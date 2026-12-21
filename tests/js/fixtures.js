import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { vi } from "vitest";

const STYLES_PATH = resolve(process.cwd(), "static/styles.css");

export function word({
  x0 = 10,
  y0 = 100,
  x1 = 30,
  y1 = 110,
  text = "x",
  start = 0,
  end = 1,
  unitId = "word-unit",
} = {}) {
  return {
    x0,
    y0,
    x1,
    y1,
    word: text,
    block: 0,
    line: 0,
    word_no: 0,
    global_char_start: start,
    global_char_end: end,
    unit_id: unitId,
    stream: "main",
  };
}

export function block({
  op = "DELETE",
  start = 0,
  end = 1,
  sourceAnchor = null,
  targetAnchor = null,
  targetOffsetY = 0,
  unitId = null,
  sourceUnitId = null,
  targetUnitId = null,
} = {}) {
  return {
    op,
    text: "x",
    html: "",
    char_start: op === "MOVED" ? null : start,
    char_end: op === "MOVED" ? null : end,
    unit_id: unitId,
    source_unit_id: sourceUnitId,
    target_unit_id: targetUnitId,
    source_anchor_id: sourceAnchor,
    target_anchor_id: targetAnchor,
    target_offset_y: targetOffsetY,
  };
}

export function zoneLine({ op = "DELETE", bbox = [10, 700, 120, 710] } = {}) {
  return { text: "line", bbox, char_start: 0, char_end: 4, op };
}

export function compareResult({
  leftWords = [],
  rightWords = [],
  leftBlocks = [],
  rightBlocks = [],
  headerLinesA = [],
  footerLinesA = [],
  headerLinesB = [],
  footerLinesB = [],
  pages = null,
} = {}) {
  // По умолчанию — прежняя одна страница 600×800: старые тесты не меняются.
  const specs = pages ?? [
    {
      width: 600,
      height: 800,
      wordsA: leftWords,
      wordsB: rightWords,
      headerLinesA,
      footerLinesA,
      headerLinesB,
      footerLinesB,
    },
  ];
  const page = (index, spec, panel) => ({
    page_number: index + 1,
    text: "x",
    width: spec.width,
    height: spec.height,
    words: panel === "A" ? (spec.wordsA ?? []) : (spec.wordsB ?? []),
    blocks: [],
    header_lines: panel === "A" ? (spec.headerLinesA ?? []) : (spec.headerLinesB ?? []),
    footer_lines: panel === "A" ? (spec.footerLinesA ?? []) : (spec.footerLinesB ?? []),
  });
  return {
    ok: true,
    left_panel: { blocks: leftBlocks, html: "" },
    right_panel: { blocks: rightBlocks, html: "" },
    coords_left: {
      page_count: specs.length,
      pages: specs.map((spec, index) => page(index, spec, "A")),
    },
    coords_right: {
      page_count: specs.length,
      pages: specs.map((spec, index) => page(index, spec, "B")),
    },
    summary: {
      equal_chars: 0,
      inserted_chars: 1,
      deleted_chars: 1,
      moved_chars: 0,
    },
    meta: {
      file_a: "a.pdf",
      file_b: "b.pdf",
      page_count_a: specs.length,
      page_count_b: specs.length,
    },
  };
}

const DOM = `
<header>
  <input type="file" id="fileA" />
  <input type="file" id="fileB" />
  <button id="btnCompare">Сравнить</button>
  <div id="statusBar"></div>
  <button id="aiPanelHeader" aria-controls="aiPanel" aria-expanded="true" aria-label="Свернуть панель ИИ аналитики"><span id="aiPanelToggle">▲</span></button>
</header>
<main>
  <div id="panelA"><div id="canvasContainerA"></div></div>
  <div id="panelB"><div id="canvasContainerB"></div></div>
  <aside id="aiPanel">
    <div id="aiPanelContent">
      <textarea id="aiSystemPrompt"></textarea>
      <button id="btnAiAnalyze"></button>
      <button id="btnAiPageReport"></button>
      <div id="aiOutput"></div>
      <div id="aiError" class="ui-hidden"></div>
      <div id="aiEmpty" class="ui-hidden"></div>
    </div>
  </aside>
</main>
`;

/**
 * Смонтировать настоящий фронтенд с подменёнными данными сравнения.
 * Вход: результат /api/v1/compare. Возвращает element-хелперы и функцию перезагрузки.
 */
export async function mountApp(
  result,
  { pageSizes = null, panelWidths = {} } = {}
) {
  document.body.innerHTML = DOM;
  const style = document.createElement("style");
  style.textContent = readFileSync(STYLES_PATH, "utf8");
  document.head.appendChild(style);

  const sizes = pageSizes ?? (result.coords_left.pages ?? []).map((p) => ({
    width: p.width,
    height: p.height,
  }));
  const fakePageFor = (width, height) => ({
    getViewport: () => ({ width, height }),
    render: () => ({ promise: Promise.resolve() }),
  });
  const fakeDoc = {
    getPage: async (pageNum) => {
      const size = sizes[pageNum - 1] ?? sizes[0] ?? { width: 600, height: 800 };
      return fakePageFor(size.width, size.height);
    },
    numPages: sizes.length || 1,
  };
  globalThis.pdfjsLib = {
    getDocument: () => ({ promise: Promise.resolve(fakeDoc) }),
  };
  globalThis.fetch = vi.fn(async () => ({ ok: true, json: async () => result }));

  // jsdom не считает layout: доступную ширину панелей задаём явно.
  for (const [panelKey, width] of Object.entries(panelWidths)) {
    const container = document.getElementById(`canvasContainer${panelKey}`);
    Object.defineProperty(container, "clientWidth", {
      configurable: true,
      value: width,
    });
  }

  for (const id of ["fileA", "fileB"]) {
    const input = document.getElementById(id);
    const file = new File(["x"], `${id}.pdf`, { type: "application/pdf" });
    Object.defineProperty(input, "files", {
      configurable: true,
      value: [file],
    });
  }

  vi.resetModules();
  const { initApp } = await import("../../static/app.js");
  initApp();
  document.getElementById("btnCompare").click();
  await vi.waitFor(() => {
    if (!document.getElementById("statusBar").textContent.startsWith("Сравнено")) {
      throw new Error("сравнение ещё не завершилось");
    }
  });

  const panelA = document.getElementById("panelA");
  const panelB = document.getElementById("panelB");
  panelA.scrollTop = 0;
  panelB.scrollTop = 0;

  return {
    panelA,
    panelB,
    fetch: globalThis.fetch,
    sizes,
  };
}

export function click(el) {
  el.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true }));
}

export function lines() {
  return document.querySelectorAll("path.arrow-path");
}

/** Перехватить попытки прокрутки панели, даже если jsdom их не применяет. */
export function trackScroll(panel) {
  let value = 0;
  const writes = [];
  Object.defineProperty(panel, "scrollTop", {
    configurable: true,
    get: () => value,
    set: (next) => {
      writes.push(next);
      value = next;
    },
  });
  return writes;
}

export function flushFrames() {
  return new Promise((resolve) => setTimeout(resolve, 0));
}
