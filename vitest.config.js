import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    environment: "jsdom",
    environmentOptions: {
      jsdom: { pretendToBeVisual: true },
    },
    setupFiles: ["./tests/js/setup.js"],
    include: ["tests/js/**/*.test.js"],
    restoreMocks: true,
  },
});
