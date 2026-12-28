"""Калибровочные метрики K1–K5 качества OCR (improve-scanned-ocr-quality).

Проверяют пункт 1.10 матрицы ``tasks.md`` на синтетическом письме с
контролируемым мусором бланка и пятью известными правками. Файлы ``input/``
не читаются; реальные кейсы подключаются только по отдельному разрешению.
"""

from __future__ import annotations

from typing import Any

EXPECTED_COMPARE_KEYS = {
    "ok",
    "left_panel",
    "right_panel",
    "coords_left",
    "coords_right",
    "summary",
    "meta",
}


def _texts(payload: dict[str, Any], side: str, op: str) -> list[str]:
    """Вернуть тексты блоков одной операции из панели ответа /compare."""
    return [
        str(block.get("text", ""))
        for block in payload[side]["blocks"]
        if block["op"] == op and block.get("text")
    ]


def _zone_ops(payload: dict[str, Any], side: str) -> set[str]:
    """Вернуть набор операций строк колонтитулов одной панели."""
    return {
        str(line["op"])
        for page in payload[side]["pages"]
        for field in ("header_lines", "footer_lines")
        for line in page[field]
    }


def _assert_bboxes_inside(payload: dict[str, Any]) -> None:
    """Проверить, что координаты слов и строк лежат в границах страниц."""
    for side in ("coords_left", "coords_right"):
        for page in payload[side]["pages"]:
            width, height = page["width"], page["height"]
            for item in [*page["words"], *page["blocks"]]:
                assert 0 <= item["x0"] <= item["x1"] <= width + 1
                assert 0 <= item["y0"] <= item["y1"] <= height + 1
            for field in ("header_lines", "footer_lines"):
                for line in page[field]:
                    assert 0 <= line["bbox"][0] <= line["bbox"][2] <= width + 1
                    assert 0 <= line["bbox"][1] <= line["bbox"][3] <= height + 1


def test_calibration_metrics_k1_to_k5(
    make_letter_scans, letter_case, post_compare
) -> None:
    """1.10: K1–K5 выполняются на синтетическом письме с мусором и пятью правками."""
    path_a, path_b = make_letter_scans(
        letter_case["lines_a"], letter_case["lines_b"], "calibration"
    )
    response = post_compare(path_a, path_b)

    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == EXPECTED_COMPARE_KEYS

    deletes = _texts(payload, "left_panel", "DELETE")
    inserts = _texts(payload, "right_panel", "INSERT")
    changed = deletes + inserts

    # K1: ложные подсветки в области бланка/номера отсутствуют.
    garbage_hits = [
        token
        for token in letter_case["garbage"]
        if any(token in text for text in changed)
    ]
    assert garbage_hits == []

    # K2: все пять известных правок остаются видимыми.
    edits = letter_case["edits"]
    assert any(edits["insert"] in text for text in inserts)
    left_text = "".join(
        str(block.get("text", ""))
        for block in payload["left_panel"]["blocks"]
        if block["op"] != "MOVED"
    )
    right_text = "".join(
        str(block.get("text", ""))
        for block in payload["right_panel"]["blocks"]
        if block["op"] != "MOVED"
    )
    assert edits["before"] in left_text and edits["before"] not in right_text
    assert edits["after"] in right_text and edits["after"] not in left_text

    # K3: переносы получают MOVED, а не INSERT колонтитула.
    assert "INSERT" not in _zone_ops(payload, "coords_right")
    assert "DELETE" not in _zone_ops(payload, "coords_left")
    for side in ("left_panel", "right_panel"):
        moved = _texts(payload, side, "MOVED")
        for marker in ("moved_phrase", "moved_signature", "reordered"):
            assert any(edits[marker] in text for text in moved), (side, marker)

    # K4: summary согласован с видимыми операциями, без счётчика колонтитулов.
    summary = payload["summary"]
    assert "header_footer_chars" not in summary
    assert summary["equal_chars"] > 0
    assert summary["inserted_chars"] > 0
    assert summary["deleted_chars"] > 0
    assert summary["moved_chars"] > 0
    _assert_bboxes_inside(payload)
