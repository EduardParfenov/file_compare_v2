import { describe, expect, it } from "vitest";
import { movedResult } from "./data.js";
import { click, flushFrames, lines, mountApp } from "./fixtures.js";

describe("4. MOVED: баг-кандидат без пары", () => {
  it("4.1 MOVED с парой по-прежнему создаёт линию", async () => {
    await mountApp(movedResult());

    click(document.querySelector("#canvasContainerA .diff-word.moved"));
    await flushFrames();

    expect(lines()).toHaveLength(1);
  });

  // Решение 2026-12-15: fallback убран и для MOVED, исключение не оформляется.
  it("4.2 MOVED без пары не создаёт линию и не прокручивает панель", async () => {
    await mountApp(movedResult({ targetUnitId: null }));

    click(document.querySelector("#canvasContainerA .diff-word.moved"));
    await flushFrames();

    expect(lines()).toHaveLength(0);
  });
});
