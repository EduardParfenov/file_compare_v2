import { describe, expect, it } from "vitest";
import { pairedResult } from "./data.js";
import { click, flushFrames, lines, mountApp, trackScroll } from "./fixtures.js";

describe("1. Колонтитулы не кликабельны", () => {
  it("1.1 клик по строке колонтитула не меняет прокрутку ни одной панели", async () => {
    await mountApp(pairedResult({ withHeader: true }));
    const writesA = trackScroll(document.getElementById("panelA"));
    const writesB = trackScroll(document.getElementById("panelB"));

    click(document.querySelector(".diff-line"));

    expect(writesA).toEqual([]);
    expect(writesB).toEqual([]);
  });

  it("1.2 клик по колонтитулу не создаёт линию", async () => {
    await mountApp(pairedResult({ withHeader: true }));

    click(document.querySelector(".diff-line"));
    await flushFrames();

    expect(lines()).toHaveLength(0);
  });

  it("1.3 клик по колонтитулу не гасит уже показанную линию слова", async () => {
    await mountApp(pairedResult({ withHeader: true }));
    const word = document.querySelector(".diff-word.delete");

    click(word);
    await flushFrames();
    expect(lines()).toHaveLength(1);

    click(document.querySelector(".diff-line"));
    await flushFrames();

    expect(lines()).toHaveLength(1);
  });

  it("1.4 клик по колонтитулу не сбрасывает активное состояние блока", async () => {
    await mountApp(pairedResult({ withHeader: true }));
    const word = document.querySelector(".diff-word.delete");

    click(word);
    await flushFrames();
    expect(lines()).toHaveLength(1);

    click(document.querySelector(".diff-line"));
    click(word);
    await flushFrames();

    // Активное состояние сохранилось → повторный клик гасит линию.
    expect(lines()).toHaveLength(0);
  });

  it("1.5 бокс колонтитула не выглядит интерактивным", async () => {
    await mountApp(pairedResult({ withHeader: true }));
    const line = document.querySelector(".diff-line");

    expect(window.getComputedStyle(line).cursor).not.toBe("pointer");
  });
});
