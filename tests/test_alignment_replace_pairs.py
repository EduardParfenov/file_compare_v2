"""Красные тесты P2: уникальные идентичные строки в многопозиционной замене.

Проверяют требования дельты `fix-alignment-identical-replace-pairs` к
`services/alignment.py::align_units`. Вход — только синтетические PDF из
`tmp_path` (кириллица через `cyrillic_font`), без чтения `input/` и `.env`.
Все тесты написаны до реализации и должны быть красными на текущем коде.
"""

from __future__ import annotations

from pathlib import Path

import fitz

from services.alignment import _same_context, align_units
from services.pdf_handler import extract_text_and_coords

P1 = "Пункт первый общего раздела."
P2 = "Пункт второй общего раздела."
P3 = "Пункт третий общего раздела."
P4 = "Раздел второй начинается здесь."
P5 = "Общий реквизит документа."
P6 = "Общая дата оформления."
A1 = "Запись старого отчёта об остатках."
A2 = "Сводка старого отчёта по складу."
A2_EDITED = "Сводка старого отчёта по складе."
A3 = "Запись нового отчёта об остатках."
TARGET = "Идентичная строка верхней зоны."
DUPLICATE = "Повторяющаяся строка бланка."
FRAG_A = "\\57/ NeFBH"
FRAG_B = "NoGPBH #22"

# Паттерн с тем же текстовым окружением TARGET (1:1) на одной позиции:
# SequenceMatcher не выделяет TARGET в equal-блок, а _leftover_moves
# пропускает его из-за _same_context == True.
LINES_EQUAL_A = [P1, P2, A1, TARGET, A2, P3]
LINES_EQUAL_B = [P1, A1, A2, TARGET, P2, P3]

# Паттерн с блоками replace: TARGET (1:1) разнесён по разным replace-блокам,
# один из них помечает TARGET в B как used, поэтому _leftover_moves его не видит.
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


def _units_for(lines: list[str], path: Path, font_path: str) -> list[dict]:
    """Извлечь юниты из синтетического PDF."""
    pdf_path = _make_lines_pdf(path, lines, font_path)
    return extract_text_and_coords(pdf_path)["units"]


def _ops_for(units_a: list[dict], units_b: list[dict], text: str) -> list[str]:
    """Вернуть операции выравнивания для юнитов с заданным текстом."""
    return [
        item["op"] for item in align_units(units_a, units_b) if item["text"] == text
    ]


def test_unique_identical_unit_in_replace_is_equal(
    cyrillic_font: str, tmp_path: Path
) -> None:
    """1.1 Уникальная идентичная строка с тем же окружением остаётся EQUAL."""
    units_a = _units_for(LINES_EQUAL_A, tmp_path / "eq_a.pdf", cyrillic_font)
    units_b = _units_for(LINES_EQUAL_B, tmp_path / "eq_b.pdf", cyrillic_font)

    assert _ops_for(units_a, units_b, TARGET) == ["EQUAL"]


def test_unique_identical_unit_in_replace_is_moved(
    cyrillic_font: str, tmp_path: Path
) -> None:
    """1.2 Уникальная идентичная строка со сменой окружения получает MOVED."""
    units_a = _units_for(LINES_MOVED_A, tmp_path / "mv_a.pdf", cyrillic_font)
    units_b = _units_for(LINES_MOVED_B, tmp_path / "mv_b.pdf", cyrillic_font)

    aligned = align_units(units_a, units_b)
    target_items = [item for item in aligned if item["text"] == TARGET]
    assert [item["op"] for item in target_items] == ["MOVED"]
    assert target_items[0]["source_unit_id"] is not None
    assert target_items[0]["target_unit_id"] is not None
    assert sum(len(item["text"]) for item in aligned if item["op"] == "MOVED") >= len(
        TARGET
    )


def test_duplicate_hashes_in_replace_stay_delete_insert(
    cyrillic_font: str, tmp_path: Path
) -> None:
    """1.3 Дубли не получают MOVED, уникальная пара не теряется среди дублей."""
    units_a = _units_for(
        LINES_EQUAL_A + [DUPLICATE, DUPLICATE],
        tmp_path / "dup_a.pdf",
        cyrillic_font,
    )
    units_b = _units_for(
        LINES_EQUAL_B + [DUPLICATE, DUPLICATE],
        tmp_path / "dup_b.pdf",
        cyrillic_font,
    )

    assert _ops_for(units_a, units_b, TARGET) == ["EQUAL"]
    dup_ops = _ops_for(units_a, units_b, DUPLICATE)
    assert len(dup_ops) == 2
    assert "MOVED" not in dup_ops


def test_unpaired_fragments_in_replace_are_not_suppressed(
    cyrillic_font: str, tmp_path: Path
) -> None:
    """1.4 Непарные обрывки остаются DELETE/INSERT, уникальная пара исправлена."""
    units_a = _units_for(
        LINES_EQUAL_A + [FRAG_A], tmp_path / "unpaired_a.pdf", cyrillic_font
    )
    units_b = _units_for(
        LINES_EQUAL_B + [FRAG_B], tmp_path / "unpaired_b.pdf", cyrillic_font
    )

    assert _ops_for(units_a, units_b, TARGET) == ["EQUAL"]
    assert _ops_for(units_a, units_b, FRAG_A) == ["DELETE"]
    assert _ops_for(units_a, units_b, FRAG_B) == ["INSERT"]


def test_real_edit_in_replace_remains_visible(
    cyrillic_font: str, tmp_path: Path
) -> None:
    """1.5 Настоящая правка в остатке блока замены не скрывается."""
    units_a = _units_for(LINES_EQUAL_A, tmp_path / "edit_a.pdf", cyrillic_font)
    lines_b = [A2_EDITED if line == A2 else line for line in LINES_EQUAL_B]
    units_b = _units_for(lines_b, tmp_path / "edit_b.pdf", cyrillic_font)

    aligned = align_units(units_a, units_b)
    edited_ops = [
        item["op"]
        for item in aligned
        if "складу" in item["text"] or "складе" in item["text"]
    ]
    assert _ops_for(units_a, units_b, TARGET) == ["EQUAL"]
    assert set(edited_ops) & {"MODIFIED", "DELETE", "INSERT"}


def test_original_context_protects_moved_inside_replace(
    cyrillic_font: str, tmp_path: Path
) -> None:
    """1.6 Исходный контекст до подавления шума защищает MOVED внутри replace."""
    units_a = _units_for(LINES_MOVED_A, tmp_path / "ctx_a.pdf", cyrillic_font)
    units_b = _units_for(LINES_MOVED_B, tmp_path / "ctx_b.pdf", cyrillic_font)
    for unit in units_a:
        if unit["text"] == TARGET:
            unit["context_before_hashes"] = ["orig_head_a"]
            unit["context_after_hashes"] = []
    for unit in units_b:
        if unit["text"] == TARGET:
            unit["context_before_hashes"] = ["orig_head_b"]
            unit["context_after_hashes"] = ["orig_tail_b"]

    index_a = next(i for i, unit in enumerate(units_a) if unit["text"] == TARGET)
    index_b = next(i for i, unit in enumerate(units_b) if unit["text"] == TARGET)
    assert _same_context(units_a, index_a, units_b, index_b) is False
    assert _ops_for(units_a, units_b, TARGET) == ["MOVED"]
