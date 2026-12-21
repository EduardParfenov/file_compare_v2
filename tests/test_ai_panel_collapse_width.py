"""Тесты change'а fix-ai-panel-responsive-width (браузер и разметка).

Атрибуты каждого теста: номер пункта tasks.md / что проверяем / вход /
ожидаемый результат. До правки проверки падали: панель не сходила с 320 px,
а единственного переключателя в верхнем <header> не было.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from pathlib import Path

import pytest
from playwright.sync_api import Page

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


@pytest.fixture
def panel_page(chromium_browser, live_server) -> Iterator[tuple[Page, list[dict]]]:
    """Свежая страница на тест: состояние сворачивания не протекает между тестами.

    Yields:
        Кортеж (страница, список ошибок JavaScript).
    """
    js_errors: list[dict] = []
    page = chromium_browser.new_page(viewport={"width": 1024, "height": 700})
    page.on("pageerror", lambda exc: js_errors.append({"message": str(exc)}))
    page.on(
        "console",
        lambda msg: js_errors.append({"message": msg.text})
        if msg.type == "error"
        else None,
    )
    page.goto(f"{live_server}/static/index.html")
    page.wait_for_timeout(1500)
    yield page, js_errors
    page.close()


class _TwoChunkStreamClient:
    """Мок vLLM: два фрагмента с паузой, чтобы свёртывание попало в стрим."""

    async def stream_analysis(self, prompt: str, **kwargs):
        """Первый фрагмент — сразу, второй — через 2 секунды."""
        yield "ФРАГМЕНТ_ПЕРВЫЙ"
        await asyncio.sleep(2)
        yield "ФРАГМЕНТ_ВТОРОЙ"


def _measure(page: Page) -> dict[str, int]:
    """Измерить видимые ширины панелей и отсутствие горизонтальной прокрутки."""
    return page.evaluate("""() => {
        const width = (id) => Math.round(
            document.getElementById(id).getBoundingClientRect().width
        );
        return {
            ai: width('aiPanel'),
            a: width('panelA'),
            b: width('panelB'),
            content: width('aiPanelContent'),
            container_a: document.getElementById('canvasContainerA').clientWidth,
            body_scroll: document.body.scrollWidth,
            viewport: window.innerWidth,
        };
    }""")


def _new_js_errors(js_errors: list[dict], mark: int) -> list[dict]:
    """Ошибки JavaScript, накопленные после отметки ``mark``."""
    return js_errors[mark:]


def _compare_documents(page: Page, pdf_a: str, pdf_b: str) -> None:
    """Загрузить два PDF и выполнить сравнение — это включает кнопки ИИ."""
    with page.expect_file_chooser() as fc_info:
        page.click('label:has-text("Оригинал (PDF)")')
    fc_info.value.set_files([pdf_a])
    with page.expect_file_chooser() as fc_info:
        page.click('label:has-text("Новая версия (PDF)")')
    fc_info.value.set_files([pdf_b])
    page.click("#btnCompare")
    page.wait_for_timeout(2500)


def _assert_reclaimed(before: dict[str, int], after: dict[str, int]) -> None:
    """Проверить: панель вышла из потока, A/B получили по 160 px."""
    assert after["ai"] == 0, f"Закрытая панель занимает место: {after}"
    assert after["content"] == 0, f"Контент закрытой панели виден: {after}"
    assert abs(after["a"] - (before["a"] + 160)) <= 3, (before, after)
    assert abs(after["b"] - (before["b"] + 160)) <= 3, (before, after)
    assert after["body_scroll"] <= after["viewport"], after


def test_collapse_reclaims_320px_at_1024(panel_page):
    """1.1 При 1024×700 сворачивание возвращает A/B по 160 px."""
    page, js_errors = panel_page
    mark = len(js_errors)
    page.set_viewport_size({"width": 1024, "height": 700})
    page.wait_for_timeout(300)

    # Вход: открытая панель 320 px, A/B ≈351 px. Ожидаемо после клика: ai=0, A/B≈511.
    before = _measure(page)
    assert before["ai"] == 320, before
    assert abs(before["a"] - 351) <= 3, before

    page.click("#aiPanelToggle")
    page.wait_for_timeout(500)
    after = _measure(page)

    # До правки: ai=320, A=351 — падение по всем трём условиям.
    _assert_reclaimed(before, after)
    assert _new_js_errors(js_errors, mark) == []


def test_collapse_reclaims_320px_at_800(panel_page):
    """1.2 При 800×700 сворачивание возвращает A/B по 160 px."""
    page, js_errors = panel_page
    mark = len(js_errors)
    page.set_viewport_size({"width": 800, "height": 700})
    page.wait_for_timeout(300)

    # Вход: открытая панель 320 px, A/B ≈239 px. Ожидаемо: ai=0, A/B≈399.
    before = _measure(page)
    assert before["ai"] == 320, before
    assert abs(before["a"] - 239) <= 3, before

    page.click("#aiPanelToggle")
    page.wait_for_timeout(500)
    after = _measure(page)

    # До правки: ai=320, A=239 — падение.
    _assert_reclaimed(before, after)
    assert _new_js_errors(js_errors, mark) == []


def test_expand_restores_320px_and_content(panel_page):
    """1.3 Разворачивание внешней кнопкой возвращает 320 px и контент."""
    page, js_errors = panel_page
    mark = len(js_errors)
    page.set_viewport_size({"width": 1024, "height": 700})
    before = _measure(page)

    page.click("#aiPanelToggle")
    page.wait_for_timeout(400)
    _assert_reclaimed(before, _measure(page))

    # Вход: закрытая панель. Ожидаемо: шапка в общем <header> остаётся видна
    # и разворачивает панель, ширина снова 320 px, A/B возвращаются к 351 px.
    header = page.locator("#aiPanelHeader")
    assert header.is_visible() is True
    assert header.get_attribute("aria-expanded") == "false"
    header.click()
    page.wait_for_timeout(400)
    restored = _measure(page)

    assert restored["ai"] == 320, restored
    assert abs(restored["a"] - before["a"]) <= 3, (before, restored)
    assert abs(restored["b"] - before["b"]) <= 3, (before, restored)
    assert page.is_visible("#aiPanelContent") is True
    assert page.inner_text("#aiPanelToggle").strip() == "▲"
    assert header.get_attribute("aria-expanded") == "true"
    assert _new_js_errors(js_errors, mark) == []


def test_header_toggle_is_keyboard_accessible_when_closed(panel_page):
    """1.4 В закрытом состоянии шапка видна и доступна с клавиатуры."""
    page, js_errors = panel_page
    mark = len(js_errors)
    page.click("#aiPanelToggle")
    page.wait_for_timeout(400)

    header = page.locator("#aiPanelHeader")
    # Вход: свёрнутая панель. Ожидаемо: aria-controls/aria-expanded, Tab и Enter,
    # видимая надпись «AI аналитика» и доступное имя «Развернуть…».
    assert header.is_visible() is True
    assert header.get_attribute("aria-controls") == "aiPanel"
    assert header.get_attribute("aria-expanded") == "false"
    assert header.get_attribute("aria-label") == "Развернуть панель ИИ аналитики"
    assert "AI аналитика" in header.inner_text()
    assert page.is_visible("#aiPanelContent") is False

    header.focus()
    assert page.evaluate("() => document.activeElement.id") == "aiPanelHeader"
    page.keyboard.press("Enter")
    page.wait_for_timeout(400)

    assert header.get_attribute("aria-expanded") == "true"
    assert header.get_attribute("aria-label") == "Свернуть панель ИИ аналитики"
    assert page.is_visible("#aiPanelContent") is True
    assert _new_js_errors(js_errors, mark) == []


def test_ai_stream_output_survives_collapse(panel_page, pdf_files, monkeypatch):
    """1.5 SSE-вывод не сбрасывается при сворачивании панели."""
    page, js_errors = panel_page
    pdf_a, pdf_b = pdf_files
    mark = len(js_errors)
    monkeypatch.setattr("main.vllm_client", _TwoChunkStreamClient())

    _compare_documents(page, pdf_a, pdf_b)
    page.click("#btnAiAnalyze")
    page.wait_for_function(
        "() => document.querySelectorAll('#aiOutput .ai-chunk').length >= 1",
        timeout=15000,
    )
    assert "ФРАГМЕНТ_ПЕРВЫЙ" in page.inner_text("#aiOutput")

    page.click("#aiPanelToggle")
    page.wait_for_timeout(300)
    page.wait_for_function(
        "() => document.querySelectorAll('#aiOutput .ai-chunk').length >= 2",
        timeout=15000,
    )

    # Вход: поток продолжается в свёрнутой панели. Ожидаемо после разворачивания:
    # оба фрагмента на месте, без перезапуска анализа.
    header = page.locator("#aiPanelHeader")
    assert header.is_visible() is True
    header.click()
    page.wait_for_timeout(300)

    output = page.inner_text("#aiOutput")
    assert "ФРАГМЕНТ_ПЕРВЫЙ" in output, output
    assert "ФРАГМЕНТ_ВТОРОЙ" in output, output
    assert page.is_visible("#aiPanelContent") is True
    assert _new_js_errors(js_errors, mark) == []


def test_single_toggle_does_not_raise_js_errors(panel_page):
    """1.6 Единственный переключатель работает без inline и ошибок JavaScript."""
    page, js_errors = panel_page
    mark = len(js_errors)

    page.click("#aiPanelHeader")
    page.wait_for_timeout(300)
    assert page.is_visible("#aiPanelContent") is False
    page.click("#aiPanelHeader")
    page.wait_for_timeout(300)
    assert page.is_visible("#aiPanelContent") is True

    assert _new_js_errors(js_errors, mark) == [], (
        f"JS ошибки: {[e['message'] for e in _new_js_errors(js_errors, mark)]}"
    )


def test_per_page_scale_survives_width_change(panel_page, pdf_files):
    """1.7 Per-page масштаб пересчитывается после смены ширины A/B."""
    page, js_errors = panel_page
    pdf_a, pdf_b = pdf_files
    mark = len(js_errors)
    page.set_viewport_size({"width": 1024, "height": 700})

    _compare_documents(page, pdf_a, pdf_b)
    page.wait_for_selector(".page-wrap", timeout=15000)
    before = _measure(page)

    # Вход: открытая панель, отрендеренная страница. Ожидаемо после сворачивания:
    # A/B стали ≈511 px, а .page-wrap вписалась в новую ширину.
    # До правки: ширина A/B не меняется — падение.
    page.click("#aiPanelToggle")
    page.wait_for_timeout(500)
    after = _measure(page)
    wrap_a = page.evaluate("""() => {
        const wrap = document.querySelector('#canvasContainerA .page-wrap');
        return wrap ? Math.round(parseFloat(wrap.style.width)) : null;
    }""")

    assert after["ai"] == 0, after
    assert after["a"] >= before["a"] + 150, (before, after)
    # Масштаб считается из clientWidth контейнера панели, а не из rect панели
    # с учётом padding: сравниваем с доступной шириной, а не с rect.
    assert after["container_a"] >= before["container_a"] + 150, (before, after)
    assert wrap_a is not None
    assert abs(wrap_a - after["container_a"]) <= 3, (wrap_a, after)
    assert _new_js_errors(js_errors, mark) == []


def test_header_markup_has_single_ai_toggle():
    """1.4 Разметка: единственная кнопка в <header>, не внутри aside, без inline."""
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    header, aside = html.split("<main", 1)
    aside = aside.split("</aside>", 1)[0]

    assert '<button id="aiPanelHeader"' in header, "Кнопки нет в <header>"
    assert 'aria-controls="aiPanel"' in header
    assert 'aria-expanded="true"' in header
    assert 'aria-label="Свернуть панель ИИ аналитики"' in header
    assert "AI аналитика" in header
    assert "aiPanelHeader" not in aside, "Шапка осталась внутри aside"
    assert "aiPanelExternalToggle" not in html, "Дублирующий переключатель остался"
    assert 'onclick="toggleAiPanel"' not in html


def test_ai_header_is_right_aligned_above_panel(panel_page):
    """1.4 Шапка AI прижата к правому краю и стоит строго над `aside`."""
    page, js_errors = panel_page
    mark = len(js_errors)

    def geometry() -> dict[str, int]:
        return page.evaluate("""() => {
            const h = document.getElementById('aiPanelHeader').getBoundingClientRect();
            const a = document.getElementById('aiPanel').getBoundingClientRect();
            return {
                header_right: Math.round(h.right),
                header_width: Math.round(h.width),
                panel_right: Math.round(a.right),
                viewport: window.innerWidth,
            };
        }""")

    for width in (1024, 800):
        page.set_viewport_size({"width": width, "height": 700})
        page.wait_for_timeout(300)
        opened = geometry()
        assert opened["header_width"] == 320, opened
        assert abs(opened["header_right"] - opened["viewport"]) <= 1, opened
        assert abs(opened["header_right"] - opened["panel_right"]) <= 1, opened

        page.click("#aiPanelToggle")
        page.wait_for_timeout(300)
        closed = geometry()
        assert closed["header_right"] == opened["header_right"], (opened, closed)
        assert abs(closed["panel_right"] - closed["viewport"]) <= 1, closed
        page.click("#aiPanelHeader")
        page.wait_for_timeout(300)

    assert _new_js_errors(js_errors, mark) == []


def test_styles_define_collapsed_panel_state():
    """2.2 CSS задаёт состояние закрытой панели без горизонтального места."""
    css = (STATIC_DIR / "styles.css").read_text(encoding="utf-8")

    assert ".ai-panel-collapsed" in css
    collapsed = css.split(".ai-panel-collapsed", 1)[1].split("}", 1)[0]
    assert "width: 0" in collapsed, collapsed
    assert "flex-basis: 0" in collapsed, collapsed
