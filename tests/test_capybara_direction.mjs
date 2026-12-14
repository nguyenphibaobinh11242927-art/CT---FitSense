import assert from "node:assert/strict";
import test from "node:test";

globalThis.window = { location: { origin: "https://fitsense.test" } };
const { Capybara } = await import("../frontend/js/components/capybara.js");

function makeClassList(initial = []) {
  const classes = new Set(initial);
  return {
    contains: (name) => classes.has(name),
    add(name) { classes.add(name); },
    remove(name) { classes.delete(name); },
    toggle(name, force) {
      if (force) classes.add(name);
      else classes.delete(name);
    },
  };
}

function makeStyle() {
  const props = new Map();
  return {
    transform: "",
    transition: "",
    setProperty(k, v) { props.set(k, String(v)); },
    getPropertyValue(k) { return props.get(k) || ""; },
  };
}

function cleanupTimers() {
  Capybara.stopWalk();
  if (Capybara.wanderTimer) clearInterval(Capybara.wanderTimer);
  if (Capybara.initialWalkTimer) clearTimeout(Capybara.initialWalkTimer);
  if (Capybara.cycleTimer) clearInterval(Capybara.cycleTimer);
  if (Capybara.hideTimeout) clearTimeout(Capybara.hideTimeout);
  if (Capybara.dismissTimer) clearTimeout(Capybara.dismissTimer);
  if (Capybara.resumeTimer) clearTimeout(Capybara.resumeTimer);
  if (Capybara.popTimer) clearTimeout(Capybara.popTimer);
  Capybara.wanderTimer = null;
  Capybara.initialWalkTimer = null;
  Capybara.cycleTimer = null;
  Capybara.hideTimeout = null;
  Capybara.dismissTimer = null;
  Capybara.resumeTimer = null;
  Capybara.popTimer = null;
}

function setup({ width, viewportWidth = 1280, currentX = 0, observing = false, workoutActive = false } = {}) {
  cleanupTimers();
  let geometryReads = 0;
  const elClassList = makeClassList();
  const bubbleClassList = makeClassList();
  const avatarClassList = makeClassList();
  const elStyle = makeStyle();
  const avatarStyle = makeStyle();
  const workoutClassList = makeClassList(workoutActive ? ["active"] : []);

  Capybara.element = {
    classList: elClassList,
    style: elStyle,
    getBoundingClientRect() {
      geometryReads += 1;
      return { left: 100 };
    },
  };
  Capybara.bubbleEl = { classList: bubbleClassList };
  Capybara.avatarEl = { classList: avatarClassList, style: avatarStyle };
  Capybara.isChatOpen = false;
  Capybara.isPaused = false;
  Capybara.isDragging = false;
  Capybara.isDismissedByUser = false;
  Capybara.isFacingLeft = false;
  Capybara.elementWidth = width ?? null;
  Capybara.resizeObserver = observing ? {} : null;
  Capybara.currentX = currentX;
  Capybara.currentY = 0;
  globalThis.window = { innerWidth: viewportWidth };
  globalThis.document = {
    getElementById: (id) => (id === "view-workout" ? { classList: workoutClassList } : null),
  };
  return {
    hasRightBubble: () => elClassList.contains("bubble-right"),
    isBubbleHidden: () => bubbleClassList.contains("hidden"),
    isWalking: () => avatarClassList.contains("is-walking"),
    isMoving: () => elClassList.contains("is-moving"),
    getFaceVar: () => avatarStyle.getPropertyValue("--capy-face"),
    setWorkoutActive: (active) => workoutClassList.toggle("active", active),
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
  cleanupTimers();
});

test("takeWalk moves companion across a 1280px viewport, sets facing var, and clears walking classes on arrival", async () => {
  const state = setup({ width: 300, viewportWidth: 1280, currentX: 0 });
  const maxWalkLeft = 1280 - 28 - 300 - 16;

  Capybara.takeWalk();

  assert.ok(Capybara.currentX < -39 && Capybara.currentX >= -maxWalkLeft);
  assert.equal(Capybara.isFacingLeft, true);
  assert.equal(state.getFaceVar(), "-1");
  assert.equal(state.isWalking(), true);
  assert.equal(state.isMoving(), true);
  assert.ok(Capybara.element.style.transition.includes("transform"));

  Capybara.stopWalk();
  assert.equal(state.isWalking(), false);
  assert.equal(state.isMoving(), false);
  cleanupTimers();
});

test("takeWalk aborts when paused, dragging, chatting, or in workout view", () => {
  const state = setup({ width: 300, viewportWidth: 1280, currentX: -150 });

  for (const flag of ["isChatOpen", "isPaused", "isDragging"]) {
    Capybara[flag] = true;
    Capybara.takeWalk();
    assert.equal(Capybara.currentX, -150);
    Capybara[flag] = false;
  }

  state.setWorkoutActive(true);
  Capybara.takeWalk();
  assert.equal(Capybara.currentX, -150);
  cleanupTimers();
});

test("onViewChange hides bubble on workout view and shows it again on dashboard", () => {
  const state = setup({ width: 300, viewportWidth: 1280 });
  Capybara.element.classList.add("is-moving");
  Capybara.avatarEl.classList.add("is-walking");

  state.setWorkoutActive(true);
  Capybara.onViewChange("workout");
  assert.equal(state.isBubbleHidden(), true);
  assert.equal(state.isWalking(), false);
  assert.equal(state.isMoving(), false);

  state.setWorkoutActive(false);
  Capybara.onViewChange("dashboard");
  assert.equal(state.isBubbleHidden(), false);
  cleanupTimers();
});