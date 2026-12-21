import { describe, expect, it } from "vitest";
import { pairedResult, unpairedResult } from "./data.js";
import { click, flushFrames, lines, mountApp, trackScroll } from "./fixtures.js";

describe("3. Блоки без якоря не создают линию", () => {
  it("3.1 блок без якоря помечен как «пара не определена»", async () => {
    await mountApp(unpairedResult());
    const block = document.querySelector(".diff-word.delete");

    expect(block.className).toMatch(/unpaired|no-pair/);
    expect(block.getAttribute("title")).toContain("Пара не определена");
    expect(block.getAttribute("aria-label")).toContain("Пара не определена");
  });

  it("3.2 клик по блоку без якоря не создаёт линию", async () => {
    await mountApp(unpairedResult());

    click(document.querySelector(".diff-word.delete"));
    await flushFrames();

    expect(lines()).toHaveLength(0);
  });

  it("3.3 клик по блоку без якоря не прокручивает панели", async () => {
    await mountApp(unpairedResult());
    const writesA = trackScroll(document.getElementById("panelA"));
    const writesB = trackScroll(document.getElementById("panelB"));

    click(document.querySelector(".diff-word.delete"));
    await flushFrames();

    expect(writesA).toEqual([]);
    expect(writesB).toEqual([]);
  });

  it("3.4 клик по блоку без якоря не меняет активное состояние другого блока", async () => {
    await mountApp(
      (() => {
        const result = pairedResult();
        // Якорный DELETE слева и дополнительный непарный INSERT справа.
        result.right_panel.blocks.push({
          op: "INSERT",
          char_start: 20,
          char_end: 21,
          source_anchor_id: null,
          target_anchor_id: null,
          target_offset_y: 0,
        });
        result.coords_right.pages[0].words.push({
          x0: 10,
          y0: 200,
          x1: 30,
          y1: 210,
          word: "z",
          global_char_start: 20,
          global_char_end: 21,
          unit_id: "extraB",
        });
        return result;
      })()
    );
    const paired = document.querySelector(".diff-word.delete");
    const unpaired = document.querySelectorAll(".diff-word.insert")[1];

    click(paired);
    await flushFrames();
    expect(lines()).toHaveLength(1);

    click(unpaired);
    click(paired);
    await flushFrames();

    // Клик по непарному блоку не должен перехватить активное состояние.
    expect(lines()).toHaveLength(0);
  });

  it("3.5 заполненный, но не найденный якорь ведёт себя как пустой", async () => {
    await mountApp(unpairedResult({ targetAnchor: "missing-unit" }));

    click(document.querySelector(".diff-word.delete"));
    await flushFrames();

    expect(lines()).toHaveLength(0);
  });

  it("3.6 цвет подсветки сохраняет смысл операции", async () => {
    await mountApp(unpairedResult());

    expect(document.querySelector(".diff-word.delete")).not.toBeNull();
    expect(document.querySelector(".diff-word.insert")).not.toBeNull();
  });

  it("3.7 появление якоря восстанавливает линию", async () => {
    await mountApp(pairedResult());

    expect(document.querySelector(".diff-word.delete").className).not.toMatch(
      /unpaired|no-pair/
    );
    click(document.querySelector(".diff-word.delete"));
    await flushFrames();
    expect(lines()).toHaveLength(1);
  });

  it("3.8 легенда «Пунктир — пара не определена» удалена из интерфейса", async () => {
    // По замечанию пользователя 2026-12-21 легенда убрана совсем; состояние
    // на самих блоках (title/aria-label) сохраняется — проверяется в 3.1.
    await mountApp(unpairedResult());

    expect(document.querySelector(".diff-legend")).toBeNull();
    expect(document.body.textContent).not.toMatch(/Пунктир/);
  });
});
