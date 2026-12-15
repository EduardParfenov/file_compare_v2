// Глобальные подмены, необходимые для загрузки настоящего static/app.js в jsdom.

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}

globalThis.ResizeObserver = ResizeObserverStub;

// jsdom с pretendToBeVisual даёт requestAnimationFrame с реальной задержкой
// кадра; для детерминированных проверок заменяем его на таймер 0.
globalThis.requestAnimationFrame = (callback) =>
  setTimeout(() => callback(Date.now()), 0);
globalThis.cancelAnimationFrame = (id) => clearTimeout(id);

// jsdom без пакета canvas не реализует 2D-контекст; подложка нас не интересует.
HTMLCanvasElement.prototype.getContext = () => ({});

if (!File.prototype.arrayBuffer) {
  File.prototype.arrayBuffer = async () => new ArrayBuffer(0);
}

export {};
