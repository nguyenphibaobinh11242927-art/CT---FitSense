import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";
import {runInNewContext} from "node:vm";
import {ActiveTimeTracker} from "../frontend/js/components/active_time_tracker.js";

// Exercise the actual SPA methods with simulated landmarks and DOM, not a webcam.
function setup() {
  const source = readFileSync(new URL("../frontend/js/views/workout.js", import.meta.url), "utf8")
    .replace(/^import .*;\r?$/gm, "")
    .replace("export const WorkoutView", "const WorkoutView");
  const timers = [];
  const view = runInNewContext(source + "\nWorkoutView", {
    ActiveTimeTracker,
    document: {getElementById: () => null},
    Toast: {success() {}},
    setTimeout: callback => { timers.push(callback); },
  });
  let completed = 0;
  Object.assign(view, {
    isWorkingOut: true, isResting: false, speak() {},
    completeCurrentSet() { completed++; this.isResting = true; },
  });
  return {view, count: () => completed, timers};
}

function pose(distance = 20) {
  const points = Array(33).fill(null);
  points[0] = {x: 150, y: 50};
  points[11] = {x: 100, y: 100};
  points[12] = {x: 200, y: 100};
  points[23] = {x: 110, y: 200};
  points[24] = {x: 190, y: 200};
  points[15] = {x: 150, y: 150};
  points[16] = {x: 150 + distance, y: 150};
  return points;
}

test("SCRUM-24 SPA X: no transition before 1500 ms; one transition at 1500 ms", () => {
  const {view, count} = setup();
  view.checkXGesture(pose(), 100);
  view.checkXGesture(pose(), 1599);
  assert.equal(count(), 0);
  view.checkXGesture(pose(), 1600);
  assert.equal(count(), 1);
  view.checkXGesture(pose(), 4000);
  assert.equal(count(), 1);
});

test("SCRUM-24 SPA X: lost pose resets incomplete hold", () => {
  const {view, count} = setup();
  view.checkXGesture(pose(), 100);
  view.checkXGesture(null, 1500);
  assert.equal(view.xGestureStartTime, null);
  view.checkXGesture(pose(), 1600);
  view.checkXGesture(pose(), 3099);
  assert.equal(count(), 0);
  view.checkXGesture(pose(), 3100);
  assert.equal(count(), 1);
});

test("SCRUM-24 SPA X: missing wrist cannot complete a set", () => {
  const {view, count} = setup();
  const points = pose();
  view.checkXGesture(points, 100);
  points[15] = null;
  view.checkXGesture(points, 1700);
  assert.equal(view.xGestureStartTime, null);
  assert.equal(count(), 0);
});

test("SCRUM-24 SPA X: inactive or resting workout cannot trigger completion", () => {
  const {view, count} = setup();
  view.isWorkingOut = false;
  view.checkXGesture(pose(), 100);
  view.checkXGesture(pose(), 2000);
  view.isWorkingOut = true;
  view.isResting = true;
  view.checkXGesture(pose(), 3000);
  view.checkXGesture(pose(), 5000);
  assert.equal(count(), 0);
});

test("SCRUM-24 SPA X: wrists outside current 35% width threshold do not trigger", () => {
  const {view, count} = setup();
  view.checkXGesture(pose(36), 100);
  view.checkXGesture(pose(36), 2000);
  assert.equal(count(), 0);
});
