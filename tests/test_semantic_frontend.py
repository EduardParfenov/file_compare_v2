"""Тесты-спецификации для этапа 4 плана `fix-diff-semantics`.

Используют реальный `static/app.js` в браузере через Playwright — не Python-порт.
Проверяют MOVED-подсветку, гаусовские стрелки по нажатию и toggle, боксы
целых строк колонтитулов без стрелок, список колонтитулов и привязку стрелки
при изменении размера окна. Тесты написаны до реализации и должны быть
красными на текущем коде.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import fitz
import pytest
from playwright.sync_api import Page


def _make_pdf(
    tmp_dir: Path,
    name: str,
    lines: list[str],
    header: str,
    footer: str,
) -> str:
    """Собрать одностраничный PDF с телом, верхним и нижним колонтитулами."""
    path = tmp_dir / name
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 20), header, fontsize=10)
    for index, line in enumerate(lines):
        page.insert_text((72, 100 + index * 24), line, fontsize=12)
    page.insert_text((72, page.rect.height - 20), footer, fontsize=10)
    doc.save(str(path))
    doc.close()
    return str(path)


@pytest.fixture(scope="module")
def semantic_pdfs(tmp_path_factory) -> Iterator[list[str]]:
    """Пара PDF: абзац перемещён, колонтитулы изменены."""
    tmp_dir = tmp_path_factory.mktemp("semantic_pdfs")
    a = _make_pdf(
        tmp_dir,
        "a.pdf",
        ["Alpha paragraph", "Beta paragraph", "Gamma paragraph"],
        "Head A",
        "Foot A",
    )
    b = _make_pdf(
        tmp_dir,
        "b.pdf",
        ["Gamma paragraph", "Alpha paragraph", "Beta paragraph"],
        "Head B",
        "Foot B",
    )
    yield [a, b]


@pytest.fixture(scope="module")
def delete_pdfs(tmp_path_factory) -> Iterator[list[str]]:
    """Пара PDF: одно предложение удалено, есть блок DELETE."""
    tmp_dir = tmp_path_factory.mktemp("delete_pdfs")
    a = _make_pdf(tmp_dir, "a.pdf", ["Keep", "Remove me", "End"], "Head", "Foot")
    b = _make_pdf(tmp_dir, "b.pdf", ["Keep", "End"], "Head", "Foot")
    yield [a, b]


def _compare(page: Page, pdf_a: str, pdf_b: str) -> None:
    """Загрузить два PDF через интерфейс и нажать «Сравнить документы»."""
    with page.expect_file_chooser() as chooser_a:
        page.click('label:has-text("Оригинал (PDF)")')
    chooser_a.value.set_files([pdf_a])
    with page.expect_file_chooser() as chooser_b:
        page.click('label:has-text("Новая версия (PDF)")')
    chooser_b.value.set_files([pdf_b])
    page.click("#btnCompare")
    page.wait_for_timeout(3000)


def test_moved_block_is_rendered_with_yellow_style(
    browser_page, semantic_pdfs: list[str]
) -> None:
    """Перемещённый абзац получает отдельный жёлтый класс MOVED."""
    page, _ = browser_page
    _compare(page, semantic_pdfs[0], semantic_pdfs[1])

    moved = page.locator(".diff-layer .diff-word.moved")
    assert moved.count() >= 1, "Ожидался хотя бы один блок MOVED на diff-слое"


def test_arrow_appears_on_click_and_hides_on_second_click(
    browser_page, delete_pdfs: list[str]
) -> None:
    """Клик по DELETE показывает стрелку, повторный клик её скрывает."""
    page, _ = browser_page
    _compare(page, delete_pdfs[0], delete_pdfs[1])

    deleted = page.locator(".diff-layer .diff-word.delete")
    assert deleted.count() >= 1, "Ожидался блок DELETE для проверки стрелки"
    deleted.first.dispatch_event("click")
    assert page.locator("svg.arrow-layer path").count() == 1

    deleted.first.dispatch_event("click")
    assert page.locator("svg.arrow-layer path").count() == 0


def test_footer_line_box_exists_and_has_no_arrow(
    browser_page, semantic_pdfs: list[str]
) -> None:
    """Колонтитул подсвечивается целой строкой и не даёт стрелки."""
    page, _ = browser_page
    _compare(page, semantic_pdfs[0], semantic_pdfs[1])

    lines = page.locator('.diff-layer .diff-line[data-stream="footer"]')
    assert lines.count() >= 1, "Ожидался бокс целой строки нижнего колонтитула"
    box = lines.first.bounding_box()
    assert box is not None and box["height"] > 0

    lines.first.dispatch_event("click")
    assert page.locator("svg.arrow-layer path").count() == 0


def test_header_footer_list_is_kept(browser_page, semantic_pdfs: list[str]) -> None:
    """Список «Изменения в колонтитулах» остаётся в интерфейсе."""
    page, _ = browser_page
    _compare(page, semantic_pdfs[0], semantic_pdfs[1])

    assert page.get_by_text("Изменения в колонтитулах").count() >= 1


def test_arrow_keeps_target_after_resize(browser_page, delete_pdfs: list[str]) -> None:
    """После изменения размера окна стрелка остаётся привязана к цели."""
    page, _ = browser_page
    _compare(page, delete_pdfs[0], delete_pdfs[1])

    deleted = page.locator(".diff-layer .diff-word.delete")
    assert deleted.count() >= 1
    deleted.first.dispatch_event("click")
    assert page.locator("svg.arrow-layer path").count() == 1
    before = page.locator("svg.arrow-layer path").first.get_attribute("d")

    page.set_viewport_size({"width": 1024, "height": 700})
    page.wait_for_timeout(500)
    after = page.locator("svg.arrow-layer path").first.get_attribute("d")

    assert before is not None and after is not None and before != after
