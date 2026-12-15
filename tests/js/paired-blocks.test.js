import { describe, expect, it } from "vitest";
import { pairedResult } from "./data.js";
import { click, flushFrames, lines, mountApp, trackScroll } from "./fixtures.js";

describe("2. Блоки с якорем по-прежнему показывают линию", () => {
  it("2.1 клик по DELETE в левой панели создаёт линию", async () => {
    await mountApp(pairedResult());

    click(document.querySelector(".diff-word.delete"));
    await flushFrames();

    expect(lines()).toHaveLength(1);
  });

  it("2.2 повторный клик по тому же блоку скрывает линию", async () => {
    await mountApp(pairedResult());
    const word = document.querySelector(".diff-word.delete");

    click(word);
    await flushFrames();
    expect(lines()).toHaveLength(1);

    click(word);
    await flushFrames();
    expect(lines()).toHaveLength(0);
  });

  it("2.3 клик по другому блоку заменяет линию", async () => {
    await mountApp(pairedResult());

    click(document.querySelector(".diff-word.delete"));
    await flushFrames();
    expect(lines()).toHaveLength(1);

    click(document.querySelector(".diff-word.insert"));
    await flushFrames();

    expect(lines()).toHaveLength(1);
  });

  it("2.4 Escape скрывает линию", async () => {
    await mountApp(pairedResult());

    click(document.querySelector(".diff-word.delete"));
    await flushFrames();
    expect(lines()).toHaveLength(1);

    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));

    expect(lines()).toHaveLength(0);
  });

  it("2.5 линия остаётся при прокрутке и изменении размера", async () => {
    await mountApp(pairedResult());

    click(document.querySelector(".diff-word.delete"));
    await flushFrames();
    expect(lines()).toHaveLength(1);

    document.getElementById("panelA").dispatchEvent(new Event("scroll"));
    window.dispatchEvent(new Event("resize"));
    await flushFrames();

    expect(lines()).toHaveLength(1);
  });

  it("2.6 конец линии привязан к якорю, а не к верху первой страницы", async () => {
    await mountApp(pairedResult());
    const writes = trackScroll(document.getElementById("panelB"));

    click(document.querySelector(".diff-word.delete"));
    await flushFrames();

    // Якорь в фикстуре: центр bbox 55 + смещение 5 = 60; fallback дал бы 20.
    expect(writes).toContain(60);
    expect(writes).not.toContain(20);
  });

  it("2.7 базовые классы delete/insert сохраняются", async () => {
    await mountApp(pairedResult());

    expect(document.querySelector(".diff-word.delete")).not.toBeNull();
    expect(document.querySelector(".diff-word.insert")).not.toBeNull();
  });
});
