"""Тесты-спецификации раздела 12 плана `fix-diff-semantics`.

Проверяют новый критерий `MOVED`: текстовое окружение и номер страницы,
а не bbox и не глобальный номер строки. Все тесты написаны до реализации
и должны быть красными на текущем коде. Файлы `input/` не используются.
"""

from __future__ import annotations

from pathlib import Path

import fitz
from playwright.sync_api import Page

from services.alignment import align_units
from services.pdf_handler import extract_text_and_coords


def _make_pdf(
    tmp_dir: Path, name: str, pages: list[list[str]], y_offset: float = 0.0
) -> str:
    """Собрать PDF со страницами и строками тела.

    Args:
        tmp_dir: Временный каталог pytest.
        name: Имя файла.
        pages: Список страниц, каждая — список строк.
        y_offset: Небольшое смещение текста по вертикали (пункты).

    Returns:
        Путь к созданному PDF.
    """
    path = tmp_dir / name
    doc = fitz.open()
    for lines in pages:
        page = doc.new_page()
        for index, line in enumerate(lines):
            page.insert_text((72, 80 + index * 20 + y_offset), line, fontsize=11)
    doc.save(str(path))
    doc.close()
    return str(path)


def _compare(page: Page, pdf_a: str, pdf_b: str) -> None:
    """Загрузить два PDF через интерфейс и нажать «Сравнить документы»."""
    for label, path in (
        ("Оригинал (PDF)", pdf_a),
        ("Новая версия (PDF)", pdf_b),
    ):
        with page.expect_file_chooser() as chooser:
            page.click(f'label:has-text("{label}")')
        chooser.value.set_files([path])
    page.click("#btnCompare")
    page.wait_for_timeout(3000)


def _unit(data: dict, text: str) -> dict:
    """Найти юнит по тексту строки."""
    return next(unit for unit in data["units"] if unit["text"].strip() == text)


def test_line_split_shifts_index_but_keeps_text_equal(tmp_path: Path) -> None:
    """Разбиение строк до фрагмента не превращает его в MOVED."""
    pdf_a = _make_pdf(
        tmp_path,
        "split_a.pdf",
        [["Alpha line", "Beta line"], ["Prev", "Target", "Next"]],
    )
    pdf_b = _make_pdf(
        tmp_path,
        "split_b.pdf",
        [["Alpha line", "Beta", "line"], ["Prev", "Target", "Next"]],
        y_offset=2.0,
    )
    data_a = extract_text_and_coords(pdf_a)
    data_b = extract_text_and_coords(pdf_b)

    # Диагностическое поле остаётся, но не должно решать судьбу фрагмента.
    assert (
        _unit(data_a, "Target")["text_index"] != _unit(data_b, "Target")["text_index"]
    )

    ops = [
        item["op"]
        for item in align_units(data_a["units"], data_b["units"])
        if item["text"].strip() == "Target"
    ]
    assert ops == ["EQUAL"]


def test_line_split_has_no_yellow_boxes(browser_page, tmp_path: Path) -> None:
    """Сдвиг индекса из-за разбиения строк не даёт жёлтую подсветку."""
    page, _ = browser_page
    pdf_a = _make_pdf(
        tmp_path,
        "split_ui_a.pdf",
        [["Alpha line", "Beta line"], ["Prev", "Target", "Next"]],
    )
    pdf_b = _make_pdf(
        tmp_path,
        "split_ui_b.pdf",
        [["Alpha line", "Beta", "line"], ["Prev", "Target", "Next"]],
        y_offset=2.0,
    )
    _compare(page, pdf_a, pdf_b)

    assert page.locator(".diff-layer .diff-word.moved").count() == 0


def test_neighbor_edit_with_near_anchor_is_equal(tmp_path: Path) -> None:
    """Правка соседей не делает фрагмент перемещённым, если есть якорь рядом."""
    pdf_a = _make_pdf(
        tmp_path,
        "anchor_a.pdf",
        [["P1", "NeighborOld", "Target", "N1Old", "N2"]],
    )
    pdf_b = _make_pdf(
        tmp_path,
        "anchor_b.pdf",
        [["P1", "Extra", "NeighborNew", "Target", "N1New", "Extra2", "N2"]],
    )
    aligned = align_units(
        extract_text_and_coords(pdf_a)["units"],
        extract_text_and_coords(pdf_b)["units"],
    )
    ops = [item["op"] for item in aligned if item["text"].strip() == "Target"]
    assert ops == ["EQUAL"]


def test_page_change_with_same_neighbors_is_moved(tmp_path: Path) -> None:
    """Тот же текст и соседи на другой странице — MOVED."""
    pdf_a = _make_pdf(tmp_path, "page_a.pdf", [["Prev", "Target", "Next"]])
    pdf_b = _make_pdf(tmp_path, "page_b.pdf", [[], ["Prev", "Target", "Next"]])
    aligned = align_units(
        extract_text_and_coords(pdf_a)["units"],
        extract_text_and_coords(pdf_b)["units"],
    )
    ops = [item["op"] for item in aligned if item["text"].strip() == "Target"]
    assert ops == ["MOVED"]


def test_modified_text_with_same_context_is_modified(tmp_path: Path) -> None:
    """Правка текста при том же окружении — MODIFIED, а не MOVED."""
    pdf_a = _make_pdf(
        tmp_path,
        "mod_a.pdf",
        [["Alpha line", "Beta line"], ["Prev", "Alpha target", "Next"]],
    )
    pdf_b = _make_pdf(
        tmp_path,
        "mod_b.pdf",
        [["Alpha line", "Beta", "line"], ["Prev", "Alpha target edited", "Next"]],
    )
    aligned = align_units(
        extract_text_and_coords(pdf_a)["units"],
        extract_text_and_coords(pdf_b)["units"],
    )
    item = next(i for i in aligned if i["text"].startswith("Alpha target"))
    assert item["op"] == "MODIFIED"
    assert item["inner_diff"] is not None


def test_moved_and_edited_text_is_moved_with_inner_diff(tmp_path: Path) -> None:
    """Перенесённая правка — MOVED с внутренним diff."""
    pdf_a = _make_pdf(tmp_path, "move_edit_a.pdf", [["Prev", "Alpha target", "Next"]])
    pdf_b = _make_pdf(
        tmp_path,
        "move_edit_b.pdf",
        [[], ["Prev", "Alpha target edited", "Next"]],
    )
    aligned = align_units(
        extract_text_and_coords(pdf_a)["units"],
        extract_text_and_coords(pdf_b)["units"],
    )
    item = next(i for i in aligned if i["text"].startswith("Alpha target"))
    assert item["op"] == "MOVED"
    assert item["inner_diff"] is not None
