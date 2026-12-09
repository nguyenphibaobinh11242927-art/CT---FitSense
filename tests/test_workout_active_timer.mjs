import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";
import {runInNewContext} from "node:vm";

function loadWorkoutView({nowRef, sendAngle, summaryReps = 0} = {}) {
  const timerIds = new Map();
  let nextTimerId = 1;
  const FakeDate = class extends Date {
    static now() {
      return nowRef.now;
    }
  };
  const source = readFileSync(new URL("../frontend/js/views/workout.js", import.meta.url), "utf8")
    .replace(/import\.meta\.url/g, '"http://localhost/js/views/workout.js"')
    .replace(/^import\s+[\s\S]*?from\s+["'][^"']+["'];\r?$/gm, "")
    .replace("export const WorkoutView", "const WorkoutView");

  const view = runInNewContext(source + "\nWorkoutView", {
    API: {
      session: {
        start: async () => ({session_id: "sess-1"}),
        setPaused: async () => ({current_set: 1, exercise_index: 0, rep_count: 0}),
        summary: async () => ({total_reps: summaryReps}),
        sendAngle: sendAngle || (async () => ({rep_count: 0, angle: 175, state: "STATE_UP", depth_pct: 0, status: "active"})),
        switchExercise: async () => ({rep_count: 0}),
      },
    },
    Toast: {success() {}, error() {}, info() {}},
    Date: FakeDate,
    setTimeout(fn) {
      const id = nextTimerId++;
      timerIds.set(id, fn);
      return id;
    },
    clearTimeout(id) {
      timerIds.delete(id);
    },
    setInterval(fn) {
      const id = nextTimerId++;
      timerIds.set(id, fn);
      return id;
    },
    clearInterval(id) {
      timerIds.delete(id);
    },
    structuredClone,
    cancelAnimationFrame() {},
    document: {
      getElementById: () => null,
      querySelector: () => null,
      addEventListener() {},
      removeEventListener() {},
      dispatchEvent() {},
    },
    window: {speechSynthesis: null},
  });
  view.voiceCoach = {enabled: false, busy: false, receive() {}, stop() {}};
  return view;
}

function loadProgressHelpers() {
  const source = readFileSync(new URL("../frontend/js/views/progress.js", import.meta.url), "utf8")
    .replace(/^import\s+[\s\S]*?from\s+["'][^"']+["'];\r?$/gm, "")
    .replace(/^export\s+(?=const|let|var|function|async\s+function)/gm, "");
  return runInNewContext(`${source}\n({ parseCompletionRate, formatCompletionRate })`, {
    document: {
      getElementById: () => null,
      querySelector: () => null,
      addEventListener() {},
      removeEventListener() {},
      dispatchEvent() {},
    },
    window: {},
  });
}

test("finishWorkout excludes paused duration from elapsed active seconds", async () => {
  const clock = {now: 1_000};
  const view = loadWorkoutView({nowRef: clock, summaryReps: 10});
  const captured = [];
  Object.assign(view, {
    sessionId: "sess-1",
    workoutMode: "ai",
    openRPEEvaluationModal(reps, durationSec, outcome) {
      captured.push({reps, durationSec, outcome});
    },
  });

  assert.ok(await view.startWorkout());
  clock.now += 120_000;
  await view.pauseWorkout();
  clock.now += 780_000;
  assert.ok(await view.startWorkout());
  clock.now += 30_000;
  await view.finishWorkout("completed");

  assert.deepEqual(captured, [{reps: 10, durationSec: 150, outcome: "completed"}]);
});

test("rest period and leave exclude non-active time", async () => {
  const clock = {now: 0};
  const view = loadWorkoutView({nowRef: clock});
  view.sessionId = "sess-rest";
  view.updateRestDisplay = () => {};

  assert.ok(await view.startWorkout());
  clock.now = 60_000;
  view.startRestTimer(60);
  clock.now = 120_000;
  view.finishRestPeriod();
  clock.now = 150_000;
  await view.leave();

  assert.equal(view.getActiveElapsedSeconds(), 90);
});

test("pause during rest, mode switch, and poseTrackingLost keep T_active accurate", async () => {
  const clock = {now: 0};
  const view = loadWorkoutView({
    nowRef: clock,
    sendAngle: async (_sid, angle) => ({
      rep_count: 1,
      angle: angle ?? 175,
      state: "STATE_UP",
      depth_pct: 0,
      status: angle === null ? "paused" : "active",
      tracking_lost: angle === null,
    }),
  });
  Object.assign(view, {
    sessionId: "ai-1",
    workoutMode: "ai",
    modeSessions: new Map(),
    renderUpNextListUI() {},
    updateHUDDisplay() {},
    updateRestDisplay() {},
    stopVideoSource() {
      this.videoSourceType = "none";
      this.poseTrackingLost = false;
      this.syncActiveTimer();
    },
  });

  assert.ok(await view.startWorkout());
  clock.now = 20_000;
  view.startRestTimer(30);
  clock.now = 35_000;
  await view.pauseWorkout();
  clock.now = 55_000;
  assert.ok(await view.startWorkout());
  assert.equal(view.activeSpanStartTime, null);
  clock.now = 70_000;
  view.finishRestPeriod();
  assert.equal(view.activeSpanStartTime, 70_000);
  clock.now = 80_000;

  assert.ok(await view.changeWorkoutMode("manual"));
  assert.equal(view.getActiveElapsedSeconds(), 0);
  assert.ok(await view.startWorkout());
  clock.now = 95_000;
  await view.pauseWorkout();
  assert.equal(view.getActiveElapsedSeconds(), 15);

  assert.ok(await view.changeWorkoutMode("ai"));
  assert.equal(view.getActiveElapsedSeconds(), 30);

  view.videoSourceType = "camera";
  assert.ok(await view.startWorkout());
  clock.now = 105_000;
  view.dispatchAngleToFSM(null, clock.now, "knee", true);
  await view.poseRequest;
  assert.equal(view.poseTrackingLost, true);
  clock.now = 125_000;
  view.dispatchAngleToFSM(170, clock.now, "knee", false);
  await view.poseRequest;
  assert.equal(view.poseTrackingLost, false);
  clock.now = 130_000;
  await view.pauseWorkout();
  assert.equal(view.getActiveElapsedSeconds(), 45);
});

test("progress completion rate helpers never round 69.99 or 49.6 up to 70 or 50", () => {
  const {parseCompletionRate, formatCompletionRate} = loadProgressHelpers();
  assert.equal(parseCompletionRate("69.696969", 90), 69.696969);
  assert.equal(formatCompletionRate(69.696969), "69.6");
  assert.equal(formatCompletionRate(69.99), "69.9");
  assert.equal(formatCompletionRate(49.6), "49.6");
  assert.equal(formatCompletionRate(70), "70");
  assert.equal(formatCompletionRate(85.7), "85.7");
  assert.equal(parseCompletionRate("0", 90), 0);
  assert.equal(parseCompletionRate("", 90), 90);
});
