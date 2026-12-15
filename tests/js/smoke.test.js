import { describe, expect, it } from "vitest";
import { block, compareResult, mountApp, word } from "./fixtures.js";

describe("инфраструктура честных JS-тестов", () => {
  it("загружает настоящий static/app.js и строит diff-слой по подменённым данным", async () => {
    const result = compareResult({
      leftWords: [
        word({ unitId: "srcA", start: 0, end: 1, y0: 100, y1: 110 }),
        word({ unitId: "anchorA", start: 10, end: 11, y0: 50, y1: 60 }),
      ],
      rightWords: [
        word({ unitId: "tgtB", start: 0, end: 1, y0: 100, y1: 110 }),
        word({ unitId: "anchorB", start: 10, end: 11, y0: 50, y1: 60 }),
      ],
      leftBlocks: [
        block({ op: "DELETE", sourceAnchor: "anchorA", targetAnchor: "anchorB" }),
      ],
      rightBlocks: [
        block({ op: "INSERT", sourceAnchor: "anchorA", targetAnchor: "anchorB" }),
      ],
    });

    await mountApp(result);

    expect(document.querySelectorAll(".diff-word.delete")).toHaveLength(1);
    expect(document.querySelectorAll(".diff-word.insert")).toHaveLength(1);
    expect(document.querySelector("svg.arrow-layer")).not.toBeNull();
  });
});
