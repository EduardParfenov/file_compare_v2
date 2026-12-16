"""Тесты change'а `fix-zone-footer-op-per-panel`.

Проверяют пункты 1.1–1.3 плана:
* 1.1 — ``test_zone_lines_carry_ops`` в ``test_semantic_details.py``;
* 1.2 — API- и unit-тесты операций зон ``header`` и ``footer``;
* 1.3 — браузерные тесты полной цепочки с проверкой цвета боксов.

Вход для всех тестов — синтетические PDF из ``tmp_path``, приватная папка
``input/`` не используется. Тесты написаны до исправления ``main.py`` и в
исходном состоянии красные: изменённая строка версии B получает ``DELETE``
вместо ``INSERT``, а неизменённая строка получает ложный ``DELETE``.
"""

from __future__ import annotations

from pathlib import Path

import fitz
from playwright.sync_api import Page

from main import _annotate_zone_ops
from services.pdf_handler import extract_text_and_coords

RED = "rgba(239, 68, 68, 0.3)"
GREEN = "rgba(34, 197, 94, 0.3)"
PAGES = 4


def _build_pdf(path: Path, head: str, first: str, second: str) -> str:
    """Собрать четырёхстраничный PDF с заголовком и двумя строками колонтитула.

    Args:
        path: Путь создаваемого файла.
        head: Строка в верхней зоне.
        first: Первая строка нижней зоны.
        second: Вторая строка нижней зоны.

    Returns:
        Путь к созданному PDF.
    """
    doc = fitz.open()
    for page_no in range(1, PAGES + 1):
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 45), head, fontsize=10)
        page.insert_text((72, 130), f"Body page {page_no}", fontsize=12)
        page.insert_text((72, 790), first, fontsize=10)
        page.insert_text((72, 812), second, fontsize=10)
    doc.save(str(path))
    doc.close()
    return str(path)


def _build_pair(tmp_dir: Path) -> tuple[str, str]:
    """Пара с заменой в обеих зонах и неизменённой строкой номера.

    В A: ``Head_v3.docx`` / ``Report_v3.docx`` / ``2``; в B: ``Head_v4`` /
    ``Report_v4`` / ``2``. Разная длина первых строк воспроизводит смещение
    символьных потоков, из-за которого текущий код помечает ``DELETE``
    и в B, и в неизменённом номере страницы.

    Args:
        tmp_dir: Временный каталог pytest.

    Returns:
        Пути к PDF версии A и версии B.
    """
    return (
        _build_pdf(tmp_dir / "a.pdf", "Head_v3.docx", "Report_v3.docx", "2"),
        _build_pdf(tmp_dir / "b.pdf", "Head_v4", "Report_v4", "2"),
    )


def _build_number_pair(tmp_dir: Path) -> tuple[str, str]:
    """Пара, в которой меняется только номер страницы: ``2`` → ``3``.

    Args:
        tmp_dir: Временный каталог pytest.

    Returns:
        Пути к PDF версии A и версии B.
    """
    return (
        _build_pdf(tmp_dir / "na.pdf", "Head stable", "Report stable", "2"),
        _build_pdf(tmp_dir / "nb.pdf", "Head stable", "Report stable", "3"),
    )


def _compare_via_api(client, pdf_a: str, pdf_b: str) -> dict:
    """Получить ответ ``/api/v1/compare`` для пары PDF."""
    with open(pdf_a, "rb") as file_a, open(pdf_b, "rb") as file_b:
        response = client.post(
            "/api/v1/compare",
            files={
                "file_a": ("a.pdf", file_a, "application/pdf"),
                "file_b": ("b.pdf", file_b, "application/pdf"),
            },
        )
    assert response.status_code == 200
    return response.json()


def _zone_ops(payload: dict, key: str, zone: str, page_no: int) -> list[str]:
    """Вернуть операции строк зоны на указанной странице."""
    lines = payload[key]["pages"][page_no - 1][f"{zone}_lines"]
    return [line["op"] for line in lines]


def test_zone_ops_via_api(client, tmp_path: Path) -> None:
    """API отдаёт ``DELETE`` в A и ``INSERT`` в B для обеих зон.

    Вход: ``POST /api/v1/compare`` с синтетической парой.
    Ожидаемый результат на всех четырёх страницах: header — ``DELETE`` /
    ``INSERT``; footer — ``["DELETE", "EQUAL"]`` / ``["INSERT", "EQUAL"]``.
    """
    payload = _compare_via_api(client, *_build_pair(tmp_path))
    for page_no in range(1, PAGES + 1):
        assert _zone_ops(payload, "coords_left", "header", page_no) == ["DELETE"]
        assert _zone_ops(payload, "coords_right", "header", page_no) == ["INSERT"]
        assert _zone_ops(payload, "coords_left", "footer", page_no) == [
            "DELETE",
            "EQUAL",
        ]
        assert _zone_ops(payload, "coords_right", "footer", page_no) == [
            "INSERT",
            "EQUAL",
        ]


def test_zone_ops_direct(tmp_path: Path) -> None:
    """Аннотация каждой зоны работает в потоке своей версии.

    Вход: ``extract_text_and_coords`` обеих версий и вызов
    ``_annotate_zone_ops`` для ``header`` и ``footer``.
    Ожидаемый результат тот же, что и через API, на всех страницах.
    """
    pdf_a, pdf_b = _build_pair(tmp_path)
    data_a = extract_text_and_coords(pdf_a)
    data_b = extract_text_and_coords(pdf_b)
    for zone in ("header", "footer"):
        _annotate_zone_ops(data_a, data_b, zone)
    for page_no in range(1, PAGES + 1):
        page_a = data_a["pages"][page_no - 1]
        page_b = data_b["pages"][page_no - 1]
        assert [line["op"] for line in page_a["header_lines"]] == ["DELETE"]
        assert [line["op"] for line in page_b["header_lines"]] == ["INSERT"]
        assert [line["op"] for line in page_a["footer_lines"]] == [
            "DELETE",
            "EQUAL",
        ]
        assert [line["op"] for line in page_b["footer_lines"]] == [
            "INSERT",
            "EQUAL",
        ]


def test_zone_page_number_change_ops(client, tmp_path: Path) -> None:
    """Смена номера страницы даёт ``DELETE`` в A и ``INSERT`` в B.

    Вход: пара с единственным изменением ``2`` → ``3`` внизу страницы.
    Ожидаемый результат на всех страницах: footer — ``["EQUAL", "DELETE"]``
    в A и ``["EQUAL", "INSERT"]`` в B; header остаётся ``EQUAL``.
    """
    payload = _compare_via_api(client, *_build_number_pair(tmp_path))
    for page_no in range(1, PAGES + 1):
        assert _zone_ops(payload, "coords_left", "footer", page_no) == [
            "EQUAL",
            "DELETE",
        ]
        assert _zone_ops(payload, "coords_right", "footer", page_no) == [
            "EQUAL",
            "INSERT",
        ]
        assert _zone_ops(payload, "coords_left", "header", page_no) == ["EQUAL"]
        assert _zone_ops(payload, "coords_right", "header", page_no) == ["EQUAL"]


def _compare_ui(page: Page, pdf_a: str, pdf_b: str) -> None:
    """Загрузить PDF через интерфейс и нажать «Сравнить документы»."""
    for label, path in (
        ("Оригинал (PDF)", pdf_a),
        ("Новая версия (PDF)", pdf_b),
    ):
        with page.expect_file_chooser() as chooser:
            page.click(f'label:has-text("{label}")')
        chooser.value.set_files([path])
    page.click("#btnCompare")
    page.wait_for_timeout(3000)


def _box_colors(page: Page, panel: str, zone: str) -> list[str]:
    """Получить вычисленный фон боксов заданной зоны и панели."""
    locator = page.locator(f'#canvasContainer{panel} .diff-line[data-stream="{zone}"]')
    return [
        locator.nth(index).evaluate("el => getComputedStyle(el).backgroundColor")
        for index in range(locator.count())
    ]


def test_zone_boxes_have_op_colors(
    browser_page: tuple[Page, list[dict]], tmp_path: Path
) -> None:
    """В UI изменённые зоны красные в A и зелёные в B.

    Вход: основная пара через интерфейс. Ожидаемый результат: по одному
    боксу на страницу в каждой панели и зоне — красному в A и зелёному в B;
    неизменённая строка номера бокс не создаёт.
    """
    page, _ = browser_page
    _compare_ui(page, *_build_pair(tmp_path))
    assert _box_colors(page, "A", "footer") == [RED] * PAGES
    assert _box_colors(page, "B", "footer") == [GREEN] * PAGES
    assert _box_colors(page, "A", "header") == [RED] * PAGES
    assert _box_colors(page, "B", "header") == [GREEN] * PAGES


def test_zone_page_number_box_colors(
    browser_page: tuple[Page, list[dict]], tmp_path: Path
) -> None:
    """Смена номера страницы видна красным в A и зелёным в B.

    Вход: пара с единственным изменением номера. Ожидаемый результат: по
    одному боксу на страницу в каждой панели, без боксов в верхней зоне.
    """
    page, _ = browser_page
    page.reload()
    page.wait_for_timeout(2000)
    _compare_ui(page, *_build_number_pair(tmp_path))
    assert _box_colors(page, "A", "footer") == [RED] * PAGES
    assert _box_colors(page, "B", "footer") == [GREEN] * PAGES
    assert _box_colors(page, "A", "header") == []
    assert _box_colors(page, "B", "header") == []
