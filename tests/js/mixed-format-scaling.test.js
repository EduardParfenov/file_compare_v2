// Тесты спецификации fix-diff-overlay-scaling-and-lockstep на смешанные форматы.
// Настоящий static/app.js в jsdom, без Python-порта. Пояснения к каждому тесту:
// что проверяем / вход / ожидаемый результат / поведение до правки.

import { describe, expect, it } from "vitest";
import { mixedFormatResult, pairedResult } from "./data.js";
import { click, flushFrames, mountApp } from "./fixtures.js";

const AVAILABLE = 480;
const LANDSCAPE = { width: 842, height: 595 }; // страница 1
const PORTRAIT = { width: 595, height: 842 }; // страница 2
const K_LANDSCAPE = AVAILABLE / LANDSCAPE.width;
const K_PORTRAIT = AVAILABLE / PORTRAIT.width;
const K_COMMON = Math.min(K_LANDSCAPE, K_PORTRAIT);

function arrowEndpointY(path) {
  const numbers = path.match(/-?\d+(?:\.\d+)?/g).map(Number);
  return numbers[numbers.length - 1];
}

/** Видимая ширина бокса = его CSS-ширина в пойнтах × фактический k страницы. */
function visualWidth(box, wrap, naturalPageWidth) {
  const kActual = parseFloat(wrap.style.width) / naturalPageWidth;
  return parseFloat(box.style.width) * kActual;
}

describe("Смешанные форматы: коэффициент по ширине каждой страницы", () => {
  it("1.1 фикстура задаёт разные размеры страниц и ширину панелей", async () => {
    // Проверяем: инфраструктура тестов умеет mixed-формат (это вход всех ниже).
    // Вход: mixedFormatResult() + clientWidth панелей A/B = 480 px.
    // Ожидаемо: canvas страницы 1 = 842×595, страницы 2 = 595×842; ширина 480.
    const { panelA } = await mountApp(mixedFormatResult(), {
      panelWidths: { A: AVAILABLE, B: AVAILABLE },
    });
    const canvases = panelA.querySelectorAll("canvas.page-canvas");
    expect(canvases.length).toBe(2);
    expect(canvases[0].width).toBe(LANDSCAPE.width);
    expect(canvases[0].height).toBe(LANDSCAPE.height);
    expect(canvases[1].width).toBe(PORTRAIT.width);
    expect(canvases[1].height).toBe(PORTRAIT.height);
    expect(document.getElementById("canvasContainerA").clientWidth).toBe(AVAILABLE);
  });

  it("1.2 одна страница: постраничный k совпадает с общим (страж)", async () => {
    // Проверяем: регрессия уже устранённого первого этапа не вернётся.
    // Вход: одна страница 600×800, панель 240 px → k = 0.4.
    // Ожидаемо: потоковая область .page-wrap 240×320. На текущем коде зелёное.
    await mountApp(pairedResult(), { panelWidths: { A: 240, B: 240 } });
    const wrap = document.querySelector("#canvasContainerA .page-wrap");
    expect(parseFloat(wrap.style.width)).toBeCloseTo(240, 0);
    expect(parseFloat(wrap.style.height)).toBeCloseTo(320, 0);
  });

  it("1.3 портретная страница занимает всю доступную ширину", async () => {
    // Проверяем: k каждой страницы считается по её ширине.
    // Вход: альбом 842 и портрет 595 при доступной ширине 480.
    // Ожидаемо: обе страницы имеют видимую ширину 480 px.
    // До правки: портретная получает общий k = 480/842 → ≈339 px (падение).
    const { panelA } = await mountApp(mixedFormatResult(), {
      panelWidths: { A: AVAILABLE, B: AVAILABLE },
    });
    const wraps = panelA.querySelectorAll(".page-wrap");
    const landscapeWidth = parseFloat(wraps[0].style.width);
    const portraitWidth = parseFloat(wraps[1].style.width);

    expect(landscapeWidth).toBeCloseTo(AVAILABLE, 0);
    expect(portraitWidth).toBeCloseTo(AVAILABLE, 0);
  });

  it("1.4 соотношение сторон каждой страницы сохраняется (страж)", async () => {
    // Проверяем: новый k не искажает геометрию.
    // Вход: тот же mixed-формат, k портретной должен быть 480/595.
    // Ожидаемо: высота = ширина × pageHeight/pageWidth у обеих страниц.
    const { panelA } = await mountApp(mixedFormatResult(), {
      panelWidths: { A: AVAILABLE, B: AVAILABLE },
    });
    const wraps = panelA.querySelectorAll(".page-wrap");
    for (const [index, page] of [LANDSCAPE, PORTRAIT].entries()) {
      const width = parseFloat(wraps[index].style.width);
      const height = parseFloat(wraps[index].style.height);
      expect(height).toBeCloseTo((width * page.height) / page.width, 0);
    }
  });

  it("1.5 бокс колонтитула масштабируется коэффициентом своей страницы", async () => {
    // Проверяем: бокс строки footer_lines остаётся внутри страницы и масштабируется
    // вместе с ней, а не с чужим коэффициентом.
    // Вход: footer на портретной странице 2, bbox шириной 110 pt, панель 480 px.
    // Ожидаемо: видимая ширина бокса ≈ 110 × 480/595 ≈ 88.7 px.
    // До правки: 110 × 480/842 ≈ 62.7 px — бокс «уезжает» по масштабу (падение).
    const { panelA } = await mountApp(mixedFormatResult(), {
      panelWidths: { A: AVAILABLE, B: AVAILABLE },
    });
    const portraitWrap = panelA.querySelectorAll(".page-wrap")[1];
    const footer = portraitWrap.querySelector(".diff-line[data-stream='footer']");
    expect(footer).not.toBeNull();

    expect(visualWidth(footer, portraitWrap, PORTRAIT.width)).toBeCloseTo(
      110 * K_PORTRAIT,
      0
    );
  });

  it("1.6 конец линии считается с коэффициентом страницы якоря", async () => {
    // Проверяем: линия от DELETE на альбомной странице 1 к якорю на портретной 2.
    // Вход: rect слоя B страницы 2: top=100; bbox якоря y 50..60; offsetY=5.
    // Ожидаемо: endpointY = 100 + 60 × 480/595 ≈ 148.4.
    // До правки: 100 + 60 × 480/842 ≈ 134.2 (общий k) — падение.
    const { panelB } = await mountApp(mixedFormatResult(), {
      panelWidths: { A: AVAILABLE, B: AVAILABLE },
    });
    window.dispatchEvent(new Event("resize"));
    await flushFrames();

    const layerB = panelB.querySelectorAll(".diff-layer")[1]; // портретная страница
    layerB.getBoundingClientRect = () => ({
      left: 0,
      top: 100,
      width: PORTRAIT.width * K_PORTRAIT,
      height: PORTRAIT.height * K_PORTRAIT,
      right: PORTRAIT.width * K_PORTRAIT,
      bottom: 100 + PORTRAIT.height * K_PORTRAIT,
      x: 0,
      y: 100,
      toJSON: () => ({}),
    });

    click(document.querySelector("#canvasContainerA .diff-word.delete"));
    await flushFrames();

    const path = document.querySelector("path.arrow-path");
    expect(path).not.toBeNull();
    expect(arrowEndpointY(path.getAttribute("d"))).toBeCloseTo(
      100 + (55 + 5) * K_PORTRAIT,
      0
    );
  });

  it("1.7 потолок k = 1 и отсутствие повторного сравнения при resize (страж)", async () => {
    // Проверяем: страница не увеличивается выше натурального размера; resize
    // не вызывает новых запросов к /api/v1/compare.
    // Вход: доступная ширина 1000 px > 842 pt; затем window.resize.
    // Ожидаемо: ширина альбомной страницы 842, число fetch остаётся равным 1.
    const { fetch: fetchMock } = await mountApp(mixedFormatResult(), {
      panelWidths: { A: 1000, B: 1000 },
    });
    const callsBefore = fetchMock.mock.calls.length;
    expect(
      parseFloat(document.querySelector("#canvasContainerA .page-wrap").style.width)
    ).toBeCloseTo(LANDSCAPE.width, 0);

    window.dispatchEvent(new Event("resize"));
    await flushFrames();

    expect(fetchMock.mock.calls.length).toBe(callsBefore);
    expect(callsBefore).toBe(1);
  });

  it("1.8 общий коэффициент текущего кода занижает портрет (фиксация дефекта)", () => {
    // Проверяем: входные данные действительно воспроизводят дефект — ожидаемые
    // коэффициенты различны, а общий равен минимальному от альбомной страницы.
    expect(K_PORTRAIT).toBeGreaterThan(K_LANDSCAPE);
    expect(K_COMMON).toBe(K_LANDSCAPE);
    expect(110 * K_COMMON).toBeLessThan(110 * K_PORTRAIT);
  });
});
