import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";
import {runInNewContext} from "node:vm";

function workoutView({voices = [], sendAngle, sessionApi = {}, timers = {}} = {}) {
  const speech = [], cues = [], calls = [];
  const voice = {
    enabled: true,
    receive(event) { cues.push(event); },
    stop() { calls.push("stop"); },
  };
  const source = readFileSync(new URL("../frontend/js/views/workout.js", import.meta.url), "utf8")
    .replace(/import\.meta\.url/g, '"http://localhost/js/views/workout.js"')
    .replace(/^import .*;\r?$/gm, "").replace("export const WorkoutView", "const WorkoutView");
  const view = runInNewContext(source + "\nWorkoutView", {
    API: {session: {sendAngle, ...sessionApi}},
    Toast: {success() {}, error() {}, info() {}},
    setTimeout,
    setInterval,
    clearTimeout,
    clearInterval,
    ...timers,
    structuredClone,
    document: {getElementById: () => null},
    window: {speechSynthesis: {
      getVoices: () => voices,
      cancel() { calls.push("cancel"); },
      speak(utterance) { speech.push(utterance); },
    }},
    SpeechSynthesisUtterance: class { constructor(text) { this.text = text; } },
  });
  view.voiceCoach = voice;
  return {view, speech, cues, calls};
}

test("SPA never uses the default browser voice when Vietnamese is unavailable", () => {
  const voices = [{lang: "en-US", default: true}];
  const {view, speech, cues, calls} = workoutView({voices});
  view.speak("Bắt đầu!");
  assert.equal(speech.length, 0);
  const vietnamese = {lang: "vi-VN"};
  voices.push(vietnamese);
  view.speak("Bắt đầu!");
  assert.equal(speech[0].voice, vietnamese);

  const rep = {kind: "rep", count: 2};
  view.playVoiceEvent(rep);
  assert.deepEqual(cues, [rep]);
  assert.deepEqual(calls, ["cancel"]);
});

test("SPA starts each set with the new set number and ignores feedback from the previous set", async () => {
  const requests = [];
  const {view, cues} = workoutView({
    sendAngle: (...args) => new Promise(resolve => requests.push({args, resolve})),
  });
  Object.assign(view, {
    isWorkingOut: true, sessionId: "test-session", currentSet: 1, totalSets: 2,
    updateHUDDisplay() {}, updateSetsDisplay() {}, renderUpNextListUI() {},
    startRestTimer() { this.isResting = true; },
  });
  view.dispatchAngleToFSM(170, 0);
  assert.equal(requests[0].args[4], 1);
  view.completeCurrentSet();
  assert.equal(view.currentSet, 2);
  assert.equal(view.dispatchAngleToFSM(170, 50), false);
  requests[0].resolve({rep_count: 12, voice_event: {kind: "rep", count: 12}});
  await view.poseRequest;
  assert.equal(view.repCount, 0);
  assert.equal(cues.length, 0);

  view.finishRestPeriod();
  await view.poseRequest;
  view.dispatchAngleToFSM(170, 100);
  assert.equal(requests[1].args[4], 2);
  requests[1].resolve({rep_count: 0});
  await view.poseRequest;
});

test("SPA plays a shallow-squat event without a counted rep and ignores an old response after pausing", async () => {
  let finish;
  const {view, cues, calls} = workoutView({sendAngle: () => new Promise(resolve => { finish = resolve; })});
  view.isWorkingOut = true;
  view.sessionId = "test-session";
  view.updateHUDDisplay = () => {};
  const event = {kind: "shallow_squat"};
  assert.ok(view.dispatchAngleToFSM(165, 123));
  finish({rep_count: 0, rep_incremented: false, voice_event: event});
  await view.poseRequest;
  assert.equal(cues.length, 1);
  assert.equal(cues[0].kind, event.kind);
  assert.equal(cues[0].captured_at, 123);

  assert.ok(view.dispatchAngleToFSM(165, 200));
  const old = view.poseRequest;
  view.isWorkingOut = false;
  view.resetPoseFeedback();
  finish({rep_count: 1, rep_incremented: true, voice_event: {kind: "rep", count: 1}});
  await old;
  await new Promise(resolve => setImmediate(resolve));
  finish({rep_count: 1, state: "WAITING_FOR_UP"});
  await view.poseRequest;
  assert.equal(view.repCount, 1);
  assert.equal(cues.length, 1);
  assert.deepEqual(calls, ["stop"]);
});

test("SPA stops audio once when tracking is lost so later camera guidance can finish", async () => {
  let trackingLost = true;
  const {view, calls} = workoutView({sendAngle: async () => ({rep_count: 0, tracking_lost: trackingLost})});
  view.isWorkingOut = true;
  view.sessionId = "test-session";
  view.updateHUDDisplay = () => {};
  for (let frame = 0; frame < 3; frame++) {
    view.dispatchAngleToFSM(null, frame);
    await view.poseRequest;
  }
  assert.deepEqual(calls, ["stop"]);
  trackingLost = false;
  view.dispatchAngleToFSM(165, 4);
  await view.poseRequest;
  trackingLost = true;
  view.dispatchAngleToFSM(null, 5);
  await view.poseRequest;
  assert.deepEqual(calls, ["stop", "stop"]);
});

test("AI and manual modes keep independent sessions and counters with the mic enabled", async () => {
  const pauses = [], micStates = [];
  const {view} = workoutView({sessionApi: {
    start: async (...args) => ({session_id: args[6].mode + "-session"}),
    setPaused: async (id, paused) => {
      pauses.push([id, paused]);
      return {current_set: 1, exercise_index: 0, rep_count: 6};
    },
  }});
  Object.assign(view, {
    sessionId: "ai-session", repCount: 6, currentSet: 1, isWorkingOut: true,
    voiceCommands: {setBlocked(message) { micStates.push(message); }, stop() { micStates.push("off"); }},
    stopVideoSource() { this.videoSourceType = "none"; },
    updateSetsDisplay() {}, renderUpNextListUI() {},
  });
  assert.equal(view.changeManualReps(1), false);
  assert.equal(view.repCount, 6);
  assert.equal(await view.selectWorkoutMode("manual"), true);
  assert.equal(view.sessionId, "manual-session");
  assert.equal(view.repCount, 0);
  view.isWorkingOut = true;
  assert.ok(view.changeManualReps(1));
  assert.equal(view.dispatchAngleToFSM(170, 0), false);
  assert.equal(view.repCount, 1);
  assert.equal(await view.selectWorkoutMode("ai"), true);
  assert.equal(view.sessionId, "ai-session");
  assert.equal(view.repCount, 6);
  assert.equal(await view.selectWorkoutMode("manual"), true);
  assert.equal(view.sessionId, "manual-session");
  assert.equal(view.repCount, 1);
  assert.deepEqual(pauses, [["ai-session", true], ["manual-session", true], ["ai-session", true]]);
  assert.deepEqual(micStates, Array.from({length: 3}, () => ["Đang cập nhật buổi tập…", ""]).flat());
});

test("AI needs a visible in-frame joint chain even during the warning delay", () => {
  const {view} = workoutView();
  const pose = Array(33).fill(null);
  pose[23] = {x: 0.5, y: 0.3, visibility: 0.95};
  pose[25] = {x: 0.5, y: 0.5, visibility: 0.95};
  pose[27] = {x: 0.5, y: 0.7, visibility: 0.95};
  assert.equal(view.measureTrackedAngle(pose, 640, 480, false), 180);
  pose[25].visibility = 0.4;
  assert.equal(view.measureTrackedAngle(pose, 640, 480, false), null);
  pose[25].visibility = 0.95;
  pose[27].y = 1.1;
  assert.equal(view.measureTrackedAngle(pose, 640, 480, false), null);
});

test("measureTrackedAngle picks the higher-visibility camera-facing arm for upper-body exercises", () => {
  const {view} = workoutView();
  const pose = Array(33).fill(null);
  // Left arm partially occluded (~110 deg, min visibility 0.62)
  pose[11] = {x: 0.4, y: 0.3, visibility: 0.65};
  pose[13] = {x: 0.4, y: 0.5, visibility: 0.62};
  pose[15] = {x: 0.58, y: 0.43, visibility: 0.64};
  // Right arm clearly facing camera (~180 deg, min visibility 0.96)
  pose[12] = {x: 0.6, y: 0.3, visibility: 0.98};
  pose[14] = {x: 0.6, y: 0.5, visibility: 0.96};
  pose[16] = {x: 0.6, y: 0.7, visibility: 0.97};

  const picked = view.measureTrackedAngle(pose, 640, 480, true);
  assert.ok(picked !== null && picked > 175);
});

test("AI completion preview uses the server total across sets", async () => {
  const {view} = workoutView({sessionApi: {
    summary: async () => ({total_reps: 24}),
  }});
  Object.assign(view, {
    sessionId: "ai-session", repCount: 12,
    leave: async () => true,
    openRPEEvaluationModal(reps) { this.previewReps = reps; },
  });
  await view.finishWorkout();
  assert.equal(view.previewReps, 24);
});

test("HUD starts, pauses and resumes a rest countdown without losing reps or restarting the timer", async () => {
  const intervals = new Map(), pauses = [];
  let timerId = 0;
  const {view} = workoutView({
    timers: {
      setInterval(callback) { intervals.set(++timerId, callback); return timerId; },
      clearInterval(id) { intervals.delete(id); },
    },
    sessionApi: {
      async setPaused(_id, paused) {
        pauses.push(paused);
        return {current_set: 1, exercise_index: 0, rep_count: 6};
      },
    },
  });
  Object.assign(view, {
    sessionId: "ai-session", repCount: 6, currentSet: 1,
    updateSetsDisplay() {},
  });
  assert.ok(await view.runWorkoutAction("start"));
  assert.ok(await view.runWorkoutAction("rest"));
  const restTimer = view.restTimerInterval;
  intervals.get(restTimer)();
  assert.equal(view.restRemainingSec, 59);
  assert.equal(await view.runWorkoutAction("rest"), false);
  assert.equal(view.restTimerInterval, restTimer);
  assert.equal(view.repCount, 6);

  assert.ok(await view.runWorkoutAction("pause"));
  assert.equal(intervals.has(restTimer), false);
  assert.equal(view.restRemainingSec, 59);
  assert.equal(view.isResting, true);
  assert.ok(await view.runWorkoutAction("start"));
  assert.equal(view.restRemainingSec, 59);
  assert.equal(view.restDurationSec, 60);
  intervals.get(view.restTimerInterval)();
  assert.equal(view.restRemainingSec, 58);
  assert.equal(view.repCount, 6);
  assert.deepEqual(pauses, [false, true, false]);
});

test("HUD next uses the exercise switch and preserves an active rest at the last exercise", async () => {
  const calls = [];
  const {view} = workoutView({sessionApi: {
    async switchExercise(...args) {
      calls.push(args);
      return {rep_count: 0};
    },
  }});
  Object.assign(view, {
    sessionId: "ai-session", isWorkingOut: true, isResting: true,
    onRestFinishCallback() { throw new Error("Canceled rest callback ran"); },
    exerciseList: [{id: "squat"}, {id: "push_up", name: "Chống đẩy", sets: 2, reps: 8, rest_sec: 45}],
    updateSetsDisplay() {}, renderUpNextListUI() {},
  });
  assert.ok(await view.runWorkoutAction("next"));
  assert.equal(view.currentExerciseIdx, 1);
  assert.equal(view.currentSet, 1);
  assert.equal(view.exerciseId, "push_up");
  assert.equal(view.restDurationSec, 45);
  assert.equal(view.isResting, false);
  assert.equal(view.onRestFinishCallback, null);
  assert.deepEqual(calls, [["ai-session", "push_up", "Chống đẩy", 8, 1, 2, 1]]);
  view.isResting = true;
  view.restRemainingSec = 30;
  assert.equal(await view.runWorkoutAction("next"), false);
  assert.equal(view.isResting, true);
  assert.equal(view.restRemainingSec, 30);
  assert.equal(calls.length, 1);
});

test("HUD blocks speech recognition through browser TTS and releases the mic on leave", async () => {
  const blocks = [];
  const {view, speech} = workoutView({voices: [{lang: "vi-VN"}]});
  Object.assign(view, {
    voiceCommands: {setBlocked(message) { blocks.push(message); }, stop() { blocks.push("off"); }},
    stopVideoSource() {},
  });
  view.speak("Nghỉ giữa hiệp.");
  assert.match(blocks.at(-1), /phát xong/);
  speech[0].onend();
  assert.equal(blocks.at(-1), "");
  await view.leave();
  assert.equal(blocks.at(-1), "off");
});

test("Voice command start skips active rest immediately and HUD answers 1-1 hands-free queries", async () => {
  const intervals = new Map();
  let timerId = 0;
  const {view, speech} = workoutView({
    voices: [{lang: "vi-VN"}],
    timers: {
      setInterval(callback) { intervals.set(++timerId, callback); return timerId; },
      clearInterval(id) { intervals.delete(id); },
    },
    sessionApi: {
      async setPaused() { return {current_set: 1, exercise_index: 0, rep_count: 5}; },
      async switchExercise() { return {rep_count: 0}; },
    },
  });
  // Simulated hands-free state: Khẩu lệnh ON, HLV Giọng nói OFF
  view.voiceCoach.enabled = false;
  view.voiceCommands = {enabled: true, setBlocked() {}, stop() {}};
  Object.assign(view, {
    sessionId: "ai-session",
    isWorkingOut: true,
    repCount: 5,
    targetReps: 12,
    currentSet: 1,
    totalSets: 3,
    exerciseId: "squat",
    exerciseName: "Squat thể dục",
    exerciseList: [
      {id: "squat", name: "Squat thể dục", sets: 3, reps: 12, rest_sec: 60, substitute: "Squat chạm ghế", substitute_id: "chair_squat", form_tip: "Giữ lưng thẳng."},
      {id: "push_up", name: "Hít đất chuẩn", sets: 3, reps: 10, rest_sec: 60},
    ],
    updateSetsDisplay() {},
    renderUpNextListUI() {},
  });

  // Start rest, adjust +15s / -15s by voice, then say "start" while resting -> skips rest immediately!
  assert.equal(await view.runWorkoutAction("rest", true), true);
  assert.equal(view.isResting, true);
  speech.at(-1)?.onend?.();

  assert.equal(await view.runWorkoutAction("rest_more", true), true);
  assert.equal(view.restRemainingSec, 75);
  speech.at(-1)?.onend?.();

  assert.equal(await view.runWorkoutAction("rest_less", true), true);
  assert.equal(view.restRemainingSec, 60);
  speech.at(-1)?.onend?.();

  assert.equal(await view.runWorkoutAction("start", true), true);
  assert.equal(view.isResting, false);
  assert.equal(intervals.size, 0);
  speech.at(-1)?.onend?.();

  // Conversational 1-1 queries reply visually + via spoken Vietnamese TTS
  const statusReply = view.handleVoiceQuery("status");
  assert.match(statusReply, /5 trên 12 reps/);
  speech.at(-1)?.onend?.();

  const nextReply = view.handleVoiceQuery("next_info");
  assert.match(nextReply, /Hít đất chuẩn/);
  speech.at(-1)?.onend?.();

  const formReply = view.handleVoiceQuery("form_tip");
  assert.match(formReply, /Giữ lưng thẳng/);
  speech.at(-1)?.onend?.();

  // prev & swap by voice
  assert.equal(await view.runWorkoutAction("next", true), true);
  assert.equal(view.currentExerciseIdx, 1);
  speech.at(-1)?.onend?.();
  assert.equal(await view.runWorkoutAction("prev", true), true);
  assert.equal(view.currentExerciseIdx, 0);
  speech.at(-1)?.onend?.();
  assert.equal(await view.runWorkoutAction("swap", true), true);
  assert.equal(view.exerciseId, "chair_squat");
  speech.at(-1)?.onend?.();
});

test("Voice transcript falls back to 1-1 AI coach for natural questions, toggles voiceCoach, and chimes without English TTS", async () => {
  const chats = [];
  let oscCreated = 0;
  const source = readFileSync(new URL("../frontend/js/views/workout.js", import.meta.url), "utf8")
    .replace(/import\.meta\.url/g, '"http://localhost/js/views/workout.js"')
    .replace(/^import .*;\r?$/gm, "").replace("export const WorkoutView", "const WorkoutView");
  const speech = [];
  const fakeAudioCtx = {
    state: "running",
    currentTime: 0,
    destination: {},
    createOscillator() {
      oscCreated++;
      return {
        type: "sine",
        frequency: {setValueAtTime() {}},
        connect() {},
        start() {},
        stop() {},
        disconnect() {},
        set onended(fn) { this._onended = fn; },
      };
    },
    createGain() {
      return {
        gain: {setValueAtTime() {}, exponentialRampToValueAtTime() {}},
        connect() { return this; },
        disconnect() {},
      };
    },
  };
  const view = runInNewContext(source + "\nWorkoutView", {
    API: {
      session: {},
      capybara: {
        chat: async (msg) => {
          chats.push(msg);
          return {reply: "**Giữ gối** thẳng hàng với mũi chân và hít sâu trước khi xuống!"};
        },
      },
    },
    Toast: {success() {}, error() {}, info() {}},
    setTimeout,
    clearTimeout,
    setInterval,
    clearInterval,
    structuredClone,
    document: {getElementById: () => null},
    window: {
      AudioContext: class { constructor() { return fakeAudioCtx; } },
      speechSynthesis: {
        getVoices: () => [{lang: "en-US", default: true}],
        cancel() {},
        speak(u) { speech.push(u); },
      },
    },
    SpeechSynthesisUtterance: class { constructor(text) { this.text = text; } },
  });

  let coachEnabled = false;
  view.voiceCoach = {
    enabled: false,
    supported: true,
    toggle() { coachEnabled = !coachEnabled; this.enabled = coachEnabled; },
    stop() {},
  };
  view.voiceCommands = {enabled: true, setBlocked() {}, stop() {}};
  view.exerciseName = "Squat thể dục";
  view.currentSet = 2;
  view.totalSets = 3;
  view.repCount = 4;
  view.targetReps = 12;

  assert.equal(await view.runWorkoutAction("voice_on", true), true);
  assert.equal(coachEnabled, true);
  assert.equal(await view.runWorkoutAction("voice_off", true), true);
  assert.equal(coachEnabled, false);

  // Conversational question asks AI coach, cleans reply, never falls back to en-US TTS, plays chime instead
  const reply = await view.askHudVoiceCoach("Mình hơi mỏi gối thì chỉnh tư thế sao?");
  assert.equal(chats.length, 1);
  assert.match(chats[0], /Squat thể dục, hiệp 2\/3, 4\/12 reps/);
  assert.equal(reply, "Giữ gối thẳng hàng với mũi chân và hít sâu trước khi xuống!");
  assert.equal(speech.length, 0);
  assert.ok(oscCreated >= 2);
});

test("HUD voice bar renders separated heard/reply blocks cleanly and never chops coach replies mid-word", async () => {
  const nodes = new Map([
    ["hud-voice-bar-status", {textContent: ""}],
    ["btn-hud-voice-clear", {hidden: true}],
    ["hud-voice-live-text", {innerHTML: "", textContent: ""}],
    ["voice-commands-feedback", {textContent: ""}],
  ]);
  const source = readFileSync(new URL("../frontend/js/views/workout.js", import.meta.url), "utf8")
    .replace(/import\.meta\.url/g, '"http://localhost/js/views/workout.js"')
    .replace(/^import .*;\r?$/gm, "").replace("export const WorkoutView", "const WorkoutView");
  const longText = "Squat thể dục: Đứng hai chân rộng bằng vai. Đẩy hông ra sau, gập gối trong biên độ thoải mái. Tránh lỗi: Đầu gối chụm vào trong hoặc gót chân nhấc khỏi sàn. Lưu ý an toàn: Dừng tập nếu đau, chóng mặt hoặc mất kiểm soát chuyển động. Chọn mức tạ nhẹ hơn.";
  const view = runInNewContext(source + "\nWorkoutView", {
    API: {session: {}, capybara: {chat: async () => ({reply: longText})}},
    Toast: {success() {}, error() {}, info() {}},
    setTimeout,
    clearTimeout,
    document: {getElementById: id => nodes.get(id) || null},
    window: {speechSynthesis: {getVoices: () => [], cancel() {}, speak() {}}},
    SpeechSynthesisUtterance: class {},
  });
  view.voiceCommands = {supported: true, enabled: true};
  view.voiceLastTranscript = "bài tiếp theo";
  const reply = await view.askHudVoiceCoach("Hỏi kỹ thuật squat");
  assert.ok(reply.length <= 220);
  assert.match(reply, /[.!?…]$/);
  assert.ok(!reply.endsWith("Chọn mức"));
  assert.equal(nodes.get("btn-hud-voice-clear").hidden, false);
  const liveHtml = nodes.get("hud-voice-live-text").innerHTML;
  assert.match(liveHtml, /hud-voice-heard-row/);
  assert.match(liveHtml, /hud-voice-reply-row/);
});

test("SPA caps rep count at targetReps, prevents rep 6, and completes set on resume after pause", async () => {
  const sendCalls = [];
  const restCalls = [];
  const {view} = workoutView({
    sendAngle: async (...args) => {
      sendCalls.push(args);
      return {rep_count: 5, rep_incremented: true, set_target_reached: true, angle: 150, state: "STATE_UP", depth_pct: 0};
    },
    sessionApi: {
      setPaused: async () => ({current_set: 1, exercise_index: 0, rep_count: 5}),
    },
  });
  Object.assign(view, {
    isWorkingOut: true,
    sessionId: "cap-sess",
    exerciseId: "push_up",
    exerciseName: "Hít đất chuẩn",
    targetReps: 5,
    currentSet: 1,
    totalSets: 3,
    repCount: 4,
    updateHUDDisplay() {},
    updateSetsDisplay() {},
    renderUpNextListUI() {},
    renderManualBulkList() {},
    startRestTimer(sec, info) {
      this.isResting = true;
      restCalls.push({sec, info});
    },
  });

  assert.equal(view.dispatchAngleToFSM(150, 100, "elbow"), true);
  await view.poseRequest;
  assert.equal(view.repCount, 5);
  assert.equal(view.setCompletionPending, true);

  // Attempt to dispatch a 6th rep while pending -> strictly blocked
  assert.equal(view.dispatchAngleToFSM(95, 200, "elbow"), false);
  assert.equal(sendCalls.length, 1);

  // User pauses during the 500ms settle window -> resuming completes set immediately instead of allowing rep 6
  await view.pauseWorkout();
  clearTimeout(view.setCompletionTimer);
  view.setCompletionTimer = null;
  await view.startWorkout();
  clearInterval(view.sessionTimerInterval);
  view.sessionTimerInterval = null;
  assert.equal(restCalls.length, 1);
  assert.equal(view.currentSet, 2);
  assert.equal(view.setCompletionPending, false);
});

test("measureTrackedAngle rejects upright standing posture for floor push-ups while accepting horizontal push-ups and wall push-ups", () => {
  const {view} = workoutView();

  // Upright standing person waving / bending arm in front of camera
  const standingPose = Array(33).fill(null);
  standingPose[11] = {x: 0.45, y: 0.22, visibility: 0.95, presence: 0.95};
  standingPose[12] = {x: 0.55, y: 0.22, visibility: 0.95, presence: 0.95};
  standingPose[13] = {x: 0.43, y: 0.34, visibility: 0.95, presence: 0.95};
  standingPose[14] = {x: 0.57, y: 0.34, visibility: 0.95, presence: 0.95};
  standingPose[15] = {x: 0.46, y: 0.24, visibility: 0.95, presence: 0.95};
  standingPose[16] = {x: 0.58, y: 0.25, visibility: 0.95, presence: 0.95};
  standingPose[23] = {x: 0.46, y: 0.52, visibility: 0.95, presence: 0.95};
  standingPose[24] = {x: 0.54, y: 0.52, visibility: 0.95, presence: 0.95};
  standingPose[25] = {x: 0.46, y: 0.72, visibility: 0.95, presence: 0.95};
  standingPose[26] = {x: 0.54, y: 0.72, visibility: 0.95, presence: 0.95};
  standingPose[27] = {x: 0.46, y: 0.90, visibility: 0.95, presence: 0.95};
  standingPose[28] = {x: 0.54, y: 0.90, visibility: 0.95, presence: 0.95};

  assert.equal(view.measureTrackedAngle(standingPose, 640, 480, true, "push_up"), null);
  assert.equal(view.postureGateBlocked, true);

  // Wall push-up IS upright -> still tracks elbow angle
  const wallAngle = view.measureTrackedAngle(standingPose, 640, 480, true, "wall_push_up");
  assert.ok(Number.isFinite(wallAngle));
  assert.equal(view.postureGateBlocked, false);

  // Horizontal push-up pose -> tracks elbow angle cleanly
  const pushupPose = Array(33).fill(null);
  pushupPose[11] = {x: 0.62, y: 0.58, visibility: 0.95, presence: 0.95};
  pushupPose[13] = {x: 0.66, y: 0.68, visibility: 0.95, presence: 0.95};
  pushupPose[15] = {x: 0.62, y: 0.78, visibility: 0.95, presence: 0.95};
  pushupPose[23] = {x: 0.36, y: 0.56, visibility: 0.95, presence: 0.95};
  pushupPose[27] = {x: 0.14, y: 0.64, visibility: 0.95, presence: 0.95};

  const pushAngle = view.measureTrackedAngle(pushupPose, 640, 480, true, "push_up");
  assert.ok(Number.isFinite(pushAngle) && pushAngle < 140);
  assert.equal(view.postureGateBlocked, false);
});

test("Set completion, rest timer, manual rest action, and exercise switching never get stuck at old 5/5 reps", async () => {
  const switchCalls = [];
  const restCalls = [];
  let playCalls = 0;
  let resolveSwitchPromise = null;
  const {view} = workoutView({
    sessionApi: {
      async switchExercise(...args) {
        switchCalls.push(args);
        if (resolveSwitchPromise) {
          return new Promise(resolve => { resolveSwitchPromise = () => resolve({rep_count: 0}); });
        }
        return {rep_count: 0};
      },
    },
  });
  Object.assign(view, {
    sessionId: "pushup-sets-sess",
    workoutMode: "ai",
    isWorkingOut: true,
    exerciseList: [
      {id: "push_up", name: "Hít đất chuẩn", sets: 2, reps: 5, rest_sec: 60},
      {id: "squat", name: "Squat thể dục", sets: 2, reps: 5, rest_sec: 45},
    ],
    currentExerciseIdx: 0,
    exerciseId: "push_up",
    exerciseName: "Hít đất chuẩn",
    currentSet: 1,
    totalSets: 2,
    targetReps: 5,
    restDurationSec: 60,
    repCount: 5,
    setCompletionPending: true,
    updateHUDDisplay() {},
    updateSetsDisplay() {},
    renderUpNextListUI() {},
    renderManualBulkList() {},
    startRestTimer(sec, info, cb) {
      this.isResting = true;
      this.onRestFinishCallback = cb || null;
      restCalls.push({sec, info, hasCb: Boolean(cb)});
    },
  });

  // 1. Manual "rest" button/voice when set reached 5/5 completes the set -> Set 2, 0 reps
  assert.equal(await view.runWorkoutAction("rest", true), true);
  assert.equal(view.currentSet, 2);
  assert.equal(view.repCount, 0);
  assert.equal(view.setCompletionPending, false);
  assert.equal(view.isResting, true);
  view.finishRestPeriod();
  assert.equal(view.isResting, false);
  assert.equal(view.currentSet, 2);
  assert.equal(view.repCount, 0);

  // 2. Jumping away (e.g. Squat) and returning to Push-up resumes Set 2/2 (NOT Set 1 with old 5/5)
  assert.equal(await view.jumpToExercise(1), true);
  assert.equal(view.currentExerciseIdx, 1);
  assert.equal(view.currentSet, 1);
  assert.equal(await view.jumpToExercise(0), true);
  assert.equal(view.currentExerciseIdx, 0);
  assert.equal(view.currentSet, 2);
  assert.equal(view.repCount, 0);
  assert.equal(switchCalls.at(-1)[4], 2);

  // 3. Safety guard: exiting bare rest while setCompletionPending / 5/5 advances without restarting rest
  view.currentSet = 1;
  view.repCount = 5;
  view.setCompletionPending = true;
  view.isResting = true;
  view.onRestFinishCallback = null;
  view.finishRestPeriod();
  assert.equal(view.isResting, false);
  assert.equal(view.currentSet, 2);
  assert.equal(view.repCount, 0);

  // 4. Last set (2/2) completion + finishRestPeriod awaits switchExercise BEFORE resuming video playback
  view.currentSet = 2;
  view.repCount = 5;
  view.videoSourceType = "file";
  view.videoEl = {paused: true, ended: false, play: () => { playCalls++; return Promise.resolve(); }};
  view.completeCurrentSet();
  assert.ok(view.completedExercises.has(0));
  assert.equal(typeof view.onRestFinishCallback, "function");
  view._videoPausedByRest = true;
  resolveSwitchPromise = () => {};
  view.finishRestPeriod();
  assert.equal(playCalls, 0);
  await new Promise(resolve => setImmediate(resolve));
  resolveSwitchPromise();
  await new Promise(resolve => setImmediate(resolve));
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(view.currentExerciseIdx, 1);
  assert.equal(view.exerciseId, "squat");
  assert.equal(view.currentSet, 1);
  assert.equal(view.repCount, 0);
  assert.equal(playCalls, 1);
});
