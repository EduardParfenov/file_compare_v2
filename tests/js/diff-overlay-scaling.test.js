// Красные тесты change'а fix-diff-overlay-scaling-and-lockstep (план 1.1–1.3).
// Используется настоящий static/app.js через mountApp — не Python-порт логики.

import { describe, expect, it } from "vitest";
import { pairedResult } from "./data.js";
import { click, flushFrames, mountApp } from "./fixtures.js";

// Вьюпорт фикстуры tests/js/fixtures.js: 600×800.
const PAGE = { width: 600, height: 800 };

/** Ожидаемый коэффициент: доступная ширина / ширина страницы, потолок 1. */
function expectedScale(panelWidth) {
  return Math.min(panelWidth / PAGE.width, 1);
}

/** Последние два числа в `d` кубической Безье — конечная точка линии. */
function arrowEndpointY(path) {
  const numbers = path.match(/-?\d+(?:\.\d+)?/g).map(Number);
  return numbers[numbers.length - 1];
}

describe("P0.3: единый масштаб пары canvas + diff-слой", () => {
  it("1.1 canvas и diff-слой лежат в одной масштабируемой обёртке", async () => {
    // Вход: ответ /api/v1/compare с DELETE, INSERT и якорями (pairedResult).
    // Выход: DOM после mountApp. Проверяем: общая обёртка .page-scale,
    // одинаковые inline-размеры canvas и слоя. Ожидаемо на текущем коде —
    // обёртки нет, layer — прямой ребёнок .page-wrap.
    await mountApp(pairedResult());

    const canvas = document.querySelector("canvas.page-canvas");
    const layer = document.querySelector(".diff-layer");
    const wrap = document.querySelector(".page-wrap");

    expect(canvas.parentElement).toBe(layer.parentElement);
    expect(layer.parentElement).toBe(wrap.querySelector(".page-scale"));
  });

  it("1.2 потоковая область страницы следует за коэффициентом", async () => {
    // Вход: панель 240 px при странице 600 px → k = 0.4; событие resize.
    // Выход: inline-ширина/высота .page-wrap. Ожидаемо: 240 и 320.
    // Текущий код не меняет размеры обёртки — inline-стилей нет.
    await mountApp(pairedResult());
    // jsdom не считает layout: доступную ширину задаём явно.
    const container = document.getElementById("canvasContainerA");
    Object.defineProperty(container, "clientWidth", {
      configurable: true,
      value: 240,
    });
    const k = expectedScale(240);

    window.dispatchEvent(new Event("resize"));
    await flushFrames();

    const wrap = document.querySelector(".page-wrap");
    expect(parseFloat(wrap.style.width)).toBeCloseTo(PAGE.width * k, 0);
    expect(parseFloat(wrap.style.height)).toBeCloseTo(PAGE.height * k, 0);
  });

  it("1.3 конец линии масштабируется вместе со слоем", async () => {
    // Вход: панель B 300 px (k = 0.5), rect слоя уже масштабирован;
    // якорь B из data.js — bbox [10,50,30,60], offsetY = 5.
    // Выход: конечная точка path.arrow-path. Ожидаемо: 100 + 60·0.5 = 130.
    // Текущий код складывает неомасштабированные 60 → 160.
    await mountApp(pairedResult());
    // jsdom не считает layout: доступную ширину и rect слоя задаём явно.
    const containerB = document.getElementById("canvasContainerB");
    Object.defineProperty(containerB, "clientWidth", {
      configurable: true,
      value: 300,
    });
    const k = expectedScale(300);
    window.dispatchEvent(new Event("resize"));
    await flushFrames();

    const layerB = document.querySelector("#canvasContainerB .diff-layer");
    layerB.getBoundingClientRect = () => ({
      left: 0,
      top: 100,
      width: PAGE.width * k,
      height: PAGE.height * k,
      right: PAGE.width * k,
      bottom: 100 + PAGE.height * k,
      x: 0,
      y: 100,
      toJSON: () => ({}),
    });

    click(document.querySelector(".diff-word.delete"));
    await flushFrames();

    const path = document.querySelector("path.arrow-path");
    expect(path).not.toBeNull();
    expect(arrowEndpointY(path.getAttribute("d"))).toBeCloseTo(100 + (55 + 5) * k, 0);
  });
});
