import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

import {
  classifyExerciseProfile,
  createShallowRepTracker,
  createVideoExerciseSync,
  formatVideoTime,
} from "../frontend/js/video_exercise_sync.mjs";

function makePose(pointsMap) {
  const pose = Array.from({ length: 33 }, () => ({
    x: 0.5,
    y: 0.5,
    visibility: 0.0,
    presence: 0.0,
  }));
  for (const [idxStr, pt] of Object.entries(pointsMap)) {
    const idx = Number(idxStr);
    pose[idx] = { x: pt.x, y: pt.y, visibility: 0.98, presence: 0.98 };
  }
  return pose;
}

function squatPose(depth = 0) {
  // depth 0 = upright standing, depth 1 = bottom squat (knee ~88deg)
  const hipY = 0.50 + depth * 0.16;
  const shoulderY = 0.24 + depth * 0.20;
  const kneeX = 0.50 - depth * 0.11;
  const kneeY = 0.72 + depth * 0.02;
  const wristY = shoulderY + 0.12 - depth * 0.06;
  return makePose({
    0: { x: 0.50, y: shoulderY - 0.08 },
    11: { x: 0.46, y: shoulderY },
    12: { x: 0.54, y: shoulderY },
    13: { x: 0.46, y: shoulderY + 0.12 },
    14: { x: 0.54, y: shoulderY + 0.12 },
    15: { x: 0.45, y: wristY },
    16: { x: 0.55, y: wristY },
    23: { x: 0.47, y: hipY },
    24: { x: 0.53, y: hipY },
    25: { x: kneeX - 0.02, y: kneeY },
    26: { x: kneeX + 0.02, y: kneeY },
    27: { x: 0.48, y: 0.92 },
    28: { x: 0.52, y: 0.92 },
  });
}

function pushupPose(depth = 0) {
  // Prone horizontal facing left (head on left, ankles on right), wrists under shoulders
  const shoulderY = 0.50 + depth * 0.18;
  const hipY = 0.56 + depth * 0.11;
  const elbowX = 0.36 + depth * 0.06;
  const elbowY = 0.62 + depth * 0.06;
  return makePose({
    0: { x: 0.24, y: shoulderY - 0.03 },
    11: { x: 0.34, y: shoulderY },
    12: { x: 0.35, y: shoulderY + 0.01 },
    13: { x: elbowX, y: elbowY },
    14: { x: elbowX + 0.01, y: elbowY + 0.01 },
    15: { x: 0.34, y: 0.74 },
    16: { x: 0.35, y: 0.75 },
    23: { x: 0.58, y: hipY },
    24: { x: 0.59, y: hipY + 0.01 },
    25: { x: 0.73, y: 0.64 + depth * 0.05 },
    26: { x: 0.74, y: 0.65 + depth * 0.05 },
    27: { x: 0.88, y: 0.73 },
    28: { x: 0.89, y: 0.74 },
  });
}

function forearmPlankPose() {
  // Static forearm hold facing left: elbows under shoulders, wrists forward on floor
  return makePose({
    0: { x: 0.24, y: 0.56 },
    11: { x: 0.34, y: 0.58 },
    12: { x: 0.35, y: 0.59 },
    13: { x: 0.34, y: 0.74 },
    14: { x: 0.35, y: 0.75 },
    15: { x: 0.23, y: 0.74 },
    16: { x: 0.24, y: 0.75 },
    23: { x: 0.58, y: 0.62 },
    24: { x: 0.59, y: 0.63 },
    25: { x: 0.74, y: 0.67 },
    26: { x: 0.75, y: 0.68 },
    27: { x: 0.88, y: 0.74 },
    28: { x: 0.89, y: 0.75 },
  });
}

function gluteBridgePose(lift = 1) {
  const hipY = 0.72 - lift * 0.14;
  return makePose({
    0: { x: 0.20, y: 0.70 },
    11: { x: 0.27, y: 0.72 },
    12: { x: 0.28, y: 0.73 },
    13: { x: 0.37, y: 0.73 },
    14: { x: 0.38, y: 0.74 },
    15: { x: 0.47, y: 0.74 },
    16: { x: 0.48, y: 0.75 },
    23: { x: 0.48, y: hipY },
    24: { x: 0.49, y: hipY + 0.01 },
    25: { x: 0.64, y: 0.46 },
    26: { x: 0.65, y: 0.47 },
    27: { x: 0.74, y: 0.74 },
    28: { x: 0.75, y: 0.75 },
  });
}

function bicepsCurlPose(flex = 0) {
  // Upright standing with straight legs and dynamic elbow flexion
  const wristX = 0.53 + flex * 0.04;
  const wristY = 0.60 - flex * 0.30;
  return makePose({
    0: { x: 0.50, y: 0.16 },
    11: { x: 0.46, y: 0.26 },
    12: { x: 0.54, y: 0.26 },
    13: { x: 0.46, y: 0.42 },
    14: { x: 0.54, y: 0.42 },
    15: { x: wristX - 0.05, y: wristY },
    16: { x: wristX + 0.03, y: wristY },
    23: { x: 0.47, y: 0.56 },
    24: { x: 0.53, y: 0.56 },
    25: { x: 0.47, y: 0.76 },
    26: { x: 0.53, y: 0.76 },
    27: { x: 0.47, y: 0.94 },
    28: { x: 0.53, y: 0.94 },
  });
}

function feedSequence(sync, frames, { exerciseList, currentIdx, width = 640, height = 480 }) {
  let lastDecision = { action: "none" };
  for (const { pose, now } of frames) {
    lastDecision = sync.update({ pose, width, height, now, exerciseList, currentIdx });
  }
  return lastDecision;
}

test("formatVideoTime and classifyExerciseProfile handle FitSense catalog names cleanly", () => {
  assert.equal(formatVideoTime(0), "00:00");
  assert.equal(formatVideoTime(75.8), "01:15");
  assert.equal(classifyExerciseProfile({ id: "squat", name: "Squat thể dục" }), "standing_lower");
  assert.equal(classifyExerciseProfile({ id: "push_up", name: "Hít đất chuẩn" }), "prone_push");
  assert.equal(classifyExerciseProfile({ id: "knee_push_up", name: "Hít đất quỳ gối" }), "knee_push");
  assert.equal(classifyExerciseProfile({ id: "plank", name: "Plank khuỷu tay" }), "prone_hold");
  assert.equal(classifyExerciseProfile({ id: "glute_bridge", name: "Nâng hông" }), "supine_bridge");
  assert.equal(classifyExerciseProfile({ id: "band_biceps_curl", name: "Gập tay trước" }), "standing_upper");
});

test("auto-sync switches Squat -> Push-up after missed reps and enforces cooldown", () => {
  const sync = createVideoExerciseSync();
  const exerciseList = [
    { id: "squat", name: "Squat thể dục", sets: 3, reps: 12 },
    { id: "push_up", name: "Hít đất chuẩn", sets: 3, reps: 10 },
    { id: "plank", name: "Plank khuỷu tay", sets: 3, reps: 30 },
  ];

  // Trainee starts doing squats (~1.5s), stays on idx 0
  const squatFrames = Array.from({ length: 12 }, (_, i) => ({
    now: i * 120,
    pose: squatPose((i % 4) / 3),
  }));
  const beforeSwitch = feedSequence(sync, squatFrames, { exerciseList, currentIdx: 0 });
  assert.equal(beforeSwitch.action, "none");

  // Trainee moves directly to Push-up (without finishing Squat reps); sustained > 2.2s switches cleanly
  const pushFrames = Array.from({ length: 24 }, (_, i) => ({
    now: 2000 + i * 160,
    pose: pushupPose(i % 2 === 0 ? 0.1 : 0.9),
  }));
  let switched = null;
  for (const frame of pushFrames) {
    const res = sync.update({ ...frame, width: 640, height: 480, exerciseList, currentIdx: 0 });
    if (res.action === "switch") {
      switched = res;
      sync.notifySwitched(frame.now);
      break;
    }
  }
  assert.ok(switched, "expected switch decision from squat to push_up");
  assert.equal(switched.targetIdx, 1);
  assert.equal(switched.targetExercise.id, "push_up");

  // During 4000ms cooldown right after switching, squat frames do not immediately re-trigger
  const duringCooldown = sync.update({
    pose: squatPose(0.9),
    width: 640,
    height: 480,
    now: 4600,
    exerciseList,
    currentIdx: 1,
  });
  assert.equal(duringCooldown.action, "none");
});

test("auto-sync recovers when HUD started on wrong exercise (Push-up selected, Squat performed)", () => {
  const sync = createVideoExerciseSync();
  const exerciseList = [
    { id: "squat", name: "Squat thể dục", sets: 3, reps: 12 },
    { id: "push_up", name: "Hít đất chuẩn", sets: 3, reps: 10 },
  ];

  let decision = { action: "none" };
  for (let i = 0; i < 25; i++) {
    decision = sync.update({
      pose: squatPose((i % 4) / 3),
      width: 640,
      height: 480,
      now: i * 160,
      exerciseList,
      currentIdx: 1,
    });
    if (decision.action === "switch") break;
  }
  assert.equal(decision.action, "switch");
  assert.equal(decision.targetIdx, 0);
  assert.equal(decision.targetExercise.id, "squat");
});

test("auto-sync switches Push-up -> Forearm Plank on sustained isometric forearm posture", () => {
  const sync = createVideoExerciseSync();
  const exerciseList = [
    { id: "squat", name: "Squat thể dục", sets: 3, reps: 12 },
    { id: "push_up", name: "Hít đất chuẩn", sets: 3, reps: 10 },
    { id: "plank", name: "Plank khuỷu tay", sets: 3, reps: 30 },
  ];

  let decision = { action: "none" };
  for (let i = 0; i < 30; i++) {
    decision = sync.update({
      pose: forearmPlankPose(),
      width: 640,
      height: 480,
      now: i * 160,
      exerciseList,
      currentIdx: 1,
    });
    if (decision.action === "switch") break;
  }
  assert.equal(decision.action, "switch");
  assert.equal(decision.targetIdx, 2);
});

test("auto-sync switches Squat -> Glute Bridge and Squat -> Standing Biceps Curl", () => {
  const bridgeList = [
    { id: "squat", name: "Squat thể dục" },
    { id: "glute_bridge", name: "Nâng hông" },
  ];
  const bridgeSync = createVideoExerciseSync();
  let bridgeDecision = { action: "none" };
  for (let i = 0; i < 28; i++) {
    bridgeDecision = bridgeSync.update({
      pose: gluteBridgePose(i % 2 === 0 ? 0.5 : 1.0),
      width: 640,
      height: 480,
      now: i * 160,
      exerciseList: bridgeList,
      currentIdx: 0,
    });
    if (bridgeDecision.action === "switch") break;
  }
  assert.equal(bridgeDecision.action, "switch");
  assert.equal(bridgeDecision.targetIdx, 1);

  const curlList = [
    { id: "squat", name: "Squat thể dục" },
    { id: "band_biceps_curl", name: "Gập tay trước bằng dây" },
  ];
  const curlSync = createVideoExerciseSync();
  let curlDecision = { action: "none" };
  for (let i = 0; i < 28; i++) {
    curlDecision = curlSync.update({
      pose: bicepsCurlPose((i % 4) / 3),
      width: 640,
      height: 480,
      now: i * 160,
      exerciseList: curlList,
      currentIdx: 0,
    });
    if (curlDecision.action === "switch") break;
  }
  assert.equal(curlDecision.action, "switch");
  assert.equal(curlDecision.targetIdx, 1);
});

test("idle standing rest and short transient frames never trigger false switches", () => {
  const sync = createVideoExerciseSync();
  const exerciseList = [
    { id: "push_up", name: "Hít đất chuẩn" },
    { id: "squat", name: "Squat thể dục" },
  ];

  // Idle standing for 3.5 seconds while Push-up is selected -> should NOT switch
  for (let i = 0; i < 22; i++) {
    const res = sync.update({
      pose: squatPose(0),
      width: 640,
      height: 480,
      now: i * 160,
      exerciseList,
      currentIdx: 0,
    });
    assert.equal(res.action, "none");
  }

  // Only 600ms of actual squat movement (shorter than 900ms span + 1200ms hold) -> should NOT switch
  for (let i = 0; i < 5; i++) {
    const res = sync.update({
      pose: squatPose(0.9),
      width: 640,
      height: 480,
      now: 4000 + i * 150,
      exerciseList,
      currentIdx: 0,
    });
    assert.equal(res.action, "none");
  }
});

test("ties prefer the next exercise in list (currentIdx + 1) and single-exercise plan emits mismatch hint", () => {
  const syncMulti = createVideoExerciseSync();
  const duplicateList = [
    { id: "push_up", name: "Hít đất chuẩn" },
    { id: "squat", name: "Squat A" },
    { id: "chair_squat", name: "Squat chạm ghế" },
    { id: "squat", name: "Squat B" },
  ];
  let multiRes = { action: "none" };
  for (let i = 0; i < 28; i++) {
    multiRes = syncMulti.update({
      pose: squatPose((i % 4) / 3),
      width: 640,
      height: 480,
      now: i * 160,
      exerciseList: duplicateList,
      currentIdx: 0,
    });
    if (multiRes.action === "switch") break;
  }
  assert.equal(multiRes.action, "switch");
  assert.equal(multiRes.targetIdx, 1);

  const syncSingle = createVideoExerciseSync();
  let mismatchRes = { action: "none" };
  for (let i = 0; i < 35; i++) {
    mismatchRes = syncSingle.update({
      pose: squatPose((i % 4) / 3),
      width: 640,
      height: 480,
      now: i * 160,
      exerciseList: [{ id: "push_up", name: "Hít đất chuẩn" }],
      currentIdx: 0,
    });
    if (mismatchRes.action === "mismatch") break;
  }
  assert.equal(mismatchRes.action, "mismatch");
  assert.equal(mismatchRes.detectedProfile, "standing_lower");
});

test("createShallowRepTracker flags incomplete Squat and Push-up attempts and skips valid or timed exercises", () => {
  const tracker = createShallowRepTracker();

  // Shallow squat down to 118 deg, then returns upright without repCount increment
  for (const angle of [172, 138, 118, 136]) {
    assert.equal(tracker.update({ angle, repCount: 0, isTimed: false }), null);
  }
  const shallow = tracker.update({ angle: 166, repCount: 0, isTimed: false });
  assert.deepEqual(shallow, { shallow: true, minAngle: 118, targetAngle: 90 });

  // Full rep reaching 88 deg with repCount increment -> no warning
  for (const [angle, count] of [[170, 0], [130, 0], [88, 0], [125, 0], [168, 1]]) {
    assert.equal(tracker.update({ angle, repCount: count, isTimed: false }), null);
  }

  // Shallow push-up to 122 deg triggers warn, while deep enough 104 deg does not
  for (const angle of [146, 128, 122, 130]) {
    assert.equal(tracker.update({ angle, repCount: 1, isTimed: false, isUpper: true }), null);
  }
  const shallowPush = tracker.update({ angle: 144, repCount: 1, isTimed: false, isUpper: true });
  assert.deepEqual(shallowPush, { shallow: true, minAngle: 122, targetAngle: 110 });

  for (const angle of [144, 125, 104, 126, 145]) {
    assert.equal(tracker.update({ angle, repCount: 1, isTimed: false, isUpper: true }), null);
  }

  // Timed exercise (Plank) never logs shallow rep
  for (const angle of [165, 115, 165]) {
    assert.equal(tracker.update({ angle, repCount: 1, isTimed: true }), null);
  }
});

test("WorkoutView integrates auto-sync switchExercise, logs timeline events, and blocks sendAngle during inspection mode", async () => {
  const apiCalls = [];
  const toasts = [];
  const source = readFileSync(new URL("../frontend/js/views/workout.js", import.meta.url), "utf8")
    .replace(/import\.meta\.url/g, '"http://localhost/js/views/workout.js"')
    .replace(/^import .*;\r?$/gm, "")
    .replace("export const WorkoutView", "const WorkoutView");

  const view = runInNewContext(source + "\nWorkoutView", {
    API: {
      session: {
        async switchExercise(sessionId, exerciseId, exerciseName, targetReps, currentSet, totalSets, exerciseIndex) {
          apiCalls.push({ kind: "switchExercise", sessionId, exerciseId, exerciseName, exerciseIndex });
          return { rep_count: 0 };
        },
        async sendAngle(sessionId, angle, landmarkType, trackingInterrupted, currentSet, exerciseIndex, frameId) {
          apiCalls.push({ kind: "sendAngle", sessionId, angle, landmarkType, exerciseIndex, frameId });
          return { rep_count: 0, state: "STATE_UP", depth_pct: 0, angle };
        },
      },
    },
    Toast: {
      success(msg) { toasts.push({ kind: "success", msg }); },
      error(msg) { toasts.push({ kind: "error", msg }); },
      info(msg) { toasts.push({ kind: "info", msg }); },
    },
    document: { getElementById: () => null, querySelector: () => null },
    window: { speechSynthesis: { getVoices: () => [], cancel() {}, speak() {} } },
    performance: { now: () => 5000 },
    structuredClone,
    setTimeout,
    clearTimeout,
    clearInterval,
    console,
  });

  view.sessionId = "sess-auto-1";
  view.workoutMode = "ai";
  view.isWorkingOut = true;
  view.videoSourceType = "file";
  view.videoAutoSyncEnabled = true;
  view.videoReviewInspectionMode = false;
  view.isResting = true;
  view.exerciseList = [
    { id: "squat", name: "Squat thể dục", sets: 3, reps: 12, rest_sec: 60 },
    { id: "push_up", name: "Hít đất chuẩn", sets: 3, reps: 10, rest_sec: 60 },
  ];
  view.currentExerciseIdx = 0;
  view.exerciseId = "squat";
  view.exerciseName = "Squat thể dục";
  view.targetReps = 12;
  view.totalSets = 3;
  view.repCount = 2;
  view.videoExerciseSync = createVideoExerciseSync();
  view.videoShallowTracker = createShallowRepTracker();
  view.resetVideoReviewState();

  const switched = await view.handleAutoExerciseSync(
    {
      action: "switch",
      targetIdx: 1,
      targetExercise: view.exerciseList[1],
      detectedProfile: "prone_push",
      currentScore: 0.1,
      targetScore: 0.88,
    },
    18.4,
    5000
  );

  assert.equal(switched, true);
  assert.equal(view.currentExerciseIdx, 1);
  assert.equal(view.exerciseId, "push_up");
  assert.equal(view.isResting, false);
  assert.equal(apiCalls.filter((c) => c.kind === "switchExercise").length, 1);
  assert.equal(view.videoReviewEvents.length, 1);
  assert.equal(view.videoReviewEvents[0].kind, "auto_switch");
  assert.equal(view.videoReviewEvents[0].timeLabel, "00:18");
  assert.ok(toasts.some((t) => t.kind === "success" && t.msg.includes("Hít đất chuẩn")));

  // Seeking for form review enables inspection mode and prevents extra rep dispatches
  view.videoEl = { pause() {}, duration: 60, currentTime: 18, ended: false };
  view.seekVideoToReviewTime(18.4);
  assert.equal(view.videoReviewInspectionMode, true);
  assert.ok(Math.abs(view.videoEl.currentTime - 18.1) < 1e-6);

  // Even if handleAutoExerciseSync is called while in inspection mode, it refuses to switch
  const blockedInReview = await view.handleAutoExerciseSync(
    { action: "switch", targetIdx: 0, targetExercise: view.exerciseList[0] },
    18.1,
    6000
  );
  assert.equal(blockedInReview, false);
});

test("auto-sync skips completed exercises, supports post-rest suppressFor, and blocks switches while setCompletionPending", async () => {
  const sync = createVideoExerciseSync();
  const exerciseList = [
    { id: "squat", name: "Squat thể dục", sets: 2, reps: 5 },
    { id: "push_up", name: "Hít đất chuẩn", sets: 2, reps: 5 },
  ];

  // User already finished Squat (idx 0) and is doing Push-up (idx 1), then stands up between Push-up sets:
  // completedIndices includes 0 -> must NEVER switch back to Squat!
  for (let i = 0; i < 28; i++) {
    const decision = sync.update({
      pose: squatPose((i % 4) / 3),
      width: 640,
      height: 480,
      now: i * 160,
      exerciseList,
      currentIdx: 1,
      completedIndices: new Set([0]),
    });
    assert.equal(decision.action, "none");
  }

  // Without completedIndices, suppressFor(now, 3500) clears samples and suppresses switch until cooldown expires
  sync.suppressFor(10000, 3500);
  for (let i = 0; i < 18; i++) {
    const t = 10100 + i * 160; // up to 12820 < 13500
    const decision = sync.update({
      pose: squatPose((i % 4) / 3),
      width: 640,
      height: 480,
      now: t,
      exerciseList,
      currentIdx: 1,
    });
    assert.equal(decision.action, "none");
  }

  // WorkoutView.handleAutoExerciseSync refuses switching to completed targetIdx or when setCompletionPending is true
  const source = readFileSync(new URL("../frontend/js/views/workout.js", import.meta.url), "utf8")
    .replace(/import\.meta\.url/g, '"http://localhost/js/views/workout.js"')
    .replace(/^import .*;\r?$/gm, "")
    .replace("export const WorkoutView", "const WorkoutView");
  let switchCalls = 0;
  const view = runInNewContext(source + "\nWorkoutView", {
    API: { session: { async switchExercise() { switchCalls++; return { rep_count: 0 }; } } },
    Toast: { success() {}, error() {}, info() {} },
    document: { getElementById: () => null, querySelector: () => null },
    window: { speechSynthesis: { getVoices: () => [], cancel() {}, speak() {} } },
    structuredClone,
    setTimeout,
    clearTimeout,
    clearInterval,
    console,
  });
  view.sessionId = "sess-sync-guard";
  view.workoutMode = "ai";
  view.videoSourceType = "file";
  view.videoAutoSyncEnabled = true;
  view.videoReviewInspectionMode = false;
  view.exerciseList = exerciseList;
  view.currentExerciseIdx = 1;
  view.completedExercises = new Set([0]);

  assert.equal(
    await view.handleAutoExerciseSync({ action: "switch", targetIdx: 0, targetExercise: exerciseList[0] }, 30, 5000),
    false
  );
  view.completedExercises = new Set();
  view.setCompletionPending = true;
  assert.equal(
    await view.handleAutoExerciseSync({ action: "switch", targetIdx: 0, targetExercise: exerciseList[0] }, 30, 5000),
    false
  );
  assert.equal(switchCalls, 0);
});

test("alternating Squat -> Push-up -> Squat triggers quickly with bufferedFrames and replays buffered rep", async () => {
  const sync = createVideoExerciseSync();
  const exerciseList = [
    { id: "squat", name: "Squat thể dục", sets: 2, reps: 5 },
    { id: "push_up", name: "Hít đất chuẩn", sets: 2, reps: 5 },
  ];

  // Squat warmup for 800ms
  for (let i = 0; i < 6; i++) {
    sync.update({ pose: squatPose((i % 3) / 2), width: 640, height: 480, now: i * 160, exerciseList, currentIdx: 0 });
  }
  // Switch to Push-up; should switch in < 2.2s and attach bufferedFrames
  let sw1 = null;
  for (let i = 0; i < 16; i++) {
    const t = 1100 + i * 160;
    const dec = sync.update({ pose: pushupPose(i % 2 === 0 ? 0.0 : 1.0), width: 640, height: 480, now: t, exerciseList, currentIdx: 0 });
    if (dec.action === "switch") {
      sw1 = dec;
      sync.notifySwitched(t);
      break;
    }
  }
  assert.ok(sw1, "expected fast switch to Push-up");
  assert.equal(sw1.targetIdx, 1);
  assert.ok(Array.isArray(sw1.bufferedFrames) && sw1.bufferedFrames.length >= 4);

  // Cooldown is 1800ms; alternating back to Squat after cooldown succeeds promptly
  let sw2 = null;
  for (let i = 0; i < 20; i++) {
    const t = 5400 + i * 160;
    const dec = sync.update({ pose: squatPose((i % 4) / 3), width: 640, height: 480, now: t, exerciseList, currentIdx: 1 });
    if (dec.action === "switch") {
      sw2 = dec;
      break;
    }
  }
  assert.ok(sw2, "expected switch back to Squat on alternating session");
  assert.equal(sw2.targetIdx, 0);

  // Verify WorkoutView replays bufferedFrames (in both file and camera modes) and counts the rep + updates depth honestly
  const source = readFileSync(new URL("../frontend/js/views/workout.js", import.meta.url), "utf8")
    .replace(/import\.meta\.url/g, '"http://localhost/js/views/workout.js"')
    .replace(/^import .*;\r?$/gm, "")
    .replace("export const WorkoutView", "const WorkoutView");
  const { computeDisplayDepthPct, createLocalRepFsm } = runInNewContext(
    source + "\n({ computeDisplayDepthPct, createLocalRepFsm })",
    { window: {}, document: { getElementById: () => null }, console }
  );
  assert.equal(computeDisplayDepthPct(90, "squat", "WAITING_FOR_UP"), 0);
  assert.equal(computeDisplayDepthPct(92.4, "squat", "STATE_GOING_DOWN"), 99);
  assert.equal(computeDisplayDepthPct(92.0, "squat", "STATE_DOWN"), 100);
  const softFsm = createLocalRepFsm("squat", "STATE_UP", 0);
  assert.equal(softFsm.update(90).state, "STATE_DOWN");
  assert.equal(softFsm.update(154).rep_incremented, true);

  const elements = new Map(["hud-rep-count", "hud-fsm-badge", "hud-depth-bar", "hud-depth-percent"].map((id) => [
    id, { textContent: "", style: {} },
  ]));
  const sentAngles = [];
  let now = 5000;
  class StubWorker {
    postMessage(msg, transfer = []) {
      if (msg.type === "init") queueMicrotask(() => this.onmessage({ data: { type: "ready", delegate: "CPU" } }));
      if (msg.type === "frame") transfer[0]?.close?.();
    }
    terminate() {}
  }
  const view = runInNewContext(source + "\nWorkoutView", {
    API: {
      session: {
        async switchExercise() { return { rep_count: 0, state: "STATE_UP" }; },
        async sendAngle(_sid, angle) {
          sentAngles.push(angle);
          return { rep_count: 1, rep_incremented: angle >= 140, state: "STATE_UP", depth_pct: 0, angle };
        },
      },
    },
    Toast: { success() {}, error() {}, info() {} },
    Worker: StubWorker,
    URL,
    OffscreenCanvas: class {},
    createImageBitmap: async () => ({ close() {} }),
    fetch: async () => ({ ok: true, arrayBuffer: async () => new ArrayBuffer(16) }),
    navigator: { userAgent: "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", platform: "Win32", maxTouchPoints: 0 },
    window: { location: { origin: "http://localhost" }, speechSynthesis: { getVoices: () => [], cancel() {}, speak() {} } },
    document: { getElementById: (id) => elements.get(id) || null, querySelector: () => null },
    performance: { now: () => now },
    requestAnimationFrame() { return 1; },
    cancelAnimationFrame() {},
    queueMicrotask,
    structuredClone,
    setTimeout,
    clearTimeout,
    clearInterval,
    console,
  });

  view.sessionId = "sess-replay";
  view.workoutMode = "ai";
  view.isWorkingOut = true;
  view.videoSourceType = "camera";
  view.videoAutoSyncEnabled = true;
  view.videoReviewInspectionMode = false;
  view.exerciseList = exerciseList;
  view.currentExerciseIdx = 0;
  view.exerciseId = "squat";
  view.exerciseName = "Squat thể dục";
  view.targetReps = 5;
  view.totalSets = 2;
  view.currentSet = 1;
  view.videoEl = { readyState: 2, paused: false, ended: false, currentTime: 0, videoWidth: 640, videoHeight: 480 };
  view.canvasEl = { width: 640, height: 480 };
  view.ctx = { clearRect() {} };
  view.startFrameAnalysisLoop(0);
  await new Promise((r) => setTimeout(r, 10));

  const ok = await view.handleAutoExerciseSync({
    action: "switch",
    targetIdx: 1,
    targetExercise: exerciseList[1],
    detectedProfile: "prone_push",
    bufferedFrames: [
      { t: 4800, pose: pushupPose(0.0), width: 640, height: 480 },
      { t: 4900, pose: pushupPose(1.0), width: 640, height: 480 },
      { t: 5000, pose: pushupPose(0.0), width: 640, height: 480 },
    ],
  }, 5.0, 5000);
  assert.equal(ok, true);
  assert.equal(view.currentState, "STATE_UP");
  assert.equal(view.repCount, 1);
  assert.ok(sentAngles.length >= 1);
});

test("loadVideoFile keeps STATE_UP across video switch and ignores stale detector result", async () => {
  const source = readFileSync(new URL("../frontend/js/views/workout.js", import.meta.url), "utf8")
    .replace(/import\.meta\.url/g, '"http://localhost/js/views/workout.js"')
    .replace(/^import .*;\r?$/gm, "")
    .replace("export const WorkoutView", "const WorkoutView");

  const sentAngles = [];
  let switchCalls = 0;
  let now = 100;
  let nextRafId = 1;
  const rafCallbacks = new Map();
  let workerInstance = null;
  class StubWorker {
    constructor() { workerInstance = this; }
    postMessage(msg, transfer = []) {
      if (msg.type === "init") {
        queueMicrotask(() => this.onmessage({ data: { type: "ready", delegate: "GPU" } }));
      } else if (msg.type === "prefer-cpu") {
        queueMicrotask(() => this.onmessage({ data: { type: "delegate-change", delegate: "CPU" } }));
      } else if (msg.type === "frame") {
        transfer[0]?.close?.();
      }
    }
    terminate() {}
  }

  const fakeVideo = {
    style: {},
    classList: { remove() {}, add() {} },
    listeners: {},
    readyState: 2,
    paused: false,
    ended: false,
    currentTime: 0,
    videoWidth: 640,
    videoHeight: 480,
    src: "",
    addEventListener(evt, cb) { this.listeners[evt] = cb; },
    removeEventListener(evt) { delete this.listeners[evt]; },
    load() { queueMicrotask(() => this.listeners.loadeddata?.()); },
    async play() {},
    pause() {},
    removeAttribute() {},
  };

  const elements = new Map([
    ["hud-fsm-badge", { textContent: "", style: {} }],
    ["hud-rep-count", { textContent: "0", style: {} }],
    ["hud-depth-bar", { textContent: "", style: {} }],
    ["hud-depth-percent", { textContent: "", style: {} }],
    ["hud-angle-val", { textContent: "", style: {} }],
  ]);

  class MockURL extends URL {
    static createObjectURL() { return "blob:video-2"; }
    static revokeObjectURL() {}
  }

  const view = runInNewContext(source + "\nWorkoutView", {
    API: {
      session: {
        async switchExercise() { switchCalls++; return { rep_count: 0, state: "STATE_UP" }; },
        async sendAngle(_sid, angle) {
          sentAngles.push(angle);
          return { rep_count: 0, rep_incremented: false, state: "STATE_UP", depth_pct: 0, angle };
        },
      },
    },
    Toast: { success() {}, error() {}, info() {} },
    Worker: StubWorker,
    URL: MockURL,
    OffscreenCanvas: class {},
    createImageBitmap: async () => ({ close() {} }),
    fetch: async () => ({ ok: true, arrayBuffer: async () => new ArrayBuffer(16) }),
    navigator: { userAgent: "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", platform: "Win32", maxTouchPoints: 0 },
    window: { location: { origin: "http://localhost" }, speechSynthesis: { getVoices: () => [], cancel() {}, speak() {} } },
    document: { getElementById: (id) => elements.get(id) || null, querySelector: () => null, body: { classList: { add() {}, remove() {} } } },
    performance: { now: () => now },
    requestAnimationFrame(cb) { const id = nextRafId++; rafCallbacks.set(id, cb); return id; },
    cancelAnimationFrame(id) { rafCallbacks.delete(id); },
    queueMicrotask,
    structuredClone,
    setTimeout,
    clearTimeout,
    clearInterval,
    console,
  });

  view.sessionId = "sess-switch-vid";
  view.workoutMode = "ai";
  view.isWorkingOut = true;
  view.videoSourceType = "file";
  view.exerciseList = [{ id: "squat", name: "Squat thể dục", sets: 2, reps: 5 }];
  view.currentExerciseIdx = 0;
  view.exerciseId = "squat";
  view.exerciseName = "Squat thể dục";
  view.targetReps = 5;
  view.totalSets = 2;
  view.currentSet = 1;
  view.videoEl = fakeVideo;
  view.canvasEl = { width: 0, height: 0, style: {} };
  view.ctx = { clearRect() {} };

  view.startFrameAnalysisLoop(0);
  await new Promise((r) => setTimeout(r, 15));
  // Simulate a stale result sitting on detector.latestResult from Video 1
  workerInstance.onmessage({ data: { type: "result", id: 9, capturedAt: 50, landmarks: squatPose(1.0), delegate: "GPU", inferMs: 10 } });

  await view.loadVideoFile({ name: "video2.mp4" });
  assert.equal(switchCalls, 1);
  assert.equal(view.currentState, "STATE_UP");
  assert.equal(sentAngles.includes(null), false);

  // First RAF tick must NOT process stale id=9 from Video 1
  const runNextRaf = () => {
    const first = rafCallbacks.entries().next();
    if (!first.done) {
      rafCallbacks.delete(first.value[0]);
      first.value[1]();
    }
  };
  const beforeCalls = sentAngles.length;
  runNextRaf();
  await new Promise((r) => setTimeout(r, 5));
  assert.equal(sentAngles.length, beforeCalls);

  // New result from Video 2 (bottom then up) immediately counts Rep 1 without waiting for a prior upright frame
  now = 250;
  workerInstance.onmessage({ data: { type: "result", id: 10, capturedAt: 200, landmarks: squatPose(1.0), delegate: "CPU", inferMs: 10 } });
  runNextRaf();
  now = 450;
  workerInstance.onmessage({ data: { type: "result", id: 11, capturedAt: 400, landmarks: squatPose(0.0), delegate: "CPU", inferMs: 10 } });
  runNextRaf();
  assert.equal(view.repCount, 1);
});
