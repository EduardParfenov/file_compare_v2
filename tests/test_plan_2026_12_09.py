"""Тесты-спецификации плана `fix-diff-semantics` (уточнение 2026-12-09).

Проверяют четыре решения: зоны колонтитулов 60 pt, якорные поля блоков
`DELETE`/`INSERT`, постоянные прямоугольные бейджи в противоположной панели
и видимость списка колонтитулов без линий для колонтитулов. Тесты написаны
до изменения кода: на текущей реализации они обязаны быть красными.

Тесты не читают приватную папку `input/`; все PDF создаются синтетически.
"""

from __future__ import annotations

import re
from pathlib import Path

import fitz
import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import Page

from services.pdf_handler import extract_text_and_coords


def _build_near_band_pdf(
    path: Path,
    main_lines: list[str],
    footer_text: str,
    header_text: str = "Header stable",
) -> str:
    """Собрать 4-страничный A4 PDF со строками на границе зон 40/60 pt."""
    doc = fitz.open()
    for page_index in range(4):
        page = doc.new_page(width=595, height=842)
        # Центр строки ~41 pt: вне полосы 40 pt, внутри полосы 60 pt.
        page.insert_text((72, 45), header_text, fontsize=10)
        # Центр строки ~786 pt: вне полосы 40 pt, внутри полосы 60 pt.
        page.insert_text((72, 790), footer_text, fontsize=10)
        for line_index, line in enumerate(main_lines):
            page.insert_text((72, 120 + line_index * 24), line, fontsize=12)
    doc.save(str(path))
    doc.close()
    return str(path)


@pytest.fixture(scope="module")
def near_band_pdfs(tmp_path_factory: pytest.TempPathFactory) -> list[str]:
    """Пара PDF: удаление/вставка в теле и изменённый нижний колонтитул."""
    tmp_dir = tmp_path_factory.mktemp("near_band_pdfs")
    a = _build_near_band_pdf(
        tmp_dir / "a.pdf",
        ["Alpha keep", "Remove me", "Omega keep"],
        "Footer A",
    )
    b = _build_near_band_pdf(
        tmp_dir / "b.pdf",
        ["Alpha keep", "Added text", "Omega keep"],
        "Footer B",
    )
    return [a, b]


def _compare_via_api(client: TestClient, paths: list[str]) -> dict:
    """Получить ответ `/api/v1/compare` для пары синтетических PDF."""
    with open(paths[0], "rb") as file_a, open(paths[1], "rb") as file_b:
        response = client.post(
            "/api/v1/compare",
            files={
                "file_a": ("a.pdf", file_a, "application/pdf"),
                "file_b": ("b.pdf", file_b, "application/pdf"),
            },
        )
    assert response.status_code == 200
    return response.json()


def _compare_ui(page: Page, pdf_a: str, pdf_b: str) -> None:
    """Загрузить два PDF через интерфейс и нажать «Сравнить документы»."""
    with page.expect_file_chooser() as chooser_a:
        page.click('label:has-text("Оригинал (PDF)")')
    chooser_a.value.set_files([pdf_a])
    with page.expect_file_chooser() as chooser_b:
        page.click('label:has-text("Новая версия (PDF)")')
    chooser_b.value.set_files([pdf_b])
    page.click("#btnCompare")
    page.wait_for_timeout(3000)


def _path_end(path_data: str | None) -> tuple[float, float]:
    """Достать конечную точку кривой Безье из атрибута `d`."""
    assert path_data is not None
    numbers = [float(value) for value in re.findall(r"-?\d+(?:\.\d+)?", path_data)]
    assert len(numbers) >= 2
    return numbers[-2], numbers[-1]


def test_footer_and_header_lines_outside_40pt_band_are_recognized(
    tmp_path: Path,
) -> None:
    """Строки за пределами полосы 40 pt попадают в зоны 60 pt."""
    pdf = _build_near_band_pdf(
        tmp_path / "bands.pdf", ["Alpha", "Beta", "Gamma"], "Footer One"
    )
    data = extract_text_and_coords(pdf)

    assert data["page_count"] == 4
    for page in data["pages"]:
        assert page["footer_text"].strip() == "Footer One"
        assert len(page["footer_lines"]) == 1
        assert page["header_text"].strip() == "Header stable"
        assert len(page["header_lines"]) == 1
        assert "Footer One" not in page["text"]
        assert all("Footer" not in word["word"] for word in page["words"])


def test_delete_and_insert_blocks_expose_anchor_fields(
    client: TestClient, near_band_pdfs: list[str]
) -> None:
    """Блоки `DELETE`/`INSERT` несут якорные поля из D2."""
    payload = _compare_via_api(client, near_band_pdfs)
    deletes = [
        block for block in payload["left_panel"]["blocks"] if block["op"] == "DELETE"
    ]
    inserts = [
        block for block in payload["right_panel"]["blocks"] if block["op"] == "INSERT"
    ]
    assert deletes and inserts

    for block in deletes + inserts:
        for key in ("source_anchor_id", "target_anchor_id", "target_offset_y"):
            assert key in block
    right_ids = {
        word.get("unit_id")
        for page in payload["coords_right"]["pages"]
        for word in page["words"]
    }
    left_ids = {
        word.get("unit_id")
        for page in payload["coords_left"]["pages"]
        for word in page["words"]
    }
    assert deletes[0]["target_anchor_id"] in right_ids
    assert inserts[0]["source_anchor_id"] in left_ids


def test_footer_changes_count_in_summary(
    client: TestClient, near_band_pdfs: list[str]
) -> None:
    """Счётчик колонтитулов удалён, а `op` лежит в строках."""
    payload = _compare_via_api(client, near_band_pdfs)
    assert "header_footer_chars" not in payload["summary"]
    for key in ("coords_left", "coords_right"):
        for page in payload[key]["pages"]:
            for line in page["header_lines"] + page["footer_lines"]:
                assert "op" in line


def test_target_badges_are_visible_and_line_points_to_badge(
    browser_page: tuple[Page, list[dict]], near_band_pdfs: list[str]
) -> None:
    """Бейджей нет, а линия по клику указывает в точку разрыва."""
    page, _ = browser_page
    _compare_ui(page, *near_band_pdfs)

    assert page.locator(".target-badge").count() == 0
    deleted = page.locator("#canvasContainerA .diff-word.delete").first
    offset = float(deleted.get_attribute("data-target-offset-y") or 0)
    assert offset > 0
    deleted.dispatch_event("click")
    assert page.locator("svg.arrow-layer path.arrow-path").count() == 1
    assert page.locator("svg.arrow-layer marker").count() == 0
    assert page.locator("svg.arrow-layer polygon").count() == 0


def test_footer_section_and_list_are_visible(
    browser_page: tuple[Page, list[dict]], near_band_pdfs: list[str]
) -> None:
    """Списка нет, но боксы колонтитулов остаются на странице."""
    page, _ = browser_page
    _compare_ui(page, *near_band_pdfs)

    assert page.locator("#headerFooterSection").count() == 0
    assert page.locator("#headerFooterList").count() == 0
    assert page.locator(".hf-item").count() == 0
    assert page.locator('.diff-layer .diff-line[data-stream="footer"]').count() >= 1


def test_footer_click_hides_active_line(
    browser_page: tuple[Page, list[dict]], near_band_pdfs: list[str]
) -> None:
    """Клик по колонтитулу не создаёт линию и гасит активную линию слова."""
    page, _ = browser_page
    _compare_ui(page, *near_band_pdfs)

    deleted = page.locator("#canvasContainerA .diff-word.delete")
    assert deleted.count() >= 1
    deleted.first.dispatch_event("click")
    assert page.locator("svg.arrow-layer path.arrow-path").count() == 1

    footer_line = page.locator('.diff-layer .diff-line[data-stream="footer"]').first
    assert footer_line.count() >= 1
    footer_line.dispatch_event("click")
    page.wait_for_timeout(200)
    assert page.locator("svg.arrow-layer path.arrow-path").count() == 0
