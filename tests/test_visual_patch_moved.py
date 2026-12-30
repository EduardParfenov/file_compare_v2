"""Красные тесты защиты MOVED и страниц с текстовым слоем (п. 1.6–1.7).

Входы — синтетические сканы и смешанный PDF из ``tmp_path``; ``input/`` и
``.env`` не читаются.
"""

from __future__ import annotations

from typing import Any

from services.pdf_handler import (
    extract_text_and_coords,
    pages_without_text_layer,
    prepare_ocr_pair,
)

NOISE_A = (72.0, 160.0, "№ 101/26-А")
NOISE_B = (72.0, 160.0, "TNH-OR 57")
NEUTRAL_GRAPHIC = (72.0, 160.0, "ГРАФИЧЕСКИЙ БЛАНК")


def _panel_texts(payload: dict[str, Any], side: str, op: str) -> list[str]:
    """Вернуть тексты блоков одной операции панели ответа /compare."""
    return [
        str(block.get("text", ""))
        for block in payload[side]["blocks"]
        if block["op"] == op and block.get("text")
    ]


def test_moved_context_intact_after_patch_filter(
    make_visual_ocr_pair, post_compare, monkeypatch, normalized_pair
) -> None:
    """1.6: визуальная шумовая пара среди соседей не ломает MOVED и контекст."""
    lines_a = [
        (72.0, 100.0, "Срок рассмотрения установлен."),
        (72.0, 120.0, "Уникальная строка А один"),
        (72.0, 140.0, "Уникальная строка А два"),
        NOISE_A,
        (72.0, 180.0, "Инженер АСУТП Петров"),
        (72.0, 200.0, "Копия: Примерову"),
        (72.0, 220.0, "Отдел кадров"),
    ]
    lines_b = [
        (72.0, 100.0, "Уникальная строка Б один"),
        (72.0, 120.0, "Уникальная строка Б два"),
        (72.0, 140.0, "Срок рассмотрения установлен."),
        NOISE_B,
        (72.0, 180.0, "Инженер АСУТП Петров"),
        (72.0, 500.0, "Дополнительный абзац Б"),
        (72.0, 520.0, "Заключительная строка Б"),
    ]
    graphic_a = [NEUTRAL_GRAPHIC if line == NOISE_A else line for line in lines_a]
    graphic_b = [NEUTRAL_GRAPHIC if line == NOISE_B else line for line in lines_b]
    path_a, path_b = make_visual_ocr_pair(
        graphic_a, graphic_b, lines_a, lines_b, "moved_patch"
    )

    from services.pdf_handler import _read_ocr_lines
    from services.visual_patch_filter import select_visual_noise_pairs

    norm_a, norm_b = normalized_pair(path_a, path_b)
    orig_a, heights_a = _read_ocr_lines(norm_a, {1})
    orig_b, heights_b = _read_ocr_lines(norm_b, {1})
    drop_a, drop_b = select_visual_noise_pairs(
        norm_a, norm_b, orig_a, orig_b, {**heights_a, **heights_b}
    )
    assert NOISE_A[2] in {key[3] for key in drop_a}
    assert NOISE_B[2] in {key[3] for key in drop_b}

    data_a, _ = prepare_ocr_pair(norm_a, norm_b, {1}, {1})
    moved = [
        unit for unit in data_a["units"] if "Инженер АСУТП Петров" in str(unit["text"])
    ]
    assert moved and moved[0].get("context_before_hashes")

    response = post_compare(path_a, path_b)
    assert response.status_code == 200
    payload = response.json()
    from services import visual_patch_filter as vpf

    monkeypatch.setattr(vpf, "select_visual_noise_pairs", lambda *args: (set(), set()))
    baseline = post_compare(path_a, path_b).json()
    for side in ("left_panel", "right_panel"):
        assert _panel_texts(payload, side, "MOVED") == _panel_texts(
            baseline, side, "MOVED"
        ), side
    assert payload["summary"]["moved_chars"] == baseline["summary"]["moved_chars"]


def test_native_text_layer_untouched_by_patch_filter(
    make_mixed_pdf, post_compare, normalized_pair
) -> None:
    """1.7: страница с исходным текстовым слоем не проходит визуальный фильтр."""
    from services.visual_patch_filter import select_visual_noise_pairs

    path_a = make_mixed_pdf("mixed_patch_a.pdf")
    path_b = make_mixed_pdf("mixed_patch_b.pdf")
    ocr_pages = set(pages_without_text_layer(path_a))
    assert ocr_pages == {2}

    assert select_visual_noise_pairs(path_a, path_b, {}, {}, {}) == (set(), set())

    norm_a, _ = normalized_pair(path_a, path_a)
    baseline = extract_text_and_coords(norm_a, ocr_pages)
    response = post_compare(path_a, path_b)

    assert response.status_code == 200
    payload = response.json()
    for side in ("coords_left", "coords_right"):
        expected = baseline["pages"][0]["words"]
        actual = payload[side]["pages"][0]["words"]
        assert [word["word"] for word in actual] == [word["word"] for word in expected]
        assert [word["global_char_start"] for word in actual] == [
            word["global_char_start"] for word in expected
        ]
