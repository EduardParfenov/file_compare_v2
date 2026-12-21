// Тесты change'а fix-ai-panel-responsive-width на настоящем static/app.js в jsdom.
// Атрибуты тестов: номер пункта tasks.md / что проверяем / вход / ожидаемый результат.
// jsdom не считает flex-layout: геометрию 320 → 0 → 320 проверяют Playwright-тесты,
// а здесь проверяются наблюдаемые DOM-атрибуты единственного переключателя.

import { describe, expect, it } from "vitest";
import { pairedResult } from "./data.js";
import { click, flushFrames, mountApp } from "./fixtures.js";

const HEADER = "aiPanelHeader";
const COLLAPSED = "ai-panel-collapsed";

function stateOf() {
  const panel = document.getElementById("aiPanel");
  const header = document.getElementById(HEADER);
  const content = document.getElementById("aiPanelContent");
  const toggle = document.getElementById("aiPanelToggle");
  return {
    collapsed: panel.classList.contains(COLLAPSED),
    contentHidden: content.classList.contains("ui-hidden"),
    indicator: toggle.textContent.trim(),
    header,
    controls: header?.getAttribute("aria-controls") ?? null,
    expanded: header?.getAttribute("aria-expanded") ?? null,
    label: header?.getAttribute("aria-label") ?? null,
    headerHidden: header?.classList.contains("ui-hidden") ?? true,
    output: document.getElementById("aiOutput").textContent,
  };
}

async function mount() {
  // Вход: один результат /api/v1/compare, доступная ширина A/B = 352 px
  // (окно 1024 px при открытой панели 320 px).
  return mountApp(pairedResult(), { panelWidths: { A: 352, B: 352 } });
}

describe("Сворачивание ИИ-панели возвращает место панелям A/B", () => {
  it("1.3 шапка сворачивает панель и обновляет свои атрибуты", async () => {
    // Проверяем: состояние закрытой панели и доступность управления.
    // Вход: клик по шапке в общем <header>.
    // Ожидаемо: класс ai-panel-collapsed, ui-hidden на контенте, индикатор ▼,
    // aria-expanded="false", шапка остаётся видимой, имя «Развернуть…».
    // До правки: класс и aria не меняются — тест красный.
    await mount();
    expect(stateOf().collapsed).toBe(false);

    click(document.getElementById(HEADER));
    await flushFrames();
    const state = stateOf();

    expect(state.collapsed).toBe(true);
    expect(state.contentHidden).toBe(true);
    expect(state.indicator).toBe("▼");
    expect(state.controls).toBe("aiPanel");
    expect(state.expanded).toBe("false");
    expect(state.label).toBe("Развернуть панель ИИ аналитики");
    expect(state.headerHidden).toBe(false);
  });

  it("1.3 повторный клик по шапке разворачивает панель", async () => {
    // Проверяем: тот же единственный переключатель доступен в закрытом состоянии.
    // Вход: два клика по #aiPanelHeader.
    // Ожидаемо: класс снят, контент виден, индикатор ▲, aria-expanded="true".
    await mount();
    click(document.getElementById(HEADER));
    await flushFrames();
    expect(stateOf().collapsed).toBe(true);

    click(document.getElementById(HEADER));
    await flushFrames();
    const state = stateOf();

    expect(state.collapsed).toBe(false);
    expect(state.contentHidden).toBe(false);
    expect(state.indicator).toBe("▲");
    expect(state.expanded).toBe("true");
    expect(state.label).toBe("Свернуть панель ИИ аналитики");
  });

  it("1.4 переключатель остаётся доступным с клавиатуры", async () => {
    // Проверяем: шапка панели — настоящий <button> в <header>, не скрыта и не
    // исключена из tab-навигации; Enter разворачивает панель.
    // Вход: закрытая панель, фокус на шапке.
    // Ожидаемо: tagName === BUTTON, tabindex !== "-1", aria-expanded false→true.
    await mount();
    click(document.getElementById(HEADER));
    await flushFrames();

    const button = stateOf().header;
    expect(button).not.toBeNull();
    expect(button.tagName).toBe("BUTTON");
    expect(button.disabled).toBe(false);
    expect(button.getAttribute("tabindex")).not.toBe("-1");
    expect(button.classList.contains("ui-hidden")).toBe(false);
    expect(stateOf().expanded).toBe("false");
    expect(stateOf().collapsed).toBe(true);

    button.focus();
    expect(document.activeElement).toBe(button);
    button.click();
    await flushFrames();
    expect(stateOf().expanded).toBe("true");
    expect(stateOf().collapsed).toBe(false);
  });

  it("1.5 вывод ИИ сохраняется при сворачивании и разворачивании", async () => {
    // Проверяем: скрывается только отображение, DOM вывода не очищается.
    // Вход: два фрагмента в #aiOutput, сворачивание и разворачивание.
    // Ожидаемо: оба фрагмента остаются в выводе, шапка работает.
    await mount();
    const output = document.getElementById("aiOutput");
    output.textContent = "ФРАГМЕНТ_ПЕРВЫЙ ФРАГМЕНТ_ВТОРОЙ";

    click(document.getElementById(HEADER));
    await flushFrames();
    expect(stateOf().contentHidden).toBe(true);
    expect(stateOf().output).toContain("ФРАГМЕНТ_ПЕРВЫЙ");

    click(document.getElementById(HEADER));
    await flushFrames();
    const state = stateOf();
    expect(state.contentHidden).toBe(false);
    expect(state.output).toContain("ФРАГМЕНТ_ПЕРВЫЙ");
    expect(state.output).toContain("ФРАГМЕНТ_ВТОРОЙ");
  });

  it("1.6 обработчик подписан из модуля, без inline и глобальной функции", async () => {
    // Проверяем: разметка не вызывает toggleAiPanel напрямую, шапка
    // работает после инициализации модуля.
    // Вход: смонтированное приложение; два клика по шапке.
    // Ожидаемо: нет inline-атрибута, window.toggleAiPanel не определён,
    // состояние переключается туда и обратно.
    await mount();
    expect(stateOf().header.getAttribute("onclick")).toBeNull();
    expect(globalThis.toggleAiPanel).toBeUndefined();

    click(document.getElementById(HEADER));
    await flushFrames();
    expect(stateOf().collapsed).toBe(true);

    click(document.getElementById(HEADER));
    await flushFrames();
    expect(stateOf().collapsed).toBe(false);
  });

  it("1.7 после смены ширины A/B сохраняется per-page масштаб", async () => {
    // Проверяем: сворачивание переводит панель в состояние ai-panel-collapsed,
    // а пересчёт коэффициента берёт новую доступную ширину 512 px.
    // Вход: collapsed-панель, clientWidth контейнера A/B заменён с 352 на 512,
    // dispatch resize — так jsdom имитирует браузерный ResizeObserver.
    // Ожидаемо: .page-wrap имеет ширину ≈512 px, класс свёрнутой панели есть.
    await mount();
    click(document.getElementById(HEADER));
    await flushFrames();
    expect(stateOf().collapsed).toBe(true);

    for (const key of ["A", "B"]) {
      const container = document.getElementById(`canvasContainer${key}`);
      Object.defineProperty(container, "clientWidth", {
        configurable: true,
        value: 512,
      });
    }
    window.dispatchEvent(new Event("resize"));
    await flushFrames();

    for (const key of ["A", "B"]) {
      const wrap = document.querySelector(`#canvasContainer${key} .page-wrap`);
      expect(parseFloat(wrap.style.width)).toBeCloseTo(512, 0);
    }
  });
});
