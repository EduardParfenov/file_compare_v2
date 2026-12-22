// Красные тесты change'а fix-ai-analysis-context на настоящем static/app.js в jsdom.
// Атрибуты тестов: номер пункта tasks.md / что проверяем / вход / ожидаемый результат.
// Тесты проверяют наблюдаемое поведение через подменённый fetch: контекст запроса,
// отсутствие вызова ИИ внутри /compare и композитную картинку A+B для отчёта.

import { afterEach, describe, expect, it, vi } from "vitest";
import { pairedResult } from "./data.js";
import { click, flushFrames, mountApp } from "./fixtures.js";

const ANALYZE_URL = "/api/v1/analyze";
const REPORT_URL = "/api/v1/ai-report-page";

const originalGetContext = HTMLCanvasElement.prototype.getContext;
const originalToDataURL = HTMLCanvasElement.prototype.toDataURL;

afterEach(() => {
  HTMLCanvasElement.prototype.getContext = originalGetContext;
  HTMLCanvasElement.prototype.toDataURL = originalToDataURL;
  vi.restoreAllMocks();
});

/** Минимальный Response-подобный объект с SSE-телом для consumeSseStream(). */
function sseResponse(body) {
  const encoder = new TextEncoder();
  let sent = false;
  return {
    ok: true,
    status: 200,
    body: {
      getReader: () => ({
        read: async () => {
          if (sent) return { done: true, value: undefined };
          sent = true;
          return { done: false, value: encoder.encode(body) };
        },
      }),
    },
    json: async () => ({}),
  };
}

/** Подменить fetch после сравнения: AJAX-запросы и data-URL для Blob. */
function installFetch(requests) {
  globalThis.fetch = vi.fn(async (url, options = {}) => {
    const target = String(url);
    requests.push({ url: target, options });
    if (target.startsWith("data:image/")) {
      return { blob: async () => new Blob(["PNG"], { type: "image/png" }) };
    }
    if (target.includes(ANALYZE_URL) || target.includes(REPORT_URL)) {
      return sseResponse('data: "фрагмент ответа"\n\n');
    }
    throw new Error(`Неожиданный запрос: ${target}`);
  });
}

/** Найти первый запрос к указанному маршруту. */
function requestTo(requests, urlPart) {
  return requests.find((request) => request.url.includes(urlPart));
}

async function mountWithChanges() {
  const result = pairedResult();
  await mountApp(result, { panelWidths: { A: 352, B: 352 } });
  return result;
}

describe("1. Контекст ИИ-анализа (fix-ai-analysis-context)", () => {
  it("1.1 кнопка анализа отправляет в /analyze prompt и context из state.diffResult", async () => {
    // Проверяем: тело запроса содержит обе формы-переменные.
    // Вход: результат /compare с блоками DELETE/INSERT; клик по #btnAiAnalyze.
    // Ожидаемо: context — JSON со summary, meta и изменёнными блоками A/B.
    // До правки: context отсутствует — тест красный.
    const result = await mountWithChanges();
    const requests = [];
    installFetch(requests);

    document.getElementById("btnAiAnalyze").click();
    await vi.waitFor(() => {
      if (!requestTo(requests, ANALYZE_URL)) {
        throw new Error("запрос к /analyze ещё не отправлен");
      }
    });

    const body = new URLSearchParams(requestTo(requests, ANALYZE_URL).options.body);
    expect(body.has("prompt")).toBe(true);
    expect(body.has("context")).toBe(true);

    const context = JSON.parse(body.get("context"));
    expect(context.summary).toEqual(result.summary);
    expect(context.meta).toEqual(result.meta);
    expect(context.changes).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          side: "left",
          op: "DELETE",
          text: "x",
          char_start: 0,
          char_end: 1,
        }),
        expect.objectContaining({
          side: "right",
          op: "INSERT",
          text: "x",
          char_start: 0,
          char_end: 1,
        }),
      ])
    );
  });

  it("сценарий: пустой промпт не отменяет запуск анализа", async () => {
    // Проверяем: пустое поле #aiSystemPrompt не блокирует кнопку.
    // Вход: поле промпта очищено, клик по #btnAiAnalyze.
    // Ожидаемо: дефолтная инструкция в prompt + тот же context, потоковый ответ.
    // До правки: context отсутствует — тест красный.
    await mountWithChanges();
    document.getElementById("aiSystemPrompt").value = "";
    const requests = [];
    installFetch(requests);

    document.getElementById("btnAiAnalyze").click();
    await vi.waitFor(() => {
      if (!requestTo(requests, ANALYZE_URL)) {
        throw new Error("запрос к /analyze ещё не отправлен");
      }
    });

    const body = new URLSearchParams(requestTo(requests, ANALYZE_URL).options.body);
    expect(body.get("prompt")).toContain("Проанализируй изменения");
    expect(body.has("context")).toBe(true);
    await vi.waitFor(() => {
      if (!document.getElementById("aiOutput").textContent.includes("фрагмент ответа")) {
        throw new Error("SSE-фрагмент ещё не выведен");
      }
    });
  });

  it("1.2 /compare не вызывает ИИ; анализ стартует только кнопкой", async () => {
    // Проверяем: сравнение не порождает /analyze, а кнопка — порождает с context.
    // Вход: клик по #btnCompare (в mountApp), затем клик по #btnAiAnalyze.
    // Ожидаемо: до клика /analyze нет; после клика есть и содержит context.
    // До правки: вторая проверка падает — тест красный.
    await mountWithChanges();
    const requests = [];
    installFetch(requests);

    expect(requests.some((request) => request.url.includes(ANALYZE_URL))).toBe(false);

    document.getElementById("btnAiAnalyze").click();
    await vi.waitFor(() => {
      if (!requestTo(requests, ANALYZE_URL)) {
        throw new Error("запрос к /analyze ещё не отправлен");
      }
    });

    const body = new URLSearchParams(requestTo(requests, ANALYZE_URL).options.body);
    expect(body.has("context")).toBe(true);
  });

  it("1.5 отчёт по странице рисует A+B в один offscreen-canvas", async () => {
    // Проверяем: два drawImage и один toDataURL с offscreen-canvas, одно поле image.
    // Вход: отрендеренные страницы A и B; клик по #btnAiPageReport.
    // Ожидаемо: drawImage(A), drawImage(B), PNG не из canvas A, system_prompt на месте,
    // /analyze не вызывается. До правки: drawImage нет, PNG берётся из A — красный.
    await mountWithChanges();
    const canvasA = document.querySelector("#canvasContainerA canvas");
    const canvasB = document.querySelector("#canvasContainerB canvas");
    const drawCalls = [];
    const dataUrlCalls = [];

    HTMLCanvasElement.prototype.getContext = () => ({
      drawImage: (...args) => drawCalls.push(args),
      clearRect: () => {},
      fillRect: () => {},
      save: () => {},
      restore: () => {},
      scale: () => {},
    });
    HTMLCanvasElement.prototype.toDataURL = function toDataURL(type) {
      dataUrlCalls.push({ canvas: this, type });
      return `data:${type};base64,AA==`;
    };

    const requests = [];
    installFetch(requests);
    document.getElementById("btnAiPageReport").click();
    await vi.waitFor(() => {
      if (!requestTo(requests, REPORT_URL)) {
        throw new Error("запрос к /api/v1/ai-report-page ещё не отправлен");
      }
    });

    expect(drawCalls).toHaveLength(2);
    expect(drawCalls[0][0]).toBe(canvasA);
    expect(drawCalls[1][0]).toBe(canvasB);
    expect(dataUrlCalls).toHaveLength(1);
    expect(dataUrlCalls[0].type).toBe("image/png");
    expect(dataUrlCalls[0].canvas).not.toBe(canvasA);
    expect(dataUrlCalls[0].canvas).not.toBe(canvasB);

    const form = requestTo(requests, REPORT_URL).options.body;
    expect(form).toBeInstanceOf(FormData);
    expect(form.get("image")).toBeTruthy();
    expect(form.get("system_prompt")).toBeTruthy();
    expect(requests.some((request) => request.url.includes(ANALYZE_URL))).toBe(false);
  });

  it("1.5 сценарий: без страницы B отчёт не отправляется и показывается ошибка", async () => {
    // Проверяем: явная ошибка вместо одностороннего снимка.
    // Вход: результат /compare с page_count_b = 0 (страница B не отрендерена).
    // Ожидаемо: #aiError не пуст, запроса к /api/v1/ai-report-page нет.
    // До правки: запрос уходит, ошибки нет — тест красный.
    const result = pairedResult();
    result.coords_right.page_count = 0;
    result.meta.page_count_b = 0;
    await mountApp(result, { panelWidths: { A: 352, B: 352 } });

    // jsdom не реализует toDataURL: подменяем, чтобы запрос ушёл по
    // существующему коду и проверка падала именно из-за отсутствия проверки B.
    HTMLCanvasElement.prototype.toDataURL = () => "data:image/png;base64,AA==";

    const requests = [];
    installFetch(requests);
    document.getElementById("btnAiPageReport").click();
    await flushFrames();
    await flushFrames();

    expect(requestTo(requests, REPORT_URL)).toBeUndefined();
    expect(document.getElementById("aiError").textContent).toContain("B");
  });
});
