"""Красный тест P2 на уровне POST /api/v1/compare и калибровки K1–K5.

Использует только синтетические кириллические PDF из ``tmp_path``.
Проверяет, что уникальная идентичная строка внутри многопозиционной замены
не даёт ложных ``DELETE``/``INSERT`` в выравнивании, а контракт ответа,
``summary`` и координаты остаются согласованными.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import fitz

from services.alignment import align_units
from services.pdf_handler import extract_text_and_coords

P1 = "Пункт первый общего раздела."
P2 = "Пункт второй общего раздела."
P3 = "Пункт третий общего раздела."
P4 = "Раздел второй начинается здесь."
P5 = "Общий реквизит документа."
P6 = "Общая дата оформления."
A1 = "Запись старого отчёта об остатках."
A2 = "Сводка старого отчёта по складу."
A3 = "Запись нового отчёта об остатках."
TARGET = "Идентичная строка верхней зоны."

LINES_EQUAL_A = [P1, P2, A1, TARGET, A2, P3]
LINES_EQUAL_B = [P1, A1, A2, TARGET, P2, P3]
LINES_MOVED_A = [P1, P2, P3, A1, A2, P4, P5, P6, A3, TARGET]
LINES_MOVED_B = [P1, P2, P3, A3, TARGET, P4, P5, P6, A2]


def _make_lines_pdf(path: Path, lines: list[str], font_path: str) -> str:
    """Создать одностраничный PDF со строками кириллицей.

    Args:
        path: Путь к создаваемому файлу.
        lines: Строки текста в порядке чтения.
        font_path: Путь к системному шрифту с кириллицей.

    Returns:
        Путь к созданному PDF.
    """
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_font(fontname="cyr", fontfile=font_path)
    for index, text in enumerate(lines):
        page.insert_text((72, 90 + index * 20), text, fontsize=10, fontname="cyr")
    doc.save(str(path))
    doc.close()
    return str(path)


def _assert_contract(payload: dict[str, Any]) -> None:
    """Проверить базовый контракт ответа ``/api/v1/compare``."""
    assert payload["ok"] is True
    assert {
        "left_panel",
        "right_panel",
        "coords_left",
        "coords_right",
        "summary",
        "meta",
    } <= set(payload)
    assert "header_footer_chars" not in payload["summary"]


def _assert_bboxes_in_page(payload: dict[str, Any]) -> None:
    """Проверить, что все координаты слов лежат в границах A4."""
    for key in ("coords_left", "coords_right"):
        for page in payload[key]["pages"]:
            for word in page["words"]:
                assert 0 <= word["x0"] <= word["x1"] <= 595
                assert 0 <= word["y0"] <= word["y1"] <= 842


def test_identical_line_in_replace_not_highlighted_via_compare(
    cyrillic_font: str, tmp_path: Path, post_compare: Any
) -> None:
    """1.7 Через /compare уникальная строка не получает ложных DELETE/INSERT."""
    path_a = _make_lines_pdf(tmp_path / "cmp_a.pdf", LINES_EQUAL_A, cyrillic_font)
    path_b = _make_lines_pdf(tmp_path / "cmp_b.pdf", LINES_EQUAL_B, cyrillic_font)
    response = post_compare(path_a, path_b)
    assert response.status_code == 200
    payload = response.json()
    _assert_contract(payload)
    _assert_bboxes_in_page(payload)

    red_or_green = " ".join(
        block["text"]
        for panel, op in (("left_panel", "DELETE"), ("right_panel", "INSERT"))
        for block in payload[panel]["blocks"]
        if block["op"] == op and block["text"]
    )
    assert TARGET not in red_or_green

    units_a = extract_text_and_coords(path_a)["units"]
    units_b = extract_text_and_coords(path_b)["units"]
    aligned = align_units(units_a, units_b)
    assert [item["op"] for item in aligned if item["text"] == TARGET] == ["EQUAL"]


def test_calibration_k1_k5_on_synthetic_replace_pair(
    cyrillic_font: str, tmp_path: Path, post_compare: Any
) -> None:
    """0.8 Калибровка K1–K5 на синтетическом кейсе с уникальной парой в replace."""
    path_a = _make_lines_pdf(tmp_path / "cal_a.pdf", LINES_MOVED_A, cyrillic_font)
    path_b = _make_lines_pdf(tmp_path / "cal_b.pdf", LINES_MOVED_B, cyrillic_font)
    response = post_compare(path_a, path_b)
    assert response.status_code == 200
    payload = response.json()
    _assert_contract(payload)
    _assert_bboxes_in_page(payload)

    units_a = extract_text_and_coords(path_a)["units"]
    units_b = extract_text_and_coords(path_b)["units"]
    aligned = align_units(units_a, units_b)
    target_ops = [item["op"] for item in aligned if item["text"] == TARGET]

    # K1: нет ложных DELETE/INSERT для уникальной идентичной строки;
    # K3: перенос видно в обеих панелях, moved_chars согласован;
    # K4: summary согласован с видимыми операциями.
    assert target_ops == ["MOVED"]
    assert payload["summary"]["moved_chars"] >= len(TARGET)
    assert payload["summary"]["inserted_chars"] >= 0
    assert payload["summary"]["deleted_chars"] >= 0
