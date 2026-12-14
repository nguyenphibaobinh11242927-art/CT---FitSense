import assert from "node:assert/strict";
import test from "node:test";

test("Plotly is loaded once on demand and reuses the loaded chart API", async () => {
  const previousWindow = globalThis.window;
  const previousDocument = globalThis.document;
  const previousLocalStorage = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  const appendedScripts = [];
  let script;

  globalThis.window = {location: {origin: "http://localhost"}, Plotly: undefined};
  globalThis.document = {
    createElement(tagName) {
      assert.equal(tagName, "script");
      script = {async: false, src: "", onload: null, onerror: null};
      return script;
    },
    head: {
      appendChild(element) {
        appendedScripts.push(element);
      },
    },
  };
  try {
    Object.defineProperty(globalThis, "localStorage", {
      configurable: true,
      value: {getItem: () => null},
    });
    const {loadPlotly} = await import("../frontend/js/views/progress.js?lazy-plotly-test");
    const first = loadPlotly();
    const second = loadPlotly();

    assert.strictEqual(first, second);
    assert.equal(appendedScripts.length, 1);
    assert.equal(script.async, true);
    assert.equal(script.src, "https://cdn.plot.ly/plotly-2.35.2.min.js");

    const plotly = {newPlot() {}};
    globalThis.window.Plotly = plotly;
    script.onload();

    assert.strictEqual(await first, plotly);
    assert.strictEqual(await loadPlotly(), plotly);
    assert.equal(appendedScripts.length, 1);
  } finally {
    if (previousWindow === undefined) delete globalThis.window;
    else globalThis.window = previousWindow;
    if (previousDocument === undefined) delete globalThis.document;
    else globalThis.document = previousDocument;
    if (previousLocalStorage) {
      Object.defineProperty(globalThis, "localStorage", previousLocalStorage);
    } else {
      delete globalThis.localStorage;
    }
  }
});
