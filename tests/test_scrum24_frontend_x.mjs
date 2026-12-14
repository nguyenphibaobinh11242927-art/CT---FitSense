import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";
import {runInNewContext} from "node:vm";

// Exercise the actual SPA methods with simulated landmarks and DOM, not a webcam.
function setup() {
  const source = readFileSync(new URL("../frontend/js/views/workout.js", import.meta.url), "utf8")
    .replace(/import\.meta\.url/g, '"http://localhost/js/views/workout.js"')
    .replace(/^import .*;\r?$/gm, "")
    .replace("export const WorkoutView", "const WorkoutView");
  const timers = [];
  const view = runInNewContext(source + "\nWorkoutView", {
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

test("Slow-rep regression: mid-rep states never trigger X-gesture set switch", () => {
  const {view, count} = setup();
  for (const state of ["STATE_GOING_DOWN", "STATE_DOWN", "STATE_GOING_UP"]) {
    view.currentState = state;
    view.checkXGesture(pose(10), 100);
    view.checkXGesture(pose(10), 2500);
    assert.equal(count(), 0);
    assert.equal(view.xGestureStartTime, null);
  }
});

test("Slow-rep regression: side-view profile pose does not false-trigger X-gesture", () => {
  const {view, count} = setup();
  const sidePoints = Array(33).fill(null);
  sidePoints[0] = {x: 150, y: 50};
  // Side-view shoulders nearly overlap on X (width 15 vs torsoHeight 120 => ratio 0.125 < 0.35)
  sidePoints[11] = {x: 145, y: 100};
  sidePoints[12] = {x: 160, y: 100};
  sidePoints[23] = {x: 148, y: 220};
  sidePoints[24] = {x: 158, y: 220};
  sidePoints[15] = {x: 152, y: 160};
  sidePoints[16] = {x: 153, y: 160};
  view.currentState = "STATE_UP";
  view.checkXGesture(sidePoints, 100);
  view.checkXGesture(sidePoints, 3000);
  assert.equal(count(), 0);
});

test("Slow-rep regression: frontal pose with elbows requires crossed or tight (<15%) wrists", () => {
  const {view, count} = setup();
  const points = pose(25); // 25% of bodyWidth=100, uncrossed
  points[13] = {x: 90, y: 140};
  points[14] = {x: 210, y: 140};
  view.currentState = "STATE_UP";
  view.checkXGesture(points, 100);
  view.checkXGesture(points, 3000);
  assert.equal(count(), 0);

  // Genuine crossed wrists (leftWrist.x > rightWrist.x while leftShoulder.x < rightShoulder.x) triggers at 1500ms
  points[15] = {x: 165, y: 150};
  points[16] = {x: 135, y: 150};
  view.checkXGesture(points, 3100);
  view.checkXGesture(points, 4600);
  assert.equal(count(), 1);
});

test("Custom dumbbell curl uses elbow tracking and picks actively flexing arm", () => {
  const source = readFileSync(new URL("../frontend/js/views/workout.js", import.meta.url), "utf8")
    .replace(/import\.meta\.url/g, '"http://localhost/js/views/workout.js"')
    .replace(/^import .*;\r?$/gm, "")
    .replace("export const WorkoutView", "const WorkoutView");
  const ctx = runInNewContext(
    source + "\n({ WorkoutView, usesElbowAngle, isBicepsCurlExercise })",
    { document: {getElementById: () => null}, Toast: {success() {}} }
  );
  assert.equal(ctx.usesElbowAngle("custom", "Gập tay trước với tạ đơn"), true);
  assert.equal(ctx.usesElbowAngle("calf_raise", "Nhón bắp chân"), false);
  assert.equal(ctx.isBicepsCurlExercise("custom", "Gập tay trước với tạ đơn"), true);

  // Pose: left arm straight (~180 deg, slightly higher visibility 0.99), right arm curled (~60 deg, visibility 0.85)
  const fullPose = Array.from({length: 33}, () => ({x: 0.5, y: 0.5, visibility: 0.9, presence: 0.9}));
  fullPose[11] = {x: 0.3, y: 0.3, visibility: 0.99, presence: 0.99};
  fullPose[13] = {x: 0.3, y: 0.5, visibility: 0.99, presence: 0.99};
  fullPose[15] = {x: 0.3, y: 0.7, visibility: 0.99, presence: 0.99}; // ~180 deg
  fullPose[12] = {x: 0.7, y: 0.3, visibility: 0.85, presence: 0.85};
  fullPose[14] = {x: 0.7, y: 0.5, visibility: 0.85, presence: 0.85};
  fullPose[16] = {x: 0.62, y: 0.35, visibility: 0.85, presence: 0.85}; // ~30-45 deg curled
  const angle = ctx.WorkoutView.measureTrackedAngle(fullPose, 640, 480, true, "custom", "Gập tay trước với tạ đơn");
  assert.ok(angle !== null && angle < 90, `Expected flexed arm angle < 90, got ${angle}`);
});
