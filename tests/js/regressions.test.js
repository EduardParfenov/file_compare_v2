import { describe, expect, it } from "vitest";
import { pairedResult, unpairedResult } from "./data.js";
import { click, flushFrames, lines, mountApp } from "./fixtures.js";

describe("5. Регрессии", () => {
  it("5.1 компенсирующие блоки по-прежнему находят delete/insert", async () => {
    await mountApp(pairedResult());

    expect(document.querySelectorAll(".diff-spacer").length).toBeGreaterThan(0);
  });

  it("5.2 пустой якорь не считается ошибкой сравнения", async () => {
    await mountApp(unpairedResult());

    expect(document.getElementById("statusBar").textContent).toMatch(/^Сравнено/);
  });

  it("5.3 синтетическая смена символа маркера не даёт линии по клику", async () => {
    const result = unpairedResult();
    result.coords_left.pages[0].words[0].word = "\uf02d";
    result.coords_right.pages[0].words[0].word = "\u2212";
    await mountApp(result);

    click(document.querySelector(".diff-word.delete"));
    await flushFrames();

    expect(lines()).toHaveLength(0);
  });

  it("5.4 toggle и Escape работают при наличии непарных блоков", async () => {
    const result = pairedResult();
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
    await mountApp(result);
    const paired = document.querySelector(".diff-word.delete");
    const unpaired = document.querySelectorAll(".diff-word.insert")[1];

    click(unpaired);
    click(paired);
    await flushFrames();
    expect(lines()).toHaveLength(1);

    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
    expect(lines()).toHaveLength(0);
  });
});
