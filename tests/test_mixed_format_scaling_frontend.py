"""Тесты спецификации mixed-форматов в реальном браузере (план 1.5).

Синтетические PDF (без `input/`): альбомная страница 842×595 и две портретные
595×842. Проверяем на ширинах 1280/1024/800: совпадение canvas и слоя,
пропорции, отсутствие горизонтальной прокрутки, заполнение доступной ширины
портретной страницей и попадание боксов внутрь страницы.
"""

from __future__ import annotations

from pathlib import Path

import fitz
import pytest
from playwright.sync_api import Page

WIDTHS = (1280, 1024, 800)
LANDSCAPE = (842, 595)
PORTRAIT = (595, 842)


def _make_pdf(tmp_dir: Path, name: str, changed: bool) -> str:
    """Собрать трёхстраничный PDF: альбом + две портретные страницы."""
    path = tmp_dir / name
    doc = fitz.open()
    sizes = (LANDSCAPE, PORTRAIT, PORTRAIT)
    for index, (page_width, page_height) in enumerate(sizes, start=1):
        page = doc.new_page(width=page_width, height=page_height)
        # На альбомной странице версия А содержит удаляемую строку.
        if index == 1 and not changed:
            page.insert_text((72, 100), "Removed line", fontsize=10)
        page.insert_text((72, 150), "Kept line", fontsize=10)
        footer = f"Page {index} changed" if changed else f"Page {index}"
        page.insert_text((72, page_height - 20), footer, fontsize=10)
    doc.save(str(path))
    doc.close()
    return str(path)


@pytest.fixture(scope="module")
def mixed_pdfs(tmp_path_factory) -> list[str]:
    """Пара PDF с смешанными форматами и разными колонтитулами."""
    tmp_dir = tmp_path_factory.mktemp("mixed_format_pdfs")
    return [
        _make_pdf(tmp_dir, "a.pdf", changed=False),
        _make_pdf(tmp_dir, "b.pdf", changed=True),
    ]


def _compare(page: Page, pdf_a: str, pdf_b: str) -> None:
    """Загрузить оба PDF через интерфейс и дождаться результата."""
    with page.expect_file_chooser() as chooser_a:
        page.click('label:has-text("Оригинал (PDF)")')
    chooser_a.value.set_files([pdf_a])
    with page.expect_file_chooser() as chooser_b:
        page.click('label:has-text("Новая версия (PDF)")')
    chooser_b.value.set_files([pdf_b])
    page.click("#btnCompare")
    page.wait_for_timeout(3000)


def _available_width(page: Page) -> float:
    """Доступная ширина контейнера панели A в пикселях."""
    return page.evaluate(
        "() => document.getElementById('canvasContainerA').clientWidth"
    )


@pytest.mark.parametrize("width", WIDTHS)
def test_portrait_takes_available_width(
    browser_page, live_server: str, mixed_pdfs: list[str], width: int
) -> None:
    """1.5: портретная страница занимает всю доступную ширину.

    Вход: документ 842×595 + 595×842 + 595×842, окно ``width`` px.
    Ожидаемо: ширина портретной страницы ≈ доступной ширине панели.
    До правки: общий k от альбомной страницы даёт ≈ 0,707 от доступной ширины.
    """
    page, _ = browser_page
    page.set_viewport_size({"width": width, "height": 800})
    page.goto(f"{live_server}/static/index.html")
    page.wait_for_timeout(500)
    _compare(page, mixed_pdfs[0], mixed_pdfs[1])

    available = _available_width(page)
    portrait = page.locator(
        "#canvasContainerA .page-wrap[data-page-num='2'] canvas.page-canvas"
    ).bounding_box()
    assert portrait is not None
    assert abs(portrait["width"] - available) <= 1.0, (portrait, available)


@pytest.mark.parametrize("width", WIDTHS)
def test_layers_and_ratios_without_scroll(
    browser_page, live_server: str, mixed_pdfs: list[str], width: int
) -> None:
    """1.5 (страж): canvas и слой совпадают, пропорции сохранены, скролла нет.

    Вход: тот же mixed-документ, окно ``width`` px.
    Ожидаемо: границы canvas и слоя совпадают, соотношение сторон каждой страницы
    равно MediaBox.width/MediaBox.height, горизонтальной прокрутки нет.
    """
    page, _ = browser_page
    page.set_viewport_size({"width": width, "height": 800})
    page.goto(f"{live_server}/static/index.html")
    page.wait_for_timeout(500)
    _compare(page, mixed_pdfs[0], mixed_pdfs[1])

    for page_num, ratio in (
        (1, LANDSCAPE[0] / LANDSCAPE[1]),
        (2, PORTRAIT[0] / PORTRAIT[1]),
    ):
        canvas = page.locator(
            f"#canvasContainerA .page-wrap[data-page-num='{page_num}'] canvas.page-canvas"
        ).bounding_box()
        layer = page.locator(
            f"#canvasContainerA .page-wrap[data-page-num='{page_num}'] .diff-layer"
        ).bounding_box()
        assert canvas is not None and layer is not None
        assert abs(canvas["width"] - layer["width"]) <= 1.0, (canvas, layer)
        assert abs(canvas["height"] - layer["height"]) <= 1.0, (canvas, layer)
        assert abs(canvas["width"] / canvas["height"] - ratio) <= 0.01

    scroll = page.evaluate(
        "() => ({width: document.documentElement.scrollWidth, "
        "client: document.documentElement.clientWidth})"
    )
    assert scroll["width"] <= scroll["client"] + 1, scroll


def test_highlights_inside_own_page_after_resize(
    browser_page, live_server: str, mixed_pdfs: list[str]
) -> None:
    """1.6а (страж): боксы слов и колонтитулов остаются внутри своей страницы.

    Вход: mixed-документ, окно 1280 px → resize до 800 px.
    Ожидаемо: каждый бокс лежит внутри canvas своей страницы.
    """
    page, _ = browser_page
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(f"{live_server}/static/index.html")
    page.wait_for_timeout(500)
    _compare(page, mixed_pdfs[0], mixed_pdfs[1])
    page.set_viewport_size({"width": 800, "height": 800})
    page.wait_for_timeout(500)

    total_boxes = 0
    for page_num in (1, 2):
        wrap = page.locator(f"#canvasContainerA .page-wrap[data-page-num='{page_num}']")
        canvas = wrap.locator("canvas.page-canvas").bounding_box()
        assert canvas is not None
        boxes = wrap.locator(".diff-word, .diff-line")
        # На неизменённой странице боксов может не быть — проверяем те, что есть.
        total_boxes += boxes.count()
        for index in range(boxes.count()):
            box = boxes.nth(index).bounding_box()
            assert box is not None
            assert box["x"] >= canvas["x"] - 1
            assert box["x"] + box["width"] <= canvas["x"] + canvas["width"] + 1
            assert box["y"] >= canvas["y"] - 1
            assert box["y"] + box["height"] <= canvas["y"] + canvas["height"] + 1
    assert total_boxes >= 1, "Нет боксов для проверки попадания в страницу"
