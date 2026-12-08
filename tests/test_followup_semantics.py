"""Тесты-спецификации уточнений плана от 2026-12-08.

Проверяют пять пунктов раздела 11 ``PLAN-fix-diff-semantics.md``:
MOVED по текстовой позиции, отсутствие треугольников у линий,
распознавание нумерованных колонтитулов по шаблону, непустой список
изменений в AI-панели и отсутствие контура у жёлтого блока MOVED.

Тесты написаны до реализации и должны быть красными на текущем коде.
"""

from __future__ import annotations

from pathlib import Path

import fitz
from playwright.sync_api import Page

from services.alignment import align_units
from services.pdf_handler import extract_text_and_coords


def _make_pdf(
    tmp_dir: Path,
    name: str,
    lines: list[str],
    *,
    footers: list[str] | None = None,
    x: float = 72.0,
) -> str:
    """Собрать PDF с телом и, опционально, нижними колонтитулами.

    Args:
        tmp_dir: Временный каталог pytest.
        name: Имя файла.
        lines: Строки тела (по одной на страницу).
        footers: Колонтитулы по страницам; None — без колонтитулов.
        x: Горизонтальное смещение текста (пункты).

    Returns:
        Путь к созданному PDF.
    """
    path = tmp_dir / name
    doc = fitz.open()
    for index, line in enumerate(lines):
        page = doc.new_page()
        page.insert_text((x, 100), line, fontsize=12)
        if footers and index < len(footers):
            page.insert_text((x, page.rect.height - 20), footers[index], fontsize=10)
    doc.save(str(path))
    doc.close()
    return str(path)


def _shifted_pair(tmp_dir: Path) -> tuple[str, str]:
    """Два PDF с одинаковым текстом и порядком, но сдвигом поля на 3 pt."""
    lines = ["Alpha paragraph", "Beta paragraph", "Gamma paragraph"]
    return (
        _make_pdf(tmp_dir, "shift_a.pdf", lines),
        _make_pdf(tmp_dir, "shift_b.pdf", lines, x=75.0),
    )


def _moved_pair(tmp_dir: Path) -> tuple[str, str]:
    """Два PDF, в которых абзацы реально переставлены в тексте."""
    return (
        _make_pdf(tmp_dir, "moved_a.pdf", ["Alpha", "Beta", "Gamma"]),
        _make_pdf(tmp_dir, "moved_b.pdf", ["Gamma", "Alpha", "Beta"]),
    )


def _paged_pair(tmp_dir: Path) -> tuple[str, str]:
    """Четырёхстраничные PDF с разными номерами внизу; номер 4 изменён на 9."""
    footers_a = ["Page 1", "Page 2", "Page 3", "Page 4"]
    footers_b = ["Page 1", "Page 2", "Page 3", "Page 9"]
    return (
        _make_pdf(
            tmp_dir,
            "pages_a.pdf",
            [f"Body page {i}" for i in range(1, 5)],
            footers=footers_a,
        ),
        _make_pdf(
            tmp_dir,
            "pages_b.pdf",
            [f"Body page {i}" for i in range(1, 5)],
            footers=footers_b,
        ),
    )


def _delete_pair(tmp_dir: Path) -> tuple[str, str]:
    """Пара PDF с удалённым предложением — источник красной линии."""
    return (
        _make_pdf(tmp_dir, "del_a.pdf", ["Keep", "Remove me", "End"]),
        _make_pdf(tmp_dir, "del_b.pdf", ["Keep", "End"]),
    )


def _compare(page: Page, pdf_a: str, pdf_b: str, wait_ms: int = 3000) -> None:
    """Загрузить два PDF через интерфейс и нажать «Сравнить документы»."""
    for label, path in (
        ("Оригинал (PDF)", pdf_a),
        ("Новая версия (PDF)", pdf_b),
    ):
        with page.expect_file_chooser() as chooser:
            page.click(f'label:has-text("{label}")')
        chooser.value.set_files([path])
    page.click("#btnCompare")
    page.wait_for_timeout(wait_ms)


def test_geometric_shift_is_not_moved(tmp_path: Path) -> None:
    """Сдвиг полей без смены порядка текста не даёт MOVED."""
    pdf_a, pdf_b = _shifted_pair(tmp_path)
    data_a = extract_text_and_coords(pdf_a)
    data_b = extract_text_and_coords(pdf_b)

    result = align_units(data_a["units"], data_b["units"])

    assert not [item for item in result if item["op"] == "MOVED"]


def test_geometric_shift_has_no_yellow_boxes(browser_page, tmp_path: Path) -> None:
    """Сдвинутый, но не перемещённый текст не получает жёлтый бокс."""
    page, _ = browser_page
    pdf_a, pdf_b = _shifted_pair(tmp_path)
    _compare(page, pdf_a, pdf_b)

    assert page.locator(".diff-layer .diff-word.moved").count() == 0


def test_arrows_have_no_triangle_markers(browser_page, tmp_path: Path) -> None:
    """У линий нет треугольных наконечников."""
    page, _ = browser_page
    pdf_a, pdf_b = _delete_pair(tmp_path)
    _compare(page, pdf_a, pdf_b)

    deleted = page.locator(".diff-layer .diff-word.delete")
    assert deleted.count() >= 1
    deleted.first.dispatch_event("click")

    path = page.locator("svg.arrow-layer path.arrow-path")
    assert path.count() == 1
    assert path.first.get_attribute("marker-end") is None
    assert page.locator("svg.arrow-layer marker").count() == 0
    assert page.locator("svg.arrow-layer polygon").count() == 0


def test_unique_page_number_footers_are_recognized(tmp_path: Path) -> None:
    """Разные номера страниц распознаются как один повторяющийся колонтитул."""
    for pdf_path in _paged_pair(tmp_path):
        data = extract_text_and_coords(pdf_path)

        assert data["page_count"] == 4
        for page in data["pages"]:
            assert page["footer_text"].startswith("Page")
            assert len(page["footer_lines"]) == 1
            assert "Page" not in page["text"]


def test_multipage_footer_changes_are_visible_in_ui(
    browser_page, tmp_path: Path
) -> None:
    """На многостраничном PDF список и боксы колонтитулов не пусты."""
    page, _ = browser_page
    pdf_a, pdf_b = _paged_pair(tmp_path)
    _compare(page, pdf_a, pdf_b, wait_ms=4500)

    section = page.locator("#headerFooterSection")
    assert section.is_visible()
    assert "изменения в колонтитулах" in section.inner_text().lower()
    assert page.locator("#aiPanelContent #headerFooterList").count() == 1
    assert page.locator("#headerFooterList .hf-item").count() >= 1

    lines = page.locator('.diff-layer .diff-line[data-stream="footer"]')
    assert lines.count() >= 1
    assert lines.first.evaluate("e => getComputedStyle(e).outlineStyle") == "none"

    lines.first.dispatch_event("click")
    assert page.locator("svg.arrow-layer path").count() == 0


def test_moved_box_has_no_outline(browser_page, tmp_path: Path) -> None:
    """Жёлтый блок MOVED сохраняет заливку, но не имеет контура."""
    page, _ = browser_page
    pdf_a, pdf_b = _moved_pair(tmp_path)
    _compare(page, pdf_a, pdf_b)

    moved = page.locator(".diff-layer .diff-word.moved")
    assert moved.count() >= 1
    style = moved.first.evaluate(
        "e => ({outline: getComputedStyle(e).outlineStyle, "
        "background: getComputedStyle(e).backgroundColor})"
    )
    assert style["outline"] == "none"
    assert style["background"] == "rgba(234, 179, 8, 0.3)"
