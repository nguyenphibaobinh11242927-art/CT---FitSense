import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";
import {runInNewContext} from "node:vm";

function loadWorkoutView({nowRef, sendAngle, summaryReps = 0, recordActivity = async () => ({success: true})} = {}) {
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
        recordActivity,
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

function advanceWorkoutTime(view, clock, durationMs) {
  for (let elapsed = 0; elapsed < durationMs; elapsed += 1_000) {
    clock.now += 1_000;
    view.syncActiveTimer(clock.now);
  }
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

  view.videoSourceType = "camera";
  assert.ok(await view.startWorkout());
  advanceWorkoutTime(view, clock, 60_000);
  view.lastWorkoutActivityAt = clock.now;
  advanceWorkoutTime(view, clock, 60_000);
  await view.pauseWorkout();
  clock.now += 780_000;
  assert.ok(await view.startWorkout());
  advanceWorkoutTime(view, clock, 30_000);
  await view.finishWorkout("completed");

  assert.deepEqual(captured, [{reps: 10, durationSec: 150, outcome: "completed"}]);
});

test("rest period and leave exclude non-active time", async () => {
  const clock = {now: 0};
  const view = loadWorkoutView({nowRef: clock});
  view.sessionId = "sess-rest";
  view.videoSourceType = "camera";
  view.updateRestDisplay = () => {};

  assert.ok(await view.startWorkout());
  advanceWorkoutTime(view, clock, 60_000);
  view.startRestTimer(60);
  advanceWorkoutTime(view, clock, 60_000);
  view.finishRestPeriod();
  advanceWorkoutTime(view, clock, 30_000);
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

  view.videoSourceType = "camera";
  assert.ok(await view.startWorkout());
  advanceWorkoutTime(view, clock, 20_000);
  view.startRestTimer(30);
  advanceWorkoutTime(view, clock, 15_000);
  await view.pauseWorkout();
  advanceWorkoutTime(view, clock, 20_000);
  assert.ok(await view.startWorkout());
  assert.equal(view.activeSpanStartTime, null);
  advanceWorkoutTime(view, clock, 15_000);
  view.finishRestPeriod();
  assert.equal(view.activeSpanStartTime, 70_000);
  advanceWorkoutTime(view, clock, 10_000);

  assert.ok(await view.changeWorkoutMode("manual"));
  assert.equal(view.getActiveElapsedSeconds(), 0);
  assert.ok(await view.startWorkout());
  advanceWorkoutTime(view, clock, 15_000);
  await view.pauseWorkout();
  assert.equal(view.getActiveElapsedSeconds(), 15);

  assert.ok(await view.changeWorkoutMode("ai"));
  assert.equal(view.getActiveElapsedSeconds(), 30);

  assert.ok(await view.changeWorkoutMode("ai"));
  view.videoSourceType = "camera";
  assert.ok(await view.startWorkout());
  advanceWorkoutTime(view, clock, 10_000);
  view.dispatchAngleToFSM(null, clock.now, "knee", true);
  await view.poseRequest;
  assert.equal(view.poseTrackingLost, true);
  advanceWorkoutTime(view, clock, 20_000);
  view.dispatchAngleToFSM(170, clock.now, "knee", false);
  await view.poseRequest;
  assert.equal(view.poseTrackingLost, false);
  advanceWorkoutTime(view, clock, 5_000);
  await view.pauseWorkout();
  assert.equal(view.getActiveElapsedSeconds(), 45);
});

test("manual reps keep no-camera time active but idle time auto-pauses", async () => {
  const clock = {now: 0};
  const view = loadWorkoutView({nowRef: clock});
  Object.assign(view, {
    sessionId: "manual-session",
    workoutMode: "manual",
    targetReps: 20,
    manualSetReps: new Map(),
    manualSetKey: () => "manual-set",
  });

  assert.ok(await view.startWorkout());
  assert.ok(view.changeManualReps(1));
  advanceWorkoutTime(view, clock, 60_000);
  assert.ok(view.changeManualReps(1));
  advanceWorkoutTime(view, clock, 60_000);
  assert.ok(view.changeManualReps(1));
  assert.equal(view.getActiveElapsedSeconds(), 120);

  advanceWorkoutTime(view, clock, 120_000);
  assert.equal(view.isWorkingOut, false);
  const elapsedAtIdlePause = view.getActiveElapsedSeconds();
  clock.now += 600_000;
  view.syncActiveTimer(clock.now);
  assert.equal(view.getActiveElapsedSeconds(), elapsedAtIdlePause);
});

test("manual rep decrease and reset do not record workout activity", async () => {
  const activityCalls = [];
  const clock = {now: 0};
  const view = loadWorkoutView({
    nowRef: clock,
    recordActivity: async (...args) => {
      activityCalls.push(args);
      return {success: true};
    },
  });
  Object.assign(view, {
    sessionId: "manual-activity",
    workoutMode: "manual",
    isWorkingOut: true,
    manualSetReps: new Map(),
    manualSetKey: () => "manual-set",
  });

  assert.ok(view.changeManualReps(2));
  await view.manualActivityRequest;
  assert.equal(view.repCount, 2);
  assert.equal(activityCalls.length, 1);

  assert.ok(view.changeManualReps(-1));
  await view.manualActivityRequest;
  assert.equal(view.repCount, 1);
  assert.equal(activityCalls.length, 1);

  assert.ok(view.changeManualReps(null));
  await view.manualActivityRequest;
  assert.equal(view.repCount, 0);
  assert.equal(activityCalls.length, 1);
});

test("AI mode without a video source never records active time", async () => {
  const clock = {now: 0};
  const view = loadWorkoutView({nowRef: clock});
  Object.assign(view, {sessionId: "ai-no-video", workoutMode: "ai"});

  assert.ok(await view.startWorkout());
  advanceWorkoutTime(view, clock, 600_000);
  assert.equal(view.getActiveElapsedSeconds(), 0);
});

test("a long timer tick after sleep is excluded and pauses the workout", async () => {
  const clock = {now: 0};
  const view = loadWorkoutView({nowRef: clock});
  Object.assign(view, {sessionId: "sleep-session", workoutMode: "manual"});

  assert.ok(await view.startWorkout());
  advanceWorkoutTime(view, clock, 1_000);
  clock.now += 600_000;
  view.syncActiveTimer(clock.now);

  assert.equal(view.isWorkingOut, false);
  assert.equal(view.getActiveElapsedSeconds(), 1);
});

test("AI mode standing still with static camera angles auto-pauses and excludes 10-minute idle", async () => {
  const clock = {now: 0};
  const view = loadWorkoutView({
    nowRef: clock,
    sendAngle: async (_sid, angle) => ({
      rep_count: 1,
      angle,
      state: "STATE_UP",
      depth_pct: 0,
      status: "active",
      tracking_lost: false,
    }),
  });
  Object.assign(view, {
    sessionId: "ai-static-idle",
    workoutMode: "ai",
    videoSourceType: "camera",
    updateHUDDisplay() {},
  });

  assert.ok(await view.startWorkout());
  for (let sec = 1; sec <= 240; sec += 1) {
    clock.now = sec * 1_000;
    view.dispatchAngleToFSM(175 + (sec % 2) * 2, clock.now, "knee", false);
    await view.poseRequest;
    view.syncActiveTimer(clock.now);
  }

  assert.equal(view.isWorkingOut, false);
  assert.equal(view.getActiveElapsedSeconds(), 120);
});

test("AI mode with smooth slow joint movement >= 8 deg keeps active timer running", async () => {
  const clock = {now: 0};
  const view = loadWorkoutView({
    nowRef: clock,
    sendAngle: async (_sid, angle) => ({
      rep_count: 0,
      angle,
      state: angle < 150 ? "STATE_GOING_DOWN" : "STATE_UP",
      depth_pct: 0,
      status: "active",
      tracking_lost: false,
    }),
  });
  Object.assign(view, {
    sessionId: "ai-smooth-move",
    workoutMode: "ai",
    videoSourceType: "camera",
    updateHUDDisplay() {},
  });

  assert.ok(await view.startWorkout());
  // Move smoothly by 2 degrees every 15s (accumulates >= 8 deg every 60s across 3 minutes)
  let angle = 175;
  let dir = -1;
  for (let sec = 1; sec <= 180; sec += 1) {
    clock.now = sec * 1_000;
    if (sec % 15 === 0) {
      angle += dir * 2;
      if (angle <= 95) dir = 1;
      if (angle >= 175) dir = -1;
    }
    view.dispatchAngleToFSM(angle, clock.now, "knee", false);
    await view.poseRequest;
    view.syncActiveTimer(clock.now);
  }

  assert.equal(view.isWorkingOut, true);
  assert.equal(view.getActiveElapsedSeconds(), 180);
});

test("manual mode rest period excludes rest time and preserves set activity sync", async () => {
  const clock = {now: 0};
  const activities = [];
  const view = loadWorkoutView({nowRef: clock});
  const source = readFileSync(new URL("../frontend/js/views/workout.js", import.meta.url), "utf8")
    .replace(/import\.meta\.url/g, '"http://localhost/js/views/workout.js"')
    .replace(/^import\s+[\s\S]*?from\s+["'][^"']+["'];\r?$/gm, "")
    .replace("export const WorkoutView", "const WorkoutView");
  const FakeDate = class extends Date { static now() { return clock.now; } };
  const customView = runInNewContext(source + "\nWorkoutView", {
    API: {
      session: {
        start: async () => ({session_id: "manual-rest"}),
        setPaused: async () => ({current_set: 1, exercise_index: 0, rep_count: 0}),
        recordActivity: async (sid, resting) => {
          activities.push({sid, resting});
          return {success: true};
        },
        summary: async () => ({total_reps: 0}),
        sendAngle: async () => ({rep_count: 0}),
        switchExercise: async () => ({rep_count: 0}),
      },
    },
    Toast: {success() {}, error() {}, info() {}},
    Date: FakeDate,
    setTimeout: () => 1,
    clearTimeout() {},
    setInterval: () => 1,
    clearInterval() {},
    structuredClone,
    cancelAnimationFrame() {},
    document: {getElementById: () => null, querySelector: () => null, addEventListener() {}, removeEventListener() {}, dispatchEvent() {}},
    window: {speechSynthesis: null},
  });
  customView.voiceCoach = {enabled: false, busy: false, receive() {}, stop() {}};
  Object.assign(customView, {
    sessionId: "manual-rest",
    workoutMode: "manual",
    targetReps: 20,
    manualSetReps: new Map(),
    manualSetKey: () => "m1",
    updateRestDisplay() {},
  });

  assert.ok(await customView.startWorkout());
  assert.ok(customView.changeManualReps(5));
  advanceWorkoutTime(customView, clock, 60_000);
  customView.startRestTimer(60);
  advanceWorkoutTime(customView, clock, 60_000);
  customView.finishRestPeriod();
  advanceWorkoutTime(customView, clock, 60_000);
  assert.ok(customView.changeManualReps(5));
  await customView.manualActivityRequest;

  assert.equal(customView.getActiveElapsedSeconds(), 120);
  assert.deepEqual(activities, [
    {sid: "manual-rest", resting: undefined},
    {sid: "manual-rest", resting: true},
    {sid: "manual-rest", resting: undefined},
    {sid: "manual-rest", resting: undefined},
  ]);
  void view;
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
