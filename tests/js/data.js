import { block, compareResult, word, zoneLine } from "./fixtures.js";

// Входные данные для тестов: только observable-поля ответа /api/v1/compare.
// Слова идут в порядке возрастания global_char_start, как в реальном PDF.

export function pairedResult({ withHeader = false } = {}) {
  return compareResult({
    leftWords: [
      word({ unitId: "srcA", start: 0, end: 1 }),
      word({ unitId: "anchorA", start: 10, end: 11, y0: 50, y1: 60 }),
    ],
    rightWords: [
      word({ unitId: "tgtB", start: 0, end: 1 }),
      word({ unitId: "anchorB", start: 10, end: 11, y0: 50, y1: 60 }),
    ],
    leftBlocks: [
      block({
        op: "DELETE",
        sourceAnchor: "anchorA",
        targetAnchor: "anchorB",
        targetOffsetY: 5,
      }),
    ],
    rightBlocks: [
      block({
        op: "INSERT",
        sourceAnchor: "anchorA",
        targetAnchor: "anchorB",
        targetOffsetY: 5,
      }),
    ],
    footerLinesA: withHeader ? [zoneLine()] : [],
  });
}

/**
 * Смешанный формат: страница 1 — альбом 842×595, страница 2 — портрет 595×842.
 * Источник DELETE/INSERT лежит на альбомной странице, якорь — на портретной.
 * Так общий коэффициент от альбомной страницы занижает k портретной.
 */
export function mixedFormatResult() {
  return compareResult({
    pages: [
      {
        width: 842,
        height: 595,
        wordsA: [word({ unitId: "srcA", start: 0, end: 1, y0: 100, y1: 110 })],
        wordsB: [word({ unitId: "tgtB", start: 0, end: 1, y0: 100, y1: 110 })],
      },
      {
        width: 595,
        height: 842,
        wordsA: [word({ unitId: "anchorA", start: 10, end: 11, y0: 50, y1: 60 })],
        wordsB: [word({ unitId: "anchorB", start: 10, end: 11, y0: 50, y1: 60 })],
        footerLinesA: [zoneLine({ bbox: [10, 700, 120, 710] })],
        footerLinesB: [zoneLine({ bbox: [10, 700, 120, 710] })],
      },
    ],
    leftBlocks: [
      block({
        op: "DELETE",
        start: 0,
        end: 1,
        sourceAnchor: "anchorA",
        targetAnchor: "anchorB",
        targetOffsetY: 5,
      }),
    ],
    rightBlocks: [
      block({
        op: "INSERT",
        start: 0,
        end: 1,
        sourceAnchor: "anchorA",
        targetAnchor: "anchorB",
        targetOffsetY: 5,
      }),
    ],
  });
}

export function unpairedResult({ targetAnchor = null, sourceAnchor = null } = {}) {
  return compareResult({
    leftWords: [
      word({ unitId: "srcA", start: 0, end: 1 }),
      word({ unitId: "anchorA", start: 10, end: 11, y0: 50, y1: 60 }),
    ],
    rightWords: [
      word({ unitId: "tgtB", start: 0, end: 1 }),
      word({ unitId: "anchorB", start: 10, end: 11, y0: 50, y1: 60 }),
    ],
    leftBlocks: [
      block({
        op: "DELETE",
        sourceAnchor,
        targetAnchor,
        targetOffsetY: 5,
      }),
    ],
    rightBlocks: [
      block({
        op: "INSERT",
        sourceAnchor,
        targetAnchor,
        targetOffsetY: 5,
      }),
    ],
  });
}

export function movedResult({ targetUnitId = "movedB" } = {}) {
  return compareResult({
    leftWords: [word({ unitId: "movedA", start: 0, end: 1 })],
    rightWords: [word({ unitId: "movedB", start: 10, end: 11 })],
    leftBlocks: [
      block({
        op: "MOVED",
        unitId: "movedA",
        sourceUnitId: "movedA",
        targetUnitId,
      }),
    ],
    rightBlocks: [
      block({
        op: "MOVED",
        unitId: "movedB",
        sourceUnitId: "movedA",
        targetUnitId,
      }),
    ],
  });
}
