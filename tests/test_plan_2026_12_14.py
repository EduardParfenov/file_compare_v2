"""Тесты-спецификации уточнения 2026-12-14 плана `fix-diff-semantics`.

Проверяют отказ от бейджей, точность конца линии (точка разрыва), якоря
только из `EQUAL`, удаление zone-diff из API и сохранение красно-зелёной
подсветки колонтитулов. На текущем коде тесты обязаны быть красными.

Тесты не читают приватную папку `input/`; все PDF создаются синтетически.
"""

from __future__ import annotations

import re
from pathlib import Path

import fitz
import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import Page

API_FIELDS_REMOVED = (
    "header_diff",
    "footer_diff",
    "header_diff_pages",
    "footer_diff_pages",
)
REPO_ROOT = Path(__file__).resolve().parents[1]


def _build_pdf(path: Path, main_lines: list[str], footer_text: str) -> str:
    """Собрать 4-страничный A4 PDF с колонтитулом и заданным телом."""
    doc = fitz.open()
    for _ in range(4):
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 45), "Header stable", fontsize=10)
        page.insert_text((72, 790), footer_text, fontsize=10)
        for index, line in enumerate(main_lines):
            page.insert_text((72, 120 + index * 24), line, fontsize=12)
    doc.save(str(path))
    doc.close()
    return str(path)


@pytest.fixture(scope="module")
def spec_pdfs(tmp_path_factory: pytest.TempPathFactory) -> list[str]:
    """Пара PDF: удаление/вставка в теле и изменённый колонтитул."""
    tmp_dir = tmp_path_factory.mktemp("spec_2026_12_14")
    a = _build_pdf(
        tmp_dir / "a.pdf",
        ["Alpha keep", "Remove me", "Omega keep"],
        "Footer A",
    )
    b = _build_pdf(
        tmp_dir / "b.pdf",
        ["Alpha keep", "Added text", "Omega keep"],
        "Footer B",
    )
    return [a, b]


@pytest.fixture(scope="module")
def modified_anchor_pdfs(tmp_path_factory: pytest.TempPathFactory) -> list[str]:
    """Пара PDF: MODIFIED перед DELETE, дальше есть EQUAL-якорь."""
    tmp_dir = tmp_path_factory.mktemp("modified_anchor")
    a = _build_pdf(
        tmp_dir / "a.pdf",
        ["Alpha one", "Remove me", "Omega keep"],
        "Footer stable",
    )
    b = _build_pdf(
        tmp_dir / "b.pdf",
        ["Alpha two", "Added text", "Omega keep"],
        "Footer stable",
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


def _unit_box(
    payload: dict, coords_key: str, unit_id: str
) -> tuple[int, list[float]] | None:
    """Вернуть объединённый bbox всех слов одного юнита."""
    for page in payload[coords_key]["pages"]:
        words = [word for word in page["words"] if word.get("unit_id") == unit_id]
        if not words:
            continue
        bbox = [
            min(word["x0"] for word in words),
            min(word["y0"] for word in words),
            max(word["x1"] for word in words),
            max(word["y1"] for word in words),
        ]
        return page["page_number"], bbox
    return None


def test_badges_removed_and_delete_line_still_works(
    browser_page: tuple[Page, list[dict]], spec_pdfs: list[str]
) -> None:
    """Бейджей нет, но клик по DELETE по-прежнему показывает линию."""
    page, _ = browser_page
    _compare_ui(page, *spec_pdfs)

    assert page.locator(".target-badge").count() == 0
    deleted = page.locator("#canvasContainerA .diff-word.delete")
    assert deleted.count() >= 1
    deleted.first.dispatch_event("click")
    assert page.locator("svg.arrow-layer path.arrow-path").count() == 1


def test_line_ends_at_gap_not_at_badge_center(
    browser_page: tuple[Page, list[dict]],
    client: TestClient,
    spec_pdfs: list[str],
) -> None:
    """Конец линии совпадает с якорем, смещённым на половину высоты юнита."""
    page, _ = browser_page
    _compare_ui(page, *spec_pdfs)
    payload = _compare_via_api(client, spec_pdfs)

    deleted = page.locator("#canvasContainerA .diff-word.delete").first
    anchor_id = deleted.get_attribute("data-target-anchor")
    offset = float(deleted.get_attribute("data-target-offset-y") or 0)
    assert anchor_id
    assert offset > 0, "смещение должно быть половиной высоты целого юнита"

    found = _unit_box(payload, "coords_right", anchor_id)
    assert found is not None
    page_num, bbox = found
    layer = page.locator(
        f'#canvasContainerB .page-wrap[data-page-num="{page_num}"] .diff-layer'
    )
    layer_box = layer.bounding_box()
    svg_box = page.locator("svg.arrow-layer").bounding_box()
    assert layer_box is not None and svg_box is not None

    deleted.dispatch_event("click")
    x2, y2 = _path_end(
        page.locator("svg.arrow-layer path.arrow-path").first.get_attribute("d")
    )
    # После P0.3 слой масштабирован: смещения из PDF-пойнтов умножаются на k.
    page_width = payload["coords_right"]["pages"][page_num - 1]["width"]
    k = layer_box["width"] / page_width
    expected_x = layer_box["x"] + ((bbox[0] + bbox[2]) / 2) * k - svg_box["x"]
    expected_y = layer_box["y"] + ((bbox[1] + bbox[3]) / 2 + offset) * k - svg_box["y"]
    assert abs(x2 - expected_x) <= 4
    assert abs(y2 - expected_y) <= 4


def test_anchor_uses_only_equal_units(
    client: TestClient, modified_anchor_pdfs: list[str]
) -> None:
    """Якорь DELETE берётся из EQUAL, а не из соседнего MODIFIED."""
    payload = _compare_via_api(client, modified_anchor_pdfs)
    assert (
        _unit_box(payload, "coords_right", "") is None
    )  # пустой id не должен находиться

    omega_ids = {
        word.get("unit_id")
        for page in payload["coords_right"]["pages"]
        for word in page["words"]
        if word["word"] == "Omega"
    }
    assert omega_ids
    deletes = [
        block for block in payload["left_panel"]["blocks"] if block["op"] == "DELETE"
    ]
    assert deletes
    anchored = [block for block in deletes if block["target_anchor_id"]]
    assert anchored
    assert all(block["target_anchor_id"] in omega_ids for block in anchored)


def test_moved_target_is_scoped_to_target_panel() -> None:
    """MOVED ищет цель через карту якорей панели, а не global querySelector."""
    source = (REPO_ROOT / "static" / "app.js").read_text(encoding="utf-8")
    assert ".diff-word.moved[data-unit-id=" not in source
    assert "anchorClientCenter(active.targetPanelKey" in source


def test_zone_diff_fields_removed_and_ops_embedded(
    client: TestClient, spec_pdfs: list[str]
) -> None:
    """API не отдаёт zone-diff и счётчик; op лежит в строках колонтитулов."""
    payload = _compare_via_api(client, spec_pdfs)
    for key in API_FIELDS_REMOVED:
        assert key not in payload
    assert "header_footer_chars" not in payload["summary"]

    for key in ("coords_left", "coords_right"):
        for page in payload[key]["pages"]:
            assert "header_text" not in page
            assert "footer_text" not in page
            lines = page["header_lines"] + page["footer_lines"]
            assert lines
            assert all(line["op"] in {"DELETE", "INSERT", "EQUAL"} for line in lines)


def test_footer_list_removed_but_highlight_kept(
    browser_page: tuple[Page, list[dict]], spec_pdfs: list[str]
) -> None:
    """Списка колонтитулов нет, красно-зелёная подсветка строк осталась."""
    page, _ = browser_page
    _compare_ui(page, *spec_pdfs)

    assert page.locator("#headerFooterSection").count() == 0
    assert page.locator(".hf-item").count() == 0
    lines = page.locator('.diff-layer .diff-line[data-stream="footer"]')
    assert lines.count() >= 1
    colors = {
        lines.nth(index).evaluate("el => getComputedStyle(el).backgroundColor")
        for index in range(lines.count())
    }
    assert colors & {"rgba(239, 68, 68, 0.3)", "rgba(34, 197, 94, 0.3)"}
