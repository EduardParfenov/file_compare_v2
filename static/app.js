/*!
 * file-compare-v2 — фронтенд (static/app.js)
 *
 * Логика:
 *   - загрузка двух PDF-файлов и отправка на /api/v1/compare
 *   - рендер страниц через pdf.js в <canvas> (визуальная подложка)
 *   - размещение текстовых элементов строго над своими координатами
 *     на прозрачном diff-слое (координаты слов/блоков из бэкенда, PyMuPDF)
 *   - подсветка: левая панель — удаленные (DELETE, красный + зачеркивание),
 *     правая панель — добавленные (INSERT, зеленый)
 *   - умный синхронный скроллинг (lock-step) с привязкой к текстовым якорям
 *   - боковая панель ИИ-аналитики со стримингом ответа (SSE)
 *   - кнопка "Сгенерировать ИИ-отчет по странице" (скриншот canvas -> vLLM)
 *
 * Комментарии на русском языке.
 */

const API_BASE = ""; // относительные пути — готово к Nginx/Docker

// Текст пояснения, показываемого, когда ИИ-модель вернула успешный, но
// пустой ответ (ни одного фрагмента). Это не ошибка — оформление блока
// нейтральное, в отличие от блока `#aiError`.
const AI_EMPTY_ANSWER_MESSAGE =
  "ИИ-модель вернула пустой ответ — разбор изменений не сформирован.";

const state = {
  pdfDocA: null,
  pdfDocB: null,
  pageCountA: 0,
  pageCountB: 0,
  diffResult: null,
  coordsLeft: null,
  coordsRight: null,
  renderedPagesA: new Map(), // pageNum -> {canvas, container, diffLayer}
  renderedPagesB: new Map(),
  activePageA: 1,
  activePageB: 1,
  isScrolling: false, // защита от рекурсии при синхронном скроллинге
  scale: 1.0, // масштаб рендера страниц (1 PDF-пойнт = 1 пиксель canvas)
  // Координаты всех слов панели по unit_id — якоря для линий (включая EQUAL).
  anchorBoxes: { A: new Map(), B: new Map() },
  arrowLayer: null, // один SVG-слой поверх обеих панелей
  activeArrow: null, // {sourceEl, targetOp, counterpartId, anchorId, panelKey}
  activeArrowKey: null, // ключ блока, показавшего линию (для toggle)
  resizeObserver: null,
};

// Цвета операций для подсветки и линий (решение пользователя 2026-12-07).
const OP_COLORS = {
  MOVED: "#EAB308",
  DELETE: "#EF4444",
  INSERT: "#22C55E",
};

// -------------------- Инициализация --------------------

/**
 * Подписать элементы панели ИИ-аналитики на действия пользователя.
 *
 * Обработчики подписываются из модуля: inline-атрибут `onclick` в разметке
 * искал бы функцию в глобальной области видимости, недоступной ES-модулю.
 */
function bindAiPanel() {
  document.getElementById("btnAiAnalyze").addEventListener("click", runAiAnalysis);
  document
    .getElementById("btnAiPageReport")
    .addEventListener("click", generateAiPageReport);
  document.getElementById("aiPanelHeader").addEventListener("click", toggleAiPanel);
}

export function initApp() {
  const fileA = document.getElementById("fileA");
  const fileB = document.getElementById("fileB");
  const btnCompare = document.getElementById("btnCompare");
  const statusBar = document.getElementById("statusBar");

  function updateCompareButton() {
    btnCompare.disabled = !(fileA.files.length && fileB.files.length);
  }
  fileA.addEventListener("change", updateCompareButton);
  fileB.addEventListener("change", updateCompareButton);
  updateCompareButton();

  btnCompare.addEventListener("click", () => {
    comparePdfs(fileA.files[0], fileB.files[0]);
  });

  // Прокрутка панелей: синхронизация и пересчёт показанной линии.
  const panelA = document.getElementById("panelA");
  const panelB = document.getElementById("panelB");

  panelA.addEventListener("scroll", () => {
    syncScroll(panelA, panelB, "A");
    scheduleArrowUpdate();
  });
  panelB.addEventListener("scroll", () => {
    syncScroll(panelB, panelA, "B");
    scheduleArrowUpdate();
  });

  // Клики по подсветке: линия для слов, навигация для строк колонтитулов.
  for (const panelKey of ["A", "B"]) {
    const container = document.getElementById(`canvasContainer${panelKey}`);
    container.addEventListener("click", (event) =>
      handleDiffClick(event, panelKey)
    );
  }
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") hideArrow();
  });
  window.addEventListener("resize", handleViewportResize);
  state.resizeObserver = new ResizeObserver(handleViewportResize);
  state.resizeObserver.observe(panelA);
  state.resizeObserver.observe(panelB);

  ensureArrowLayer();
  bindAiPanel();

  statusBar.textContent = "Готово к загрузке двух PDF-файлов.";
}

// -------------------- Сравнение PDF --------------------

async function comparePdfs(fileA, fileB) {
  const statusBar = document.getElementById("statusBar");
  const formData = new FormData();
  formData.append("file_a", fileA);
  formData.append("file_b", fileB);

  try {
    document.getElementById("btnCompare").disabled = true;
    statusBar.textContent = "Сравнение документов...";

    const response = await fetch(`${API_BASE}/api/v1/compare`, {
      method: "POST",
      body: formData,
    });

    if (!response.ok) {
      const err = await response.json().catch(() => ({}));
      throw new Error(err.detail || `Ошибка ${response.status}`);
    }

    const result = await response.json();
    // Новое сравнение сбрасывает линию, якоря и список колонтитулов.
    hideArrow();
    state.diffResult = result;
    state.coordsLeft = result.coords_left;
    state.coordsRight = result.coords_right;
    state.anchorBoxes = { A: new Map(), B: new Map() };
    state.pageCountA = result.meta.page_count_a;
    state.pageCountB = result.meta.page_count_b;

    statusBar.textContent = `Сравнено: ${result.meta.file_a} ↔ ${result.meta.file_b} (стр. ${state.pageCountA} / ${state.pageCountB})`;

    // Загружаем PDF-документы в pdf.js и рендерим страницы
    await loadAndRenderPdf(fileA, "A");
    await loadAndRenderPdf(fileB, "B");

    // Наносим diff на оба окна (включая боксы целых строк колонтитулов)
    applyDiffToPanel("A");
    applyDiffToPanel("B");

    // Вставляем спейсеры для синхронизации скроллинга противоположных окон
    insertDiffSpacers();

    // Подгоняем визуальный размер страниц под доступную ширину панелей
    applyDisplayScale(true);

    // Активируем ИИ-кнопки
    document.getElementById("btnAiAnalyze").disabled = false;
    document.getElementById("btnAiPageReport").disabled = false;

    // Прокручиваем к первой странице
    scrollToPage("A", 1);
    scrollToPage("B", 1);
  } catch (err) {
    console.error(err);
    alert("Ошибка при сравнении: " + err.message);
    statusBar.textContent = "Ошибка при сравнении документов.";
  } finally {
    document.getElementById("btnCompare").disabled = !(document.getElementById("fileA").files.length && document.getElementById("fileB").files.length);
  }
}

async function loadAndRenderPdf(file, panelKey) {
  const arrayBuffer = await file.arrayBuffer();
  const loadingTask = pdfjsLib.getDocument({ data: arrayBuffer });
  const pdfDoc = await loadingTask.promise;

  if (panelKey === "A") {
    state.pdfDocA = pdfDoc;
  } else {
    state.pdfDocB = pdfDoc;
  }

  const containerId = `canvasContainer${panelKey}`;
  const renderedMap = panelKey === "A" ? state.renderedPagesA : state.renderedPagesB;
  const pageCount = panelKey === "A" ? state.pageCountA : state.pageCountB;

  const container = document.getElementById(containerId);
  container.innerHTML = "";

  for (let i = 1; i <= pageCount; i++) {
    await renderPage(pdfDoc, i, container, panelKey, renderedMap);
  }
}

async function renderPage(pdfDoc, pageNum, container, panelKey, renderedMap) {
  const page = await pdfDoc.getPage(pageNum);
  const viewport = page.getViewport({ scale: state.scale });

  // Контейнер страницы
  const pageWrap = document.createElement("div");
  pageWrap.className = "page-wrap relative";
  pageWrap.dataset.pageNum = pageNum;

  // Обёртка масштабирования: canvas и слой меняют видимый размер одной парой.
  // Базовые размеры — в PDF-пойнтах (state.scale = 1), transform задаёт k.
  const pageScale = document.createElement("div");
  pageScale.className = "page-scale";
  pageScale.style.width = `${viewport.width}px`;
  pageScale.style.height = `${viewport.height}px`;

  // Canvas — визуальная подложка страницы (pdf.js)
  const canvas = document.createElement("canvas");
  canvas.className = "page-canvas";
  canvas.width = viewport.width;
  canvas.height = viewport.height;
  // Отображаем в натуральную величину (1:1 с PDF-пойнтами при scale=1)
  canvas.style.width = `${viewport.width}px`;
  canvas.style.height = `${viewport.height}px`;

  // Прозрачный diff-слой поверх canvas
  const diffLayer = document.createElement("div");
  diffLayer.className = "diff-layer";
  diffLayer.style.width = `${viewport.width}px`;
  diffLayer.style.height = `${viewport.height}px`;

  pageScale.appendChild(canvas);
  pageScale.appendChild(diffLayer);
  pageWrap.appendChild(pageScale);
  container.appendChild(pageWrap);

  // Рендер страницы на canvas
  const renderContext = {
    canvasContext: canvas.getContext("2d"),
    viewport,
  };
  await page.render(renderContext).promise;

  renderedMap.set(pageNum, {
    canvas,
    diffLayer,
    pageScale,
    pageWrap,
    viewport,
    page,
  });
}

// -------------------- Адаптивный масштаб страниц --------------------

/**
 * Вычислить коэффициент масштаба одной страницы по её собственной ширине.
 * Источник — доступная ширина её панели; потолок 1 (без увеличения растра).
 * Альбомная страница поэтому не занижает коэффициент портретной.
 *
 * @param {string} panelKey - Ключ панели ("A" или "B").
 * @param {Object} entry - Запись отрендеренной страницы.
 * @returns {number} Коэффициент визуального масштаба 0 < k ≤ 1.
 */
function computeDisplayScaleFor(panelKey, entry) {
  const available =
    document.getElementById(`canvasContainer${panelKey}`)?.clientWidth || 0;
  if (!available || entry.viewport.width <= 0) return 1;
  return Math.min(available / entry.viewport.width, 1);
}

/**
 * Применить коэффициент каждой страницы к её паре canvas + diff-слой.
 * transform не влияет на layout, поэтому .page-wrap получает явные размеры
 * pageWidth·k × pageHeight·k — иначе ломаются offsetTop и скролл.
 * Новый коэффициент хранится в entry и используется якорями линий.
 * force нужен после нового сравнения: свежесозданные страницы должны получить
 * transform, даже если набор коэффициентов совпадает с предыдущим.
 *
 * @param {boolean} force - Применить даже при неизменившемся наборе коэффициентов.
 */
function applyDisplayScale(force = false) {
  const panels = [
    ["A", state.renderedPagesA],
    ["B", state.renderedPagesB],
  ];
  const scales = new Map();
  let changed = false;

  for (const [panelKey, map] of panels) {
    for (const entry of map.values()) {
      const scale = computeDisplayScaleFor(panelKey, entry);
      scales.set(entry, scale);
      if (Math.abs((entry.displayScale ?? 1) - scale) >= 1e-6) changed = true;
    }
  }
  if (!force && !changed) return;

  for (const [, map] of panels) {
    for (const entry of map.values()) {
      const scale = scales.get(entry);
      entry.displayScale = scale;
      entry.pageScale.style.transform = `scale(${scale})`;
      entry.pageWrap.style.width = `${entry.viewport.width * scale}px`;
      entry.pageWrap.style.height = `${entry.viewport.height * scale}px`;
    }
  }
}

/**
 * Пересчёт на resize: только коэффициент и размеры обёрток, без сравнения,
 * пересчёта diff и повторного рендера PDF. Скролл и линия сохраняются.
 */
function handleViewportResize() {
  const panelA = document.getElementById("panelA");
  const panelB = document.getElementById("panelB");
  const scrollA = panelA.scrollTop;
  const scrollB = panelB.scrollTop;
  applyDisplayScale();
  panelA.scrollTop = scrollA;
  panelB.scrollTop = scrollB;
  scheduleArrowUpdate();
}

// -------------------- Нанесение diff на панель --------------------

/**
 * Сопоставить каждое слово с операцией diff (EQUAL/DELETE/INSERT),
 * используя сквозные символьные индексы слов (global_char_start /
 * global_char_end) и сквозные символьные индексы блоков diff
 * (char_start / char_end).
 *
 * Слова на странице и блоки diff идут по возрастания своих start-индексов,
 * поэтому один проход с двумя указателями достаточно. Указатель блока
 * только двигается вперёд — без сброса на каждой странице.
 *
 * Параметр startBlockIdx позволяет переносить позицию итератора между
 * страницами: вместо сброса в 0 в начале каждой страницы мы продолжаем
 * с того же места в глобальном массиве блоков diffResult.
 *
 * Блоки diff (left_panel.blocks / right_panel.blocks) и слова имеют
 * согласованные системы координат: char_start/char_end блока измеряются
 * от начала текста панели, global_char_start/global_char_end слова — от
 * начала того же документа. Поэтому прямое сравнение диапазонов корректно.
 *
 * Возвращает обновлённое значение blockIdx для передачи на следующую страницу.
 *
 * Операция берётся только от бэкенда: по ``unit_id`` для MOVED и по
 * сквозным символьным диапазонах для DELETE/INSERT. Подавление по тексту
 * слова (`otherDocText.includes`) удалено — оно скрывало реальные правки.
 *
 * @param {Array} words - слова страницы (с полями global_char_start, global_char_end, unit_id)
 * @param {Array} blocks - блоки diff панели (с полями char_start, char_end, op, unit_id)
 * @param {number} startBlockIdx - стартовый индекс блока (сквозной итератор)
 * @param {Map} movedByUnit - отображение unit_id -> блок MOVED
 * @returns {number} обновлённый blockIdx
 */
function mapWordsToOps(words, blocks, startBlockIdx = 0, movedByUnit = new Map()) {
  let blockIdx = startBlockIdx;

  for (const w of words) {
    // Слово без надёжного индекса не получает ложную подсветку.
    if (w.global_char_start == null || w.global_char_end == null) continue;

    // MOVED приоритетнее символьного diff: перенос — не DELETE и не INSERT.
    const movedBlock = w.unit_id ? movedByUnit.get(w.unit_id) : null;
    if (movedBlock) {
      w.op = "MOVED";
      w.block = movedBlock;
      continue;
    }

    const wordGlobalStart = w.global_char_start;
    const wordGlobalEnd = w.global_char_end;
    let wordOp = "EQUAL";

    // Пропускаем блоки, которые заканчиваются до начала слова.
    while (
      blockIdx < blocks.length &&
      (blocks[blockIdx].char_end == null ||
        blocks[blockIdx].char_end <= wordGlobalStart)
    ) {
      blockIdx++;
    }

    // Проверяем все блоки, которые пересекаются с диапазоном слова.
    // Приоритет отдаём не-EQUAL операциям (DELETE/INSERT над EQUAL).
    let probeIdx = blockIdx;
    while (
      probeIdx < blocks.length &&
      blocks[probeIdx].char_start < wordGlobalEnd
    ) {
      const block = blocks[probeIdx];
      if (block.char_start == null) {
        probeIdx++;
        continue;
      }
      if (block.op === "DELETE" || block.op === "INSERT") {
        wordOp = block.op;
        w.block = block;
      }
      probeIdx++;
    }

    w.op = wordOp;
  }

  return blockIdx;
}

/**
 * Собрать CSS-позицию бокса из PDF-координат (пунктов) для diff-слоя.
 *
 * @param {Array<number>} bbox - [x0, y0, x1, y1] в пунктах страницы
 * @param {number} scale - масштаб рендера (сейчас 1.0)
 * @returns {string} Строка стилей left/top/width/height
 */
function boxStyle(bbox, scale) {
  const left = Math.round(bbox[0] * scale);
  const top = Math.round(bbox[1] * scale);
  const width = Math.round((bbox[2] - bbox[0]) * scale);
  const height = Math.round((bbox[3] - bbox[1]) * scale);
  return `left:${left}px;top:${top}px;width:${width}px;height:${height}px`;
}

/**
 * Построить HTML-размещение слов на diff-слое для одной страницы одной панели.
 *
 * MOVED приходит от бэкенда через ``unit_id``: по нему слово получает жёлтый
 * бокс и данные обоих концов переноса для линии. EQUAL не рендерится,
 * но его bbox сохраняется в ``anchors`` как якорь для красных/зелёных линий.
 *
 * @param {number} pageNum - номер страницы (1-based)
 * @param {string} panelKey - "A" или "B"
 * @param {number} startBlockIdx - стартовый индекс блока (сквозной итератор)
 * @returns {{html: string, blockIdx: number, anchors: Map}} Разметка, итератор и якоря
 */
function buildDiffWordsHtml(pageNum, panelKey, startBlockIdx = 0) {
  const coords = panelKey === "A" ? state.coordsLeft : state.coordsRight;
  const blocks = panelKey === "A"
    ? state.diffResult.left_panel.blocks
    : state.diffResult.right_panel.blocks;
  const pageInfo = coords.pages.find((p) => p.page_number === pageNum);
  if (!pageInfo) return { html: "", blockIdx: startBlockIdx, anchors: new Map() };

  const words = pageInfo.words.slice();
  const movedByUnit = new Map(
    blocks
      .filter((b) => b.op === "MOVED" && b.unit_id)
      .map((b) => [b.unit_id, b])
  );
  const endBlockIdx = mapWordsToOps(words, blocks, startBlockIdx, movedByUnit);

  const renderedMap = panelKey === "A"
    ? state.renderedPagesA
    : state.renderedPagesB;
  const vp = renderedMap.get(pageNum);
  if (!vp) return { html: "", blockIdx: endBlockIdx, anchors: new Map() };

  const anchors = new Map();
  let html = "";
  for (const w of words) {
    const bbox = [w.x0, w.y0, w.x1, w.y1];
    if (w.unit_id) {
      const scaled = bbox.map((v) => v * state.scale);
      const prev = anchors.get(w.unit_id);
      anchors.set(
        w.unit_id,
        prev
          ? [
              Math.min(prev[0], scaled[0]),
              Math.min(prev[1], scaled[1]),
              Math.max(prev[2], scaled[2]),
              Math.max(prev[3], scaled[3]),
            ]
          : scaled
      );
    }
    if (!w.op || w.op === "EQUAL") continue;
    const cls = w.op === "DELETE" ? "delete" : w.op === "INSERT" ? "insert" : "moved";
    const block = w.block || {};
    // Для DELETE в A нужен якорь в B, для INSERT в B — якорь в A.
    const anchorId = panelKey === "A"
      ? block.target_anchor_id
      : block.source_anchor_id;
    // Признак «пара не определена» относится только к DELETE/INSERT:
    // жёлтый MOVED не получает контура по прежнему требованию.
    const unpaired = w.op !== "MOVED" && !anchorId;
    const label = unpaired ? `${w.op} · Пара не определена` : w.op;
    html += `<div class="diff-word ${cls}${unpaired ? " unpaired" : ""}" data-op="${w.op}" data-unit-id="${escapeHtml(w.unit_id || "")}" data-source-unit-id="${escapeHtml(block.source_unit_id || "")}" data-target-unit-id="${escapeHtml(block.target_unit_id || "")}" data-source-anchor="${escapeHtml(block.source_anchor_id || "")}" data-target-anchor="${escapeHtml(block.target_anchor_id || "")}" data-target-offset-y="${Number(block.target_offset_y || 0)}" data-page-num="${pageNum}" data-panel="${panelKey}" data-unpaired="${unpaired}" aria-label="${escapeHtml(label)}" style="${boxStyle(bbox, state.scale)}" title="${escapeHtml(label)}"></div>`;
  }
  return { html, blockIdx: endBlockIdx, anchors };
}

/**
 * Построить боксы целых строк колонтитула на странице.
 *
 * Бокс покрывает весь bbox строки, использует обычные красный/зелёный цвета
 * и не является источником линии — клик по нему только ведёт к странице.
 *
 * @param {number} pageNum - номер страницы (1-based)
 * @param {string} panelKey - "A" или "B"
 * @param {string} zone - поток: "header" или "footer"
 * @returns {string} HTML-разметка боксов изменённых строк
 */
function buildDiffLinesHtml(pageNum, panelKey, zone) {
  const coords = panelKey === "A" ? state.coordsLeft : state.coordsRight;
  const pageInfo = coords.pages.find((p) => p.page_number === pageNum);
  if (!pageInfo) return "";

  const lines = pageInfo[`${zone}_lines`] || [];

  let html = "";
  for (const line of lines) {
    const op = line.op || "EQUAL";
    if (op === "EQUAL") continue;
    const cls = op === "DELETE" ? "delete" : "insert";
    html += `<div class="diff-line ${cls}" data-stream="${zone}" data-op="${op}" data-page-num="${pageNum}" data-panel="${panelKey}" style="${boxStyle(line.bbox, state.scale)}" title="${op}"></div>`;
  }
  return html;
}

function escapeHtml(text) {
  return String(text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

function applyDiffToPanel(panelKey) {
  const container = document.getElementById(`canvasContainer${panelKey}`);
  const anchors = state.anchorBoxes[panelKey];

  // Сквозной итератор по глобальному массиву блоков diffResult.
  // Переносится между страницами — не сбрасывается в 0 в начале каждой.
  let blockIdx = 0;

  // Проходим по всем page-wrap и наполняем их diff-слои
  container.querySelectorAll(".page-wrap").forEach((pageWrap) => {
    const pageNum = parseInt(pageWrap.dataset.pageNum, 10);
    const diffLayer = pageWrap.querySelector(".diff-layer");

    const built = buildDiffWordsHtml(pageNum, panelKey, blockIdx);
    for (const [unitId, bbox] of built.anchors) {
      anchors.set(unitId, { pageNum, bbox });
    }
    diffLayer.innerHTML =
      built.html +
      buildDiffLinesHtml(pageNum, panelKey, "header") +
      buildDiffLinesHtml(pageNum, panelKey, "footer");

    // Переносим обновлённый blockIdx на следующую страницу
    blockIdx = built.blockIdx;
  });
}

/**
 * Вставляет блоки-заглушки (spacer) в противоположное окно при крупных
 * блоках вставки (INSERT) или удаления (DELETE), чтобы неизмененные
 * абзацы оставались на одной горизонтальной линии.
 *
 * DELETE слева → спейсер справа (чтобы правое окно "замирало" на месте удаления).
 * INSERT справа → спейсер слева (чтобы левое окно "замирало" на месте вставки).
 */
function insertDiffSpacers() {
  const pageCount = Math.max(state.pageCountA, state.pageCountB);

  for (let pageNum = 1; pageNum <= pageCount; pageNum++) {
    const entryA = state.renderedPagesA.get(pageNum);
    const entryB = state.renderedPagesB.get(pageNum);
    if (!entryA || !entryB) continue;

    const diffLayerA = entryA.pageWrap.querySelector(".diff-layer");
    const diffLayerB = entryB.pageWrap.querySelector(".diff-layer");
    if (!diffLayerA || !diffLayerB) continue;

    // Удаляем старые спейсеры (для возможности повторного вызова)
    diffLayerA.querySelectorAll(".diff-spacer").forEach((el) => el.remove());
    diffLayerB.querySelectorAll(".diff-spacer").forEach((el) => el.remove());

    // DELETE слева → спейсер справа
    insertSpacersForOps(diffLayerA, diffLayerB, "delete");
    // INSERT справа → спейсер слева
    insertSpacersForOps(diffLayerB, diffLayerA, "insert");
  }
}

/**
 * Находит serie слов с заданным классом операции в sourceLayer и вставляет
 * соответствующий спейсер в targetLayer на тех же вертикальных позициях.
 *
 * @param {HTMLElement} sourceLayer - diff-слой исходного окна (ищем слова операции)
 * @param {HTMLElement} targetLayer - diff-слой противоположного окна (куда вставляем спейсер)
 * @param {string} opClass - "delete" или "insert"
 */
function insertSpacersForOps(sourceLayer, targetLayer, opClass) {
  const words = Array.from(sourceLayer.querySelectorAll(`.diff-word.${opClass}`));
  if (words.length === 0) return;

  // Группируем соседние слова в серии (runs) по вертикальной близости
  const runs = [];
  let currentRun = [words[0]];

  for (let i = 1; i < words.length; i++) {
    const prev = currentRun[currentRun.length - 1];
    const curr = words[i];
    const prevBottom = parseFloat(prev.style.top) + parseFloat(prev.style.height);
    const currTop = parseFloat(curr.style.top);
    // Если следующее слово идет сразу после предыдущего (зазор < 5 px) — одна серия
    if (currTop - prevBottom < 5) {
      currentRun.push(curr);
    } else {
      runs.push(currentRun);
      currentRun = [curr];
    }
  }
  runs.push(currentRun);

  // Вставляем спейсер для каждой серии
  for (const run of runs) {
    insertSpacerForRun(targetLayer, run);
  }
}

/**
 * Вставляет один div.diff-spacer в targetLayer, охватывающий вертикальный
 * диапазон заданной серии слов.
 *
 * @param {HTMLElement} targetLayer - diff-слой противоположного окна
 * @param {Array<HTMLElement>} run - серия слов одной операции
 */
function insertSpacerForRun(targetLayer, run) {
  if (run.length === 0) return;

  const first = run[0];
  const last = run[run.length - 1];
  const top = parseFloat(first.style.top);
  const bottom = parseFloat(last.style.top) + parseFloat(last.style.height);
  const height = bottom - top;

  const spacer = document.createElement("div");
  spacer.className = "diff-spacer";
  spacer.style.position = "absolute";
  spacer.style.left = "0";
  spacer.style.top = `${Math.round(top)}px`;
  spacer.style.width = "100%";
  spacer.style.height = `${Math.round(height)}px`;
  spacer.style.pointerEvents = "none";
  spacer.style.overflow = "visible";

  targetLayer.appendChild(spacer);
}

// -------------------- Линии и список колонтитулов --------------------

let arrowFrame = 0;

/** Создать единственный SVG-слой поверх обеих панелей сравнения. */
function ensureArrowLayer() {
  if (state.arrowLayer) return;
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.classList.add("arrow-layer");
  // Треугольные наконечники не нужны: это просто цветная кривая.
  document.querySelector("main").appendChild(svg);
  state.arrowLayer = svg;
}

/** Скрыть линию и сбросить ключ активного блока (toggle). */
function hideArrow() {
  if (state.arrowLayer) {
    state.arrowLayer.querySelectorAll("path.arrow-path").forEach((p) => p.remove());
  }
  state.activeArrow = null;
  state.activeArrowKey = null;
}

/**
 * Перевести координаты якоря панели в экранные координаты.
 * Возвращает также коэффициент страницы якоря — он нужен для offsetY.
 *
 * @param {string} panelKey - Ключ панели ("A" или "B").
 * @param {string} unitId - Идентификатор якоря.
 * @returns {Object|null} Точка x, y и коэффициент k либо null.
 */
function anchorClientCenter(panelKey, unitId) {
  const anchor = state.anchorBoxes[panelKey].get(unitId);
  if (!anchor) return null;
  const renderedMap = panelKey === "A" ? state.renderedPagesA : state.renderedPagesB;
  const entry = renderedMap.get(anchor.pageNum);
  if (!entry) return null;
  const rect = entry.diffLayer.getBoundingClientRect();
  // rect слоя уже масштабирован — смещения из PDF-пойнтов тоже масштабируем
  // коэффициентом именно той страницы, на которой лежит якорь.
  const k = entry.displayScale ?? 1;
  return {
    x: rect.left + ((anchor.bbox[0] + anchor.bbox[2]) / 2) * k,
    y: rect.top + ((anchor.bbox[1] + anchor.bbox[3]) / 2) * k,
    k,
  };
}

/** Найти экранную точку цели линии для активного блока. */
function findArrowTarget() {
  const active = state.activeArrow;
  if (!active) return null;

  if (
    active.op === "MOVED" &&
    active.counterpartId &&
    active.counterpartId !== active.sourceEl.dataset.unitId
  ) {
    const point = anchorClientCenter(active.targetPanelKey, active.counterpartId);
    if (point) return point;
  }
  if (active.anchorId) {
    const point = anchorClientCenter(active.targetPanelKey, active.anchorId);
    if (point) {
      return { x: point.x, y: point.y + active.offsetY * point.k };
    }
  }
  // Цель не найдена: линию не рисуем (fallback на первую страницу убран).
  return null;
}

/** Нарисовать кубическую Безье по формуле из D3 (гауссоподобная S-кривая). */
function renderArrow(target) {
  const active = state.activeArrow;
  if (!active || !state.arrowLayer) return;
  const svgRect = state.arrowLayer.getBoundingClientRect();
  const sourceRect = active.sourceEl.getBoundingClientRect();
  const x1 = sourceRect.left + sourceRect.width / 2 - svgRect.left;
  const y1 = sourceRect.top + sourceRect.height / 2 - svgRect.top;
  const x2 = target.x - svgRect.left;
  const y2 = target.y - svgRect.top;
  const sign = x2 >= x1 ? 1 : -1;
  const dx = Math.min(Math.max(Math.abs(x2 - x1) * 0.45, 40), 180) * sign;
  const r = (value) => Math.round(value);
  const d = `M ${r(x1)} ${r(y1)} C ${r(x1 + dx)} ${r(y1)} ${r(x2 - dx)} ${r(y2)} ${r(x2)} ${r(y2)}`;

  state.arrowLayer.querySelectorAll("path.arrow-path").forEach((p) => p.remove());
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("class", "arrow-path");
  path.setAttribute("d", d);
  path.setAttribute("stroke", OP_COLORS[active.op]);
  path.setAttribute("stroke-width", "3");
  path.setAttribute("fill", "none");
  state.arrowLayer.appendChild(path);
}

/** Показать линию; если цель не видна — сначала прокрутить панель к ней. */
function showArrow() {
  const active = state.activeArrow;
  if (!active) return;
  const target = findArrowTarget();
  if (!target) return;
  const panel = document.getElementById(`panel${active.targetPanelKey}`);
  const rect = panel.getBoundingClientRect();
  if (target.y < rect.top || target.y > rect.bottom) {
    panel.scrollTop += target.y - (rect.top + rect.height / 2);
    requestAnimationFrame(() => {
      const next = findArrowTarget();
      if (next) renderArrow(next);
    });
    return;
  }
  renderArrow(target);
}

/** Пересчёт линии на скролле/resize с троттлингом через requestAnimationFrame. */
function scheduleArrowUpdate() {
  if (!state.activeArrow || arrowFrame) return;
  arrowFrame = requestAnimationFrame(() => {
    arrowFrame = 0;
    const target = findArrowTarget();
    if (target) renderArrow(target);
  });
}

/**
 * Обработать клик по подсветке: toggle линии для блока с парой.
 *
 * Колонтитулы не являются источником связи и не реагируют на клик. Блоки
 * `DELETE`/`INSERT` без якоря и `MOVED` без пары тоже ничего не делают:
 * линия не рисуется, прокрутка не меняется, активное состояние не создаётся.
 *
 * @param {Event} event - Событие клика в контейнере страницы
 * @param {string} panelKey - Панель, в которой произошёл клик
 */
function handleDiffClick(event, panelKey) {
  const el = event.target.closest(".diff-word, .diff-line");
  if (!el) return;
  if (el.classList.contains("diff-line")) {
    // Колонтитулы не участвуют в связях: клик не должен ничего делать.
    return;
  }
  const op = el.dataset.op;
  if (op !== "DELETE" && op !== "INSERT" && op !== "MOVED") return;

  const isMoved = op === "MOVED";
  const counterpartId = isMoved
    ? (panelKey === "A" ? el.dataset.targetUnitId : el.dataset.sourceUnitId)
    : null;
  const anchorId = isMoved
    ? null
    : (panelKey === "A" ? el.dataset.targetAnchor : el.dataset.sourceAnchor);

  // Без цели линия не строится и состояние не создаётся.
  if (isMoved ? !counterpartId : !anchorId) return;

  const key = `${panelKey}|${op}|${el.dataset.unitId}`;
  if (state.activeArrowKey === key) {
    hideArrow();
    return;
  }
  state.activeArrowKey = key;
  const targetPanelKey = panelKey === "A" ? "B" : "A";
  state.activeArrow = {
    sourceEl: el,
    panelKey,
    targetPanelKey,
    op,
    counterpartId,
    anchorId,
    offsetY: Number(el.dataset.targetOffsetY || 0),
  };
  showArrow();
}

// -------------------- Синхронный скроллинг (lock-step) --------------------

function syncScroll(sourcePanel, targetPanel, sourceKey) {
  if (state.isScrolling) return;
  state.isScrolling = true;

  try {
    const targetKey = sourceKey === "A" ? "B" : "A";
    const sourceContainer = document.getElementById(
      `canvasContainer${sourceKey}`
    );
    const targetContainer = document.getElementById(
      `canvasContainer${targetKey}`
    );

    const pageWraps = Array.from(
      sourceContainer.querySelectorAll(".page-wrap")
    );
    const panelRect = sourcePanel.getBoundingClientRect();
    const absoluteScrollTop = sourcePanel.scrollTop + panelRect.top;

    // Находим страницу, которая сейчас находится в верхней части области просмотра исходной панели.
    // Якорь — страница (блок EQUAL), а не процент от общей высоты прокрутки.
    let currentPage = null;
    for (const pw of pageWraps) {
      const pwTop = pw.offsetTop;
      const pwBottom = pwTop + pw.offsetHeight;
      if (pwTop <= absoluteScrollTop && pwBottom > absoluteScrollTop) {
        currentPage = pw;
        break;
      }
    }

    if (!currentPage) return;

    const pageNum = currentPage.dataset.pageNum;
    const relativeScroll = absoluteScrollTop - currentPage.offsetTop;

    // Находим соответствующую страницу в целевой панели и прокручиваем её
    // к тому же относительному положению внутри страницы.
    const targetPage = targetContainer.querySelector(
      `.page-wrap[data-page-num="${pageNum}"]`
    );
    if (!targetPage) return;

    const targetPanelRect = targetPanel.getBoundingClientRect();
    targetPanel.scrollTop =
      targetPage.offsetTop - targetPanelRect.top + relativeScroll;
  } finally {
    state.isScrolling = false;
  }
}

function scrollToPage(panelKey, pageNum) {
  const renderedMap = panelKey === "A" ? state.renderedPagesA : state.renderedPagesB;
  const entry = renderedMap.get(pageNum);
  if (!entry) return;
  const panel = document.getElementById(`panel${panelKey}`);
  const pageTop = entry.pageWrap.offsetTop;
  const panelTop = panel.offsetTop || 0;
  panel.scrollTop = pageTop - panelTop - 40; // небольшой отступ сверху
}

// -------------------- ИИ-анализ (стриминг, SSE) --------------------

/**
 * Разобрать один SSE-кадр и передать его обработчикам.
 *
 * Поддерживаются именованные события SSE: кадр `event: error` — это ошибка,
 * её текст передаётся в onError и в вывод не попадает. Кадры данных
 * (событие по умолчанию `message`) разбираются как раньше: JSON-строка
 * превращается в текст, не-JSON выводится как есть.
 *
 * @param {string} block - Текст кадра (строки кадра, разделённые \n)
 * @param {{onChunk: Function, onError: Function}} handlers - Обработчики
 */
function handleSseBlock(block, { onChunk, onError }) {
  const lines = block.split("\n");
  const eventLine = lines.find((l) => l.startsWith("event:"));
  const dataLines = lines.filter((l) => l.startsWith("data:"));

  if (eventLine) {
    const eventName = eventLine.slice("event:".length).trim();
    if (eventName === "error") {
      // Несколько data:-строк одного кадра соединяются переводом строки.
      const rawData = dataLines
        .map((l) => l.slice("data:".length).replace(/^ /, ""))
        .join("\n");
      let message = rawData;
      try {
        const payload = JSON.parse(rawData);
        if (payload && typeof payload === "object" && "error" in payload) {
          message = String(payload.error);
        }
      } catch (_) {
        // Полезная нагрузка не JSON — показываем как есть.
      }
      onError(message || "Ошибка ИИ-модели");
      return;
    }
  }

  if (dataLines.length === 0) return;

  const rawData = dataLines
    .map((l) => l.slice("data:".length).replace(/^ /, ""))
    .join("\n");

  let chunk = rawData;
  try {
    chunk = JSON.parse(rawData);
  } catch (_) {
    // не JSON — выводим как есть
  }
  onChunk(typeof chunk === "string" ? chunk : String(chunk));
}

/**
 * Разобрать накопленные SSE-кадры из буфера.
 *
 * Кадры разделены пустой строкой; поддерживаются и \n\n, и \r\n\r\n —
 * некоторые прокси нормализуют переводы строк.
 *
 * @param {string} buffer - Накопленные данные потока
 * @param {{onChunk: Function, onError: Function}} handlers - Обработчики
 * @returns {string} Остаток буфера — незавершённый кадр
 */
function drainSseFrames(buffer, handlers) {
  let match;
  while ((match = buffer.match(/\r?\n\r?\n/)) !== null) {
    const block = buffer.slice(0, match.index);
    buffer = buffer.slice(match.index + match[0].length);
    handleSseBlock(block, handlers);
  }
  return buffer;
}

/**
 * Прочитать поток SSE-ответа и передать фрагменты и ошибки обработчикам.
 *
 * Обрыв потока на уровне сети (соединение закрыто сервером или оборвано)
 * тоже превращается в сообщение об ошибке — пользователь не должен видеть
 * пустой вывод без объяснения причины.
 *
 * @param {Response} response - Ответ fetch с телом-потоком
 * @param {{onChunk: Function, onError: Function}} handlers - Обработчики
 * @returns {Promise<{chunkCount: number, errorShown: boolean}>} Итог разбора
 *   потока: число полученных кадров данных и признак показанной ошибки.
 *   Нулевой `chunkCount` при `errorShown === false` означает успешный, но
 *   пустой ответ модели — вызывающий код показывает об этом пояснение.
 */
async function consumeSseStream(response, { onChunk, onError }) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";
  let errorShown = false;
  let chunkCount = 0;

  // Ошибку показываем пользователю один раз: конкретная причина (кадр
  // `event: error`) важнее общего сообщения об обрыве соединения.
  const reportError = (message) => {
    if (errorShown) return;
    errorShown = true;
    onError(message);
  };

  // Каждый кадр данных увеличивает счётчик — по нему вызывающий код
  // отличает содержательный ответ модели от пустого.
  const reportChunk = (text) => {
    chunkCount += 1;
    onChunk(text);
  };
  const handlers = { onChunk: reportChunk, onError: reportError };

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      const chunk = buffer + decoder.decode(value, { stream: true });
      buffer = drainSseFrames(chunk, handlers);
    }

    // Хвост буфера без разделителя — незавершённый кадр, его отбрасываем
    // (неполный JSON не должен попасть в вывод).
    buffer += decoder.decode();
  } catch (err) {
    console.error(err);
    reportError("Соединение прервано: поток ответа оборван до завершения.");
  }
  return { chunkCount, errorShown };
}

/**
 * Показать служебное сообщение в панели ИИ-аналитики.
 *
 * Используется для сообщения об ошибке (`#aiError`) и пояснения о пустом
 * ответе модели (`#aiEmpty`) — оба блока скрываются одним механизмом
 * `ui-hidden`.
 *
 * @param {string} elementId - Идентификатор блока сообщения
 * @param {string} message - Текст сообщения
 */
function showAiNotice(elementId, message) {
  const el = document.getElementById(elementId);
  el.textContent = message;
  el.classList.remove("ui-hidden");
}

/**
 * Скрыть служебное сообщение в панели ИИ-аналитики.
 *
 * @param {string} elementId - Идентификатор блока сообщения
 */
function hideAiNotice(elementId) {
  const el = document.getElementById(elementId);
  el.textContent = "";
  el.classList.add("ui-hidden");
}

/**
 * Извлечь текст ошибки из ответа API.
 *
 * `detail` FastAPI может быть не строкой (например, массивом объектов
 * валидации) — тогда показываем его в читаемом виде.
 *
 * @param {Response} response - Ответ fetch
 * @returns {Promise<string>} Текст ошибки для пользователя
 */
async function readApiError(response) {
  const err = await response.json().catch(() => ({}));
  if (typeof err.detail === "string" && err.detail) return err.detail;
  if (err.detail) {
    try {
      return JSON.stringify(err.detail);
    } catch (_) {
      return `Ошибка ${response.status}`;
    }
  }
  return `Ошибка ${response.status}`;
}

/**
 * Очистить область вывода ИИ-аналитики и скрыть служебные сообщения.
 */
function resetAiOutput() {
  document.getElementById("aiOutput").textContent = "";
  hideAiNotice("aiError");
  hideAiNotice("aiEmpty");
}

/**
 * Обработать потоковый ответ ИИ-модели.
 *
 * Фрагменты выводятся по мере поступления, ошибка показывается пользователю,
 * а успешный, но пустой ответ сопровождается пояснением.
 *
 * @param {Response} response - Ответ fetch с телом-потоком
 */
async function streamAiResponse(response) {
  const { chunkCount, errorShown } = await consumeSseStream(response, {
    onChunk: appendAiChunk,
    onError: (message) => showAiNotice("aiError", message),
  });
  // Успешный, но пустой ответ: поясняем пользователю, что вывода нет.
  if (chunkCount === 0 && !errorShown) {
    showAiNotice("aiEmpty", AI_EMPTY_ANSWER_MESSAGE);
  }
}

/**
 * Собрать компактный контекст результата сравнения для ИИ-анализа.
 *
 * В контекст входят сводка, метаданные и изменённые блоки обеих панелей.
 * Координаты, HTML и полный текст не передаются: они не нужны для
 * смыслового разбора и увеличивают размер запроса.
 *
 * @returns {string | null} JSON-строка контекста либо null без результата сравнения.
 */
function buildAiContext() {
  const result = state.diffResult;
  if (!result) return null;

  const changes = [];
  for (const [side, panel] of [
    ["left", result.left_panel],
    ["right", result.right_panel],
  ]) {
    for (const block of (panel && panel.blocks) || []) {
      if (!block || block.op === "EQUAL") continue;
      changes.push({
        side,
        op: block.op,
        text: block.text || "",
        char_start: block.char_start ?? null,
        char_end: block.char_end ?? null,
      });
    }
  }

  return JSON.stringify({
    summary: result.summary || {},
    meta: result.meta || {},
    changes,
  });
}

async function runAiAnalysis() {
  const systemPrompt = document.getElementById("aiSystemPrompt").value ||
    "Проанализируй изменения между двумя версиями PDF-документа. Опиши, что было удалено, что добавлено и какие значения это имеет для смысла документа. Пиши по-русски, кратко и по существу.";
  const btn = document.getElementById("btnAiAnalyze");
  const body = new URLSearchParams({ prompt: systemPrompt });
  const context = buildAiContext();
  if (context) body.set("context", context);

  resetAiOutput();
  btn.disabled = true;

  try {
    const response = await fetch(`${API_BASE}/api/v1/analyze`, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: body.toString(),
    });

    if (!response.ok) {
      throw new Error(await readApiError(response));
    }

    await streamAiResponse(response);
  } catch (err) {
    console.error(err);
    showAiNotice("aiError", "Ошибка ИИ-анализа: " + err.message);
  } finally {
    btn.disabled = false;
  }
}

function appendAiChunk(text) {
  const aiOutput = document.getElementById("aiOutput");
  const span = document.createElement("span");
  span.className = "ai-chunk";
  span.textContent = text;
  aiOutput.appendChild(span);
  aiOutput.scrollTop = aiOutput.scrollHeight;
}

// -------------------- ИИ-отчет по странице --------------------

async function generateAiPageReport() {
  const btn = document.getElementById("btnAiPageReport");
  const systemPrompt = document.getElementById("aiSystemPrompt").value ||
    "Проанализируй изображение страницы PDF с учетом визуального контекста: таблиц, сдвигов верстки, логотипов и шрифтов. Опиши, что изменилось на этой странице между версиями документа. Пиши по-русски.";

  resetAiOutput();
  btn.disabled = true;

  try {
    // Композит текущей страницы обеих версий: исходная A и изменённая B.
    const pageNum = state.activePageA || 1;
    const entryA = state.renderedPagesA.get(pageNum);
    const entryB = state.renderedPagesB.get(pageNum);
    if (!entryA) throw new Error("Страница A не отрендерена");
    if (!entryB) throw new Error("Страница B не отрендерена");

    const canvasA = entryA.canvas;
    const canvasB = entryB.canvas;
    const composite = document.createElement("canvas");
    composite.width = canvasA.width + canvasB.width;
    composite.height = Math.max(canvasA.height, canvasB.height);
    const compositeCtx = composite.getContext("2d");
    compositeCtx.drawImage(canvasA, 0, 0);
    compositeCtx.drawImage(canvasB, canvasA.width, 0);

    const formData = new FormData();
    // Отправляем как файл (бэкенд принимает UploadFile + system_prompt)
    const imageDataUrl = composite.toDataURL("image/png");
    const blob = await (await fetch(imageDataUrl)).blob();
    formData.append("image", blob, `page-${pageNum}-a-b.png`);
    formData.append("system_prompt", systemPrompt);

    const response = await fetch(`${API_BASE}/api/v1/ai-report-page`, {
      method: "POST",
      body: formData,
    });

    if (!response.ok) {
      throw new Error(await readApiError(response));
    }

    await streamAiResponse(response);
  } catch (err) {
    console.error(err);
    showAiNotice("aiError", "Ошибка отчета по странице: " + err.message);
  } finally {
    btn.disabled = false;
  }
}

// -------------------- Боковая панель ИИ (сворачивание) --------------------

function toggleAiPanel() {
  const panel = document.getElementById("aiPanel");
  const content = document.getElementById("aiPanelContent");
  const toggle = document.getElementById("aiPanelToggle");
  const header = document.getElementById("aiPanelHeader");
  const hidden = content.classList.toggle("ui-hidden");
  const label = hidden ? "Развернуть" : "Свернуть";

  // Скрывается только отображение: поток SSE и уже полученный вывод не трогаем.
  panel.classList.toggle("ai-panel-collapsed", hidden);
  toggle.textContent = hidden ? "▼" : "▲";
  header.setAttribute("aria-expanded", String(!hidden));
  header.setAttribute("aria-label", `${label} панель ИИ аналитики`);
}

// Отслеживаем активную страницу (для отчета по странице)
document.getElementById("panelA").addEventListener("scroll", () => {
  state.activePageA = nearestVisiblePage("A");
});
document.getElementById("panelB").addEventListener("scroll", () => {
  state.activePageB = nearestVisiblePage("B");
});

function nearestVisiblePage(panelKey) {
  const renderedMap = panelKey === "A" ? state.renderedPagesA : state.renderedPagesB;
  const panel = document.getElementById(`panel${panelKey}`);
  const scrollTop = panel.scrollTop;
  const clientHeight = panel.clientHeight;
  let nearest = 1;
  let nearestDist = Infinity;
  for (const [pageNum, entry] of renderedMap.entries()) {
    const top = entry.pageWrap.offsetTop;
    const bottom = top + entry.pageWrap.offsetHeight;
    const center = (top + bottom) / 2;
    const viewCenter = scrollTop + clientHeight / 2;
    const dist = Math.abs(center - viewCenter);
    if (dist < nearestDist) {
      nearestDist = dist;
      nearest = pageNum;
    }
  }
  return nearest;
}
