"""Красные калибровочные тесты (п. 1.8, 1.10, 1.11 матрицы ``tasks.md``).

Синтетический golden set строится из ``letter_case`` (пять известных правок) и
визуально одинакового бланка с разным распознанным текстом. Реальные сканы
``input/скан_1.pdf`` и ``input/скан_2.pdf`` читаются только по отдельному
явному разрешению пользователя, вне репозитория и без фрагментов текста
в тестах и отчётах.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from services.pdf_handler import _read_ocr_lines

EXPECTED_COMPARE_KEYS = {
    "ok",
    "left_panel",
    "right_panel",
    "coords_left",
    "coords_right",
    "summary",
    "meta",
}
INPUT_DIR = Path(__file__).resolve().parents[1] / "input"

HEAD_NOISE_A = [
    (72.0, 40.0, "№ 101/26-А"),
    (72.0, 52.0, "\\57/ & #2"),
    (72.0, 64.0, "TNH-OR 57"),
    (72.0, 76.0, "& / #2"),
    (72.0, 88.0, "NeFBH-TnH-or _"),
]
HEAD_NOISE_B = [
    (72.0, 40.0, "TNH-OR 57"),
    (72.0, 52.0, "57/ 2 : x2"),
    (72.0, 64.0, "№ 102/26-Б"),
    (72.0, 76.0, "& / #22"),
    (72.0, 88.0, "NoFBH-TnH-or _"),
]
HEAD_GRAPHIC_CACHE = [
    (72.0, 40.0, "БЛАНК ПРЕДПРИЯТИЯ"),
    (72.0, 52.0, "БЛАНК ПРЕДПРИЯТИЯ"),
    (72.0, 64.0, "БЛАНК ПРЕДПРИЯТИЯ"),
    (72.0, 76.0, "БЛАНК ПРЕДПРИЯТИЯ"),
    (72.0, 88.0, "БЛАНК ПРЕДПРИЯТИЯ"),
]


def _panel_texts(payload: dict[str, Any], side: str, op: str) -> list[str]:
    """Вернуть тексты блоков одной операции панели ответа /compare."""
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


def test_golden_set_k1_to_k5(
    make_visual_ocr_pair, letter_case, post_compare, normalized_pair
) -> None:
    """1.8: golden set — 5 шумовых зон подавлены, 5 правок и MOVED сохранены."""
    from services.visual_patch_filter import select_visual_noise_pairs

    body_a = [line for line in letter_case["lines_a"] if line[1] >= 100.0]
    body_b = [line for line in letter_case["lines_b"] if line[1] >= 100.0]
    path_a, path_b = make_visual_ocr_pair(
        [*HEAD_GRAPHIC_CACHE, *body_a],
        [*HEAD_GRAPHIC_CACHE, *body_b],
        [*HEAD_NOISE_A, *body_a],
        [*HEAD_NOISE_B, *body_b],
        "golden_set",
    )

    norm_a, norm_b = normalized_pair(path_a, path_b)
    lines_a, heights_a = _read_ocr_lines(norm_a, {1})
    lines_b, heights_b = _read_ocr_lines(norm_b, {1})
    drop_a, drop_b = select_visual_noise_pairs(
        norm_a, norm_b, lines_a, lines_b, {**heights_a, **heights_b}
    )
    assert len(drop_a) == len(HEAD_NOISE_A) and len(drop_b) == len(HEAD_NOISE_B)

    response = post_compare(path_a, path_b)
    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == EXPECTED_COMPARE_KEYS

    # K1: ложные подсветки в верхней зоне бланка/номера отсутствуют.
    changed = _panel_texts(payload, "left_panel", "DELETE") + _panel_texts(
        payload, "right_panel", "INSERT"
    )
    noise_tokens = (
        "101/26",
        "102/26",
        "NeFBH",
        "NoFBH",
        "TnH-or",
        "#2",
        "#22",
        "TNH-OR",
    )
    assert [
        token for token in noise_tokens if any(token in text for text in changed)
    ] == []

    # K2: все пять известных правок видимы.
    edits = letter_case["edits"]
    assert any(
        edits["insert"] in text
        for text in _panel_texts(payload, "right_panel", "INSERT")
    )
    left_text = "".join(
        str(block.get("text", "")) for block in payload["left_panel"]["blocks"]
    )
    right_text = "".join(
        str(block.get("text", "")) for block in payload["right_panel"]["blocks"]
    )
    assert edits["before"] in left_text and edits["before"] not in right_text
    assert edits["after"] in right_text and edits["after"] not in left_text

    # K3: переносы получают MOVED, ложный INSERT колонтитула отсутствует.
    assert "INSERT" not in _zone_ops(payload, "coords_right")
    assert "DELETE" not in _zone_ops(payload, "coords_left")
    for side in ("left_panel", "right_panel"):
        moved = _panel_texts(payload, side, "MOVED")
        for marker in ("moved_phrase", "moved_signature", "reordered"):
            assert any(edits[marker] in text for text in moved), (side, marker)

    # K4: summary согласован, координаты в границах.
    summary = payload["summary"]
    assert "header_footer_chars" not in summary
    assert summary["equal_chars"] > 0
    assert summary["inserted_chars"] > 0
    assert summary["deleted_chars"] > 0
    assert summary["moved_chars"] > 0
    _assert_bboxes_inside(payload)


def test_vl_diagnostic_stays_isolated(
    make_visual_ocr_pair, post_compare, monkeypatch
) -> None:
    """1.10: /compare не вызывает vLLM и не зависит от VL-диагностики."""
    import main
    from services import visual_patch_filter  # noqa: F401

    def _forbidden(*args, **kwargs):
        raise AssertionError("vLLM не должен вызываться внутри /api/v1/compare")

    monkeypatch.setattr(main.vllm_client, "stream_analysis", _forbidden)
    monkeypatch.setattr(main.vllm_client, "stream_analysis_with_image", _forbidden)
    diagnostic = getattr(main, "ocr_quality_check", None)
    if diagnostic is not None:
        monkeypatch.setattr(main, "ocr_quality_check", _forbidden)

    body = (72.0, 300.0, "Основной текст письма.")
    path_a, path_b = make_visual_ocr_pair(
        [HEAD_GRAPHIC_CACHE[0], body],
        None,
        [HEAD_NOISE_A[0], body],
        [HEAD_NOISE_B[0], body],
        "vl_isolated",
    )
    response = post_compare(path_a, path_b)

    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == EXPECTED_COMPARE_KEYS
    assert payload["summary"]["deleted_chars"] == 0
    assert payload["summary"]["inserted_chars"] == 0


def test_calibration_on_authorized_scans(
    post_compare, monkeypatch, normalized_pair
) -> None:
    """1.11: на разрешённых сканах правки и MOVED сохранены, шум в голове."""
    import main
    from services.pdf_handler import prepare_ocr_pair, pages_without_text_layer
    from services.visual_patch_filter import select_visual_noise_pairs

    path_a = INPUT_DIR / "скан_1.pdf"
    path_b = INPUT_DIR / "скан_2.pdf"
    assert path_a.is_file() and path_b.is_file()

    def _forbidden(*args, **kwargs):
        raise AssertionError("vLLM не должен вызываться при сравнении сканов")

    monkeypatch.setattr(main.vllm_client, "stream_analysis", _forbidden)
    monkeypatch.setattr(main.vllm_client, "stream_analysis_with_image", _forbidden)

    response = post_compare(str(path_a), str(path_b))
    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == EXPECTED_COMPARE_KEYS
    assert payload["summary"]["equal_chars"] >= 1340
    assert payload["summary"]["moved_chars"] >= 54
    assert payload["summary"]["inserted_chars"] <= 155
    assert payload["summary"]["deleted_chars"] <= 85
    for side in ("left_panel", "right_panel"):
        moved = _panel_texts(payload, side, "MOVED")
        assert len(moved) >= 2, side
        assert moved, side

    ocr_pages_a = set(pages_without_text_layer(str(path_a)))
    ocr_pages_b = set(pages_without_text_layer(str(path_b)))
    norm_a, norm_b = normalized_pair(str(path_a), str(path_b))
    data_a, data_b = prepare_ocr_pair(norm_a, norm_b, ocr_pages_a, ocr_pages_b)
    assert data_a["units"] and data_b["units"]
    original_a, heights_a = _read_ocr_lines(norm_a, ocr_pages_a)
    original_b, heights_b = _read_ocr_lines(norm_b, ocr_pages_b)
    drop_a, drop_b = select_visual_noise_pairs(
        norm_a, norm_b, original_a, original_b, {**heights_a, **heights_b}
    )
    assert len(drop_a) == len(drop_b) and len(drop_a) >= 1
    for key in drop_a | drop_b:
        assert key[1] < 225.0, "подавление не должно затрагивать тело документа"
    _assert_bboxes_inside(payload)
