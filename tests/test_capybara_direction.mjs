import assert from "node:assert/strict";
import test from "node:test";

globalThis.window = { location: { origin: "https://fitsense.test" } };
const { Capybara } = await import("../frontend/js/components/capybara.js");

function setup({ width, viewportWidth = 1280, currentX = 0, observing = false } = {}) {
  const classes = new Set();
  let geometryReads = 0;
  const classList = {
    contains: (name) => classes.has(name),
    toggle(name, force) {
      if (force) classes.add(name);
      else classes.delete(name);
    },
    remove(name) { classes.delete(name); },
  };
  Capybara.element = {
    classList,
    getBoundingClientRect() {
      geometryReads += 1;
      return { left: 100 };
    },
  };
  Capybara.bubbleEl = { classList };
  Capybara.isChatOpen = false;
  Capybara.elementWidth = width ?? null;
  Capybara.resizeObserver = observing ? {} : null;
  Capybara.currentX = currentX;
  globalThis.window = { innerWidth: viewportWidth };
  return {
    hasRightBubble: () => classes.has("bubble-right"),
    geometryReads: () => geometryReads,
  };
}

test("computes bubble direction from cached dimensions without layout reads", () => {
  const state = setup({ width: 378, viewportWidth: 320 });

  Capybara.showBubble();

  assert.equal(state.hasRightBubble(), true);
  assert.equal(state.geometryReads(), 0);
});

test("waits for ResizeObserver instead of forcing layout before the first measurement", () => {
  const state = setup({ viewportWidth: 320, observing: true });

  Capybara.showBubble();

  assert.equal(state.hasRightBubble(), false);
  assert.equal(state.geometryReads(), 0);
});

test("updates direction from the cached width as the companion moves", () => {
  const state = setup({ width: 378, currentX: -700 });

  Capybara.updateBubbleDirection();

  assert.equal(state.hasRightBubble(), true);
  assert.equal(state.geometryReads(), 0);
});

test("uses a geometry fallback when no observed width is available", () => {
  const state = setup();

  Capybara.updateBubbleDirection();

  assert.equal(state.hasRightBubble(), true);
  assert.equal(state.geometryReads(), 1);
});