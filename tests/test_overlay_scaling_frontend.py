"""Красные тесты P0.3 по спецификации fix-diff-overlay-scaling-and-lockstep.

Проверяют наблюдаемое поведение в браузере на синтетических PDF 595×842
(без `input/`): совпадение размеров canvas и diff-слоя, сохранение отношения
сторон на ширинах 1280/1024/800, подсветку внутри страницы после resize и
привязку конца линии к якорю. Написаны до реализации и должны падать.
"""

from __future__ import annotations

import re
from pathlib import Path

import fitz
import pytest
from playwright.sync_api import Page

PAGE_WIDTH = 595
PAGE_HEIGHT = 842
PAGE_RATIO = PAGE_WIDTH / PAGE_HEIGHT
WIDTHS = (1280, 1024, 800)


def _make_pdf(
    tmp_dir: Path,
    name: str,
    items: list[tuple[float, float, str]],
    footer: str,
) -> str:
    """Собрать одностраничный PDF заданного размера с текстом и колонтитулом."""
    path = tmp_dir / name
    doc = fitz.open()
    page = doc.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
    for x, y, text in items:
        page.insert_text((x, y), text, fontsize=10)
    page.insert_text((72, PAGE_HEIGHT - 20), footer, fontsize=10)
    doc.save(str(path))
    doc.close()
    return str(path)


@pytest.fixture(scope="module")
def scaling_pdfs(tmp_path_factory) -> list[str]:
    """Пара PDF: удалённая строка, изменённый хвост у правого края, колонтитул."""
    tmp_dir = tmp_path_factory.mktemp("scaling_pdfs")
    a = _make_pdf(
        tmp_dir,
        "a.pdf",
        [(72, 100, "Removed line"), (500, 300, "Edge marker"), (500, 330, "Tail A")],
        "Foot A",
    )
    b = _make_pdf(
        tmp_dir,
        "b.pdf",
        [(500, 300, "Edge marker"), (500, 330, "Tail B")],
        "Foot B",
    )
    return [a, b]


def _compare(page: Page, pdf_a: str, pdf_b: str) -> None:
    """Загрузить пару PDF через интерфейс и дождаться результата."""
    with page.expect_file_chooser() as chooser_a:
        page.click('label:has-text("Оригинал (PDF)")')
    chooser_a.value.set_files([pdf_a])
    with page.expect_file_chooser() as chooser_b:
        page.click('label:has-text("Новая версия (PDF)")')
    chooser_b.value.set_files([pdf_b])
    page.click("#btnCompare")
    page.wait_for_timeout(3000)


def _arrow_endpoint(page: Page) -> tuple[float, float]:
    """Вернуть экранные координаты конца показанной линии из атрибута d."""
    d = page.locator("svg.arrow-layer path.arrow-path").first.get_attribute("d")
    assert d is not None, "Линия не нарисована"
    numbers = [float(value) for value in re.findall(r"-?\d+(?:\.\d+)?", d)]
    svg = page.locator("svg.arrow-layer").bounding_box()
    assert svg is not None
    return svg["x"] + numbers[-2], svg["y"] + numbers[-1]


@pytest.mark.parametrize("width", WIDTHS)
def test_canvas_and_layer_share_size_and_ratio(
    browser_page, live_server: str, scaling_pdfs: list[str], width: int
) -> None:
    """1.2: canvas и слой равны по размеру, пропорции сохранены, скролла нет."""
    page, _ = browser_page
    page.set_viewport_size({"width": width, "height": 800})
    page.goto(f"{live_server}/static/index.html")
    page.wait_for_timeout(500)
    _compare(page, scaling_pdfs[0], scaling_pdfs[1])

    canvas = page.locator("#canvasContainerA canvas.page-canvas").first.bounding_box()
    layer = page.locator("#canvasContainerA .diff-layer").first.bounding_box()
    assert canvas is not None and layer is not None

    assert abs(canvas["width"] - layer["width"]) <= 1.0, (canvas, layer)
    assert abs(canvas["height"] - layer["height"]) <= 1.0, (canvas, layer)
    ratio = canvas["width"] / canvas["height"]
    assert abs(ratio - PAGE_RATIO) <= 0.01, (ratio, PAGE_RATIO)

    scroll = page.evaluate(
        "() => ({width: document.documentElement.scrollWidth, "
        "client: document.documentElement.clientWidth})"
    )
    assert scroll["width"] <= scroll["client"] + 1, scroll


def test_highlights_stay_inside_page_after_resize(
    browser_page, live_server: str, scaling_pdfs: list[str]
) -> None:
    """1.3а: боксы слов и строк колонтитула остаются внутри canvas."""
    page, _ = browser_page
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(f"{live_server}/static/index.html")
    page.wait_for_timeout(500)
    _compare(page, scaling_pdfs[0], scaling_pdfs[1])

    page.set_viewport_size({"width": 800, "height": 800})
    page.wait_for_timeout(500)
    canvas = page.locator("#canvasContainerA canvas.page-canvas").first.bounding_box()
    assert canvas is not None

    boxes = page.locator("#canvasContainerA .diff-word, #canvasContainerA .diff-line")
    assert boxes.count() >= 2, "Нет боксов для проверки попадания в страницу"
    for index in range(boxes.count()):
        box = boxes.nth(index).bounding_box()
        assert box is not None
        assert box["x"] >= canvas["x"] - 1, (index, box, canvas)
        assert box["x"] + box["width"] <= canvas["x"] + canvas["width"] + 1, (
            index,
            box,
            canvas,
        )
        assert box["y"] >= canvas["y"] - 1, (index, box, canvas)
        assert box["y"] + box["height"] <= canvas["y"] + canvas["height"] + 1, (
            index,
            box,
            canvas,
        )


def test_arrow_endpoint_stays_inside_page_after_resize(
    browser_page, live_server: str, scaling_pdfs: list[str]
) -> None:
    """1.3б: после resize конец линии остаётся в пределах страницы."""
    page, _ = browser_page
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(f"{live_server}/static/index.html")
    page.wait_for_timeout(500)
    _compare(page, scaling_pdfs[0], scaling_pdfs[1])

    deleted = page.locator("#canvasContainerA .diff-word.delete")
    assert deleted.count() >= 1, "Нет блока DELETE для проверки линии"
    deleted.first.dispatch_event("click")
    assert page.locator("svg.arrow-layer path.arrow-path").count() == 1

    page.set_viewport_size({"width": 800, "height": 800})
    page.wait_for_timeout(500)
    # Цель линии от DELETE в A находится в панели B — измеряем её canvas.
    canvas = page.locator("#canvasContainerB canvas.page-canvas").first.bounding_box()
    assert canvas is not None
    endpoint_x, _ = _arrow_endpoint(page)

    assert canvas["x"] - 1 <= endpoint_x <= canvas["x"] + canvas["width"] + 1, (
        endpoint_x,
        canvas,
    )
