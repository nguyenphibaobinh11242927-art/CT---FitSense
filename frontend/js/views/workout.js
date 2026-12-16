/**
 * FitSense Live Workout HUD & AI Vision View
 * Full MediaPipe Pose Tracking (Skeleton & Joints), Live Joint Angles, Real Webcam & Video Upload
 */

import { API } from "../api.js?v=3.0.4";
import { Toast } from "../components/toast.js?v=3.0.2";
import { createVoiceCoach } from "/assets/webcam/voice_coach.mjs?v=voice-feedback-3";
import { createCameraPositionMonitor, POSITION_MESSAGES } from "../camera_position.mjs?v=3.0.1";
import { createVoiceCommands } from "../voice_commands.mjs?v=3.0.4";
import { createVideoExerciseSync, createShallowRepTracker, formatVideoTime } from "../video_exercise_sync.mjs?v=3.0.5";

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function trimCoachReply(raw, maxLen = 220) {
  const clean = String(raw || "")
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/[*_`#>]+/g, "")
    .replace(/\s+/g, " ")
    .trim();
  if (!clean || clean.length <= maxLen) return clean;
  const slice = clean.slice(0, maxLen);
  const sentenceMatch = slice.match(/^([\s\S]*[.!?])(?:\s|$)/);
  if (sentenceMatch && sentenceMatch[1].length >= Math.floor(maxLen * 0.55)) {
    return sentenceMatch[1].trim();
  }
  const wordEnd = slice.lastIndexOf(" ");
  const safeSlice = wordEnd >= Math.floor(maxLen * 0.5) ? slice.slice(0, wordEnd) : slice;
  return `${safeSlice.trim()}…`;
}

// Helper: Calculate joint angle in degrees from three 2D/3D points [0, 180]
function angleAt(a, b, c) {
  if (!a || !b || !c) return null;
  const ux = a.x - b.x, uy = a.y - b.y;
  const vx = c.x - b.x, vy = c.y - b.y;
  if ((!ux && !uy) || (!vx && !vy)) return null;
  return Math.atan2(Math.abs(ux * vy - uy * vx), ux * vx + uy * vy) * (180 / Math.PI);
}

function normalizeExerciseText(value) {
  return String(value ?? "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/đ/gi, "d")
    .trim()
    .toLowerCase()
    .replace(/[\s\-]+/g, "_");
}

function usesElbowAngle(exerciseId, exerciseName = "") {
  const combined = `${normalizeExerciseText(exerciseId)} ${normalizeExerciseText(exerciseName)}`;
  if (/calf_?raises?|nhon_?bap_?chan/.test(combined)) return false;
  return /push_?up|dip|pull|row|chin|arm|chest|press|hit_?dat|chong_?day|tricep|bicep|curl|(?:w_?|lateral_?|front_?|arm_?)raise|shoulder_?tap|gap_?tay|tay_?truoc|tay_?sau|ta_?don|ta_?tay|dumbbell|hammer|keo_?day|day_?nguc|nhun_?tay/.test(
    combined
  );
}

function isBicepsCurlExercise(exerciseId, exerciseName = "") {
  const combined = `${normalizeExerciseText(exerciseId)} ${normalizeExerciseText(exerciseName)}`;
  return /curl|bicep|gap_?tay|tay_?truoc|ta_?don|ta_?tay|hammer/.test(combined);
}

function getExerciseFsmThresholds(exerciseId, exerciseName = "") {
  if (usesElbowAngle(exerciseId, exerciseName)) {
    return { up: 140, down: 110, goingDown: 133, goingUp: 118 };
  }
  return { up: 152, down: 92, goingDown: 146, goingUp: 105 };
}

function computeDisplayDepthPct(angle, exerciseId, fsmState = "STATE_UP", exerciseName = "") {
  if (!Number.isFinite(angle) || fsmState === "WAITING_FOR_UP") return 0;
  const { up, down } = getExerciseFsmThresholds(exerciseId, exerciseName);
  if (angle <= down) return 100;
  return Math.max(0, Math.min(99, Math.floor(((up - angle) / Math.max(1, up - down)) * 100)));
}

function createLocalRepFsm(exerciseId, initialState = "STATE_UP", initialCount = 0, exerciseName = "") {
  const { up, down, goingDown, goingUp } = getExerciseFsmThresholds(exerciseId, exerciseName);
  const validStates = new Set([
    "STATE_UP", "WAITING_FOR_UP", "STATE_GOING_DOWN", "STATE_DOWN", "STATE_GOING_UP",
  ]);
  let state = validStates.has(initialState) ? initialState : "STATE_UP";
  let repCount = Number.isFinite(initialCount) ? Math.max(0, Math.floor(initialCount)) : 0;

  return {
    get state() { return state; },
    get repCount() { return repCount; },
    sync(nextState, nextCount) {
      if (validStates.has(nextState)) state = nextState;
      if (Number.isFinite(nextCount)) repCount = Math.max(0, Math.floor(nextCount));
    },
    update(angle) {
      let repIncremented = false;
      if (angle === null || angle === undefined || !Number.isFinite(angle)) {
        state = "WAITING_FOR_UP";
        return { rep_count: repCount, state, rep_incremented: false };
      }
      const clamped = Math.max(0, Math.min(180, Number(angle)));
      if (state === "WAITING_FOR_UP") {
        if (clamped >= up) state = "STATE_UP";
      } else if (state === "STATE_UP") {
        if (clamped <= down) state = "STATE_DOWN";
        else if (clamped < goingDown) state = "STATE_GOING_DOWN";
      } else if (state === "STATE_GOING_DOWN") {
        if (clamped <= down) state = "STATE_DOWN";
        else if (clamped >= up) state = "STATE_UP";
      } else if (state === "STATE_DOWN") {
        if (clamped >= up) {
          state = "STATE_UP";
          repCount += 1;
          repIncremented = true;
        } else if (clamped > goingUp) {
          state = "STATE_GOING_UP";
        }
      } else if (state === "STATE_GOING_UP") {
        if (clamped >= up) {
          state = "STATE_UP";
          repCount += 1;
          repIncremented = true;
        } else if (clamped <= down) {
          state = "STATE_DOWN";
        }
      }
      return { rep_count: repCount, state, rep_incremented: repIncremented };
    },
  };
}

function isFloorPushupExercise(exerciseId) {
  const id = (exerciseId || "").toLowerCase().trim();
  if (!id || /wall_?push|incline_?push|tuong|diem_tua|dip|curl|row|raise|pull/.test(id)) {
    return false;
  }
  return /(?:^|_)(?:standard_)?push_?up$|knee_push_?up|diamond_push_?up|hit_dat|chong_day/.test(id);
}

function isUprightStandingPose(pose, width = 640, height = 480) {
  if (!Array.isArray(pose) || pose.length < 25) return false;
  const pt = (idx) => {
    const p = pose[idx];
    if (!p || !Number.isFinite(p.x) || !Number.isFinite(p.y)) return null;
    if ((p.visibility ?? 1) < 0.45 || (p.presence ?? 1) < 0.45) return null;
    if (p.x < 0 || p.x > 1 || p.y < 0 || p.y > 1) return null;
    return { x: p.x * width, y: p.y * height };
  };
  const ls = pt(11);
  const rs = pt(12);
  const lh = pt(23);
  const rh = pt(24);
  const shoulder = ls && rs ? { x: (ls.x + rs.x) / 2, y: (ls.y + rs.y) / 2 } : (ls || rs);
  const hip = lh && rh ? { x: (lh.x + rh.x) / 2, y: (lh.y + rh.y) / 2 } : (lh || rh);
  if (!shoulder || !hip || hip.y <= shoulder.y) return false;

  const torsoDx = Math.abs(shoulder.x - hip.x);
  const torsoDy = hip.y - shoulder.y;
  const torsoAngleDeg = Math.atan2(torsoDy, Math.max(1e-3, torsoDx)) * (180 / Math.PI);
  const torsoHeightRatio = torsoDy / Math.max(1, height);
  if (torsoAngleDeg <= 52 || torsoHeightRatio <= 0.13) return false;

  const legCandidates = [pt(27), pt(28), pt(25), pt(26)].filter(Boolean);
  if (legCandidates.length > 0) {
    const lowest = legCandidates.reduce((best, cur) => (cur.y > best.y ? cur : best), legCandidates[0]);
    const bodyDx = Math.abs(shoulder.x - lowest.x);
    const bodyDy = lowest.y - shoulder.y;
    const bodyAngleDeg = Math.atan2(bodyDy, Math.max(1e-3, bodyDx)) * (180 / Math.PI);
    if (bodyDy <= 0 || bodyAngleDeg <= 48) return false;
  }
  return true;
}

// MediaPipe Pose Connections (33 standard landmark bones)
const POSE_BONES = [
  // Torso
  [11, 12], [11, 23], [12, 24], [23, 24],
  // Left arm
  [11, 13], [13, 15], [15, 17], [15, 19], [15, 21], [17, 19],
  // Right arm
  [12, 14], [14, 16], [16, 18], [16, 20], [16, 22], [18, 20],
  // Left leg
  [23, 25], [25, 27], [27, 29], [27, 31], [29, 31],
  // Right leg
  [24, 26], [26, 28], [28, 30], [28, 32], [30, 32],
  // Face outline
  [0, 1], [1, 2], [2, 3], [3, 7], [0, 4], [4, 5], [5, 6], [6, 8], [9, 10]
];

const ACTIVE_IDLE_TIMEOUT_MS = 120_000;
const ACTIVE_TIMER_MAX_TICK_GAP_MS = 5_000;

// SCRUM-19: Standard Default Session Exercises for Up Next List & Rest Timer
const DEFAULT_SESSION_EXERCISES = [
  {
    id: "squat",
    name: "Squat Thể dục (Bodyweight)",
    sets: 3,
    reps: 12,
    rest_sec: 60,
    primary_muscle: "Đùi trước & Mông",
    secondary_muscle: "Core",
    difficulty: "Beginner",
    substitute: "Wall Squat (Tựa tường)",
    substitute_id: "wall_squat",
    form_tip: "Giữ lưng thẳng, hạ đùi song song sàn, gối không chụm vào trong.",
  },
  {
    id: "push_up",
    name: "Chống đẩy (Push-up)",
    sets: 3,
    reps: 10,
    rest_sec: 60,
    primary_muscle: "Ngực & Tay sau",
    secondary_muscle: "Cơ vai",
    difficulty: "Beginner",
    substitute: "Knee Push-up (Chống đẩy quỳ gối)",
    substitute_id: "knee_push_up",
    form_tip: "Thân người tạo thành một đường thẳng, siết chặt cơ bụng và mông.",
  },
  {
    id: "plank",
    name: "Plank Tĩnh (Core Plank)",
    sets: 3,
    reps: 30,
    rest_sec: 45,
    primary_muscle: "Cơ bụng & Lõi (Core)",
    secondary_muscle: "Cơ vai",
    difficulty: "Beginner",
    substitute: "Knee Plank (Plank quỳ gối)",
    substitute_id: "knee_plank",
    form_tip: "Khuỷu tay vuông góc dưới vai, không võng thắt lưng hoặc nhô mông.",
  },
];

// Singleton detector & model bytes
let poseDetectorInstance = null;
let poseDetectorPromise = null;
let cachedModelBytes = null;

function setTextIfChanged(element, value) {
  if (element && element.textContent !== value) element.textContent = value;
}

function setStyleIfChanged(element, property, value) {
  if (element && element.style[property] !== value) element.style[property] = value;
}

function setClassNameIfChanged(element, value) {
  if (element && element.className !== value) element.className = value;
}

function isMobileDevice() {
  const nav = globalThis.navigator;
  return /Android|iPhone|iPad|iPod/i.test(nav?.userAgent || "") ||
    (nav?.platform === "MacIntel" && (nav.maxTouchPoints || 0) > 1);
}

function getCameraConstraints(mobile = isMobileDevice(), deviceId = "") {
  return {
    width: { ideal: 640, max: 640 },
    height: { ideal: 480, max: 480 },
    frameRate: mobile ? { ideal: 25, max: 30 } : { ideal: 30, max: 30 },
    ...(deviceId ? { deviceId: { exact: deviceId } } : mobile ? { facingMode: "user" } : {}),
  };
}

async function listCameraInputs(mediaDevices = globalThis.navigator?.mediaDevices) {
  try {
    const devices = await mediaDevices?.enumerateDevices?.();
    return (devices ?? []).filter(device => device.kind === "videoinput" && device.deviceId && device.deviceId !== "default");
  } catch {
    return [];
  }
}

function preferredCameraId(cameras, mobile = isMobileDevice()) {
  if (mobile) return "";
  return cameras.find(({label}) =>
    /\b(integrated|built[ -]?in|internal|facetime|laptop)\b/i.test(label) && !/\b(ir|infrared)\b/i.test(label),
  )?.deviceId ?? "";
}

function getPoseInferenceIntervalMs(mobile = isMobileDevice()) {
  return mobile ? Math.ceil(1000 / 15) : 50;
}

async function loadModelBuffer() {
  if (cachedModelBytes) return cachedModelBytes;
  try {
    const res = await fetch("/models/pose_landmarker_lite.task");
    if (res.ok) {
      cachedModelBytes = new Uint8Array(await res.arrayBuffer());
      return cachedModelBytes;
    }
  } catch (e) {
    console.debug("Direct model task fetch fallback to API:", e);
  }

  try {
    const apiRes = await API.session.model();
    if (apiRes && apiRes.model) {
      cachedModelBytes = Uint8Array.from(atob(apiRes.model), (c) => c.charCodeAt(0));
      return cachedModelBytes;
    }
  } catch (e2) {
    console.error("Base64 model fetch failed:", e2);
  }
  return null;
}

async function createWorkerDetector(modelBytes, { preferCPU = Boolean(WorkoutView?._preferCpuDetector) } = {}) {
  const worker = new Worker(
    new URL("../workers/pose_landmarker.worker.js?v=3.0.10", import.meta.url),
    { type: "module", name: "fitsense-pose-landmarker" }
  );
  const modelBuffer = modelBytes.slice().buffer;
  const wasmUrl = new URL("/assets/webcam/vendor/mediapipe/wasm", window.location.origin).href;
  const forceCPU = isMobileDevice();

  return new Promise((resolve, reject) => {
    let settled = false;
    const initTimer = setTimeout(() => {
      if (settled) return;
      settled = true;
      worker.terminate();
      reject(new Error("Pose worker initialization timed out."));
    }, 45000);
    const detector = {
      kind: "worker",
      worker,
      delegate: null,
      pending: false,
      latestResult: null,
      onResult: null,
      nextFrameId: 0,
      lastInferMs: 0,
      lastResultAt: 0,
      preferCpuSent: false,
      preferCpuResolvers: [],
      failed: false,
      preferCPU: () => {
        if (detector.failed || detector.delegate === "CPU") {
          return Promise.resolve(detector.delegate);
        }
        if (!detector.preferCpuSent) {
          detector.preferCpuSent = true;
          try {
            worker.postMessage({ type: "prefer-cpu" });
          } catch {
            return Promise.resolve(detector.delegate);
          }
        }
        return new Promise((resolve) => {
          const done = () => {
            clearTimeout(timer);
            resolve(detector.delegate);
          };
          const timer = setTimeout(() => {
            detector.preferCpuResolvers = detector.preferCpuResolvers.filter((fn) => fn !== done);
            done();
          }, 450);
          detector.preferCpuResolvers.push(done);
        });
      },
      preferGPU: () => {
        if (detector.failed || isMobileDevice() || detector.delegate !== "CPU") return;
        detector.preferCpuSent = false;
        try {
          worker.postMessage({ type: "prefer-gpu" });
        } catch {}
      },
      fallback: (reason) => {
        if (detector.failed) return;
        detector.failed = true;
        detector.pending = false;
        worker.terminate();
        console.error("Pose worker failed; disabling AI inference to keep the UI responsive:", reason);
        if (poseDetectorInstance === detector) {
          poseDetectorInstance = null;
          poseDetectorPromise = null;
        }
        const status = document.getElementById("tech-ai-status");
        const message = "AI Pose Worker gặp lỗi. Camera vẫn hoạt động; hãy chuyển sang chế độ tập thủ công.";
        if (status && status.textContent !== message) status.textContent = message;
      },
    };

    worker.onmessage = ({ data }) => {
      if (data?.type === "ready" && !settled) {
        settled = true;
        detector.delegate = data.delegate || null;
        clearTimeout(initTimer);
        resolve(detector);
      } else if (data?.type === "error" && !settled) {
        settled = true;
        clearTimeout(initTimer);
        worker.terminate();
        reject(new Error(data.message || "Pose worker initialization failed."));
      } else if (data?.type === "delegate-change") {
        detector.delegate = data.delegate || detector.delegate;
        if (detector.delegate === "CPU" && detector.preferCpuResolvers.length > 0) {
          const resolvers = detector.preferCpuResolvers.splice(0);
          resolvers.forEach((fn) => fn());
        }
      } else if (data?.type === "result") {
        detector.pending = false;
        detector.lastResultAt = performance.now();
        if (Number.isFinite(data.inferMs)) detector.lastInferMs = data.inferMs;
        if (data.delegate) detector.delegate = data.delegate;
        if (!data.skipped) {
          detector.latestResult = {
            id: data.id,
            capturedAt: Number.isFinite(data.capturedAt) ? data.capturedAt : detector.lastResultAt,
            landmarks: data.landmarks,
          };
          detector.onResult?.(detector.latestResult);
        }
      } else if (data?.type === "frame-error") {
        void detector.fallback(new Error(data.message || "Pose worker inference failed."));
      }
    };
    worker.onerror = (event) => {
      event.preventDefault?.();
      if (!settled) {
        settled = true;
        clearTimeout(initTimer);
        worker.terminate();
        reject(new Error(event.message || "Could not start the pose worker."));
      } else {
        void detector.fallback(new Error(event.message || "Pose worker crashed."));
      }
    };

    try {
      worker.postMessage({ type: "init", modelBuffer, wasmUrl, forceCPU, preferCPU }, [modelBuffer]);
    } catch (error) {
      settled = true;
      clearTimeout(initTimer);
      worker.terminate();
      reject(error);
    }
  });
}

async function getPoseDetector() {
  if (poseDetectorInstance) return poseDetectorInstance;
  if (poseDetectorPromise) return poseDetectorPromise;

  poseDetectorPromise = (async () => {
    if (typeof Worker !== "function" ||
        typeof createImageBitmap !== "function" ||
        typeof OffscreenCanvas !== "function") {
      const status = document.getElementById("tech-ai-status");
      const message = "Trình duyệt chưa hỗ trợ AI Pose trong Worker. Camera vẫn hoạt động; hãy dùng chế độ tập thủ công.";
      if (status && status.textContent !== message) status.textContent = message;
      console.warn("Worker pose inference is unsupported; main-thread inference is disabled to avoid blocking the UI.");
      return null;
    }

    const modelBytes = await loadModelBuffer();
    if (!modelBytes) throw new Error("Could not load pose landmarker model.");

    try {
      poseDetectorInstance = await createWorkerDetector(modelBytes);
      console.log("⚡ MediaPipe PoseLandmarker initialized in a Worker.");
      return poseDetectorInstance;
    } catch (workerError) {
      console.error("Pose worker initialization failed; AI inference disabled to keep the UI responsive:", workerError);
      const status = document.getElementById("tech-ai-status");
      const message = "Không khởi tạo được AI Pose Worker. Camera vẫn hoạt động; hãy dùng chế độ tập thủ công.";
      if (status && status.textContent !== message) status.textContent = message;
      return null;
    }
  })();

  try {
    return await poseDetectorPromise;
  } catch (error) {
    poseDetectorPromise = null;
    throw error;
  }
}

export const WorkoutView = {
  sessionId: null,
  workoutMode: "ai",
  modeSessions: new Map(),
  scheduleDirty: true,
  hasExplicitSession: false,
  isRestDayToday: false,
  restDayInfo: null,
  _pendingExplicitStart: false,
  _scheduleSyncPromise: null,
  modeRequest: null,
  sessionStartRequest: null,
  sessionClosed: false,
  sessionClosing: false,
  frameId: 0,
  manualSetReps: new Map(),
  manualBulkEntries: new Map(),
  exerciseId: "squat",
  exerciseName: "Bodyweight Squat",
  targetReps: 12,
  holdSeconds: 0,
  restSeconds: 60,
  day: null,

  // SCRUM-19: Multi-Exercise Session & Sets Tracking
  exerciseList: [],
  currentExerciseIdx: 0,
  currentSet: 1,
  totalSets: 3,
  completedExercises: new Set(),
  exerciseNextSet: new Map(),

  // SCRUM-19: Rest Timer & Web Audio State
  restDurationSec: 60,
  restCurrentTotalSec: 60,
  restRemainingSec: 60,
  isResting: false,
  restTimerInterval: null,
  setCompletionTimer: null,
  setCompletionPending: false,
  _videoPausedByRest: false,
  postureGateBlocked: false,
  _lastMeasuredSide: null,
  restSoundPlayed: { 3: false, 2: false, 1: false, 0: false },
  audioCtx: null,
  onRestFinishCallback: null,

  repCount: 0,
  currentAngle: 175,
  currentDepthPct: 0,
  currentState: "STATE_UP",
  isWorkingOut: false,
  isCameraRunning: false,
  videoSourceType: "none", // 'none' | 'camera' | 'file'
  videoFileName: "",
  _preferCpuDetector: false,
  voiceCoach: null,
  voiceCommands: null,
  capyVoiceLocked: false,
  _voiceLockListenerBound: false,
  voiceCommandStatus: "Bật micro để ra lệnh rảnh tay hoặc hỏi tiến độ, kỹ thuật trực tiếp.",
  voiceCommandFeedback: "",
  voiceLastTranscript: "",
  _hudVoiceChatPending: false,
  _voicesListenerBound: false,
  hudActionPending: false,
  activeRestBeeps: 0,
  statusSpeech: null,
  statusSpeechTimer: null,
  poseRequest: null,
  _onPoseRequestSettled: null,
  _optimisticContextKey: null,
  _optimisticRepCount: 0,
  _optimisticAnnouncedRep: 0,
  _serverConfirmedRepCount: 0,
  _hasPendingAngleSync: null,
  _onServerFsmSync: null,
  poseSwitchRequest: null,
  poseEpoch: 0,
  poseTrackingLost: false,
  positionMonitor: null,

  videoEl: null,
  canvasEl: null,
  ctx: null,
  stream: null,
  activeVideoUrl: null,
  animationLoopId: null,
  videoFrameCallbackId: null,
  _videoFrameLoopGen: 0,
  poseInitTimer: null,

  // Technical FPS tracker
  frameCount: 0,
  lastFpsTime: 0,

  // Uploaded Video Auto-Sync & Timestamped Form Review
  videoAutoSyncEnabled: true,
  videoExerciseSync: null,
  videoShallowTracker: null,
  videoReviewEvents: [],
  videoExerciseReps: new Map(),
  videoReviewInspectionMode: false,
  _autoSwitchInFlight: false,
  _lastVideoLogKeyAt: new Map(),
  _kneeValgusStartAt: null,
  _lastLoggedPositionWarning: null,

  // SCRUM-19: Real-time Camera Pose & Standing Position Warnings (Yêu cầu 30 & 38)
  posePositionWarning: null, // null | 'too_close' | 'bad_angle' | 'out_of_frame'
  poseWarningCandidate: null,
  poseWarningCandidateTime: 0,
  lastSpokenWarning: null,
  lastSpokenWarningTime: 0,

  // SCRUM-16 & SCRUM-19: Dual Gesture - Crossed Wrists 'X' to finish set & start rest timer
  xGestureStartTime: null,
  xGestureTriggered: false,

  sessionStartTime: 0,
  activeDurationMs: 0,
  activeSpanStartTime: null,
  lastWorkoutActivityAt: null,
  lastActiveTickAt: null,
  lastActivityAngle: null,
  manualActivityRequest: Promise.resolve(),
  manualActivitySyncWarned: false,
  activeTimeVisibilityHandler: null,
  sessionTimerInterval: null,
  restCountdownTimer: null,

  // Web Audio Context & Oscillator Synthesizer for 3-2-1 Beeps and Finish Chime
  getAudioContext() {
    if (!this.audioCtx) {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (AudioCtx) this.audioCtx = new AudioCtx();
    }
    if (this.audioCtx && this.audioCtx.state === "suspended") {
      this.audioCtx.resume().catch(e => console.debug("Audio resume error:", e));
    }
    return this.audioCtx;
  },

  playBeep(freq = 600, duration = 0.2, type = "sine") {
    try {
      const ctx = this.getAudioContext();
      if (!ctx) return;
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = type;
      osc.frequency.setValueAtTime(freq, ctx.currentTime);
      gain.gain.setValueAtTime(0.25, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + duration);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start();
      osc.stop(ctx.currentTime + duration);
      if (ctx.state === "running") {
        this.activeRestBeeps++;
        let ended = false;
        const finish = () => {
          if (ended) return;
          ended = true;
          this.activeRestBeeps = Math.max(0, this.activeRestBeeps - 1);
          this.syncVoiceCommandBlock();
        };
        osc.onended = finish;
        const guard = setTimeout(finish, Math.ceil((duration + 0.35) * 1000));
        guard?.unref?.();
        this.syncVoiceCommandBlock();
      }
    } catch (e) {
      console.debug("Audio beep error:", e);
    }
  },

  playVoiceAckTone(kind = "ok") {
    try {
      const ctx = this.getAudioContext();
      if (!ctx) return false;
      const notes = kind === "miss" ? [440, 340] : [660, 880];
      notes.forEach((freq, idx) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        const startAt = ctx.currentTime + idx * 0.085;
        osc.type = "triangle";
        osc.frequency.setValueAtTime(freq, startAt);
        gain.gain.setValueAtTime(0.001, startAt);
        gain.gain.exponentialRampToValueAtTime(0.14, startAt + 0.015);
        gain.gain.exponentialRampToValueAtTime(0.001, startAt + 0.09);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.onended = () => {
          try { osc.disconnect(); gain.disconnect(); } catch {}
        };
        osc.start(startAt);
        osc.stop(startAt + 0.1);
      });
      return true;
    } catch {
      return false;
    }
  },

  playChime() {
    try {
      [523.25, 659.25, 783.99, 1046.50].forEach((freq, idx) => {
        setTimeout(() => this.playBeep(freq, 0.4, "triangle"), idx * 110);
      });
    } catch (e) {
      console.debug("Chime error:", e);
    }
  },

  async render(forceRefresh = false) {
    const container = document.getElementById("view-workout");
    if (!container) return;
    this.voiceCoach ??= createVoiceCoach({
      AudioContext: window.AudioContext ?? window.webkitAudioContext,
      showCue: () => {},
      showStatus: text => {
        const status = document.getElementById("voice-playback-status");
        if (status) status.textContent = text;
      },
      onEnabledChange: () => this.updateVoiceToggle(),
      onPlaybackChange: () => this.syncVoiceCommandBlock(),
    });
    if (!this.voiceCommands) {
      this.voiceCommands = createVoiceCommands({
        SpeechRecognition: window.SpeechRecognition ?? window.webkitSpeechRecognition,
        onCommand: action => { void this.runWorkoutAction(action, true); },
        onQuery: query => { this.handleVoiceQuery(query); },
        onTranscript: (text, meta) => { this.handleVoiceTranscript(text, meta); },
        onStatus: text => {
          this.voiceCommandStatus = text;
          this.updateVoiceCommandUI();
        },
        onEnabledChange: () => this.updateVoiceCommandUI(),
      });
      window.addEventListener("pagehide", () => this.voiceCommands.stop());
    }
    if (typeof window !== "undefined" && window.speechSynthesis) {
      try {
        window.speechSynthesis.getVoices?.();
        if (!this._voicesListenerBound && typeof window.speechSynthesis.addEventListener === "function") {
          this._voicesListenerBound = true;
          window.speechSynthesis.addEventListener("voiceschanged", () => {
            window.speechSynthesis?.getVoices?.();
          });
        }
      } catch {}
    }
    if (!this._voiceLockListenerBound) {
      document.addEventListener("capy:voice-assistant-lock", (event) => {
        const detail = event.detail || {};
        this.capyVoiceLocked = Boolean(detail.locked);
        this.syncVoiceCommandBlock();
        if (this.capyVoiceLocked) {
          detail.waitUntil?.(this.voiceCommands?.whenIdle?.());
        }
      });
      this._voiceLockListenerBound = true;
    }
    this.positionMonitor ??= createCameraPositionMonitor({
      onChange: warning => {
        const notice = document.getElementById("camera-position-warning");
        if (!notice) return;
        notice.hidden = !warning;
        notice.textContent = warning ? `⚠️ ${POSITION_MESSAGES[warning]}` : "";
      },
      remind: warning => {
        if (this.statusSpeech) return false;
        return this.voiceCoach.warnPosition(warning);
      },
    });

    const wasClosed = this.sessionClosed && !this._pendingExplicitStart;
    if (wasClosed) {
      this.sessionClosed = false;
      this.hasExplicitSession = false;
      this.scheduleDirty = true;
      this.workoutMode = "ai";
      this.sessionId = null;
      this.exerciseList = [];
    }

    if (!forceRefresh && !wasClosed && container.children.length > 0) {
      if (!this._pendingExplicitStart && this.isIdleWorkout() && (this.scheduleDirty || !this.hasExplicitSession)) {
        await this.syncTodayScheduleIfIdle();
      }
      if (this.isRestDayToday && !this.hasExplicitSession) {
        this.renderRestDayView(container);
        return;
      }
      if (!container.querySelector?.("#workout-rest-day-card")) {
        return;
      }
    }
    if (!this._pendingExplicitStart && this.isIdleWorkout() && (this.scheduleDirty || this.exerciseList.length === 0 || this.isRestDayToday)) {
      await this.syncTodayScheduleIfIdle();
    }
    if (this.isRestDayToday && !this.hasExplicitSession) {
      this.renderRestDayView(container);
      return;
    }
    if (this.exerciseList.length === 0) {
      this.exerciseList = structuredClone(DEFAULT_SESSION_EXERCISES);
    }

    const yieldRenderFrame = () => new Promise((resolve) => {
      if (document.visibilityState === "hidden" || typeof requestAnimationFrame !== "function") {
        setTimeout(resolve, 0);
      } else {
        requestAnimationFrame(resolve);
      }
    });

    const curEx = this.getCurrentExerciseObj();
    const isCurTimed = this.isTimedExercise(curEx);
    const curTargetDisplay = this.formatTargetRepsDisplay(curEx, curEx?.reps ?? this.targetReps);

    container.innerHTML = `
      <div class="workout-hud-container">
        <div class="hud-topbar">
          <div class="hud-ex-info">
            <div style="display: flex; align-items: center; gap: 0.65rem; flex-wrap: wrap;">
              <h3 id="hud-exercise-title">🏋️ <span id="hud-exercise-title-text">${this.exerciseName}</span></h3>
              <span class="badge badge-primary" id="hud-set-badge" style="font-weight: 800; font-size: 0.85rem; padding: 0.25rem 0.75rem; border-radius: var(--radius-full);">
                Hiệp ${this.currentSet}/${this.totalSets}
              </span>
              <button class="btn btn-outline btn-xs" id="btn-top-skip-ex" style="border-radius: var(--radius-full);" title="Bỏ qua bài này và sang bài kế tiếp trong Up Next list">
                ⏭️ Bỏ qua bài
              </button>
            </div>
            <span class="hud-ex-target" id="hud-target-text">Mục tiêu: ${curTargetDisplay}${this.holdSeconds && !isCurTimed ? ` · Giữ ${this.holdSeconds}s mỗi rep` : ""} · Nghỉ ${this.restSeconds}s</span>
          </div>
          <div class="mode-pills-container">
            <button class="btn btn-mode-pill active" id="btn-mode-camera">Camera Rảnh tay</button>
            <button class="btn btn-mode-pill" id="btn-mode-manual">Không dùng Camera</button>
          </div>
          <div class="hud-metrics-row">
            <div class="hud-metric-box"><span class="label">Thời gian</span><span class="val" id="hud-timer">00:00</span></div>
            <div class="hud-metric-box"><span class="label">Calo ước tính</span><span class="val" id="hud-calories">0.0 kcal</span></div>
            <div class="hud-metric-box"><span class="label">Góc đo</span><span class="val" id="hud-angle-val">175°</span></div>
          </div>
        </div>
        <div class="hud-voice-bar" id="hud-voice-bar">
          <div class="hud-voice-bar-top">
            <div class="hud-voice-bar-left">
              <button type="button" class="btn btn-sm hud-voice-quick-btn" id="btn-hud-voice-quick" aria-pressed="false">🎙️ Bật Khẩu lệnh 1-1</button>
              <div class="hud-voice-status-chip">
                <span class="hud-voice-dot" id="hud-voice-dot" aria-hidden="true"></span>
                <span class="hud-voice-status-label" id="hud-voice-bar-status">Đang tắt · Bấm để nói rảnh tay</span>
              </div>
            </div>
            <div class="hud-voice-bar-actions">
              <button type="button" class="btn btn-outline btn-xs hud-voice-clear-btn" id="btn-hud-voice-clear" hidden>✕ Xóa</button>
            </div>
          </div>
          <div class="hud-voice-live-area" id="hud-voice-live-text" role="status" aria-live="polite">
            <span class="hud-voice-hint-line">VD: “Bắt đầu”, “Vào hiệp ngay”, “Nghỉ hiệp”, hoặc hỏi “Được mấy rep rồi?”</span>
          </div>
        </div>
        <div class="hud-viewport-grid">
          <div class="hud-main-column" style="display: flex; flex-direction: column; width: 100%;">
            <p id="camera-position-warning" role="status" hidden style="color:var(--accent-amber); padding:0.75rem 1rem;"></p>
            <div class="hud-stage" id="hud-stage"></div>
            <div class="hud-tech-metrics-panel" id="hud-tech-metrics"></div>
            <div class="hud-video-review-panel" id="hud-video-review" style="display: none;"></div>
            <div class="hud-up-next-panel" id="hud-up-next-panel">
              <div class="up-next-header">
                <div style="display: flex; align-items: center; gap: 0.65rem;">
                  <span style="font-size: 1.15rem;">📋</span>
                  <h4 style="font-size: 1.05rem; font-weight: 800; color: var(--text-primary); margin: 0;">
                    Danh sách Bài tập Hôm nay (Up Next List)
                  </h4>
                  <span class="badge badge-info" id="up-next-progress-badge">Bài 1/3</span>
                </div>
                <div id="up-next-sets-hint" style="font-size: 0.82rem; color: var(--text-muted);">
                  Tự động chuyển bài khi xong đủ ${this.totalSets} hiệp
                </div>
              </div>
              <div class="up-next-list" id="up-next-cards-container"></div>
            </div>
          </div>
          <div class="hud-sidebar" id="hud-sidebar"></div>
        </div>
      </div>
    `;

    await yieldRenderFrame();
    const stage = container.querySelector("#hud-stage");
    stage.innerHTML = `
      <video id="hud-video" class="hud-video-el" playsinline muted style="display: none;"></video>
      <canvas class="hud-canvas-el" id="hud-canvas"></canvas>
      <div class="hud-overlay-top" id="hud-overlay-top">
        <div class="hud-live-tag" id="hud-live-tag">
          <span class="status-dot" style="background: #fff; width: 6px; height: 6px;"></span>
          <span id="hud-live-text">AI VISION READY</span>
        </div>
        <div class="hud-x-gesture-pill" id="hud-x-indicator" style="display: none;">
          <span class="x-pill-icon">🙅</span>
          <div class="x-pill-body">
            <div class="x-pill-label"><span>Bắt chéo tay chữ X:</span><strong id="x-gesture-time">1.5s</strong></div>
            <div class="x-pill-bar"><div class="x-pill-fill" id="x-gesture-fill"></div></div>
          </div>
        </div>
        <div class="hud-gesture-badge"><span>🤖 FSM: <b id="hud-fsm-badge">STATE_UP</b></span></div>
      </div>
      <div class="hud-coach-banner" id="hud-coach-banner" style="display: none;">
        🎯 Chuẩn bị sẵn sàng: Đứng thẳng trước camera để bắt đầu
      </div>
      <div class="hud-rest-overlay" id="hud-rest-overlay" style="display: none;">
        <div class="rest-timer-box">
          <div class="rest-header">
            <span class="rest-badge-pulse">⏱️ ĐỒNG HỒ NGHỈ GIỮA HIỆP (REST TIMER)</span>
            <span class="rest-target-label" id="rest-next-info">Chuẩn bị: Hiệp ${this.currentSet + 1}/${this.totalSets} — ${this.exerciseName}</span>
          </div>
          <div class="rest-countdown-display" id="rest-countdown-val">01:00</div>
          <div class="rest-progress-track"><div class="rest-progress-fill" id="rest-progress-bar"></div></div>
          <div class="rest-quick-adjust-row">
            <button class="btn btn-outline btn-sm rest-adj-btn" id="btn-rest-minus-15" title="Giảm 15 giây nghỉ">-15s</button>
            <button class="btn btn-outline btn-sm rest-preset-btn" data-sec="30">30s</button>
            <button class="btn btn-outline btn-sm rest-preset-btn" data-sec="45">45s</button>
            <button class="btn btn-outline btn-sm rest-preset-btn" data-sec="60">60s</button>
            <button class="btn btn-outline btn-sm rest-preset-btn" data-sec="90">90s</button>
            <button class="btn btn-outline btn-sm rest-adj-btn" id="btn-rest-plus-15" title="Nghỉ thêm 15 giây">+15s</button>
          </div>
          <div class="rest-actions-row"><button class="btn btn-emerald btn-skip-rest" id="btn-skip-rest-now">⏭️ Vào hiệp ngay</button></div>
          <div class="rest-voice-hint">
            <div class="rest-voice-hint-row">
              <span>🎙️ Rảnh tay: Nói <b>“Bắt đầu”</b> / <b>“Vào hiệp ngay”</b> để tập luôn, hoặc <b>“Thêm 15 giây”</b> / <b>“Bài tiếp theo”</b></span>
              <button type="button" class="btn btn-xs btn-outline rest-voice-toggle-btn" id="btn-rest-voice-toggle">🎙️ Bật Khẩu lệnh</button>
            </div>
          </div>
          <div class="rest-tip-note">💧 <b>Mẹo phục hồi:</b> Hít sâu bằng mũi, thở chậm bằng miệng, uống từng ngụm nước nhỏ.</div>
        </div>
      </div>
    `;

    await yieldRenderFrame();
    stage.insertAdjacentHTML("beforeend", `
      <div class="stage-standby-overlay" id="stage-standby">
        <div class="standby-icon-pulse"><span style="font-size: 2.5rem;">📹</span></div>
        <h3 class="standby-title">Màn hình Giám sát Chuyển động AI (Live Feed)</h3>
        <p class="standby-desc">
          Bật camera trực tiếp hoặc tải file video bài tập lên để AI tự động vẽ khớp, đo góc chuyển động và đếm số rep.
        </p>
        <div class="standby-camera-guide">
          <div class="camera-guide-item"><span class="guide-icon">📏</span><div class="guide-text"><strong>Khoảng cách 2.0m – 2.5m</strong><small>Đứng lùi lại để camera thấy trọn vẹn từ đầu đến chân</small></div></div>
          <div class="camera-guide-item"><span class="guide-icon">📐</span><div class="guide-text"><strong>Góc quay nghiêng 45°–90°</strong><small>Đặt máy ngang ngực/thắt lưng; xoay nghiêng để thấy rõ khớp</small></div></div>
          <div class="camera-guide-item"><span class="guide-icon">💡</span><div class="guide-text"><strong>Ánh sáng rõ nét</strong><small>Tránh đứng ngược sáng; đảm bảo đủ sáng cho camera</small></div></div>
          <div class="camera-guide-item"><span class="guide-icon">🙅</span><div class="guide-text"><strong>Cử chỉ chữ X rảnh tay</strong><small>Bắt chéo 2 tay trước ngực 1.5s để kết thúc hiệp và nghỉ</small></div></div>
        </div>
        <div class="standby-btn-group">
          <button class="btn btn-emerald btn-hero-camera" id="btn-hero-camera">📷 Bật Camera Trực tiếp</button>
          <button class="btn btn-outline btn-hero-upload" id="btn-hero-upload">📁 Tải lên Video bài tập</button>
        </div>
        <input type="file" id="video-file-input" accept="video/mp4,video/webm,video/ogg,video/quicktime,video/*" style="display: none;" />
      </div>
    `);

    await yieldRenderFrame();
    stage.insertAdjacentHTML("beforeend", `
      <div class="manual-mode-panel" id="manual-panel">
        <div class="manual-header">
          <div class="manual-icon">📝</div>
          <h3 class="manual-title">Chế độ Không dùng Camera</h3>
          <p class="manual-bulk-subtitle">Nhập số hiệp và số reps cho các bài trong buổi tập rồi bấm Hoàn thành.</p>
        </div>
        <div class="manual-bulk-list" id="manual-bulk-list"></div>
        <div class="manual-bulk-summary" id="manual-bulk-summary"></div>
        <div class="manual-actions-row">
          <button class="btn btn-outline manual-action-btn" id="btn-manual-trigger-rest">⏱️ Bật nghỉ (${this.restDurationSec}s)</button>
          <button class="btn btn-emerald manual-action-btn" id="btn-manual-finish-workout">🏁 Hoàn thành buổi tập</button>
          <button class="btn btn-outline manual-action-btn" id="btn-manual-abandon-workout">Bỏ dở buổi tập</button>
        </div>
      </div>
    `);

    await yieldRenderFrame();
    container.querySelector("#hud-tech-metrics").innerHTML = `
      <div class="tech-metrics-header">
        <div style="display: flex; align-items: center; gap: 0.6rem;">
          <span style="font-size: 0.95rem;">⚙️</span>
          <strong style="font-size: 0.85rem; color: var(--text-primary);">Thông số Kỹ thuật AI Thời gian thực (Live Joints)</strong>
          <span class="badge badge-beginner" style="font-size: 0.72rem; padding: 0.15rem 0.55rem;" id="tech-fps-badge">Video: — · AI: —</span>
        </div>
        <div style="font-size: 0.82rem; color: var(--accent-cyan); font-weight: 600;" id="tech-ai-status">
          Sẵn sàng bật camera hoặc tải video.
        </div>
      </div>
      <div class="tech-joints-grid">
        <div class="joint-reading-card"><span class="joint-name">💪 Khuỷu trái</span><span class="joint-val" id="val-elbow-left">—</span></div>
        <div class="joint-reading-card"><span class="joint-name">💪 Khuỷu phải</span><span class="joint-val" id="val-elbow-right">—</span></div>
        <div class="joint-reading-card"><span class="joint-name">🦵 Gối trái</span><span class="joint-val" id="val-knee-left">—</span></div>
        <div class="joint-reading-card"><span class="joint-name">🦵 Gối phải</span><span class="joint-val" id="val-knee-right">—</span></div>
      </div>
    `;

    await yieldRenderFrame();
    container.querySelector("#hud-sidebar").innerHTML = `
      <div class="rep-dial-card">
        <div class="rep-circle-wrap">
          <svg class="rep-circle-svg" viewBox="0 0 160 160">
            <defs>
              <linearGradient id="cyanEmeraldGradient" x1="0%" y1="0%" x2="100%" y2="100%">
                <stop offset="0%" stop-color="#38bdf8" />
                <stop offset="100%" stop-color="#4ade80" />
              </linearGradient>
            </defs>
            <circle class="rep-circle-bg" cx="80" cy="80" r="70" />
            <circle class="rep-circle-progress" id="rep-progress-circle" cx="80" cy="80" r="70" />
          </svg>
          <div class="rep-counter-number">
            <span class="rep-num" id="hud-rep-count">0</span>
            <span class="rep-label">/ ${this.targetReps} ${isCurTimed ? "GIÂY" : "REPS"}</span>
          </div>
        </div>
        <div class="angle-depth-meter">
          <div class="angle-row"><span>Độ sâu bài tập</span><strong id="hud-depth-percent">0%</strong></div>
          <div class="depth-bar-bg"><div class="depth-bar-fill" id="hud-depth-bar"></div></div>
        </div>
      </div>
      <div class="hud-actions-card">
        <div class="hud-card-section-title">⚡ Điều khiển buổi tập</div>
        <button class="btn btn-emerald" id="btn-sidebar-finish-set" style="font-weight: 800; padding: 0.85rem 1rem; box-shadow: 0 0 16px rgba(74, 222, 128, 0.3);">✅ Hoàn thành hiệp</button>
        <button class="btn btn-outline" id="btn-sidebar-trigger-rest" style="font-weight: 700;">⏱️ Bật đồng hồ nghỉ (${this.restDurationSec}s)</button>
        <button class="btn ${this.isWorkingOut ? "btn-outline" : "btn-emerald"}" id="btn-toggle-workout" style="font-weight: 700;">
          ${this.isWorkingOut ? "⏸️ Tạm dừng tập" : this.sessionStartTime ? "▶️ Tiếp tục tập" : "▶️ Bắt đầu tập"}
        </button>
        <div class="hud-card-divider"></div>
        <div class="hud-card-section-title">📹 Camera &amp; Video</div>
        <div class="hud-actions-row">
          <button class="btn btn-outline" style="flex: 1; font-weight: 700;" id="btn-toggle-camera">📷 Bật Camera</button>
          <button class="btn btn-outline" style="flex: 1; font-weight: 700;" id="btn-sidebar-upload-video">📁 Tải Video</button>
        </div>
        <div class="hud-camera-select-group">
          <label for="hud-camera-device">Nguồn camera</label>
          <select id="hud-camera-device" class="hud-camera-select"><option value="">Tự động (ưu tiên webcam tích hợp)</option></select>
        </div>
        <div class="hud-card-divider"></div>
        <div class="hud-session-end-row">
          <button class="btn btn-primary" id="btn-finish-workout" style="font-weight: 700;">🏁 Hoàn thành buổi tập</button>
          <button class="btn btn-outline" id="btn-abandon-workout">Bỏ dở buổi tập</button>
        </div>
      </div>
      <div class="hud-voice-card">
        <div class="hud-card-section-title">🎧 Âm thanh &amp; Khẩu lệnh</div>
        <div class="hud-voice-control-block">
          <button type="button" class="voice-coach-toggle" id="btn-toggle-voice" aria-pressed="false">
            <span style="font-weight: 600;"><span id="voice-toggle-icon" aria-hidden="true">🔇</span> HLV Giọng nói Tiếng Việt</span>
            <span class="badge" id="voice-status-tag">TẮT</span>
          </button>
          <small id="voice-playback-status" class="hud-voice-substatus" role="status"></small>
        </div>
        <div class="hud-voice-control-block">
          <button type="button" class="voice-coach-toggle" id="btn-toggle-voice-commands" aria-pressed="false" aria-describedby="voice-commands-status">
            <span>🎙️ Khẩu lệnh</span>
            <span class="badge" id="voice-commands-tag">TẮT</span>
          </button>
          <small id="voice-commands-status" class="hud-voice-substatus" role="status"></small>
          <small id="voice-commands-feedback" class="hud-voice-feedback-box" aria-live="polite"></small>
        </div>
      </div>
    `;

    this.videoEl = container.querySelector("#hud-video");
    this.canvasEl = container.querySelector("#hud-canvas");
    this.ctx = this.canvasEl?.getContext("2d");

    this.bindEvents();
    this.renderUpNextListUI();
    this.renderManualBulkList();
  },

  bindEvents() {
    const container = document.getElementById("view-workout");
    if (!container) return;

    // Toggle workout start/pause
    container.querySelector("#btn-toggle-workout")?.addEventListener("click", () => {
      void this.runWorkoutAction(this.isWorkingOut ? "pause" : "start");
    });

    // Camera buttons
    const handleCameraClick = () => {
      if (this.videoSourceType !== "none") {
        this.stopVideoSource({ skipPoseReset: true });
      } else {
        this.startCamera();
      }
    };
    container.querySelector("#btn-hero-camera")?.addEventListener("click", handleCameraClick);
    container.querySelector("#btn-toggle-camera")?.addEventListener("click", handleCameraClick);
    void this.refreshCameraInputs();
    container.querySelector("#hud-camera-device")?.addEventListener("change", () => {
      if (this.isCameraRunning) void this.startCamera();
    });

    // Video Upload buttons
    const fileInput = container.querySelector("#video-file-input");
    const handleUploadClick = () => fileInput?.click();
    container.querySelector("#btn-hero-upload")?.addEventListener("click", handleUploadClick);
    container.querySelector("#btn-sidebar-upload-video")?.addEventListener("click", handleUploadClick);

    fileInput?.addEventListener("change", (e) => {
      const file = e.target.files?.[0];
      if (file) {
        this.loadVideoFile(file);
      }
      fileInput.value = "";
    });

    // Toggle Voice Coach
    this.updateVoiceToggle();
    container.querySelector("#btn-toggle-voice")?.addEventListener("click", () => {
      this.stopStatusSpeech();
      this.voiceCoach.toggle();
    });
    this.updateVoiceCommandUI();
    const handleVoiceCommandToggle = () => {
      if (!this.voiceCommands) return;
      this.voiceCommandFeedback = "";
      this.voiceLastTranscript = "";
      this.syncVoiceCommandBlock();
      this.voiceCommands.toggle();
      if (this.voiceCommands.enabled) {
        // Unlock WebAudio during a user gesture, before the first spoken confirmation or chime.
        try {
          this.getAudioContext();
          this.playVoiceAckTone("ok");
        } catch (e) { console.debug("Audio setup error:", e); }
      }
      this.updateVoiceCommandUI();
    };
    container.querySelector("#btn-toggle-voice-commands")?.addEventListener("click", handleVoiceCommandToggle);
    container.querySelector("#btn-hud-voice-quick")?.addEventListener("click", handleVoiceCommandToggle);
    container.querySelector("#btn-rest-voice-toggle")?.addEventListener("click", handleVoiceCommandToggle);
    container.querySelector("#btn-hud-voice-clear")?.addEventListener("click", () => {
      this.voiceLastTranscript = "";
      this.voiceCommandFeedback = "";
      this.updateVoiceCommandUI();
    });

    // Finish Workout
    container.querySelector("#btn-finish-workout")?.addEventListener("click", () => {
      this.finishWorkout();
    });
    container.querySelector("#btn-abandon-workout")?.addEventListener("click", () => {
      this.finishWorkout("abandoned");
    });

    // Mode Switcher (AI Vision vs Manual Mode)
    const btnCameraMode = container.querySelector("#btn-mode-camera");
    const btnManualMode = container.querySelector("#btn-mode-manual");
    const viewportGrid = container.querySelector(".hud-viewport-grid");
    const manualPanel = container.querySelector("#manual-panel");
    const coachBanner = container.querySelector("#hud-coach-banner");
    const topOverlay = container.querySelector("#hud-overlay-top");
    const techMetrics = container.querySelector("#hud-tech-metrics");

    const standbyOverlay = container.querySelector("#stage-standby");

    btnCameraMode?.addEventListener("click", async () => {
      if (!await this.selectWorkoutMode("ai")) return;
      btnCameraMode.classList.add("active");
      btnManualMode?.classList.remove("active");
      viewportGrid?.classList.remove("is-manual-mode");
      if (manualPanel) manualPanel.style.display = "none";

      if (this.isCameraRunning || this.videoSourceType === "file") {
        if (standbyOverlay) {
          standbyOverlay.classList.add("hidden");
          standbyOverlay.style.display = "none";
        }
        if (coachBanner) coachBanner.style.display = "flex";
        if (topOverlay) topOverlay.style.display = "flex";
      } else {
        if (standbyOverlay) {
          standbyOverlay.classList.remove("hidden");
          standbyOverlay.style.display = "flex";
        }
        if (coachBanner) coachBanner.style.display = "none";
        if (topOverlay) topOverlay.style.display = "none";
      }
      if (techMetrics) techMetrics.style.display = "";
      this.updateSetsDisplay();
    });

    btnManualMode?.addEventListener("click", async () => {
      if (!await this.selectWorkoutMode("manual")) return;
      btnManualMode.classList.add("active");
      btnCameraMode?.classList.remove("active");
      viewportGrid?.classList.add("is-manual-mode");
      this.positionMonitor?.reset();

      // Strictly isolate manual mode: show manual panel, hide all camera HUDs
      if (manualPanel) manualPanel.style.display = "flex";
      if (standbyOverlay) {
        standbyOverlay.classList.add("hidden");
        standbyOverlay.style.display = "none";
      }
      if (coachBanner) coachBanner.style.display = "none";
      if (topOverlay) topOverlay.style.display = "none";
      if (techMetrics) techMetrics.style.display = "none";

      this.renderManualBulkList();
      this.syncManualBulkToSetReps();
      this.updateSetsDisplay();
      if (!this.isWorkingOut) await this.startWorkout();
      if (this.isWorkingOut && this.manualSetReps?.size > 0) this.recordManualActivity();
    });

    container.querySelector("#btn-manual-finish-workout")?.addEventListener("click", () => {
      this.finishWorkout();
    });

    container.querySelector("#btn-manual-abandon-workout")?.addEventListener("click", () => {
      this.finishWorkout("abandoned");
    });

    // SCRUM-19: Finish Set & Rest Timer Actions
    container.querySelector("#btn-sidebar-finish-set")?.addEventListener("click", () => {
      this.completeCurrentSet();
    });

    container.querySelector("#btn-sidebar-trigger-rest")?.addEventListener("click", () => {
      void this.runWorkoutAction("rest");
    });

    container.querySelector("#btn-manual-trigger-rest")?.addEventListener("click", () => {
      void this.runWorkoutAction("rest");
    });

    container.querySelector("#btn-top-skip-ex")?.addEventListener("click", () => {
      void this.runWorkoutAction("next");
    });

    // Rest Timer Overlay Controls
    container.querySelector("#btn-skip-rest-now")?.addEventListener("click", () => {
      this.skipRestTimer();
    });

    container.querySelector("#btn-rest-minus-15")?.addEventListener("click", () => {
      this.adjustRestTimer(-15);
    });

    container.querySelector("#btn-rest-plus-15")?.addEventListener("click", () => {
      this.adjustRestTimer(15);
    });

    container.querySelectorAll(".rest-preset-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const sec = parseInt(btn.getAttribute("data-sec")) || 60;
        this.setRestTimerPreset(sec);
      });
    });

    container.querySelector("#hud-video-review")?.addEventListener("click", (e) => {
      const seekBtn = e.target.closest?.(".video-seek-btn[data-seek-sec]");
      if (seekBtn) {
        const sec = parseFloat(seekBtn.getAttribute("data-seek-sec"));
        if (Number.isFinite(sec)) this.seekVideoToReviewTime(sec);
        return;
      }
      if (e.target.closest?.("#btn-video-play-pause")) {
        const v = this.videoEl;
        if (!v || this.videoSourceType !== "file") return;
        if (v.paused || v.ended) {
          if (v.ended) {
            this.videoReviewInspectionMode = true;
            v.currentTime = 0;
          }
          v.play().catch((err) => console.debug("Video resume error:", err));
        } else {
          v.pause();
        }
        this.renderVideoReviewPanel(Boolean(v.ended));
        return;
      }
      if (e.target.closest?.("#btn-toggle-auto-sync")) {
        this.videoAutoSyncEnabled = !this.videoAutoSyncEnabled;
        this.videoExerciseSync?.reset?.();
        this.renderVideoReviewPanel(Boolean(this.videoEl?.ended));
        Toast.info(
          this.videoAutoSyncEnabled
            ? "🤖 Đã bật tự động nhận diện & chuyển bài trong video."
            : "⏸️ Đã tắt tự động chuyển bài trong video."
        );
      }
    });

    this.updateSessionTimerDisplay();
  },

  isIdleWorkout() {
    if (this.sessionClosed) return true;
    if (this.isWorkingOut || this.isResting || this.videoSourceType !== "none") return false;
    if (this.sessionStartTime > 0 || this.activeDurationMs > 0 || this.repCount > 0) return false;
    if (this.workoutMode === "manual" && this.lastWorkoutActivityAt && this.manualSetReps?.size > 0) return false;
    return true;
  },

  markScheduleDirty() {
    this.scheduleDirty = true;
    if (this.isIdleWorkout()) {
      this.hasExplicitSession = false;
      this.sessionId = null;
      this.modeSessions = new Map();
      this.sessionClosed = false;
      const sec = typeof document !== "undefined" ? document.getElementById("view-workout") : null;
      if (sec?.classList.contains("active")) {
        void this.syncTodayScheduleIfIdle();
      }
    }
  },

  applyRestDayState(dayData = null) {
    this.isRestDayToday = true;
    this.restDayInfo = {
      day: dayData?.day || "Hôm nay",
      focus: dayData?.focus || "Nghỉ ngơi phục hồi (Rest Day)",
      ai_reason: dayData?.ai_reason || "Hãy để cơ bắp phục hồi và nạp năng lượng cho các buổi rèn luyện tiếp theo nhé!",
    };
    this.exerciseList = [];
    this.currentExerciseIdx = 0;
    this.sessionId = null;
    this.modeSessions = new Map();
    this.sessionClosed = false;
    this.manualSetReps = new Map();
    this.manualBulkEntries = new Map();
  },

  renderRestDayView(container) {
    if (!container || typeof document === "undefined") return;
    const info = this.restDayInfo || {};
    const dayLabel = escapeHtml(info.day || "Hôm nay");
    const focusLabel = escapeHtml(info.focus || "Nghỉ ngơi phục hồi (Rest Day)");
    const reasonText = escapeHtml(info.ai_reason || "Hãy để cơ bắp phục hồi và nạp năng lượng cho các buổi rèn luyện tiếp theo nhé!");
    container.innerHTML = `
      <div class="fitsense-card" id="workout-rest-day-card" style="max-width: 780px; margin: 1.5rem auto; padding: 2rem;">
        <div style="display: flex; justify-content: space-between; align-items: flex-start; gap: 1rem; flex-wrap: wrap; margin-bottom: 1.25rem;">
          <div>
            <span style="font-size: 0.78rem; text-transform: uppercase; font-weight: 700; color: var(--accent-cyan); letter-spacing: 0.5px;">
              LIVE HUD • ${dayLabel}
            </span>
            <h2 style="font-size: 1.45rem; font-weight: 800; margin-top: 0.25rem; color: var(--text-primary);">
              ${focusLabel}
            </h2>
          </div>
          <span class="badge badge-beginner" style="font-size: 0.85rem; padding: 0.4rem 0.85rem;">
            🛌 Ngày nghỉ hồi phục
          </span>
        </div>

        <div class="ai-reason-box" style="margin-bottom: 1.5rem;">
          💡 <b>Ghi chú từ AI:</b> ${reasonText}
        </div>

        <div style="text-align: center; padding: 1.75rem 1rem; border-radius: var(--radius-md); background: var(--surface-card); border: 1px solid var(--border-subtle); margin-bottom: 1.5rem;">
          <div style="font-size: 2.6rem; margin-bottom: 0.5rem;">🧘</div>
          <h3 style="font-size: 1.15rem; font-weight: 800; color: var(--text-primary); margin-bottom: 0.4rem;">
            Hôm nay (${dayLabel}) là Ngày Nghỉ Ngơi (Rest Day)
          </h3>
          <p style="font-size: 0.9rem; color: var(--text-secondary); max-width: 520px; margin: 0 auto;">
            Giáo án tuần không xếp bài tập cho hôm nay để cơ bắp phục hồi tối ưu. Bạn vẫn có thể xem Kế hoạch tuần hoặc tự chọn một bài từ Thư viện nếu muốn tập bổ sung.
          </p>
        </div>

        <div style="display: flex; justify-content: center; gap: 0.85rem; flex-wrap: wrap;">
          <button class="btn btn-outline" id="btn-rest-open-planner">
            📅 Xem Kế hoạch tuần
          </button>
          <button class="btn btn-primary" id="btn-rest-open-library">
            📚 Chọn bài tập tự do từ Thư viện
          </button>
        </div>
      </div>
    `;
    container.querySelector?.("#btn-rest-open-planner")?.addEventListener("click", () => {
      window.navigateTo?.("planner");
    });
    container.querySelector?.("#btn-rest-open-library")?.addEventListener("click", () => {
      window.navigateTo?.("library");
    });
  },

  applyExerciseListState(exercises, dayName = null) {
    if (!Array.isArray(exercises) || exercises.length === 0) return;
    this.isRestDayToday = false;
    this.restDayInfo = null;
    this.exerciseList = JSON.parse(JSON.stringify(exercises));
    this.currentExerciseIdx = 0;
    const first = this.exerciseList[0];
    this.exerciseId = first?.id || "squat";
    this.exerciseName = first?.name || "Bodyweight Squat";
    this.totalSets = parseInt(first?.sets, 10) || 3;
    this.targetReps = parseInt(first?.reps, 10) || 12;
    this.holdSeconds = first?.hold_seconds ?? 0;
    this.restSeconds = first?.rest_sec ?? 60;
    this.restDurationSec = this.restSeconds;
    this.day = dayName;
    this.currentSet = 1;
    this.repCount = 0;
    this.completedExercises = new Set();
    this.exerciseNextSet = new Map();
    this.sessionId = null;
    this.modeSessions = new Map();
    this.sessionClosed = false;
    this.manualSetReps = new Map();
    this.manualBulkEntries = new Map();
    this.renderUpNextListUI();
    this.updateSetsDisplay();
    this.renderManualBulkList();
  },

  async syncTodayScheduleIfIdle() {
    if (!this.isIdleWorkout() || this._pendingExplicitStart) return false;
    if (typeof API?.planner?.getWeek !== "function") return false;
    if (this._scheduleSyncPromise) return this._scheduleSyncPromise;

    this._scheduleSyncPromise = (async () => {
      try {
        const weekData = await API.planner.getWeek();
        if (!this.isIdleWorkout() || this._pendingExplicitStart) return false;
        const todayName = weekData?.today_name || "";
        const schedule = weekData?.schedule || [];
        const todayDay = schedule.find(
          (d) => d.day && todayName && d.day.toLowerCase() === todayName.toLowerCase()
        ) || schedule[0];
        if (todayDay && !todayDay.is_rest && Array.isArray(todayDay.exercises) && todayDay.exercises.length > 0) {
          this.applyExerciseListState(todayDay.exercises, todayDay.day);
          const container = typeof document !== "undefined" ? document.getElementById("view-workout") : null;
          if (container?.querySelector?.("#workout-rest-day-card")) {
            await this.render(true);
          }
        } else if (todayDay && (todayDay.is_rest || !Array.isArray(todayDay.exercises) || todayDay.exercises.length === 0)) {
          this.applyRestDayState(todayDay);
          const container = typeof document !== "undefined" ? document.getElementById("view-workout") : null;
          if (container && container.children.length > 0) {
            this.renderRestDayView(container);
          }
        } else if (this.exerciseList.length === 0) {
          this.applyExerciseListState(DEFAULT_SESSION_EXERCISES, todayDay?.day || null);
        }
        this.scheduleDirty = false;
        return true;
      } catch (e) {
        console.warn("Could not sync today's schedule in WorkoutView:", e);
        return false;
      } finally {
        this._scheduleSyncPromise = null;
      }
    })();
    return this._scheduleSyncPromise;
  },

  resetState() {
    void this.leave();
    this.exerciseList = [];
    this.currentExerciseIdx = 0;
    this.sessionId = null;
    this.modeSessions = new Map();
    this.scheduleDirty = true;
    this.hasExplicitSession = false;
    this.isRestDayToday = false;
    this.restDayInfo = null;
    this._pendingExplicitStart = false;
    this._scheduleSyncPromise = null;
    this.sessionClosed = false;
    this.isWorkingOut = false;
    this.isResting = false;
    this.setCompletionPending = false;
    this.postureGateBlocked = false;
    this.repCount = 0;
    this.sessionStartTime = 0;
    this.activeDurationMs = 0;
    this.manualSetReps = new Map();
    this.manualBulkEntries = new Map();
    this.manualBulkTouched = false;
    this.completedExercises = new Set();
    this.exerciseNextSet = new Map();
    if (typeof document !== "undefined") {
      const container = document.getElementById("view-workout");
      if (container) container.innerHTML = "";
    }
  },

  async startSession(
    exerciseId,
    exerciseName,
    targetReps = 12,
    day = null,
    exerciseList = [],
    prescription = {}
  ) {
    this._pendingExplicitStart = true;
    try {
    await this.leave();
    this.bindActiveTimeVisibilityListener();
    this.sessionStartTime = 0;
    this.activeDurationMs = 0;
    this.activeSpanStartTime = null;
    this.lastWorkoutActivityAt = null;
    this.lastActiveTickAt = null;
    this.lastActivityAngle = null;
    this.manualActivityRequest = Promise.resolve();
    this.manualActivitySyncWarned = false;
    this.poseTrackingLost = false;
    this.sessionId = null;
    this.poseRequest = null;
    this.sessionStartRequest = null;
    this.modeSessions = new Map();
    this.workoutMode = "ai";
    this.hasExplicitSession = true;
    this.isRestDayToday = false;
    this.restDayInfo = null;
    this.scheduleDirty = false;
    this.sessionClosed = this.sessionClosing = false;
    this.frameId = 0;
    this.manualSetReps = new Map();
    this.manualBulkEntries = new Map();
    this.manualBulkTouched = false;
    this.completedExercises = new Set();
    this.exerciseNextSet = new Map();
    this.exerciseId = exerciseId || "squat";
    this.exerciseName = exerciseName || "Bodyweight Squat";
    this.targetReps = targetReps || 12;
    this.holdSeconds = prescription.hold_seconds ?? 0;
    this.restSeconds = prescription.rest_sec ?? 60;
    this.restDurationSec = this.restSeconds;
    this.day = day;
    this.repCount = 0;
    this.currentSet = 1;
    this.totalSets = 3;
    this.isResting = false;
    this.setCompletionPending = false;
    this._videoPausedByRest = false;
    this.postureGateBlocked = false;
    this._lastMeasuredSide = null;
    this.videoSourceType = "none";

    // Initialize exercise list
    if (exerciseList && exerciseList.length > 0) {
      this.exerciseList = JSON.parse(JSON.stringify(exerciseList));
      const explicitIdx = Number.isInteger(prescription?.startIndex) &&
        prescription.startIndex >= 0 &&
        prescription.startIndex < this.exerciseList.length
        ? prescription.startIndex
        : -1;
      const idx = explicitIdx !== -1
        ? explicitIdx
        : this.exerciseList.findIndex(
            (e) => (e.id && e.id === exerciseId) || (e.name && e.name === exerciseName)
          );
      this.currentExerciseIdx = idx !== -1 ? idx : 0;
      const curEx = this.exerciseList[this.currentExerciseIdx];
      if (curEx) {
        this.totalSets = parseInt(curEx.sets) || 3;
        this.targetReps = parseInt(curEx.reps) || this.targetReps;
        this.holdSeconds = curEx.hold_seconds ?? this.holdSeconds;
        this.restSeconds = curEx.rest_sec ?? this.restSeconds;
        this.restDurationSec = this.restSeconds;
      }
    } else {
      this.exerciseList = JSON.parse(JSON.stringify(DEFAULT_SESSION_EXERCISES));
      const idx = this.exerciseList.findIndex((e) => e.id === exerciseId);
      this.currentExerciseIdx = idx !== -1 ? idx : 0;
      const curEx = this.exerciseList[this.currentExerciseIdx];
      if (curEx) {
        this.totalSets = parseInt(curEx.sets) || 3;
        this.targetReps = parseInt(curEx.reps) || this.targetReps;
        this.holdSeconds = curEx.hold_seconds ?? this.holdSeconds;
        this.restSeconds = curEx.rest_sec ?? this.restSeconds;
        this.restDurationSec = this.restSeconds;
      }
    }

    await this.render();
    this.renderUpNextListUI();
    this.updateSetsDisplay();
    this.renderManualBulkList();

    try {
      if (this.exerciseId === "custom" || (this.exerciseId || "").startsWith("custom")) {
        setTimeout(() => {
          const btnManual = document.getElementById("btn-mode-manual");
          btnManual?.click();
          Toast.info("🎯 Bài tập tùy chỉnh: Đã tự động chuyển sang Chế độ Không dùng Camera (Tự do).");
        }, 50);
      } else {
        if (!await this.ensureWorkoutSession()) return;
        Toast.success(`Sẵn sàng cho bài tập ${this.exerciseName} (Hiệp 1/${this.totalSets})!`);
        this.speak(`Chào bạn! Hãy chuẩn bị bắt đầu bài tập ${this.exerciseName}, hiệp một trên ${this.totalSets}.`);
      }
    } catch (e) {
      console.warn("Could not create backend session:", e);
    }
    } finally {
      this._pendingExplicitStart = false;
    }
  },

  createWorkoutSession(mode, currentSet) {
    return API.session.start(
      this.exerciseId, this.targetReps, this.day, this.exerciseList, this.totalSets, currentSet,
      {mode, exerciseIndex: this.currentExerciseIdx, exerciseName: this.exerciseName},
    );
  },

  async ensureWorkoutSession() {
    if (this.sessionClosed) return false;
    if (this.sessionId) return true;
    if (!this.sessionStartRequest) {
      const request = this.createWorkoutSession(this.workoutMode, this.currentSet).then(data => {
        if (this.sessionStartRequest !== request) return false;
        this.sessionId = data.session_id;
        return true;
      }).catch(() => {
        Toast.error("Không thể mở phiên tập. Hãy thử lại.");
        return false;
      }).finally(() => {
        if (this.sessionStartRequest === request) this.sessionStartRequest = null;
      });
      this.sessionStartRequest = request;
    }
    return this.sessionStartRequest;
  },

  async selectWorkoutMode(mode) {
    if (this.modeRequest || this.sessionClosing) return false;
    if (mode === this.workoutMode) return this.ensureWorkoutSession();
    const request = this.changeWorkoutMode(mode);
    this.modeRequest = request;
    this.syncVoiceCommandBlock();
    try {
      return await request;
    } finally {
      if (this.modeRequest === request) this.modeRequest = null;
      this.syncVoiceCommandBlock();
    }
  },

  async changeWorkoutMode(mode) {
    const sessions = this.modeSessions;
    await this.sessionStartRequest;
    if (sessions !== this.modeSessions) return false;
    const paused = this.leave({keepVoiceCommands: true});
    const epoch = this.poseEpoch;
    await paused;
    if (sessions !== this.modeSessions || epoch !== this.poseEpoch) return false;
    const fields = [
      "sessionId", "exerciseId", "exerciseName", "exerciseList", "currentExerciseIdx", "currentSet",
      "totalSets", "targetReps", "holdSeconds", "restSeconds", "restDurationSec", "restRemainingSec",
      "isResting", "restNextInfo", "restSoundPlayed", "onRestFinishCallback", "repCount", "manualSetReps", "manualBulkEntries",
      "completedExercises", "exerciseNextSet", "frameId",
      "sessionStartTime", "activeDurationMs", "activeSpanStartTime", "sessionClosed",
      "lastWorkoutActivityAt", "lastActiveTickAt", "lastActivityAngle",
    ];
    const previous = Object.fromEntries(fields.map(field => [field, this[field]]));
    const saved = this.modeSessions.get(mode);
    if (saved && !saved.sessionClosed) {
      Object.assign(this, saved);
    } else {
      try {
        const data = await this.createWorkoutSession(mode, 1);
        if (sessions !== this.modeSessions || epoch !== this.poseEpoch) return false;
        this.sessionId = data.session_id;
      } catch {
        Toast.error("Không thể chuyển chế độ tập. Hãy thử lại.");
        return false;
      }
      this.exerciseList = structuredClone(this.exerciseList);
      this.currentSet = 1;
      this.repCount = 0;
      this.frameId = 0;
      this.isResting = false;
      this.setCompletionPending = false;
      this.onRestFinishCallback = null;
      this.sessionStartTime = 0;
      this.activeDurationMs = 0;
      this.activeSpanStartTime = null;
      this.lastWorkoutActivityAt = null;
      this.lastActiveTickAt = null;
      this.lastActivityAngle = null;
      this.sessionClosed = false;
      this.manualSetReps = new Map();
      this.manualBulkEntries = new Map();
      this.manualBulkTouched = false;
      this.completedExercises = new Set();
      this.exerciseNextSet = new Map();
    }
    this.modeSessions.set(this.workoutMode, previous);
    this.workoutMode = mode;
    const restOverlay = document.getElementById("hud-rest-overlay");
    if (restOverlay) restOverlay.style.display = this.isResting ? "flex" : "none";
    this.renderUpNextListUI();
    this.updateSessionTimerDisplay();
    return true;
  },

  manualSetKey() {
    return JSON.stringify([this.currentExerciseIdx, this.exerciseId, this.currentSet]);
  },

  changeManualReps(delta) {
    if (this.workoutMode !== "manual" || !this.isWorkingOut || this.isResting || this.sessionClosing) return false;
    this.repCount = delta === null ? 0 : Math.max(0, this.repCount + delta);
    this.manualSetReps.set(this.manualSetKey(), this.repCount);
    if (delta > 0) {
      this.manualBulkTouched = true;
      this.playVoiceEvent({kind: "rep", count: this.repCount});
      this.recordManualActivity();
    }
    return true;
  },

  getCurrentExerciseObj() {
    return this.exerciseList?.[this.currentExerciseIdx] || {
      id: this.exerciseId,
      name: this.exerciseName,
      reps: this.targetReps,
      hold_seconds: this.holdSeconds,
      rest_sec: this.restSeconds,
    };
  },

  isTimedExercise(ex) {
    const rawReps = String(ex?.reps ?? "").trim();
    if (/^\d+\s*(s|giây|sec)\b/i.test(rawReps)) return true;
    const text = `${ex?.id || ""} ${ex?.name || ""}`.toLowerCase();
    return /\b(plank|side_plank|wall_sit|hold|tĩnh|superman|march_in_place)\b/i.test(text);
  },

  formatTargetRepsDisplay(ex, repsValue) {
    const raw = String(repsValue ?? ex?.reps ?? 12).trim();
    if (/^\d+\s*(s|giây|sec)\b/i.test(raw)) {
      return raw.replace(/\s*(giây|sec)\b/i, "s");
    }
    return this.isTimedExercise(ex) ? `${parseInt(raw, 10) || 30}s` : `${raw} reps`;
  },

  getManualExerciseDefaults(ex) {
    const isTimed = this.isTimedExercise(ex);
    return {
      sets: Math.max(1, Math.min(10, parseInt(ex?.sets, 10) || 3)),
      reps: Math.max(1, Math.min(300, parseInt(ex?.reps, 10) || (isTimed ? 30 : (this.targetReps || 12)))),
      isTimed,
    };
  },

  getManualExercisesForBulk() {
    if (Array.isArray(this.exerciseList) && this.exerciseList.length > 0) {
      return this.exerciseList;
    }
    return [{
      id: this.exerciseId,
      name: this.exerciseName,
      sets: this.totalSets,
      reps: this.targetReps,
      primary_muscle: "",
    }];
  },

  renderManualBulkList() {
    if (typeof document === "undefined") return;
    const listEl = document.getElementById("manual-bulk-list");
    if (!listEl) return;

    const exercises = this.getManualExercisesForBulk();
    listEl.innerHTML = exercises.map((ex, idx) => {
      const defaults = this.getManualExerciseDefaults(ex);
      if (!this.manualBulkEntries.has(idx)) {
        this.manualBulkEntries.set(idx, { ...defaults });
      }
      const entry = this.manualBulkEntries.get(idx);
      const isTimed = Boolean(entry.isTimed ?? defaults.isTimed);
      const unitLabel = isTimed ? "Giây" : "Reps";
      const totalUnit = isTimed ? "s" : " reps";
      const rowTotal = (Number(entry.sets) || 0) * (Number(entry.reps) || 0);
      return `
        <div class="manual-bulk-row" data-ex-idx="${idx}" data-is-timed="${isTimed ? "1" : "0"}">
          <div class="manual-bulk-info">
            <div class="manual-bulk-name">${idx + 1}. ${escapeHtml(ex.name || "Bài tập")}</div>
            <div class="manual-bulk-target">Mục tiêu: ${defaults.sets} hiệp × ${defaults.reps}${isTimed ? "s" : ""}</div>
          </div>
          <div class="manual-bulk-inputs">
            <label class="manual-bulk-field">
              <span>Hiệp</span>
              <input type="number" inputmode="numeric" class="manual-bulk-input manual-bulk-sets" data-ex-idx="${idx}" min="0" max="10" value="${escapeHtml(entry.sets)}" />
            </label>
            <span class="manual-bulk-sep">×</span>
            <label class="manual-bulk-field">
              <span>${unitLabel}</span>
              <input type="number" inputmode="numeric" class="manual-bulk-input manual-bulk-reps" data-ex-idx="${idx}" min="0" max="300" value="${escapeHtml(entry.reps)}" />
            </label>
            <span class="manual-bulk-row-total" data-total-idx="${idx}">= ${rowTotal}${totalUnit}</span>
          </div>
        </div>
      `;
    }).join("");

    listEl.querySelectorAll(".manual-bulk-row").forEach((row) => {
      const idx = Number(row.getAttribute("data-ex-idx"));
      const isTimed = row.getAttribute("data-is-timed") === "1";
      const setsInput = row.querySelector(".manual-bulk-sets");
      const repsInput = row.querySelector(".manual-bulk-reps");
      const totalEl = row.querySelector(".manual-bulk-row-total");

      const onInputChange = (inputEl) => {
        inputEl.classList.remove("is-invalid");
        const prevEntry = this.manualBulkEntries.get(idx);
        const prevTotal = prevEntry
          ? Math.max(0, parseInt(prevEntry.sets, 10) || 0) * Math.max(0, parseInt(prevEntry.reps, 10) || 0)
          : 0;
        const sVal = Math.max(0, parseInt(setsInput?.value, 10) || 0);
        const rVal = Math.max(0, parseInt(repsInput?.value, 10) || 0);
        const nextTotal = sVal * rVal;
        this.manualBulkTouched = true;
        this.manualBulkEntries.set(idx, { sets: sVal, reps: rVal, isTimed });
        if (totalEl) totalEl.textContent = `= ${nextTotal}${isTimed ? "s" : " reps"}`;
        this.syncManualBulkToSetReps();
        this.updateSessionTimerDisplay();
        if (this.workoutMode === "manual" && this.isWorkingOut && !this.isResting && nextTotal > prevTotal) {
          this.recordManualActivity();
        }
      };

      setsInput?.addEventListener("input", () => onInputChange(setsInput));
      repsInput?.addEventListener("input", () => onInputChange(repsInput));
    });

    this.syncManualBulkToSetReps();
  },

  syncManualBulkToSetReps() {
    const exercises = this.getManualExercisesForBulk();
    const nextMap = new Map();
    let activeExCount = 0;
    let totalSetsDone = 0;
    let totalRepsDone = 0;
    let totalTimedSecDone = 0;

    exercises.forEach((ex, idx) => {
      const defaults = this.getManualExerciseDefaults(ex);
      const entry = this.manualBulkEntries.get(idx) || defaults;
      const isTimed = Boolean(entry.isTimed ?? defaults.isTimed);
      const sets = Math.max(0, parseInt(entry.sets, 10) || 0);
      const val = Math.max(0, parseInt(entry.reps, 10) || 0);
      if (sets > 0 && val > 0) {
        activeExCount++;
        totalSetsDone += sets;
        if (isTimed) {
          totalTimedSecDone += sets * val;
        } else {
          totalRepsDone += sets * val;
          const exId = ex?.id || this.exerciseId;
          for (let s = 1; s <= sets; s++) {
            nextMap.set(JSON.stringify([idx, exId, s]), val);
          }
        }
      }
    });

    this.manualSetReps = nextMap;

    if (typeof document !== "undefined") {
      const summaryEl = document.getElementById("manual-bulk-summary");
      if (summaryEl) {
        const parts = [`<b>${activeExCount} bài</b>`, `<b>${totalSetsDone} hiệp</b>`];
        if (totalRepsDone > 0 || totalTimedSecDone === 0) parts.push(`<b>${totalRepsDone} reps</b>`);
        if (totalTimedSecDone > 0) parts.push(`<b>${totalTimedSecDone}s giữ tĩnh</b>`);
        summaryEl.innerHTML = `Tổng buổi tập: ${parts.join(" · ")}`;
      }
    }

    if (this.workoutMode === "manual") {
      const curEntry = this.manualBulkEntries.get(this.currentExerciseIdx);
      const curTimed = Boolean(curEntry?.isTimed ?? this.isTimedExercise(exercises[this.currentExerciseIdx]));
      const curTotal = !curTimed && curEntry
        ? Math.max(0, (parseInt(curEntry.sets, 10) || 0) * (parseInt(curEntry.reps, 10) || 0))
        : 0;
      this.repCount = curTotal;
      if (typeof document !== "undefined") {
        const countEl = document.getElementById("hud-rep-count");
        const repTargetTotal = exercises.reduce((sum, ex) => {
          const d = this.getManualExerciseDefaults(ex);
          return d.isTimed ? sum : sum + d.sets * d.reps;
        }, 0);
        const timedTargetTotal = exercises.reduce((sum, ex) => {
          const d = this.getManualExerciseDefaults(ex);
          return d.isTimed ? sum + d.sets * d.reps : sum;
        }, 0);
        const circleLabel = document.querySelector(".rep-label");
        if (repTargetTotal > 0 || totalRepsDone > 0) {
          if (countEl) countEl.textContent = totalRepsDone;
          if (circleLabel) circleLabel.textContent = `/ ${Math.max(1, repTargetTotal)} REPS`;
          const circle = document.getElementById("rep-progress-circle");
          if (circle) {
            const pct = Math.min(1, totalRepsDone / Math.max(1, repTargetTotal));
            circle.style.strokeDashoffset = `${440 - 440 * pct}`;
          }
        } else {
          if (countEl) countEl.textContent = totalTimedSecDone;
          if (circleLabel) circleLabel.textContent = `/ ${Math.max(1, timedTargetTotal)} GIÂY`;
          const circle = document.getElementById("rep-progress-circle");
          if (circle) {
            const pct = Math.min(1, totalTimedSecDone / Math.max(1, timedTargetTotal));
            circle.style.strokeDashoffset = `${440 - 440 * pct}`;
          }
        }
      }
    }
  },

  validateManualBulkInputs() {
    const listEl = typeof document !== "undefined" ? document.getElementById("manual-bulk-list") : null;
    if (!listEl) return true;

    listEl.querySelectorAll(".is-invalid").forEach((el) => el.classList.remove("is-invalid"));

    const exercises = this.getManualExercisesForBulk();
    const rows = Array.from(listEl.querySelectorAll(".manual-bulk-row"));
    let totalVolumeAll = 0;

    for (const row of rows) {
      const idx = Number(row.getAttribute("data-ex-idx"));
      const isTimed = row.getAttribute("data-is-timed") === "1";
      const exName = exercises[idx]?.name || "Bài tập";
      const setsInput = row.querySelector(".manual-bulk-sets");
      const repsInput = row.querySelector(".manual-bulk-reps");
      const setsRaw = String(setsInput?.value ?? "").trim();
      const repsRaw = String(repsInput?.value ?? "").trim();

      if (!/^\d+$/.test(setsRaw) || Number(setsRaw) > 10) {
        setsInput?.classList.add("is-invalid");
        setsInput?.focus();
        setsInput?.scrollIntoView({ block: "nearest" });
        Toast.error(`Bài "${exName}": Số hiệp phải là số nguyên từ 0 đến 10.`);
        return false;
      }
      if (!/^\d+$/.test(repsRaw) || Number(repsRaw) > 300) {
        repsInput?.classList.add("is-invalid");
        repsInput?.focus();
        repsInput?.scrollIntoView({ block: "nearest" });
        Toast.error(`Bài "${exName}": ${isTimed ? "Số giây mỗi hiệp" : "Số reps mỗi hiệp"} phải là số nguyên từ 0 đến 300.`);
        return false;
      }

      const sets = Number(setsRaw);
      const reps = Number(repsRaw);
      this.manualBulkEntries.set(idx, { sets, reps, isTimed });
      totalVolumeAll += sets * reps;
    }

    if (totalVolumeAll <= 0) {
      const firstSets = listEl.querySelector(".manual-bulk-sets");
      firstSets?.classList.add("is-invalid");
      firstSets?.focus();
      Toast.error("Vui lòng nhập ít nhất 1 hiệp và 1 rep hoặc 1 giây giữ trước khi hoàn thành buổi tập.");
      return false;
    }

    this.syncManualBulkToSetReps();
    this.recordManualActivity();
    return true;
  },

  recordManualActivity(resting = undefined) {
    if (resting === undefined) {
      this.lastWorkoutActivityAt = Date.now();
      this.syncActiveTimer(this.lastWorkoutActivityAt);
    }
    const sessionId = this.sessionId;
    if (!sessionId || typeof API.session?.recordActivity !== "function") return;
    this.manualActivityRequest = this.manualActivityRequest
      .catch(() => false)
      .then(() => API.session.recordActivity(sessionId, resting))
      .catch((error) => {
        console.error("Could not sync manual workout activity:", error);
        if (!this.manualActivitySyncWarned) {
          Toast.warning?.("Không đồng bộ được hoạt động tập thủ công; thời gian thực tế có thể không được tính streak.");
          this.manualActivitySyncWarned = true;
        }
        return false;
      });
  },

  startRestTimer(seconds = null, nextInfo = "", onFinishCallback = null, resumeExisting = false) {
    this.isResting = true;
    this.syncActiveTimer();
    if (this.videoSourceType === "file" && this.videoEl && !this.videoEl.paused && !this.videoEl.ended) {
      this.videoEl.pause();
      this._videoPausedByRest = true;
    }
    if (!resumeExisting) {
      if (this.sessionId && typeof API.session?.recordActivity === "function") {
        if (this.workoutMode === "manual") {
          this.recordManualActivity(true);
        } else {
          void Promise.resolve(API.session.recordActivity(this.sessionId, true)).catch(() => false);
        }
      }
      this.restDurationSec = seconds ?? this.restDurationSec ?? 60;
      this.restSeconds = this.restDurationSec;
      this.restCurrentTotalSec = this.restDurationSec;
      this.restRemainingSec = this.restDurationSec;
      this.restSoundPlayed = { 3: false, 2: false, 1: false, 0: false };
      this.onRestFinishCallback = onFinishCallback;
      this.restNextInfo = nextInfo;
    }

    clearInterval(this.restTimerInterval);
    if (this.restRemainingSec === 0) {
      this.finishRestPeriod();
      return;
    }

    const overlay = document.getElementById("hud-rest-overlay");
    const nextInfoEl = document.getElementById("rest-next-info");
    const manualRestBtn = document.getElementById("btn-manual-trigger-rest");

    if (nextInfoEl) {
      nextInfoEl.textContent = this.restNextInfo || `Chuẩn bị: Hiệp ${this.currentSet}/${this.totalSets} — ${this.exerciseName}`;
    }

    if (overlay) {
      overlay.style.display = "flex";
    }

    if (!resumeExisting) this.speak(`Bắt đầu nghỉ giữa hiệp ${this.restRemainingSec} giây.`);
    this.updateRestDisplay();

    const interval = setInterval(() => {
      this.restRemainingSec = Math.max(0, this.restRemainingSec - 1);
      this.updateRestDisplay();

      const rem = this.restRemainingSec;

      if (rem === 3 && !this.restSoundPlayed[3]) {
        this.restSoundPlayed[3] = true;
        this.playBeep(587, 0.2);
        this.speak("Ba");
      } else if (rem === 2 && !this.restSoundPlayed[2]) {
        this.restSoundPlayed[2] = true;
        this.playBeep(659, 0.2);
        this.speak("Hai");
      } else if (rem === 1 && !this.restSoundPlayed[1]) {
        this.restSoundPlayed[1] = true;
        this.playBeep(880, 0.25);
        this.speak("Một");
      } else if (rem === 0 && !this.restSoundPlayed[0]) {
        this.restSoundPlayed[0] = true;
        this.playChime();
        this.speak("Hết giờ nghỉ! Vào hiệp mới nào!");
        Toast.success("🔔 Hết giờ nghỉ! Sẵn sàng vào hiệp mới!");
        clearInterval(this.restTimerInterval);
        setTimeout(() => {
          if (this.restTimerInterval === interval) this.finishRestPeriod();
        }, 800);
      }
    }, 1000);
    this.restTimerInterval = interval;
  },

  updateRestDisplay() {
    const rem = this.restRemainingSec;
    const total = Math.max(1, this.restCurrentTotalSec || this.restDurationSec);
    const m = String(Math.floor(rem / 60)).padStart(2, "0");
    const s = String(rem % 60).padStart(2, "0");
    const formatted = `${m}:${s}`;

    const countdownEl = document.getElementById("rest-countdown-val");
    if (countdownEl) {
      countdownEl.textContent = formatted;
      if (rem <= 5) {
        countdownEl.classList.add("urgent");
      } else {
        countdownEl.classList.remove("urgent");
      }
    }

    const progressBar = document.getElementById("rest-progress-bar");
    if (progressBar) {
      const pct = Math.max(0, Math.min(100, (rem / total) * 100));
      progressBar.style.width = `${pct}%`;
      if (rem <= 5) {
        progressBar.style.background = "linear-gradient(90deg, #f59e0b, #ef4444)";
      } else {
        progressBar.style.background = "linear-gradient(90deg, #38bdf8, #4ade80)";
      }
    }

    const manualRestBtn = document.getElementById("btn-manual-trigger-rest");
    if (manualRestBtn) {
      manualRestBtn.textContent = this.isResting ? `⏱️ Đang nghỉ: ${formatted}` : `⏱️ Bật nghỉ (${this.restDurationSec}s)`;
    }

    const sidebarRestBtn = document.getElementById("btn-sidebar-trigger-rest");
    if (sidebarRestBtn) {
      sidebarRestBtn.textContent = this.isResting ? `⏱️ Đang nghỉ: ${formatted}` : `⏱️ Bật đồng hồ nghỉ (${this.restDurationSec}s)`;
    }
  },

  getNowMs() {
    return typeof performance !== "undefined" && typeof performance.now === "function"
      ? performance.now()
      : Date.now();
  },

  ensureExerciseTrackingMaps() {
    if (typeof this.completedExercises?.has !== "function") this.completedExercises = new Set();
    if (typeof this.exerciseNextSet?.get !== "function" || typeof this.exerciseNextSet?.set !== "function") {
      this.exerciseNextSet = new Map();
    }
  },

  getExerciseTargetSet(targetIdx, totalSets) {
    this.ensureExerciseTrackingMaps();
    const saved = this.exerciseNextSet.get(targetIdx);
    return Number.isInteger(saved) ? Math.max(1, Math.min(totalSets, saved)) : 1;
  },

  recordCurrentExerciseProgressBeforeLeave() {
    this.ensureExerciseTrackingMaps();
    if (
      this.currentExerciseIdx >= 0
      && this.currentExerciseIdx < (this.exerciseList?.length || 0)
      && !this.completedExercises.has(this.currentExerciseIdx)
    ) {
      this.exerciseNextSet.set(this.currentExerciseIdx, Math.max(1, this.currentSet || 1));
    }
    if (this.workoutMode !== "ai" || !(this.targetReps > 0) || this.repCount < this.targetReps) return;
    if (this.currentSet < this.totalSets) {
      this.exerciseNextSet.set(this.currentExerciseIdx, this.currentSet + 1);
    } else {
      this.completedExercises.add(this.currentExerciseIdx);
      this.exerciseNextSet.set(this.currentExerciseIdx, this.totalSets);
    }
  },

  finishRestPeriod() {
    clearInterval(this.restTimerInterval);
    this.restTimerInterval = null;
    this.isResting = false;
    this.videoExerciseSync?.suppressFor?.(this.getNowMs(), 3500);
    this.videoShallowTracker?.reset?.();
    this.lastWorkoutActivityAt = Date.now();
    this.syncActiveTimer(this.lastWorkoutActivityAt);
    if (this.workoutMode === "manual" && this.isWorkingOut) {
      this.recordManualActivity();
    }

    const overlay = document.getElementById("hud-rest-overlay");
    if (overlay) {
      overlay.style.display = "none";
    }
    const shouldResumeVideo = Boolean(this._videoPausedByRest);
    this._videoPausedByRest = false;
    const resumeVideoIfNeeded = () => {
      if (shouldResumeVideo && this.videoSourceType === "file" && this.videoEl && this.videoEl.paused && !this.videoEl.ended && this.isWorkingOut && !this.isResting) {
        this.videoEl.play?.().catch?.(() => {});
      }
    };

    const manualRestBtn = document.getElementById("btn-manual-trigger-rest");
    if (manualRestBtn) {
      manualRestBtn.textContent = `⏱️ Bật nghỉ (${this.restDurationSec}s)`;
    }

    const sidebarRestBtn = document.getElementById("btn-sidebar-trigger-rest");
    if (sidebarRestBtn) {
      sidebarRestBtn.textContent = `⏱️ Bật đồng hồ nghỉ (${this.restDurationSec}s)`;
    }

    if (this.onRestFinishCallback) {
      const cb = this.onRestFinishCallback;
      this.onRestFinishCallback = null;
      const result = cb();
      if (result && typeof result.then === "function") {
        void result.finally(resumeVideoIfNeeded);
      } else {
        resumeVideoIfNeeded();
      }
    } else if (
      this.workoutMode === "ai" &&
      (this.setCompletionPending || (this.targetReps > 0 && this.repCount >= this.targetReps))
    ) {
      clearTimeout(this.setCompletionTimer);
      this.setCompletionTimer = null;
      this.ensureExerciseTrackingMaps();
      if (this.currentSet < this.totalSets) {
        this.poseEpoch++;
        this.currentSet++;
        this.exerciseNextSet.set(this.currentExerciseIdx, this.currentSet);
        this.setCompletionPending = false;
        this.repCount = 0;
        this.currentState = "WAITING_FOR_UP";
        this.currentDepthPct = 0;
        this.updateSetsDisplay();
        this.renderUpNextListUI();
        this.speak(`Bắt đầu hiệp ${this.currentSet}! Cố lên!`);
        resumeVideoIfNeeded();
      } else {
        this.completedExercises.add(this.currentExerciseIdx);
        this.exerciseNextSet.set(this.currentExerciseIdx, this.totalSets);
        this.setCompletionPending = false;
        if (this.currentExerciseIdx + 1 < this.exerciseList.length) {
          void Promise.resolve(this.advanceToNextExerciseAfterRest()).finally(resumeVideoIfNeeded);
        } else {
          this.finishWorkout();
        }
      }
    } else {
      resumeVideoIfNeeded();
      this.updateSetsDisplay();
      this.speak(`Bắt đầu hiệp ${this.currentSet}! Cố lên!`);
    }
  },

  adjustRestTimer(secondsDelta) {
    this.restRemainingSec = Math.max(5, this.restRemainingSec + secondsDelta);
    this.restCurrentTotalSec = Math.max(this.restRemainingSec, this.restCurrentTotalSec || this.restDurationSec);
    this.updateRestDisplay();
    Toast.info(`Đã điều chỉnh thời gian nghỉ: ${this.restRemainingSec}s`);
  },

  setRestTimerPreset(seconds) {
    this.restDurationSec = seconds;
    this.restCurrentTotalSec = seconds;
    this.restRemainingSec = seconds;
    this.restSoundPlayed = { 3: false, 2: false, 1: false, 0: false };
    this.updateRestDisplay();
    Toast.info(`Đặt thời gian nghỉ: ${seconds}s`);
  },

  skipRestTimer() {
    this.finishRestPeriod();
    Toast.info("Đã bỏ qua thời gian nghỉ! Bắt đầu hiệp mới.");
  },

  completeCurrentSet() {
    clearTimeout(this.setCompletionTimer);
    this.setCompletionTimer = null;
    if (this.isResting) {
      this.skipRestTimer();
      return;
    }
    if (this.workoutMode === "manual") {
      this.recordManualActivity();
    } else {
      this.lastWorkoutActivityAt = Date.now();
    }
    this.ensureExerciseTrackingMaps();
    this.videoExerciseSync?.reset?.();
    this.videoShallowTracker?.reset?.();

    if (this.currentSet < this.totalSets) {
      this.poseEpoch++;
      this.stopVoice();
      const finishedSet = this.currentSet;
      this.currentSet++;
      this.exerciseNextSet.set(this.currentExerciseIdx, this.currentSet);
      this.setCompletionPending = false;
      this.repCount = this.workoutMode === "manual" ? this.manualSetReps.get(this.manualSetKey()) ?? 0 : 0;
      this.currentState = "WAITING_FOR_UP";
      this.currentDepthPct = 0;
      this.updateSetsDisplay();
      this.renderUpNextListUI();
      Toast.success(`Hoàn thành hiệp ${finishedSet}/${this.totalSets}! Nghỉ ngơi hồi phục.`);
      this.startRestTimer(
        this.restDurationSec,
        `Chuẩn bị: Hiệp ${this.currentSet}/${this.totalSets} — ${this.exerciseName}`
      );
    } else {
      this.completedExercises.add(this.currentExerciseIdx);
      this.exerciseNextSet.set(this.currentExerciseIdx, this.totalSets);
      Toast.success(`🎉 Xuất sắc! Hoàn thành toàn bộ ${this.totalSets} hiệp ${this.exerciseName}!`);
      this.speak(`Xuất sắc! Bạn đã hoàn thành toàn bộ các hiệp của bài ${this.exerciseName}.`);

      if (this.currentExerciseIdx + 1 < this.exerciseList.length) {
        this.setCompletionPending = true;
        const nextEx = this.exerciseList[this.currentExerciseIdx + 1];
        this.startRestTimer(
          nextEx.rest_sec ?? 60,
          `Chuẩn bị bài tiếp theo: ${nextEx.name} (Hiệp 1/${nextEx.sets || 3})`,
          () => this.advanceToNextExerciseAfterRest()
        );
      } else {
        setTimeout(() => {
          this.finishWorkout();
        }, 1000);
      }
    }
  },

  skipToNextExercise() {
    return this.jumpToExercise(this.currentExerciseIdx + 1);
  },

  async advanceToNextExerciseAfterRest() {
    if (this.poseSwitchRequest) {
      await Promise.resolve(this.poseSwitchRequest).catch(() => false);
    }
    let ok = await this.skipToNextExercise();
    if (!ok && this.currentExerciseIdx + 1 < this.exerciseList.length && !this.sessionClosed && !this.sessionClosing) {
      await new Promise((resolve) => setTimeout(resolve, 0));
      ok = await this.skipToNextExercise();
    }
    return ok;
  },

  async jumpToExercise(targetIdx, options = {}) {
    if (targetIdx < 0 || targetIdx >= this.exerciseList.length) return false;

    this.recordCurrentExerciseProgressBeforeLeave();
    const targetEx = this.exerciseList[targetIdx];
    const exerciseId = targetEx.id || "squat";
    const exerciseName = targetEx.name || "Bài tập";
    const targetReps = parseInt(targetEx.reps) || 12;
    const totalSets = parseInt(targetEx.sets) || 3;
    const targetSet = Number.isInteger(options.setNumber)
      ? Math.max(1, Math.min(totalSets, options.setNumber))
      : this.getExerciseTargetSet(targetIdx, totalSets);
    const switched = await this.syncPoseExercise(exerciseId, exerciseName, targetReps, targetSet, totalSets, targetIdx);
    if (!switched) return false;

    clearInterval(this.restTimerInterval);
    this.restTimerInterval = null;
    this.isResting = false;
    this.syncActiveTimer();
    const overlay = document.getElementById("hud-rest-overlay");
    if (overlay) overlay.style.display = "none";

    this.ensureExerciseTrackingMaps();
    this.exerciseNextSet.set(targetIdx, targetSet);
    this.currentExerciseIdx = targetIdx;
    this.setCompletionPending = false;
    this.postureGateBlocked = false;
    this._lastMeasuredSide = null;
    this.onRestFinishCallback = null;
    this.exerciseId = exerciseId;
    this.exerciseName = exerciseName;
    this.targetReps = targetReps;
    this.totalSets = totalSets;
    this.holdSeconds = targetEx.hold_seconds ?? 0;
    this.restSeconds = targetEx.rest_sec ?? 60;
    this.restDurationSec = this.restSeconds;
    this.currentSet = targetSet;
    this.currentState = switched?.state || "STATE_UP";
    this.currentDepthPct = 0;
    this.repCount = this.workoutMode === "manual"
      ? this.manualSetReps.get(this.manualSetKey()) ?? 0
      : switched.rep_count ?? 0;
    this._lastLoggedPositionWarning = null;
    this._kneeValgusStartAt = null;
    if (!options.autoSync) {
      this.videoExerciseSync?.suppressFor?.(this.getNowMs(), 3500);
    }
    this.videoShallowTracker?.reset?.();

    this.updateSetsDisplay();
    this.renderUpNextListUI();
    this.renderManualBulkList();

    if (options.autoSync) {
      Toast.success(`🤖 AI tự đồng bộ sang bài: ${this.exerciseName}!`);
      this.speak(`AI nhận diện bạn đã chuyển sang bài ${this.exerciseName}. Đã tự động đồng bộ bộ đếm.`);
    } else {
      Toast.success(`🎯 Chuyển sang bài: ${this.exerciseName}!`);
      this.speak(`Bắt đầu bài tập ${this.exerciseName}. Mục tiêu ${this.targetReps} lần.`);
    }
    return true;
  },

  resetVideoReviewState() {
    this.videoReviewEvents = [];
    this.videoExerciseReps = new Map();
    this.videoReviewInspectionMode = false;
    this._autoSwitchInFlight = false;
    this._lastVideoLogKeyAt = new Map();
    this._kneeValgusStartAt = null;
    this._lastLoggedPositionWarning = null;
    this.videoExerciseSync?.reset?.();
    this.videoShallowTracker?.reset?.();
    const panel = typeof document !== "undefined" ? document.getElementById("hud-video-review") : null;
    if (panel && this.videoSourceType !== "file") {
      panel.style.display = "none";
      panel.innerHTML = "";
    }
  },

  recordVideoReviewEvent({ kind, severity = "warn", message, videoTime = 0, exerciseName = this.exerciseName, cooldownMs = 3000 } = {}) {
    if (!kind || !message) return false;
    const nowMs = typeof performance !== "undefined" && typeof performance.now === "function"
      ? performance.now()
      : Date.now();
    const dedupKey = `${kind}:${exerciseName || ""}`;
    if (!(this._lastVideoLogKeyAt instanceof Map)) this._lastVideoLogKeyAt = new Map();
    const lastLoggedAt = this._lastVideoLogKeyAt.get(dedupKey) ?? -Infinity;
    if (nowMs - lastLoggedAt < cooldownMs) return false;
    this._lastVideoLogKeyAt.set(dedupKey, nowMs);

    if (!Array.isArray(this.videoReviewEvents)) this.videoReviewEvents = [];
    const sec = Math.max(0, Number(videoTime) || 0);
    const timeLabel = typeof formatVideoTime === "function"
      ? formatVideoTime(sec)
      : `${String(Math.floor(sec / 60)).padStart(2, "0")}:${String(Math.floor(sec % 60)).padStart(2, "0")}`;
    this.videoReviewEvents.push({
      kind,
      severity,
      message,
      videoTime: sec,
      timeLabel,
      exerciseName: exerciseName || "Bài tập",
    });
    if (this.videoReviewEvents.length > 40) {
      this.videoReviewEvents = this.videoReviewEvents.slice(-40);
    }
    this.renderVideoReviewPanel();
    return true;
  },

  getVideoReviewChipsHtml() {
    return this.videoExerciseReps instanceof Map && this.videoExerciseReps.size > 0
      ? [...this.videoExerciseReps.values()]
          .map((item) => `<span class="video-ex-chip">${escapeHtml(item.name)}: <b>${item.reps}/${item.target}</b> reps</span>`)
          .join("")
      : `<span class="video-ex-chip">${escapeHtml(this.exerciseName)}: <b>${this.repCount || 0}/${this.targetReps || 12}</b> reps</span>`;
  },

  updateVideoReviewChips() {
    if (typeof document === "undefined" || this.videoSourceType !== "file") return;
    const chipsEl = document.getElementById("video-review-chips");
    if (!chipsEl) {
      this.renderVideoReviewPanel();
      return;
    }
    chipsEl.innerHTML = this.getVideoReviewChipsHtml();
  },

  renderVideoReviewPanel(ended = false) {
    if (typeof document === "undefined") return;
    const panel = document.getElementById("hud-video-review");
    if (!panel) return;
    if (this.videoSourceType !== "file") {
      panel.style.display = "none";
      return;
    }
    panel.style.display = "flex";

    const v = this.videoEl;
    const formatSec = (s) => (typeof formatVideoTime === "function"
      ? formatVideoTime(s)
      : `${String(Math.floor(Math.max(0, s || 0) / 60)).padStart(2, "0")}:${String(Math.floor(Math.max(0, s || 0) % 60)).padStart(2, "0")}`);
    const curStr = formatSec(v?.currentTime || 0);
    const durStr = Number.isFinite(v?.duration) && v.duration > 0 ? ` / ${formatSec(v.duration)}` : "";
    const playLabel = !v || v.paused || v.ended || ended ? "▶️ Phát" : "⏸️ Tạm dừng";
    const syncLabel = this.videoAutoSyncEnabled ? "🤖 Tự chuyển bài: Bật" : "⏸️ Tự chuyển bài: Tắt";
    const chipsHtml = this.getVideoReviewChipsHtml();

    const events = Array.isArray(this.videoReviewEvents) ? this.videoReviewEvents : [];
    const listHtml = events.length > 0
      ? events
          .map((ev) => {
            const sevClass = ev.severity === "info" ? "is-info" : "is-warn";
            const sevIcon = ev.kind === "auto_switch" ? "🔄" : (ev.severity === "info" ? "ℹ️" : "⚠️");
            return `
              <div class="video-review-item ${sevClass}">
                <button type="button" class="video-seek-btn" data-seek-sec="${ev.videoTime.toFixed(2)}" title="Tua đến mốc này để xem lại">
                  ⏱ ${escapeHtml(ev.timeLabel)}
                </button>
                <span class="video-review-icon">${sevIcon}</span>
                <div class="video-review-body">
                  <span class="video-review-ex">${escapeHtml(ev.exerciseName)}</span>
                  <span class="video-review-msg">${escapeHtml(ev.message)}</span>
                </div>
              </div>
            `;
          })
          .join("")
      : `<div class="video-review-empty">${
          ended || v?.ended
            ? "✅ Không phát hiện lỗi kỹ thuật hay sai khớp nào trong toàn bộ video!"
            : "🕵️ AI đang theo dõi video: lỗi kỹ thuật (squat nông, chụm gối, góc quay) và tự chuyển bài sẽ ghi dấu thời gian tại đây."
        }</div>`;

    panel.innerHTML = `
      <div class="video-review-header">
        <div class="video-review-title-group">
          <strong style="font-size: 0.9rem; color: var(--text-primary);">🎬 Nhật ký phân tích & Lỗi kỹ thuật Video</strong>
          <span class="badge badge-info" id="video-time-readout">${escapeHtml(curStr + durStr)}</span>
          ${this.videoReviewInspectionMode ? '<span class="badge video-inspection-badge">🔍 Chế độ xem lại (không đếm thêm rep)</span>' : ""}
        </div>
        <div class="video-review-controls">
          <button type="button" class="btn btn-outline btn-xs" id="btn-video-play-pause">${playLabel}</button>
          <button type="button" class="btn btn-xs video-sync-pill ${this.videoAutoSyncEnabled ? "active" : ""}" id="btn-toggle-auto-sync">${syncLabel}</button>
        </div>
      </div>
      <div class="video-review-chips" id="video-review-chips">${chipsHtml}</div>
      <div class="video-review-log" id="video-review-log">${listHtml}</div>
    `;
  },

  seekVideoToReviewTime(seconds) {
    const v = this.videoEl;
    if (!v || this.videoSourceType !== "file") return;
    const target = Math.max(0, (Number(seconds) || 0) - 0.3);
    this.videoReviewInspectionMode = true;
    v.pause();
    try {
      const maxDur = Number.isFinite(v.duration) && v.duration > 0 ? v.duration : target;
      v.currentTime = Math.min(maxDur, target);
    } catch (err) {
      console.debug("Video seek failed:", err);
    }
    this.renderVideoReviewPanel(Boolean(v.ended));
    Toast.info("🔍 Đã tua tới mốc thời gian lỗi (chế độ xem lại, không đếm thêm rep).");
  },

  async handleAutoExerciseSync(decision, videoTime = 0, now = 0) {
    if (!decision || decision.action === "none") return false;
    const isFileSource = this.videoSourceType === "file";
    const isCameraSource = this.videoSourceType === "camera";
    if ((!isFileSource && !isCameraSource) || !this.videoAutoSyncEnabled || this.videoReviewInspectionMode) {
      return false;
    }
    if (
      this._autoSwitchInFlight ||
      this.poseSwitchRequest ||
      this.hudActionPending ||
      this.setCompletionTimer ||
      this.setCompletionPending ||
      this.sessionClosing ||
      this.sessionClosed
    ) {
      return false;
    }

    if (decision.action === "switch") {
      const targetIdx = decision.targetIdx;
      if (
        !Number.isInteger(targetIdx) ||
        targetIdx === this.currentExerciseIdx ||
        targetIdx < 0 ||
        targetIdx >= (this.exerciseList?.length || 0) ||
        (typeof this.completedExercises?.has === "function" && this.completedExercises.has(targetIdx))
      ) {
        return false;
      }
      this._autoSwitchInFlight = true;
      const prevName = this.exerciseName;
      const prevReps = this.repCount || 0;
      const prevTarget = this.targetReps || 12;
      try {
        const ok = await this.jumpToExercise(targetIdx, { autoSync: true });
        if (!ok || (this.videoSourceType !== "file" && this.videoSourceType !== "camera")) return false;
        this.videoExerciseSync?.notifySwitched?.(now);
        this.videoShallowTracker?.reset?.();
        if (Array.isArray(decision.bufferedFrames) && decision.bufferedFrames.length > 0) {
          this._replayAutoSyncFrames?.(decision.bufferedFrames);
        }
        if (this.videoSourceType === "file") {
          if (!(this.videoExerciseReps instanceof Map)) this.videoExerciseReps = new Map();
          this.videoExerciseReps.set(targetIdx, {
            id: this.exerciseId,
            name: this.exerciseName,
            reps: this.repCount || 0,
            target: this.targetReps || 12,
          });
          this.recordVideoReviewEvent({
            kind: "auto_switch",
            severity: "info",
            videoTime,
            exerciseName: this.exerciseName,
            cooldownMs: 2000,
            message: `AI nhận diện bạn đã chuyển từ ${prevName} (${prevReps}/${prevTarget} reps) sang ${this.exerciseName} — đã tự đồng bộ bộ đếm!`,
          });
        }
        return true;
      } finally {
        this._autoSwitchInFlight = false;
      }
    }

    if (decision.action === "mismatch" && isFileSource) {
      this.recordVideoReviewEvent({
        kind: "mismatch_hint",
        severity: "warn",
        videoTime,
        exerciseName: this.exerciseName,
        cooldownMs: 12000,
        message: `Động tác trong video giống "${decision.detectedLabel}" trong khi HUD đang chọn ${this.exerciseName} (buổi tập hiện chỉ có 1 bài).`,
      });
      return true;
    }

    return false;
  },

  async swapCurrentExercise(substituteName, substituteId = null) {
    if (!substituteName) return;
    const switched = await this.syncPoseExercise(
      substituteId || this.exerciseId, substituteName, this.targetReps, this.currentSet, this.totalSets
    );
    if (!switched) return;
    const currentEx = this.exerciseList[this.currentExerciseIdx];
    if (currentEx) {
      currentEx.originalName = currentEx.originalName || currentEx.name;
      currentEx.name = substituteName;
      if (substituteId) currentEx.id = substituteId;
    }
    this.exerciseName = substituteName;
    if (substituteId) this.exerciseId = substituteId;
    this.repCount = this.workoutMode === "manual"
      ? this.manualSetReps.get(this.manualSetKey()) ?? 0
      : switched.rep_count ?? 0;

    this.updateSetsDisplay();
    this.renderUpNextListUI();
    this.renderManualBulkList();

    Toast.success(`🔄 Đã đổi sang bài tập: ${substituteName}!`);
    this.speak(`Đã đổi sang bài ${substituteName}.`);
  },

  updateSetsDisplay() {
    const curEx = this.getCurrentExerciseObj();
    const isCurTimed = this.isTimedExercise(curEx);
    const curTargetDisplay = this.formatTargetRepsDisplay(curEx, curEx?.reps ?? this.targetReps);

    const titleText = document.getElementById("hud-exercise-title-text");
    if (titleText) titleText.textContent = this.exerciseName;

    const targetEl = document.getElementById("hud-target-text");
    if (targetEl) {
      targetEl.textContent = `Mục tiêu: ${curTargetDisplay}${this.holdSeconds && !isCurTimed ? ` · Giữ ${this.holdSeconds}s mỗi rep` : ""} · Nghỉ ${this.restSeconds}s`;
    }

    const setBadge = document.getElementById("hud-set-badge");
    if (setBadge) setBadge.textContent = `Hiệp ${this.currentSet}/${this.totalSets}`;

    const circleLabel = document.querySelector(".rep-label");
    if (circleLabel && this.workoutMode !== "manual") {
      circleLabel.textContent = `/ ${this.targetReps} ${isCurTimed ? "GIÂY" : "REPS"}`;
    }

    const countEl = document.getElementById("hud-rep-count");
    if (countEl && this.workoutMode !== "manual") countEl.textContent = this.repCount;

    if (!this.isResting) {
      const sidebarRestBtn = document.getElementById("btn-sidebar-trigger-rest");
      if (sidebarRestBtn) sidebarRestBtn.textContent = `⏱️ Bật đồng hồ nghỉ (${this.restDurationSec}s)`;
      const manualRestBtn = document.getElementById("btn-manual-trigger-rest");
      if (manualRestBtn) manualRestBtn.textContent = `⏱️ Bật nghỉ (${this.restDurationSec}s)`;
    }

    if (this.workoutMode === "manual") {
      this.syncManualBulkToSetReps();
    }

    this.updateHUDDisplay(this.currentAngle, this.currentState, this.currentDepthPct, null);
  },

  renderUpNextListUI() {
    const container = document.getElementById("up-next-cards-container");
    const progressBadge = document.getElementById("up-next-progress-badge");
    const setsHint = document.getElementById("up-next-sets-hint");
    if (setsHint) {
      setsHint.textContent = `Tự động chuyển bài khi xong đủ ${this.totalSets} hiệp`;
    }
    if (!container) return;

    if (progressBadge) {
      progressBadge.textContent = `Bài ${this.currentExerciseIdx + 1}/${this.exerciseList.length}`;
    }

    if (!this.exerciseList || this.exerciseList.length === 0) {
      container.innerHTML = `<div style="color: var(--text-muted); font-size: 0.85rem; padding: 0.5rem 0;">Không có bài tập tiếp theo.</div>`;
      return;
    }

    container.innerHTML = this.exerciseList.map((ex, idx) => {
      const isCompleted =
        typeof this.completedExercises?.has === "function" &&
        this.completedExercises.has(idx) &&
        idx !== this.currentExerciseIdx;
      const isActive = idx === this.currentExerciseIdx;

      const totalSets = ex.sets || 3;
      const reps = ex.reps || 12;
      const repsDisplay = this.formatTargetRepsDisplay(ex, reps);
      const restSec = ex.rest_sec || 60;
      const muscle = ex.primary_muscle || "Toàn thân";

      const savedNextSet = typeof this.exerciseNextSet?.get === "function" ? this.exerciseNextSet.get(idx) : undefined;
      const videoLoggedReps = typeof this.videoExerciseReps?.get === "function" ? (this.videoExerciseReps.get(idx)?.reps || 0) : 0;
      const bulkEntry = typeof this.manualBulkEntries?.get === "function" ? this.manualBulkEntries.get(idx) : null;
      const isPausedOrPartial = !isCompleted && !isActive && (
        idx < this.currentExerciseIdx ||
        (Number.isInteger(savedNextSet) && savedNextSet > 1) ||
        videoLoggedReps > 0
      );

      if (isCompleted) {
        return `
          <div class="up-next-item completed">
            <div class="up-next-item-main">
              <div class="up-next-title-row">
                <span class="up-next-name">✅ ${idx + 1}. ${escapeHtml(ex.name)}</span>
                <span class="badge badge-success" style="font-size: 0.72rem; padding: 0.15rem 0.5rem;">ĐÃ HOÀN THÀNH</span>
              </div>
              <div class="up-next-sub">
                ${escapeHtml(totalSets)}/${escapeHtml(totalSets)} sets • ${escapeHtml(repsDisplay)} • ${escapeHtml(muscle)}
              </div>
            </div>
          </div>
        `;
      } else if (isActive) {
        return `
          <div class="up-next-item active">
            <div class="up-next-item-main">
              <div class="up-next-title-row">
                <span class="up-next-name active-glow">🎯 ${idx + 1}. ${escapeHtml(ex.name)}</span>
                <span class="badge badge-primary" style="font-size: 0.72rem; padding: 0.15rem 0.5rem;">ĐANG TẬP</span>
              </div>
              <div class="up-next-sub">
                <b>Tiến độ:</b> Hiệp ${this.currentSet}/${escapeHtml(totalSets)} • <b>Mục tiêu:</b> ${escapeHtml(repsDisplay)} • Nghỉ: ${escapeHtml(restSec)}s • ${escapeHtml(muscle)}
              </div>
              ${ex.form_tip ? `<div class="up-next-tip">💡 ${escapeHtml(ex.form_tip)}</div>` : ""}
            </div>
          </div>
        `;
      } else if (isPausedOrPartial) {
        const currentSetDisplay = Number.isInteger(savedNextSet) ? savedNextSet : 1;
        let progressDetail = `Tạm dừng ở Hiệp ${escapeHtml(currentSetDisplay)}/${escapeHtml(totalSets)} • Mục tiêu: ${escapeHtml(repsDisplay)}`;
        if (this.workoutMode === "manual" && bulkEntry) {
          const loggedTotal = (Number(bulkEntry.sets) || 0) * (Number(bulkEntry.reps) || 0);
          progressDetail = `Đã ghi ${escapeHtml(loggedTotal)}${bulkEntry.isTimed ? "s" : " reps"} (${escapeHtml(bulkEntry.sets)}×${escapeHtml(bulkEntry.reps)}${bulkEntry.isTimed ? "s" : ""}) • ${escapeHtml(muscle)}`;
        } else if (videoLoggedReps > 0) {
          progressDetail = `Đã tập ${escapeHtml(videoLoggedReps)} reps • Hiệp ${escapeHtml(currentSetDisplay)}/${escapeHtml(totalSets)} • ${escapeHtml(muscle)}`;
        }
        return `
          <div class="up-next-item upcoming" style="border-left-color: var(--accent-amber); opacity: 0.96;">
            <div class="up-next-item-main">
              <div class="up-next-title-row">
                <span class="up-next-name">⏸️ ${idx + 1}. ${escapeHtml(ex.name)}</span>
                <span class="badge badge-intermediate" style="font-size: 0.72rem; padding: 0.15rem 0.5rem;">CHƯA XONG</span>
              </div>
              <div class="up-next-sub">
                ${progressDetail}
              </div>
            </div>
            <div class="up-next-actions">
              <button class="btn btn-outline btn-xs btn-jump-exercise" data-idx="${idx}" title="Quay lại hoàn thành bài tập này">
                ↩️ Quay lại tập
              </button>
            </div>
          </div>
        `;
      } else {
        return `
          <div class="up-next-item upcoming">
            <div class="up-next-item-main">
              <div class="up-next-title-row">
                <span class="up-next-name">⏳ ${idx + 1}. ${escapeHtml(ex.name)}</span>
                <span class="badge badge-outline" style="font-size: 0.72rem; padding: 0.15rem 0.5rem;">SẮP TỚI</span>
              </div>
              <div class="up-next-sub">
                ${escapeHtml(totalSets)} sets × ${escapeHtml(repsDisplay)} • Nghỉ: ${escapeHtml(restSec)}s • ${escapeHtml(muscle)}
              </div>
            </div>
            <div class="up-next-actions">
              <button class="btn btn-outline btn-xs btn-jump-exercise" data-idx="${idx}" title="Chuyển ngay sang bài tập này">
                🎯 Tập bài này ngay
              </button>
            </div>
          </div>
        `;
      }
    }).join("");

    // Bind dynamic click events for jump to exercise
    container.querySelectorAll(".btn-jump-exercise").forEach((btn) => {
      btn.addEventListener("click", () => {
        const idx = parseInt(btn.getAttribute("data-idx"));
        this.jumpToExercise(idx);
      });
    });
  },

  clearActiveTimeVisibilityListener() {
    if (!this.activeTimeVisibilityHandler || typeof document === "undefined" || typeof document.removeEventListener !== "function") return;
    document.removeEventListener("visibilitychange", this.activeTimeVisibilityHandler);
    this.activeTimeVisibilityHandler = null;
  },

  bindActiveTimeVisibilityListener() {
    this.clearActiveTimeVisibilityListener();
    if (typeof document === "undefined" || typeof document.addEventListener !== "function") return;
    this.activeTimeVisibilityHandler = () => {
      this.syncActiveTimer();
      this.updateSessionTimerDisplay();
    };
    document.addEventListener("visibilitychange", this.activeTimeVisibilityHandler);
  },

  syncActiveTimer(now = Date.now()) {
    const visible = typeof document === "undefined" || !document.hidden;
    const lastTickAt = this.lastActiveTickAt;
    const sleepDetected = Boolean(
      this.isWorkingOut &&
      this.activeSpanStartTime !== null &&
      lastTickAt !== null &&
      now - lastTickAt > ACTIVE_TIMER_MAX_TICK_GAP_MS
    );
    const idleDeadline = this.lastWorkoutActivityAt === null
      ? null
      : this.lastWorkoutActivityAt + ACTIVE_IDLE_TIMEOUT_MS;
    const idleExpired = Boolean(
      this.isWorkingOut && !this.isResting && idleDeadline !== null && now >= idleDeadline
    );
    const trackingPaused = this.workoutMode === "ai" &&
      (this.videoSourceType === "none" || this.poseTrackingLost);
    const shouldRun = Boolean(
      this.isWorkingOut && !this.isResting && !this.sessionClosed &&
      !trackingPaused && !idleExpired && !sleepDetected && visible
    );
    if (shouldRun) {
      if (this.activeSpanStartTime === null) this.activeSpanStartTime = now;
    } else if (this.activeSpanStartTime !== null) {
      const endTime = sleepDetected
        ? lastTickAt
        : idleExpired
          ? Math.min(now, idleDeadline)
          : now;
      this.activeDurationMs += Math.max(0, endTime - this.activeSpanStartTime);
      this.activeSpanStartTime = null;
    }
    this.lastActiveTickAt = now;
    if (sleepDetected || idleExpired) {
      void this.pauseWorkout({
        toastMessage: sleepDetected
          ? "Buổi tập đã tự tạm dừng sau khi thiết bị ngủ hoặc tab bị treo."
          : "Buổi tập đã tự tạm dừng do không có hoạt động trong 2 phút.",
      });
    }
  },

  getActiveElapsedSeconds(now = Date.now()) {
    if (this.activeSpanStartTime === null) {
      return Math.floor(this.activeDurationMs / 1000);
    }
    const idleDeadline = this.lastWorkoutActivityAt === null
      ? null
      : this.lastWorkoutActivityAt + ACTIVE_IDLE_TIMEOUT_MS;
    const effectiveEnd = idleDeadline !== null && !this.isResting
      ? Math.min(now, idleDeadline)
      : now;
    const runningMs = Math.max(0, effectiveEnd - this.activeSpanStartTime);
    return Math.floor((this.activeDurationMs + runningMs) / 1000);
  },

  updateSessionTimerDisplay(now = Date.now()) {
    const elapsed = this.getActiveElapsedSeconds(now);
    const m = String(Math.floor(elapsed / 60)).padStart(2, "0");
    const s = String(elapsed % 60).padStart(2, "0");
    const timerEl = document.getElementById("hud-timer");
    if (timerEl) timerEl.textContent = `${m}:${s}`;

    const calEl = document.getElementById("hud-calories");
    if (calEl) {
      if (this.workoutMode === "manual" && !this.manualBulkTouched) {
        calEl.textContent = `${((elapsed / 60) * 4).toFixed(1)} kcal`;
        return;
      }
      const totalManualReps =
        this.workoutMode === "manual" && this.manualSetReps?.size > 0
          ? [...this.manualSetReps.values()].reduce((sum, n) => sum + (Number(n) || 0), 0)
          : (this.workoutMode === "manual" ? 0 : this.repCount);
      let totalManualTimedSec = 0;
      if (this.workoutMode === "manual" && this.manualBulkEntries?.size > 0) {
        for (const entry of this.manualBulkEntries.values()) {
          if (entry?.isTimed) {
            totalManualTimedSec += Math.max(0, parseInt(entry.sets, 10) || 0) * Math.max(0, parseInt(entry.reps, 10) || 0);
          }
        }
      }
      const cal = (totalManualReps * 0.4 + totalManualTimedSec * 0.08 + (elapsed / 60) * 4).toFixed(1);
      calEl.textContent = `${cal} kcal`;
    }
  },

  async startWorkout() {
    if (this.sessionClosing) return false;
    const epoch = this.poseEpoch;
    if (!await this.ensureWorkoutSession() || epoch !== this.poseEpoch ||
        !await this.queueSessionPause(false) || epoch !== this.poseEpoch) return false;
    this.isWorkingOut = true;
    if (this.isResting && this.restTimerInterval === null) {
      this.startRestTimer(null, "", null, true);
    }
    if (this.workoutMode === "ai" && !this.isResting &&
        (this.setCompletionPending || (this.targetReps > 0 && this.repCount >= this.targetReps))) {
      this.completeCurrentSet();
    }
    const btn = document.getElementById("btn-toggle-workout");
    if (btn) {
      btn.innerHTML = "⏸️ Tạm dừng tập";
      btn.className = "btn btn-outline";
    }

    if (this.videoEl && this.videoSourceType === "file" && this.videoEl.paused) {
      this.videoEl.play().catch(() => {});
    }

    if (!this.sessionStartTime) {
      this.sessionStartTime = Date.now();
    }
    this.lastWorkoutActivityAt = Date.now();
    this.lastActiveTickAt = this.lastWorkoutActivityAt;
    this.syncActiveTimer();
    this.updateSessionTimerDisplay();

    clearInterval(this.sessionTimerInterval);
    this.sessionTimerInterval = setInterval(() => {
      this.syncActiveTimer();
      this.updateSessionTimerDisplay();
    }, 1000);

    Toast.info("Buổi tập bắt đầu! Giữ đúng nhịp thở và kiểm soát tư thế.");
    this.speak("Buổi tập bắt đầu!");
    return true;
  },

  pauseWorkout({ toastMessage = "Đã tạm dừng buổi tập." } = {}) {
    this.isWorkingOut = false;
    this.syncActiveTimer();
    this.updateSessionTimerDisplay();
    this.poseEpoch++;
    this.stopVoice();
    clearInterval(this.sessionTimerInterval);
    clearInterval(this.restTimerInterval);
    this.restTimerInterval = null;

    if (this.videoEl && this.videoSourceType === "file" && !this.videoEl.paused) {
      this.videoEl.pause();
    }

    const btn = document.getElementById("btn-toggle-workout");
    if (btn) {
      btn.innerHTML = "▶️ Tiếp tục tập";
      btn.className = "btn btn-emerald";
    }
    Toast.info(toastMessage);
    return this.queueSessionPause(true);
  },

  async refreshCameraInputs() {
    const selector = document.getElementById("hud-camera-device");
    if (!selector) return;
    const cameras = await listCameraInputs();
    if (!selector.isConnected) return;
    const selected = selector.value;
    selector.length = 1;
    cameras.forEach(({deviceId, label}, index) => {
      selector.add(new Option(label || `Camera ${index + 1}`, deviceId));
    });
    if (cameras.some(camera => camera.deviceId === selected)) selector.value = selected;
  },

  async startCamera() {
    if (!await this.selectWorkoutMode("ai")) return;
    document.getElementById("btn-mode-camera")?.click();
    this.stopVideoSource({ skipPoseReset: true });

    const stage = document.getElementById("hud-stage");
    const standby = document.getElementById("stage-standby");
    const btnCam = document.getElementById("btn-toggle-camera");
    const liveText = document.getElementById("hud-live-text");
    const statusText = document.getElementById("tech-ai-status");

    if (statusText) statusText.textContent = "⏳ Đang kết nối camera và khởi tạo MediaPipe AI...";

    const generation = this.poseEpoch;
    try {
      const selectedCamera = document.getElementById("hud-camera-device")?.value;
      const deviceId = selectedCamera || preferredCameraId(await listCameraInputs());
      if (this.workoutMode !== "ai" || this.poseEpoch !== generation) return;
      const stream = await navigator.mediaDevices.getUserMedia({
        video: getCameraConstraints(isMobileDevice(), deviceId),
        audio: false,
      });
      if (this.workoutMode !== "ai" || this.poseEpoch !== generation) {
        stream.getTracks().forEach(track => track.stop());
        return;
      }
      this.stream = stream;
      void this.refreshCameraInputs();

      if (this.videoEl) {
        this.videoEl.srcObject = this.stream;
        this.videoEl.style.display = "block";
        this.videoEl.style.transform = "scaleX(-1)";
        this.videoEl.classList.add("mirrored");
        await this.videoEl.play();
      }
      if (this.poseEpoch !== generation) return;

      this.videoSourceType = "camera";
      this.isCameraRunning = true;
      this._preferCpuDetector = false;
      if (typeof createVideoExerciseSync === "function") {
        this.videoExerciseSync = createVideoExerciseSync();
      }
      globalThis.__FitSenseSpaceBg?.setPaused?.(true);
      if (typeof document !== "undefined") document.body?.classList?.add("hud-media-active");

      // Mirror video & canvas overlay for webcam mode
      if (this.canvasEl) this.canvasEl.style.transform = "scaleX(-1)";

      if (standby) {
        standby.classList.add("hidden");
        standby.style.display = "none";
      }
      const coachBanner = document.getElementById("hud-coach-banner");
      const topOverlay = document.getElementById("hud-overlay-top");
      if (coachBanner) coachBanner.style.display = "flex";
      if (topOverlay) topOverlay.style.display = "flex";
      if (stage) stage.classList.add("active");
      if (btnCam) btnCam.textContent = "⏹️ Tắt Camera";
      if (liveText) liveText.textContent = "LIVE CAMERA FEED";

      if (!this.isWorkingOut && !await this.startWorkout()) {
        this.stopVideoSource({ skipPoseReset: true });
        return;
      }
      this.startFrameAnalysisLoop(500);
      Toast.success("Đã bật Camera thành công! AI đang quét khung xương khớp...");
      this.speak("Đã kết nối camera. Hãy lùi lại để AI nhận diện tư thế.");
    } catch (err) {
      if (this.poseEpoch !== generation) return;
      console.warn("Camera access failed:", err);
      const message = err?.name === "NotAllowedError"
        ? "Hãy cấp quyền camera trong trình duyệt rồi thử lại."
        : "Không mở được camera. Hãy chọn webcam khác trong mục Nguồn camera hoặc tải video.";
      this.stopVideoSource({ skipPoseReset: true });
      void this.refreshCameraInputs();
      Toast.error(message);
      if (standby) standby.classList.remove("hidden");
      if (statusText) statusText.textContent = message;
    }
  },

  async loadVideoFile(file) {
    if (!await this.selectWorkoutMode("ai")) return;

    const btnCameraMode = document.getElementById("btn-mode-camera");
    const btnManualMode = document.getElementById("btn-mode-manual");
    const manualPanel = document.getElementById("manual-panel");
    const techMetrics = document.getElementById("hud-tech-metrics");
    btnCameraMode?.classList.add("active");
    btnManualMode?.classList.remove("active");
    document.querySelector(".hud-viewport-grid")?.classList.remove("is-manual-mode");
    if (manualPanel) manualPanel.style.display = "none";
    if (techMetrics) techMetrics.style.display = "";

    this.stopVideoSource({ skipPoseReset: true });

    const stage = document.getElementById("hud-stage");
    const standby = document.getElementById("stage-standby");
    const btnSidebarUpload = document.getElementById("btn-sidebar-upload-video");
    const btnCam = document.getElementById("btn-toggle-camera");
    const liveText = document.getElementById("hud-live-text");
    const statusText = document.getElementById("tech-ai-status");

    const videoUrl = URL.createObjectURL(file);
    this.activeVideoUrl = videoUrl;
    this.videoFileName = file.name;
    this.videoSourceType = "file";
    this.resetVideoReviewState();
    if (typeof createVideoExerciseSync === "function") {
      this.videoExerciseSync = createVideoExerciseSync();
    }
    if (typeof createShallowRepTracker === "function") {
      this.videoShallowTracker = createShallowRepTracker();
    }
    this.videoExerciseReps.set(this.currentExerciseIdx, {
      id: this.exerciseId,
      name: this.exerciseName,
      reps: this.repCount || 0,
      target: this.targetReps || 12,
    });
    this.renderVideoReviewPanel();
    globalThis.__FitSenseSpaceBg?.setPaused?.(true);
    if (typeof document !== "undefined") document.body?.classList?.add("hud-media-active");

    // Do NOT mirror uploaded video file
    if (this.videoEl) {
      this.videoEl.style.display = "block";
      this.videoEl.style.transform = "";
      this.videoEl.classList.remove("mirrored");
    }
    if (this.canvasEl) this.canvasEl.style.transform = "scaleX(1)";

    if (standby) {
      standby.classList.add("hidden");
      standby.style.display = "none";
    }
    const coachBanner = document.getElementById("hud-coach-banner");
    const topOverlay = document.getElementById("hud-overlay-top");
    if (coachBanner) coachBanner.style.display = "flex";
    if (topOverlay) topOverlay.style.display = "flex";
    if (stage) stage.classList.add("active");
    if (btnCam) btnCam.textContent = "⏹️ Dừng Video";
    if (btnSidebarUpload) btnSidebarUpload.textContent = "📁 Đổi Video";
    if (liveText) liveText.textContent = `VIDEO: ${this.videoFileName.slice(0, 18)}`;
    if (statusText) statusText.textContent = "⏳ Đang tải video và khởi tạo AI Pose...";

    if (this.videoEl) {
      const v = this.videoEl;
      v.srcObject = null;
      v.loop = false;
      v.muted = true;
      v.playsInline = true;
      v.ontimeupdate = () => {
        const timeEl = document.getElementById("video-time-readout");
        if (timeEl) {
          const fmt = (sec) => (typeof formatVideoTime === "function"
            ? formatVideoTime(sec)
            : `${String(Math.floor(Math.max(0, sec || 0) / 60)).padStart(2, "0")}:${String(Math.floor(Math.max(0, sec || 0) % 60)).padStart(2, "0")}`);
          const curStr = fmt(v.currentTime || 0);
          const durStr = Number.isFinite(v.duration) && v.duration > 0 ? ` / ${fmt(v.duration)}` : "";
          setTextIfChanged(timeEl, `${curStr}${durStr}`);
        }
        const playBtn = document.getElementById("btn-video-play-pause");
        if (playBtn) {
          setTextIfChanged(playBtn, v.paused || v.ended ? "▶️ Phát" : "⏸️ Tạm dừng");
        }
      };
      v.onended = () => {
        this.videoReviewInspectionMode = true;
        this.renderVideoReviewPanel(true);
        const totalSummaryReps = this.videoExerciseReps instanceof Map && this.videoExerciseReps.size > 0
          ? [...this.videoExerciseReps.values()].reduce((sum, item) => sum + (item?.reps || 0), 0)
          : this.repCount;
        const issueCount = Array.isArray(this.videoReviewEvents)
          ? this.videoReviewEvents.filter((ev) => ev.severity === "warn").length
          : 0;
        Toast.info(`Video "${this.videoFileName}" đã phát xong! Ghi nhận ${totalSummaryReps} reps · ${issueCount} lưu ý kỹ thuật.`);
        this.speak(`Đã phát xong video. Bạn đã hoàn thành ${totalSummaryReps} lần lặp!`);
      };

      const loaded = await new Promise((resolve) => {
        const onReady = () => { cleanup(); resolve(true); };
        const onError = () => { cleanup(); resolve(false); };
        const cleanup = () => {
          v.removeEventListener("loadeddata", onReady);
          v.removeEventListener("error", onError);
        };
        v.addEventListener("loadeddata", onReady, { once: true });
        v.addEventListener("error", onError, { once: true });
        v.src = videoUrl;
        v.load();
      });

      if (this.activeVideoUrl !== videoUrl || this.videoSourceType !== "file") return;
      if (!loaded) {
        Toast.error("Không thể phát định dạng video này. Hãy thử file MP4/WebM khác.");
        this.stopVideoSource({ skipPoseReset: true });
        return;
      }

      if (this.canvasEl && this.ctx) {
        const sourceWidth = v.videoWidth || 640;
        const sourceHeight = v.videoHeight || 480;
        const scale = Math.min(1, 640 / sourceWidth, 480 / sourceHeight);
        const w = Math.round(sourceWidth * scale);
        const h = Math.round(sourceHeight * scale);
        this.canvasEl.width = w;
        this.canvasEl.height = h;
        this.ctx.clearRect?.(0, 0, w, h);
      }
    }

    this._preferCpuDetector = true;
    let detector = null;
    try {
      detector = await getPoseDetector();
    } finally {
      this._preferCpuDetector = false;
    }
    if (detector?.delegate === "GPU") await detector.preferCPU?.();
    if (this.activeVideoUrl !== videoUrl || this.videoSourceType !== "file") return;
    if (!detector) {
      Toast.error("Không khởi tạo được AI Pose để phân tích video.");
    }

    const hadActiveSession = Boolean(this.isWorkingOut && this.sessionId);
    if (!this.isWorkingOut && !await this.startWorkout()) {
      if (this.activeVideoUrl === videoUrl) this.stopVideoSource();
      return;
    }
    if (this.activeVideoUrl !== videoUrl || this.videoSourceType !== "file") return;

    if (hadActiveSession) {
      const synced = await this.syncPoseExercise(
        this.exerciseId,
        this.exerciseName,
        this.targetReps,
        this.currentSet,
        this.totalSets,
        this.currentExerciseIdx,
      );
      if (!synced || this.activeVideoUrl !== videoUrl || this.videoSourceType !== "file") return;
      this.currentState = synced.state || "STATE_UP";
    } else {
      this.currentState = "STATE_UP";
    }
    this.updateHUDDisplay(null, this.currentState, 0, null);

    if (this.videoEl) {
      try {
        this.videoEl.currentTime = 0;
        await this.videoEl.play();
      } catch (err) {
        console.warn("Video autoplay blocked:", err);
      }
    }

    if (statusText) statusText.textContent = `Đang phân tích khung xương video: ${this.videoFileName}`;
    this.startFrameAnalysisLoop(0);
    Toast.success(`Đã tải video: ${file.name}. AI bắt đầu phân tích từng khung hình!`);
    this.speak(`Đã tải video bài tập. AI đang theo dõi chuyển động.`);
  },

  stopVideoSource(options = {}) {
    if (this.poseInitTimer !== null) {
      clearTimeout(this.poseInitTimer);
      this.poseInitTimer = null;
    }
    this.positionMonitor?.reset();
    if (this.videoSourceType !== "none" && !options.skipPoseReset) this.resetPoseFeedback();
    if (this.stream) {
      this.stream.getTracks().forEach((track) => track.stop());
      this.stream = null;
    }

    if (this.activeVideoUrl) {
      URL.revokeObjectURL(this.activeVideoUrl);
      this.activeVideoUrl = null;
    }

    this._videoFrameLoopGen++;
    if (this.videoEl && typeof this.videoEl.cancelVideoFrameCallback === "function" && this.videoFrameCallbackId !== null) {
      try {
        this.videoEl.cancelVideoFrameCallback(this.videoFrameCallbackId);
      } catch (_err) {
        // Ignore stale callback handles after video element resets.
      }
    }
    this.videoFrameCallbackId = null;

    if (this.videoEl) {
      this.videoEl.ontimeupdate = null;
      this.videoEl.pause();
      this.videoEl.srcObject = null;
      this.videoEl.removeAttribute("src");
      this.videoEl.style.display = "none";
      this.videoEl.style.transform = "scaleX(1)";
      this.videoEl.classList.remove("mirrored");
      this.videoEl.load();
    }

    if (this.ctx && this.canvasEl) {
      this.ctx.clearRect(0, 0, this.canvasEl.width, this.canvasEl.height);
    }

    cancelAnimationFrame(this.animationLoopId);
    this._onPoseRequestSettled = null;
    this._hasPendingAngleSync = null;
    this._onServerFsmSync = null;
    this._replayAutoSyncFrames = null;
    const isWorkoutActive = typeof document !== "undefined" && document.getElementById("view-workout")?.classList?.contains("active");
    if (!isWorkoutActive) {
      globalThis.__FitSenseSpaceBg?.setPaused?.(false);
    }
    if (typeof document !== "undefined") document.body?.classList?.remove("hud-media-active");
    this.setCompletionPending = false;
    this._videoPausedByRest = false;
    this.postureGateBlocked = false;
    this._lastMeasuredSide = null;
    this.videoSourceType = "none";
    this.resetVideoReviewState();
    this.isCameraRunning = false;
    this.poseTrackingLost = false;
    this.syncActiveTimer();
    this.posePositionWarning = null;
    this.poseWarningCandidate = null;
    this.poseWarningCandidateTime = 0;
    this.resetXGesture();

    const stage = document.getElementById("hud-stage");
    const standby = document.getElementById("stage-standby");
    const btnCam = document.getElementById("btn-toggle-camera");
    const btnSidebarUpload = document.getElementById("btn-sidebar-upload-video");
    const liveText = document.getElementById("hud-live-text");
    const statusText = document.getElementById("tech-ai-status");
    const fpsBadge = document.getElementById("tech-fps-badge");

    const isCameraMode = document.getElementById("btn-mode-camera")?.classList.contains("active");
    if (stage) stage.classList.remove("active");
    if (standby) {
      if (isCameraMode) {
        standby.classList.remove("hidden");
        standby.style.display = "flex";
      } else {
        standby.classList.add("hidden");
        standby.style.display = "none";
      }
    }
    const coachBanner = document.getElementById("hud-coach-banner");
    const topOverlay = document.getElementById("hud-overlay-top");
    if (coachBanner) coachBanner.style.display = "none";
    if (topOverlay) topOverlay.style.display = "none";
    if (btnCam) btnCam.textContent = "📷 Bật Camera";
    if (btnSidebarUpload) btnSidebarUpload.textContent = "📁 Tải Video";
    if (liveText) liveText.textContent = "AI VISION READY";
    if (statusText) statusText.textContent = "Sẵn sàng bật camera hoặc tải video.";
    if (fpsBadge) fpsBadge.textContent = "Video: — · AI: —";

    this.resetTechnicalMetrics();
  },

  resetTechnicalMetrics() {
    const ids = ["val-elbow-left", "val-elbow-right", "val-knee-left", "val-knee-right"];
    ids.forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.textContent = "—";
    });
  },

  startFrameAnalysisLoop(inferenceDelayMs = 0) {
    cancelAnimationFrame(this.animationLoopId);
    if (this.videoEl && typeof this.videoEl.cancelVideoFrameCallback === "function" && this.videoFrameCallbackId !== null) {
      try {
        this.videoEl.cancelVideoFrameCallback(this.videoFrameCallbackId);
      } catch (_err) {
        // Ignore stale callback handles.
      }
    }
    this.videoFrameCallbackId = null;
    const videoLoopGen = ++this._videoFrameLoopGen;
    if (this.poseInitTimer !== null) clearTimeout(this.poseInitTimer);

    let lastDispatchTime = 0;
    const DISPATCH_INTERVAL_MS = 65; // Throttled calls to backend FSM while catching fast reps
    this.frameCount = 0;
    this.lastFpsTime = performance.now();
    let inferenceFrameCount = 0;

    const INFERENCE_INTERVAL_MS = getPoseInferenceIntervalMs();
    let cachedPose = null;
    let cachedPoints = [];
    let cachedAngles = null;
    let cachedDetectedAngle = null;
    let lastVideoTime = null;
    let hasNewVideoFrame = false;
    let lastInferenceAt = 0;
    let lastProcessedResultId = poseDetectorInstance?.latestResult?.id || 0;
    let lastVideoFrameAt = performance.now();
    let lastValidAngleAt = performance.now();
    let pendingExtrema = [];
    let pendingLatest = null;
    let pendingTrackingLoss = false;
    let pendingTrackingLossAt = 0;
    let pendingTrackingLossType = "knee";
    let trackingLossSent = false;
    let captureCanvas = null;
    let captureCtx = null;
    let lastDroppedFrames = null;
    let lastTotalFrames = null;
    let gpuDropStrikes = 0;
    let fileDropBackoffMs = 0;
    let cleanDropSeconds = 0;

    const captureInferenceFrame = (videoEl, sourceWidth, sourceHeight, fallbackW, fallbackH, fallbackScale) => {
      const maxInferDim = this.videoSourceType === "camera" ? 256 : 384;
      if (typeof OffscreenCanvas === "function") {
        const inferScale = Math.min(1, maxInferDim / Math.max(sourceWidth, sourceHeight));
        const iw = Math.max(2, Math.round(sourceWidth * inferScale));
        const ih = Math.max(2, Math.round(sourceHeight * inferScale));
        try {
          if (!captureCanvas || captureCanvas.width !== iw || captureCanvas.height !== ih) {
            const nextCanvas = new OffscreenCanvas(iw, ih);
            const nextCtx = typeof nextCanvas.getContext === "function"
              ? nextCanvas.getContext("2d", { alpha: false })
              : null;
            if (nextCtx && typeof nextCanvas.transferToImageBitmap === "function") {
              nextCtx.imageSmoothingEnabled = true;
              nextCtx.imageSmoothingQuality = "low";
              captureCanvas = nextCanvas;
              captureCtx = nextCtx;
            } else {
              captureCanvas = null;
              captureCtx = null;
            }
          }
          if (captureCanvas && captureCtx) {
            captureCtx.drawImage(videoEl, 0, 0, iw, ih);
            return Promise.resolve({ bitmap: captureCanvas.transferToImageBitmap(), maxDim: maxInferDim });
          }
        } catch {
          captureCanvas = null;
          captureCtx = null;
        }
      }
      if (typeof VideoFrame === "function") {
        try {
          return Promise.resolve({ videoFrame: new VideoFrame(videoEl), maxDim: maxInferDim });
        } catch {
          // Fallback to createImageBitmap if frame isn't readable as VideoFrame yet.
        }
      }
      const bitmapOptions = fallbackScale < 1
        ? { resizeWidth: fallbackW, resizeHeight: fallbackH, resizeQuality: "medium" }
        : undefined;
      return (bitmapOptions
        ? createImageBitmap(videoEl, bitmapOptions).catch(() => createImageBitmap(videoEl))
        : createImageBitmap(videoEl)).then((bitmap) => ({ bitmap, maxDim: maxInferDim }));
    };
    const activeVideo = this.videoEl;
    const usesVideoFrameCallback = typeof activeVideo?.requestVideoFrameCallback === "function";
    if (usesVideoFrameCallback && activeVideo.readyState >= 2 && !activeVideo.paused && !activeVideo.ended) {
      hasNewVideoFrame = true;
    }
    const fpsBadge = document.getElementById("tech-fps-badge");
    const cameraModeButton = document.getElementById("btn-mode-camera");
    const ui = {
      status: document.getElementById("tech-ai-status"),
      coachBanner: document.getElementById("hud-coach-banner"),
      xIndicator: document.getElementById("hud-x-indicator"),
      xFill: document.getElementById("x-gesture-fill"),
      xTime: document.getElementById("x-gesture-time"),
      elbowLeft: document.getElementById("val-elbow-left"),
      elbowRight: document.getElementById("val-elbow-right"),
      kneeLeft: document.getElementById("val-knee-left"),
      kneeRight: document.getElementById("val-knee-right"),
      hudAngleVal: document.getElementById("hud-angle-val"),
      hudDepthBar: document.getElementById("hud-depth-bar"),
      hudDepthPct: document.getElementById("hud-depth-percent"),
    };

    const initializePoseDetector = () => {
      this.poseInitTimer = null;
      getPoseDetector().then((det) => {
        if (!det || this._videoFrameLoopGen !== videoLoopGen) return;
        if (this.videoSourceType === "camera" && !isMobileDevice()) {
          det.preferGPU?.();
        }
        if (usesVideoFrameCallback) {
          det.onResult = () => {
            if (this._videoFrameLoopGen === videoLoopGen) step(true);
          };
        }
      }).catch((error) => {
        console.error("PoseLandmarker initialization failed:", error);
        const status = document.getElementById("tech-ai-status");
        if (status) status.textContent = "Không khởi tạo được AI Pose. Hãy tải lại trang hoặc kiểm tra trình duyệt.";
      });
    };
    if (inferenceDelayMs > 0) {
      this.poseInitTimer = setTimeout(initializePoseDetector, inferenceDelayMs);
    } else {
      initializePoseDetector();
    }

    let lastSentAngle = null;
    let lastDispatchedExtremumKind = null;
    let trackedEpoch = this.poseEpoch;
    let localFsm = null;
    let localFsmContextKey = null;
    const ensureLocalFsm = () => {
      const contextKey = this.getFsmContextKey();
      if (!localFsm || localFsmContextKey !== contextKey) {
        const initCount = Number.isFinite(this.repCount) ? this.repCount : 0;
        localFsm = createLocalRepFsm(this.exerciseId, this.currentState || "STATE_UP", initCount, this.exerciseName);
        localFsmContextKey = contextKey;
        this._optimisticContextKey = contextKey;
        this._optimisticRepCount = initCount;
        this._optimisticAnnouncedRep = initCount;
        this._serverConfirmedRepCount = initCount;
      }
      return localFsm;
    };
    const clearPendingAngles = () => {
      pendingExtrema = [];
      pendingLatest = null;
      pendingTrackingLoss = false;
      trackingLossSent = false;
      lastSentAngle = null;
      lastDispatchedExtremumKind = null;
    };
    const flushTrackedAngle = (now = performance.now()) => {
      const confirmedReps = this.getConfirmedRepCount();
      if (this.setCompletionPending || (this.targetReps > 0 && confirmedReps >= this.targetReps)) {
        pendingExtrema = [];
        pendingLatest = null;
        return false;
      }
      if (pendingTrackingLoss) {
        if (this.dispatchAngleToFSM(null, pendingTrackingLossAt || now, pendingTrackingLossType, true)) {
          pendingTrackingLoss = false;
          trackingLossSent = true;
          pendingExtrema = [];
          pendingLatest = null;
          lastSentAngle = null;
          lastDispatchedExtremumKind = null;
          lastDispatchTime = now;
          return true;
        }
        return false;
      }
      if (pendingExtrema.length > 0) {
        const next = pendingExtrema[0];
        if (this.dispatchAngleToFSM(next.angle, next.capturedAt, next.landmarkType)) {
          pendingExtrema.shift();
          if (pendingLatest && pendingLatest.capturedAt <= next.capturedAt) pendingLatest = null;
          lastSentAngle = next.angle;
          lastDispatchedExtremumKind = next.kind;
          lastDispatchTime = now;
          return true;
        }
        return false;
      }
      if (pendingLatest !== null) {
        const latest = pendingLatest;
        const thresh = getExerciseFsmThresholds(this.exerciseId, this.exerciseName);
        const sameExtremumHold = (latest.angle >= thresh.up && lastDispatchedExtremumKind === "up") ||
          (latest.angle <= thresh.down && lastDispatchedExtremumKind === "down");
        const delta = lastSentAngle === null ? Infinity : Math.abs(latest.angle - lastSentAngle);
        const minGap = sameExtremumHold
          ? 400
          : (this.videoSourceType === "camera" ? (delta >= 10 ? 0 : 33) : DISPATCH_INTERVAL_MS);
        if (now - lastDispatchTime >= minGap) {
          const shouldSend = sameExtremumHold
            ? (now - lastDispatchTime) >= 400
            : (lastSentAngle === null ||
              delta >= 3.0 ||
              latest.angle <= thresh.goingUp ||
              latest.angle >= thresh.goingDown ||
              (now - lastDispatchTime) >= 400);
          if (shouldSend && this.dispatchAngleToFSM(latest.angle, latest.capturedAt, latest.landmarkType)) {
            lastSentAngle = latest.angle;
            lastDispatchedExtremumKind = latest.angle >= thresh.up
              ? "up"
              : (latest.angle <= thresh.down ? "down" : null);
            lastDispatchTime = now;
            pendingLatest = null;
            return true;
          }
        }
      }
      return false;
    };
    this._onPoseRequestSettled = () => {
      if (this._videoFrameLoopGen === videoLoopGen) {
        flushTrackedAngle(performance.now());
      }
    };
    this._hasPendingAngleSync = () => (
      this._videoFrameLoopGen === videoLoopGen &&
      (pendingExtrema.length > 0 || pendingTrackingLoss)
    );
    this._onServerFsmSync = (state, repCount) => {
      if (this._videoFrameLoopGen === videoLoopGen && localFsm && localFsmContextKey === this.getFsmContextKey()) {
        localFsm.sync(state, repCount);
      }
    };
    const sendTrackedAngle = (angle, capturedAt, landmarkType, forceInterrupt = false) => {
      const now = performance.now();
      const canRunLocalFsm = this.workoutMode === "ai" && this.isWorkingOut && !this.isResting &&
        Boolean(this.sessionId) && !this.setCompletionPending && !this.setCompletionTimer;
      if (angle === null) {
        if ((forceInterrupt || now - lastValidAngleAt >= 750) && !trackingLossSent) {
          if (canRunLocalFsm) {
            ensureLocalFsm().update(null);
          }
          pendingTrackingLoss = true;
          pendingTrackingLossAt = capturedAt;
          pendingTrackingLossType = landmarkType || "knee";
          pendingExtrema = [];
          pendingLatest = null;
          lastSentAngle = null;
          lastDispatchedExtremumKind = null;
        }
      } else {
        lastValidAngleAt = now;
        trackingLossSent = false;
        pendingTrackingLoss = false;
        const { up, down } = getExerciseFsmThresholds(this.exerciseId, this.exerciseName);
        if (canRunLocalFsm) {
          const fsm = ensureLocalFsm();
          if (!(this.targetReps > 0 && fsm.repCount >= this.targetReps)) {
            const prevLocalState = fsm.state;
            const localResult = fsm.update(angle);
            this.currentState = localResult.state;
            const liveDepth = computeDisplayDepthPct(angle, this.exerciseId, localResult.state, this.exerciseName);
            if (localResult.rep_incremented) {
              const nextCount = this.targetReps > 0
                ? Math.min(this.targetReps, localResult.rep_count)
                : localResult.rep_count;
              if (nextCount > this.repCount) {
                this.repCount = nextCount;
                this._optimisticRepCount = nextCount;
                this._optimisticAnnouncedRep = nextCount;
                this.updateHUDDisplay(angle, localResult.state, liveDepth, `Tốt lắm! Lần ${nextCount} hoàn thành!`);
                this.lastWorkoutActivityAt = Date.now();
                this.lastActivityAngle = angle;
                this.syncActiveTimer();
                this.playVoiceEvent({ kind: "rep", count: nextCount, captured_at: capturedAt });
                if (this.videoSourceType === "file") {
                  if (!(this.videoExerciseReps instanceof Map)) this.videoExerciseReps = new Map();
                  this.videoExerciseReps.set(this.currentExerciseIdx, {
                    id: this.exerciseId,
                    name: this.exerciseName,
                    reps: this.repCount,
                    target: this.targetReps,
                  });
                  this.updateVideoReviewChips();
                }
                this.onRepCounted({ deferSetCompletion: true });
              }
            } else if (localResult.state !== prevLocalState) {
              let liveCue = null;
              if (localResult.state === "STATE_DOWN") {
                liveCue = usesElbowAngle(this.exerciseId, this.exerciseName)
                  ? "Độ sâu chuẩn! Đẩy thẳng tay lên!"
                  : "Độ sâu chuẩn! Đẩy người đứng thẳng lên!";
              } else if (localResult.state === "STATE_GOING_DOWN" && angle > 110) {
                liveCue = "Hạ thấp trọng tâm thêm một chút!";
              }
              this.updateHUDDisplay(angle, localResult.state, liveDepth, liveCue);
            }
          }
        }
        if (angle <= down || angle >= up) {
          const kind = angle <= down ? "down" : "up";
          const tail = pendingExtrema[pendingExtrema.length - 1];
          if (tail && tail.kind === kind) {
            tail.angle = kind === "down" ? Math.min(tail.angle, angle) : Math.max(tail.angle, angle);
            tail.capturedAt = capturedAt;
            tail.landmarkType = landmarkType;
            pendingLatest = null;
          } else if (pendingExtrema.length > 0 || kind !== lastDispatchedExtremumKind) {
            pendingExtrema.push({ kind, angle, capturedAt, landmarkType });
            if (pendingExtrema.length > 4) pendingExtrema.shift();
            pendingLatest = null;
          } else {
            pendingLatest = { angle, capturedAt, landmarkType };
          }
        } else {
          pendingLatest = { angle, capturedAt, landmarkType };
        }
      }
      flushTrackedAngle(now);
    };

    this._replayAutoSyncFrames = (frames) => {
      if (this._videoFrameLoopGen !== videoLoopGen || !Array.isArray(frames) || !frames.length) return;
      if (
        this.workoutMode !== "ai" ||
        !this.isWorkingOut ||
        this.isResting ||
        !this.sessionId ||
        this.setCompletionPending ||
        this.setCompletionTimer
      ) {
        return;
      }
      trackedEpoch = this.poseEpoch;
      clearPendingAngles();
      const isUpper = usesElbowAngle(this.exerciseId);
      const landmarkType = isUpper ? "elbow" : "knee";
      const { up, down, goingDown } = getExerciseFsmThresholds(this.exerciseId);
      const measured = [];
      for (const f of frames) {
        const a = this.measureTrackedAngle(f?.pose, f?.width || 640, f?.height || 480, isUpper, this.exerciseId);
        if (Number.isFinite(a)) measured.push({ angle: a, t: Number(f.t) || performance.now() });
      }
      if (!measured.length) return;

      let phase = "up";
      let minDown = null;
      let minDownAt = 0;
      let peakUp = null;
      let peakUpAt = 0;
      for (const item of measured) {
        if (phase === "up") {
          if (item.angle <= down) {
            phase = "down";
            minDown = item.angle;
            minDownAt = item.t;
          }
        } else if (phase === "down") {
          if (item.angle <= down && (minDown === null || item.angle < minDown)) {
            minDown = item.angle;
            minDownAt = item.t;
          } else if (item.angle >= up) {
            phase = "done";
            peakUp = item.angle;
            peakUpAt = item.t;
          }
        } else if (phase === "done") {
          break;
        }
      }
      if (minDown !== null) {
        sendTrackedAngle(minDown, minDownAt, landmarkType);
        if (peakUp !== null) {
          sendTrackedAngle(peakUp, peakUpAt, landmarkType);
        }
      }
      const tail = measured[measured.length - 1];
      if (tail && tail.angle < goingDown && (peakUp !== null || minDown === null || tail.t > minDownAt)) {
        sendTrackedAngle(tail.angle, tail.t, landmarkType);
      }
    };

    const step = (fromWorkerResult = false) => {
      if (this.videoSourceType === "none" || !this.videoEl || !this.canvasEl || !this.ctx) return;

      if (this.poseEpoch !== trackedEpoch) {
        trackedEpoch = this.poseEpoch;
        clearPendingAngles();
      }

      const v = this.videoEl;
      const ctx = this.ctx;
      const canvas = this.canvasEl;
      const now = performance.now();
      if (v.readyState < 2 || v.paused || v.ended) {
        if (v.ended || now - lastVideoFrameAt >= 250) sendTrackedAngle(null, now, "knee", true);
        if (!usesVideoFrameCallback) this.animationLoopId = requestAnimationFrame(step);
        return;
      }

      if (!usesVideoFrameCallback && v.currentTime !== lastVideoTime) {
        lastVideoTime = v.currentTime;
        lastVideoFrameAt = now;
        this.frameCount++;
        hasNewVideoFrame = true;
      }

      const sourceWidth = v.videoWidth || 640;
      const sourceHeight = v.videoHeight || 480;
      const scale = Math.min(1, 640 / sourceWidth, 480 / sourceHeight);
      const w = Math.round(sourceWidth * scale);
      const h = Math.round(sourceHeight * scale);

      let canvasResized = false;
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w;
        canvas.height = h;
        canvasResized = true;
      }

      const detector = poseDetectorInstance;
      let poseResult = null;
      let resultCapturedAt = now;
      let hasPoseResult = false;
      if (detector?.kind === "worker") {
        if (usesVideoFrameCallback && !detector.onResult) {
          detector.onResult = () => {
            if (this._videoFrameLoopGen === videoLoopGen) step(true);
          };
        }
        const result = detector.latestResult;
        if (result && result.id > lastProcessedResultId) {
          lastProcessedResultId = result.id;
          poseResult = result.landmarks;
          if (Number.isFinite(result.capturedAt)) resultCapturedAt = result.capturedAt;
          hasPoseResult = true;
        }
        const isCamera = this.videoSourceType === "camera";
        const isFile = this.videoSourceType === "file";
        const isFileVfc = isFile && usesVideoFrameCallback;
        const effectiveIntervalMs = isFileVfc
          ? Math.max(INFERENCE_INTERVAL_MS, 125 + fileDropBackoffMs)
          : (isCamera && !isMobileDevice() ? 33 : INFERENCE_INTERVAL_MS);
        const adaptiveCooldownMs = isFile && detector.lastInferMs > 0
          ? (isFileVfc
              ? Math.min(180, Math.max(30, Math.round(detector.lastInferMs * 1.1)))
              : Math.min(90, Math.max(16, Math.round(detector.lastInferMs * 0.5))))
          : 0;
        if ((!fromWorkerResult || isCamera) && hasNewVideoFrame && !detector.failed && !detector.pending &&
            now - lastInferenceAt >= effectiveIntervalMs &&
            (adaptiveCooldownMs === 0 || now - (detector.lastResultAt || 0) >= adaptiveCooldownMs)) {
          hasNewVideoFrame = false;
          detector.pending = true;
          lastInferenceAt = now;
          const id = ++detector.nextFrameId;
          const framePromise = captureInferenceFrame(v, sourceWidth, sourceHeight, w, h, scale);
          framePromise.then((payload) => {
            const transferable = payload?.videoFrame || payload?.bitmap;
            if (!transferable || poseDetectorInstance !== detector || detector.failed) {
              transferable?.close?.();
              detector.pending = false;
              return;
            }
            try {
              const message = payload.videoFrame
                ? { type: "frame", id, timestamp: now, videoFrame: payload.videoFrame, maxDim: payload.maxDim }
                : { type: "frame", id, timestamp: now, bitmap: payload.bitmap, maxDim: payload.maxDim };
              detector.worker.postMessage(message, [transferable]);
            } catch (error) {
              transferable?.close?.();
              void detector.fallback(error);
            }
          }).catch((error) => {
            detector.pending = false;
            void detector.fallback(error);
          });
        }
      }

      if (hasPoseResult) {
        inferenceFrameCount++;
        const pose = poseResult;
        if (this.videoSourceType === "camera" && cameraModeButton?.classList.contains("active")) {
          this.positionMonitor?.update(pose, this.exerciseId, w, h, now);
        }
        if (pose && pose.length >= 29) {
          cachedPose = pose;
          const newPoints = pose.map((p) => ((p.visibility ?? 1) >= 0.35 ? { x: p.x * w, y: p.y * h } : null));
          if (cachedPoints.length === newPoints.length) {
            cachedPoints = newPoints.map((np, idx) => {
              if (!np) return null;
              const cp = cachedPoints[idx];
              if (!cp) return np;
              return { x: 0.85 * np.x + 0.15 * cp.x, y: 0.85 * np.y + 0.15 * cp.y };
            });
          } else {
            cachedPoints = newPoints;
          }
          cachedAngles = this.updateTechnicalMetrics(cachedPoints, ui);
          cachedDetectedAngle = this.measureTrackedAngle(pose, w, h, usesElbowAngle(this.exerciseId, this.exerciseName), this.exerciseId, this.exerciseName);
          if (cachedDetectedAngle !== null && this.workoutMode === "ai" && this.isWorkingOut &&
              !this.isResting && !this.setCompletionPending) {
            const fsmStateForDepth = localFsm?.state || this.currentState;
            const liveDepth = computeDisplayDepthPct(cachedDetectedAngle, this.exerciseId, fsmStateForDepth, this.exerciseName);
            const displayDepth = liveDepth >= 100 ? 100 : Math.floor(liveDepth);
            this.currentAngle = cachedDetectedAngle;
            this.currentDepthPct = liveDepth;
            setTextIfChanged(ui.hudAngleVal, `${Math.round(cachedDetectedAngle)}°`);
            setStyleIfChanged(ui.hudDepthBar, "width", `${liveDepth}%`);
            setTextIfChanged(ui.hudDepthPct, `${displayDepth}%`);
          }
          const isMediaSyncActive =
            (this.videoSourceType === "file" || this.videoSourceType === "camera") && !this.videoReviewInspectionMode;
          if (isMediaSyncActive && this.videoExerciseSync && this.videoAutoSyncEnabled &&
              (this.videoSourceType === "file" || (this.exerciseList?.length || 0) > 1)) {
            const syncDecision = this.videoExerciseSync.update({
              pose,
              width: w,
              height: h,
              now,
              exerciseList: this.exerciseList,
              currentIdx: this.currentExerciseIdx,
              completedIndices: this.completedExercises,
            });
            if (syncDecision && syncDecision.action !== "none") {
              void this.handleAutoExerciseSync(syncDecision, v.currentTime || 0, now);
            }
          }
          if (this.videoSourceType === "file" && !this.videoReviewInspectionMode && this.videoShallowTracker) {
            const currentEx = this.exerciseList?.[this.currentExerciseIdx];
            const shallowResult = this.videoShallowTracker.update({
              angle: cachedDetectedAngle,
              repCount: this.repCount,
              isTimed: this.isTimedExercise(currentEx || { id: this.exerciseId, name: this.exerciseName, reps: this.targetReps }),
              isUpper: usesElbowAngle(this.exerciseId, this.exerciseName),
            });
            if (shallowResult?.shallow) {
              this.recordVideoReviewEvent({
                kind: "shallow_rep",
                severity: "warn",
                videoTime: v.currentTime || 0,
                exerciseName: this.exerciseName,
                cooldownMs: 2500,
                message: `Chưa đủ biên độ (${shallowResult.minAngle}° thay vì ≤ ${shallowResult.targetAngle}°), rep không được tính.`,
              });
            }
          }
        } else {
          cachedPose = null;
          cachedPoints = [];
          cachedAngles = null;
          cachedDetectedAngle = null;
          if (this.videoSourceType === "file" && !this.videoReviewInspectionMode) {
            this.videoShallowTracker?.reset?.();
          }
        }
        if (!(this.videoSourceType === "file" && this.videoReviewInspectionMode)) {
          sendTrackedAngle(cachedDetectedAngle, resultCapturedAt, usesElbowAngle(this.exerciseId, this.exerciseName) ? "elbow" : "knee");
        }
      }

      if (detector && (hasPoseResult || canvasResized)) {
        try {
          ctx.clearRect?.(0, 0, w, h);
          if (cachedPose && cachedPoints.length >= 29) {
            const points = cachedPoints;
            const pose = cachedPose;
            const angles = cachedAngles;

            // Draw interactive skeleton bones batched by color (Left: Cyan #38bdf8, Right: Orange #fb923c, Center: Lime #4ade80)
            ctx.lineWidth = 3;
            ctx.lineCap = "round";
            const boneBuckets = { "#38bdf8": [], "#fb923c": [], "#4ade80": [] };
            for (const [start, end] of POSE_BONES) {
              const a = points[start];
              const b = points[end];
              if (!a || !b) continue;
              const isLeft = start % 2 === 1 && end % 2 === 1;
              const isRight = start % 2 === 0 && end % 2 === 0 && start >= 11 && end >= 11;
              const color = isLeft ? "#38bdf8" : (isRight ? "#fb923c" : "#4ade80");
              boneBuckets[color].push(a, b);
            }
            for (const color of ["#38bdf8", "#fb923c", "#4ade80"]) {
              const pairs = boneBuckets[color];
              if (!pairs.length) continue;
              ctx.strokeStyle = color;
              ctx.beginPath();
              for (let k = 0; k < pairs.length; k += 2) {
                ctx.moveTo(pairs[k].x, pairs[k].y);
                ctx.lineTo(pairs[k + 1].x, pairs[k + 1].y);
              }
              ctx.stroke();
            }

            // Draw joint dots batched by color with Knee Valgus check
            const isKneeValgus = points[25] && points[26] && points[27] && points[28] &&
              Math.abs(points[27].x - points[28].x) > 0 &&
              Math.abs(points[25].x - points[26].x) < 0.72 * Math.abs(points[27].x - points[28].x);

            const dotBuckets = { "#ef4444": [], "#ffffff": [], "#38bdf8": [], "#fb923c": [] };
            for (let i = 0; i < points.length; i++) {
              const p = points[i];
              if (!p) continue;
              const fill = ((i === 25 || i === 26) && isKneeValgus)
                ? "#ef4444"
                : (i < 11 ? "#ffffff" : (i % 2 === 1 ? "#38bdf8" : "#fb923c"));
              dotBuckets[fill].push(p);
            }
            ctx.strokeStyle = "#ffffff";
            ctx.lineWidth = 1.5;
            for (const fill of ["#ef4444", "#ffffff", "#38bdf8", "#fb923c"]) {
              const dots = dotBuckets[fill];
              if (!dots.length) continue;
              ctx.fillStyle = fill;
              ctx.beginPath();
              for (const p of dots) {
                ctx.moveTo(p.x + 4.5, p.y);
                ctx.arc(p.x, p.y, 4.5, 0, Math.PI * 2);
              }
              ctx.fill();
              ctx.stroke();
            }

            const isUpper = usesElbowAngle(this.exerciseId, this.exerciseName);
            const detectedAngle = cachedDetectedAngle;
            if (this.videoSourceType === "file" && !this.videoReviewInspectionMode) {
              if (isKneeValgus && !isUpper && detectedAngle !== null && detectedAngle < 145) {
                if (!this._kneeValgusStartAt) this._kneeValgusStartAt = now;
                if (now - this._kneeValgusStartAt >= 450) {
                  this.recordVideoReviewEvent({
                    kind: "knee_valgus",
                    severity: "warn",
                    videoTime: v.currentTime || 0,
                    exerciseName: this.exerciseName,
                    cooldownMs: 4000,
                    message: "Đầu gối có xu hướng chụm vào trong (Knee Valgus) khi hạ người.",
                  });
                }
              } else {
                this._kneeValgusStartAt = null;
              }
            }

            // Evaluate real-time positioning: too_close or bad_angle (SCRUM-19 Smart Warnings)
            const isPositionValid = this.evaluatePosePositioning(pose, points, w, h, isUpper, angles, detectedAngle, now, ui);

            // Check Dual-Gesture: Crossed Wrists 'X' to finish set & start rest timer
            this.checkXGesture(points, now, ui);

            // Draw joint angle text overlay right on active joint
            const activeJoint = isUpper
              ? (this._lastMeasuredSide === "right" ? (points[14] || points[13]) : (points[13] || points[14]))
              : (this._lastMeasuredSide === "right" ? (points[26] || points[25]) : (points[25] || points[26]));
            if (activeJoint && detectedAngle !== null && isPositionValid) {
              ctx.save();
              // If canvas is mirrored, flip text context so angle reads naturally
              if (this.videoSourceType === "camera") {
                ctx.scale(-1, 1);
                ctx.fillStyle = "rgba(15, 23, 42, 0.85)";
                ctx.fillRect(-activeJoint.x - 70, activeJoint.y - 25, 65, 24);
                ctx.font = "bold 15px monospace";
                ctx.fillStyle = isKneeValgus ? "#ef4444" : "#f59e0b";
                ctx.fillText(`${Math.round(detectedAngle)}°`, -activeJoint.x - 64, activeJoint.y - 8);
              } else {
                ctx.fillStyle = "rgba(15, 23, 42, 0.85)";
                ctx.fillRect(activeJoint.x + 10, activeJoint.y - 25, 65, 24);
                ctx.font = "bold 15px monospace";
                ctx.fillStyle = isKneeValgus ? "#ef4444" : "#f59e0b";
                ctx.fillText(`${Math.round(detectedAngle)}°`, activeJoint.x + 16, activeJoint.y - 8);
              }
              ctx.restore();
            }

          } else if (hasPoseResult) {
            this.evaluatePosePositioning(null, [], w, h, false, null, null, now, ui);
            if (this.videoSourceType === "camera" && cameraModeButton?.classList.contains("active")) {
              this.positionMonitor?.update(null, this.exerciseId, w, h, now);
            }
            this.resetXGesture(ui);
          }
        } catch (detErr) {
          console.error("Pose overlay update failed:", detErr);
          sendTrackedAngle(null, now, "knee");
        }
      }

      if (!fromWorkerResult) {
        const fpsElapsed = now - this.lastFpsTime;
        if (fpsElapsed >= 1000) {
          if (this.videoSourceType === "file" && typeof v.getVideoPlaybackQuality === "function") {
            const quality = v.getVideoPlaybackQuality();
            const curDropped = quality?.droppedVideoFrames || 0;
            const curTotal = quality?.totalVideoFrames || 0;
            if (lastDroppedFrames !== null) {
              const droppedDelta = Math.max(0, curDropped - lastDroppedFrames);
              const totalDelta = Math.max(0, curTotal - lastTotalFrames);
              if (poseDetectorInstance?.delegate === "GPU") {
                if (droppedDelta >= 3 || (totalDelta >= 10 && droppedDelta / totalDelta >= 0.12)) {
                  gpuDropStrikes++;
                  if (gpuDropStrikes >= 2) {
                    poseDetectorInstance.preferCPU?.();
                    console.info(
                      `Video frame drops detected on GPU (${droppedDelta}/${totalDelta}); switching pose inference to CPU.`
                    );
                  }
                } else {
                  gpuDropStrikes = Math.max(0, gpuDropStrikes - 1);
                }
              } else if (droppedDelta >= 2 || (totalDelta >= 10 && droppedDelta / totalDelta >= 0.08)) {
                fileDropBackoffMs = Math.min(120, fileDropBackoffMs + 40);
                cleanDropSeconds = 0;
              } else if (droppedDelta === 0) {
                cleanDropSeconds++;
                if (cleanDropSeconds >= 2 && fileDropBackoffMs > 0) {
                  fileDropBackoffMs = Math.max(0, fileDropBackoffMs - 15);
                }
              }
            }
            lastDroppedFrames = curDropped;
            lastTotalFrames = curTotal;
          }
          const videoFps = (this.frameCount * 1000 / fpsElapsed).toFixed(1);
          const inferenceFps = (inferenceFrameCount * 1000 / fpsElapsed).toFixed(1);
          const delegateTag = poseDetectorInstance?.delegate ? ` (${poseDetectorInstance.delegate})` : "";
          setTextIfChanged(fpsBadge, `Video: ${videoFps} FPS · AI: ${inferenceFps} FPS${delegateTag}`);
          this.frameCount = 0;
          inferenceFrameCount = 0;
          this.lastFpsTime = now;
        }
      }

      if (!usesVideoFrameCallback && !fromWorkerResult) {
        this.animationLoopId = requestAnimationFrame(step);
      }
    };

    if (usesVideoFrameCallback) {
      const onVideoFrame = () => {
        if (this.videoSourceType === "none" || this.videoEl !== activeVideo || this._videoFrameLoopGen !== videoLoopGen) {
          return;
        }
        hasNewVideoFrame = true;
        this.frameCount++;
        lastVideoFrameAt = performance.now();
        this.videoFrameCallbackId = activeVideo.requestVideoFrameCallback(onVideoFrame);
        step(false);
      };
      this.videoFrameCallbackId = activeVideo.requestVideoFrameCallback(onVideoFrame);
    } else {
      this.animationLoopId = requestAnimationFrame(step);
    }
  },

  measureTrackedAngle(pose, width, height, isUpper, exerciseId = this.exerciseId, exerciseName = this.exerciseName) {
    this.postureGateBlocked = false;
    this._lastMeasuredSide = null;
    if (isUpper && isFloorPushupExercise(exerciseId) && isUprightStandingPose(pose, width, height)) {
      this.postureGateBlocked = true;
      return null;
    }
    const chains = isUpper ? [[11, 13, 15], [12, 14, 16]] : [[23, 25, 27], [24, 26, 28]];
    const minVis = isUpper ? 0.42 : 0.45;
    const preferFlexedArm = isUpper && isBicepsCurlExercise(exerciseId, exerciseName);
    const trackedPoint = index => {
      const point = pose[index];
      if (!point || (point.visibility ?? 0) < minVis || (point.presence ?? 1) < minVis ||
          !(point.x >= 0 && point.x <= 1 && point.y >= 0 && point.y <= 1)) return null;
      return {
        x: point.x * width,
        y: point.y * height,
        vis: Math.min(point.visibility ?? 1, point.presence ?? 1),
      };
    };
    const validCandidates = [];
    chains.forEach((chain, sideIdx) => {
      const pts = chain.map(trackedPoint);
      const angle = angleAt(...pts);
      if (!Number.isFinite(angle)) return;
      const minChainVis = Math.min(pts[0].vis, pts[1].vis, pts[2].vis);
      const avgChainVis = (pts[0].vis + pts[1].vis + pts[2].vis) / 3;
      const score = minChainVis + 0.1 * avgChainVis;
      validCandidates.push({ angle, score, sideIdx });
    });
    if (validCandidates.length === 0) return null;
    // For biceps curls (including alternating dumbbell curls), track the actively flexing arm
    // instead of jumping back to whichever straight resting arm has slightly higher visibility.
    const chosen = preferFlexedArm && validCandidates.length > 1
      ? validCandidates.reduce((best, cur) => (cur.angle < best.angle ? cur : best), validCandidates[0])
      : validCandidates.reduce((best, cur) => (cur.score > best.score ? cur : best), validCandidates[0]);
    this._lastMeasuredSide = chosen.sideIdx === 0 ? "left" : "right";
    return chosen.angle;
  },

  // SCRUM-19: Real-time Camera Pose & Standing Position Warnings (Yêu cầu 30 & 38)
  evaluatePosePositioning(pose, points, w, h, isUpper, angles, detectedAngle, now, ui = null) {
    let detectedWarning = null; // null | 'too_close' | 'bad_angle' | 'out_of_frame'

    if (!pose || pose.length < 15 || !points || points.length === 0 || (!points[11] && !points[12] && !points[0])) {
      detectedWarning = "out_of_frame";
    } else {
      const hasValidLegChain = angles && (angles.leftKnee !== null || angles.rightKnee !== null);
      const hasValidArmChain = angles && (angles.leftElbow !== null || angles.rightElbow !== null);

      if (!isUpper) {
        // Bài tập thân dưới (Squat, Lunge):
        if (hasValidLegChain) {
          // Khớp gối và toàn bộ chuỗi Hông - Gối - Cổ chân đều đã thấy đủ và đo được góc chuẩn!
          detectedWarning = null;
        } else {
          // Không tính được góc gối: Xác định lý do cụ thể
          const hasUpper = Boolean(points[11] || points[12] || points[0]);
          const hasAnyLegPoints = Boolean(points[25] || points[26] || points[27] || points[28] || points[31] || points[32]);

          if (hasUpper && !hasAnyLegPoints) {
            // Thấy thân trên nhưng mất hoàn toàn phần chân bên dưới -> ĐỨNG QUÁ GẦN
            detectedWarning = "too_close";
          } else {
            // Có thấy chân nhưng không tính được góc gối do góc đứng bị che khuất -> ĐỨNG SAI GÓC
            detectedWarning = "bad_angle";
          }
        }
      } else {
        // Bài tập thân trên (Push-up, Dip, Tay):
        if (hasValidArmChain || this.postureGateBlocked) {
          detectedWarning = null;
        } else {
          const hasUpper = Boolean(points[11] || points[12]);
          const hasAnyArm = Boolean(points[13] || points[14] || points[15] || points[16]);

          if (!hasUpper && !hasAnyArm) {
            detectedWarning = "too_close";
          } else {
            detectedWarning = "bad_angle";
          }
        }
      }
    }

    // Debounce: Chống nhấp nháy, duy trì liên tục >= 1200ms mới kích hoạt cảnh báo
    if (detectedWarning !== this.poseWarningCandidate) {
      this.poseWarningCandidate = detectedWarning;
      this.poseWarningCandidateTime = now;
    }

    const candidateDuration = now - this.poseWarningCandidateTime;

    if (detectedWarning === null) {
      // Khi tư thế đã chuẩn, xóa cảnh báo ngay sau 250ms
      if (candidateDuration >= 250) {
        this.posePositionWarning = null;
      }
    } else {
      // Chỉ khi sai liên tục >= 1200ms mới hiển thị cảnh báo
      if (candidateDuration >= 1200) {
        this.posePositionWarning = detectedWarning;
      }
    }

    const statusEl = ui ? ui.status : document.getElementById("tech-ai-status");
    const banner = ui ? ui.coachBanner : document.getElementById("hud-coach-banner");

    if (this.videoSourceType === "file" && !this.videoReviewInspectionMode) {
      if (this.posePositionWarning && this.posePositionWarning !== this._lastLoggedPositionWarning) {
        this._lastLoggedPositionWarning = this.posePositionWarning;
        const warningMsgMap = {
          too_close: "Góc quay quá gần, chưa thấy hết cơ thể.",
          bad_angle: isUpper
            ? "Góc quay che khuỷu tay — AI khó đo biên độ rep tay."
            : "Góc quay che khớp gối — AI khó đo độ sâu chân.",
          out_of_frame: "Người tập ra khỏi khung hình.",
        };
        this.recordVideoReviewEvent({
          kind: "framing_warning",
          severity: "warn",
          videoTime: this.videoEl?.currentTime || 0,
          exerciseName: this.exerciseName,
          cooldownMs: 5000,
          message: warningMsgMap[this.posePositionWarning] || "Khung hình chưa rõ tư thế.",
        });
      } else if (!this.posePositionWarning) {
        this._lastLoggedPositionWarning = null;
      }
    }

    if (this.posePositionWarning === "too_close") {
      setTextIfChanged(statusEl, "⚠️ Bạn đang đứng quá gần: Vui lòng lùi lại 2m–2.5m để thấy rõ từ đầu đến chân.");
      setStyleIfChanged(statusEl, "color", "var(--accent-amber)");
      if (banner) {
        setTextIfChanged(banner, "⚠️ Hãy lùi lại 2m–2.5m để camera nhìn rõ toàn thân");
        setClassNameIfChanged(banner, "hud-coach-banner warn");
      }
      // Voice cue with 15s cooldown
      if (now - this.lastSpokenWarningTime > 15000 || this.lastSpokenWarning !== "too_close") {
        this.speak("Bạn đang đứng hơi gần, hãy lùi lại một chút để camera thấy rõ toàn thân nhé.");
        this.lastSpokenWarning = "too_close";
        this.lastSpokenWarningTime = now;
      }
      return false;
    } else if (this.posePositionWarning === "bad_angle") {
      const tipText = isUpper
        ? "⚠️ Chưa thấy rõ khuỷu tay: Hãy xoay ngang góc máy để AI theo dõi khớp tay."
        : "⚠️ Chưa thấy rõ khớp gối: Hãy xoay người góc nghiêng (45°–90°) để AI thấy rõ khớp gối.";
      const bannerText = isUpper
        ? "⚠️ Xoay ngang góc máy để thấy rõ khuỷu tay"
        : "⚠️ Xoay người hơi nghiêng (45°–90°) để thấy rõ khớp gối";

      setTextIfChanged(statusEl, tipText);
      setStyleIfChanged(statusEl, "color", "var(--accent-amber)");
      if (banner) {
        setTextIfChanged(banner, bannerText);
        setClassNameIfChanged(banner, "hud-coach-banner warn");
      }
      // Voice cue with 15s cooldown
      if (now - this.lastSpokenWarningTime > 15000 || this.lastSpokenWarning !== "bad_angle") {
        const voiceTip = isUpper
          ? "Hãy điều chỉnh góc máy ngang thân người để thấy rõ khuỷu tay nhé."
          : "Hãy xoay người hơi nghiêng một chút để camera nhìn rõ khớp gối nhé.";
        this.speak(voiceTip);
        this.lastSpokenWarning = "bad_angle";
        this.lastSpokenWarningTime = now;
      }
      return false;
    } else if (this.posePositionWarning === "out_of_frame") {
      setTextIfChanged(statusEl, "👀 Hãy đứng vào khung hình để camera bắt đầu nhận diện.");
      setStyleIfChanged(statusEl, "color", "var(--text-muted)");
      return false;
    } else {
      // Normal state: CÁC KHỚP ĐÃ ĐỦ VÀ CHUẨN XÁC -> KHÔI PHỤC GIAO DIỆN BÌNH THƯỜNG
      setStyleIfChanged(statusEl, "color", "var(--accent-cyan)");
      const activeAngle = (detectedAngle !== undefined && detectedAngle !== null) ? detectedAngle : null;
      if (isUpper && this.postureGateBlocked) {
        setTextIfChanged(statusEl, "💡 Vào tư thế chống đẩy ngang sàn để AI bắt đầu đếm rep.");
      } else {
        setTextIfChanged(statusEl, activeAngle !== null
          ? `🎯 Đã nhận diện toàn thân · Góc đo rep (${isUpper ? 'Khuỷu tay' : 'Khớp gối'}): ${Math.round(activeAngle)}°`
          : "🎯 Đã nhận diện toàn thân · Sẵn sàng vào bài tập");
      }
      if (banner && banner.classList.contains("warn")) {
        setClassNameIfChanged(banner, "hud-coach-banner");
        setTextIfChanged(banner, "🎯 Chuẩn bị sẵn sàng: Đứng thẳng trước camera để bắt đầu");
      }
      return true;
    }
  },

  // SCRUM-16 & SCRUM-19: Dual Gesture - Crossed Wrists 'X' to finish set & start rest timer
  checkXGesture(points, now, ui = null) {
    if (!this.isWorkingOut || this.isResting || !points || points.length < 25) {
      this.resetXGesture(ui);
      return;
    }

    // Do not trigger stop-set X gesture while user is actively mid-rep (prevents slow reps from switching sets)
    if (
      this.currentState === "STATE_GOING_DOWN" ||
      this.currentState === "STATE_DOWN" ||
      this.currentState === "STATE_GOING_UP"
    ) {
      this.resetXGesture(ui);
      return;
    }

    const head = points[0];
    const leftWrist = points[15];
    const rightWrist = points[16];
    const leftElbow = points[13];
    const rightElbow = points[14];
    const leftShoulder = points[11];
    const rightShoulder = points[12];
    const leftHip = points[23];
    const rightHip = points[24];

    let isXActive = false;

    if (head && leftWrist && rightWrist && leftShoulder && rightShoulder && leftHip && rightHip) {
      const shoulderY = (leftShoulder.y + rightShoulder.y) / 2;
      const hipY = (leftHip.y + rightHip.y) / 2;
      const torsoHeight = hipY - shoulderY;
      const bodyWidth = Math.abs(rightShoulder.x - leftShoulder.x);

      // Require frontal orientation so side-view poses (overlapping wrists on X) cannot false-trigger
      const isFrontalTorso = torsoHeight > 0 && (bodyWidth / torsoHeight) >= 0.35;

      // Both wrists are vertically in torso region (between shoulders and hips)
      const inVerticalZone = (leftWrist.y > shoulderY && leftWrist.y < hipY &&
                              rightWrist.y > shoulderY && rightWrist.y < hipY);

      const wristDistance = Math.abs(leftWrist.x - rightWrist.x);
      let isCrossedOrClose = false;
      if (leftElbow && rightElbow) {
        // Real webcam pose includes elbows: require genuine crossed forearms or tight 15% overlap
        const shoulderDeltaX = leftShoulder.x - rightShoulder.x;
        const wristDeltaX = leftWrist.x - rightWrist.x;
        const wristsCrossed = (shoulderDeltaX * wristDeltaX) <= 0;
        const elbowWidth = Math.abs(leftElbow.x - rightElbow.x);
        const forearmsAngledInward = elbowWidth > Math.max(wristDistance * 1.4, 0.28 * bodyWidth);
        isCrossedOrClose = forearmsAngledInward && (wristsCrossed || wristDistance < 0.15 * bodyWidth);
      } else {
        // Minimal synthetic landmark fallback (preserves SCRUM-24 unit test contract)
        isCrossedOrClose = wristDistance < 0.35 * bodyWidth;
      }

      if (bodyWidth > 0 && isFrontalTorso && inVerticalZone && isCrossedOrClose) {
        isXActive = true;
      }
    }

    const HOLD_DURATION_MS = 1500; // Hold for 1.5 seconds per spec
    const indicator = ui ? ui.xIndicator : document.getElementById("hud-x-indicator");
    const fill = ui ? ui.xFill : document.getElementById("x-gesture-fill");
    const timeLabel = ui ? ui.xTime : document.getElementById("x-gesture-time");

    if (isXActive) {
      if (!this.xGestureStartTime) {
        this.xGestureStartTime = now;
      }

      const elapsed = now - this.xGestureStartTime;
      const progress = Math.min(1.0, elapsed / HOLD_DURATION_MS);
      const remainingSec = Math.max(0, ((HOLD_DURATION_MS - elapsed) / 1000)).toFixed(1);
      const progressPercent = Math.min(100, Math.floor(progress * 25) * 4);

      setStyleIfChanged(indicator, "display", "flex");
      setStyleIfChanged(fill, "width", `${progressPercent}%`);
      setTextIfChanged(timeLabel, `${remainingSec}s`);

      if (elapsed >= HOLD_DURATION_MS && !this.xGestureTriggered) {
        this.xGestureTriggered = true;
        this.resetXGesture(ui);
        this.triggerXGestureComplete();
      }
    } else {
      this.resetXGesture(ui);
    }
  },

  resetXGesture(ui = null) {
    this.xGestureStartTime = null;
    const indicator = ui ? ui.xIndicator : document.getElementById("hud-x-indicator");
    const fill = ui ? ui.xFill : document.getElementById("x-gesture-fill");
    setStyleIfChanged(indicator, "display", "none");
    setStyleIfChanged(fill, "width", "0%");
  },

  triggerXGestureComplete() {
    Toast.success("🙅 Cử chỉ chữ X: Hoàn thành hiệp & Bật nghỉ!");
    this.speak("Đã nhận diện cử chỉ chữ X. Bắt đầu nghỉ giữa hiệp.");

    // Complete current set -> triggers Rest Timer -> advances to next set
    this.completeCurrentSet();

    setTimeout(() => {
      this.xGestureTriggered = false;
    }, 2500);
  },

  updateTechnicalMetrics(points, ui = null) {
    const leftElbow = angleAt(points[11], points[13], points[15]);
    const rightElbow = angleAt(points[12], points[14], points[16]);
    const leftKnee = angleAt(points[23], points[25], points[27]);
    const rightKnee = angleAt(points[24], points[26], points[28]);

    setTextIfChanged(ui ? ui.elbowLeft : document.getElementById("val-elbow-left"), leftElbow !== null ? `${Math.round(leftElbow)}°` : "—");
    setTextIfChanged(ui ? ui.elbowRight : document.getElementById("val-elbow-right"), rightElbow !== null ? `${Math.round(rightElbow)}°` : "—");
    setTextIfChanged(ui ? ui.kneeLeft : document.getElementById("val-knee-left"), leftKnee !== null ? `${Math.round(leftKnee)}°` : "—");
    setTextIfChanged(ui ? ui.kneeRight : document.getElementById("val-knee-right"), rightKnee !== null ? `${Math.round(rightKnee)}°` : "—");

    return { leftElbow, rightElbow, leftKnee, rightKnee };
  },

  getFsmContextKey() {
    return `${this.sessionId || ""}:${this.poseEpoch}:${this.currentSet}:${this.currentExerciseIdx}:${this.exerciseId || ""}`;
  },

  getConfirmedRepCount() {
    return this._optimisticContextKey === this.getFsmContextKey()
      ? this._serverConfirmedRepCount
      : this.repCount;
  },

  dispatchAngleToFSM(angle, capturedAt, landmarkType = "knee", trackingInterrupted = false) {
    if (this.workoutMode !== "ai" || !this.isWorkingOut || this.isResting || !this.sessionId ||
        this.poseRequest || this.setCompletionTimer || this.setCompletionPending ||
        (this.targetReps > 0 && this.getConfirmedRepCount() >= this.targetReps)) return false;
    const sessionId = this.sessionId, epoch = this.poseEpoch, currentSet = this.currentSet;
    const request = API.session.sendAngle(
      sessionId, angle, landmarkType, trackingInterrupted, currentSet, this.currentExerciseIdx, ++this.frameId,
    ).then(data => {
      if (sessionId !== this.sessionId || epoch !== this.poseEpoch || currentSet !== this.currentSet ||
          !this.isWorkingOut || this.isResting || this.setCompletionPending) return;
      const contextKey = this.getFsmContextKey();
      const hasOptimistic = this._optimisticContextKey === contextKey;
      const cappedCount = this.targetReps > 0 ? Math.min(this.targetReps, data.rep_count) : data.rep_count;
      const alreadyAnnouncedBefore = Boolean(hasOptimistic && cappedCount <= this._optimisticAnnouncedRep);
      if (hasOptimistic) this._serverConfirmedRepCount = cappedCount;
      const queueDrained = !this._hasPendingAngleSync || !this._hasPendingAngleSync();
      const localAhead = hasOptimistic && !queueDrained && this._optimisticRepCount > cappedCount;
      if (!localAhead) {
        this.repCount = cappedCount;
        if (hasOptimistic) {
          this._optimisticRepCount = cappedCount;
          if (cappedCount < this._optimisticAnnouncedRep) this._optimisticAnnouncedRep = cappedCount;
          this._onServerFsmSync?.(data.state, cappedCount);
        }
        this.updateHUDDisplay(data.angle, data.state, data.depth_pct, data.cue);
      }
      const trackingLost = data.status === "paused" || data.tracking_lost === true;
      if (trackingLost && !this.poseTrackingLost) this.stopVoice();
      this.poseTrackingLost = trackingLost;
      if (Number.isFinite(data.angle)) {
        if (this.lastActivityAngle === null) {
          this.lastActivityAngle = data.angle;
        }
        const moved = Math.abs(data.angle - this.lastActivityAngle) >= 8;
        if (data.rep_incremented || moved) {
          this.lastWorkoutActivityAt = Date.now();
          this.lastActivityAngle = data.angle;
        }
      } else {
        this.lastActivityAngle = null;
      }
      this.syncActiveTimer();
      const isAlreadyAnnouncedRep = Boolean(
        hasOptimistic && data.voice_event?.kind === "rep" && Number(data.voice_event.count) <= this._optimisticAnnouncedRep
      );
      if (data.voice_event && !isAlreadyAnnouncedRep) {
        if (hasOptimistic && data.voice_event.kind === "rep") {
          this._optimisticAnnouncedRep = Math.max(this._optimisticAnnouncedRep, Number(data.voice_event.count) || 0);
        }
        this.playVoiceEvent({...data.voice_event, captured_at: capturedAt});
      }
      if (this.videoSourceType === "file") {
        if (data.rep_incremented) {
          if (!(this.videoExerciseReps instanceof Map)) this.videoExerciseReps = new Map();
          this.videoExerciseReps.set(this.currentExerciseIdx, {
            id: this.exerciseId,
            name: this.exerciseName,
            reps: this.repCount,
            target: this.targetReps,
          });
          this.updateVideoReviewChips();
        } else if (data.voice_event?.kind === "shallow_squat") {
          this.recordVideoReviewEvent({
            kind: "shallow_rep",
            severity: "warn",
            videoTime: this.videoEl?.currentTime || 0,
            exerciseName: this.exerciseName,
            cooldownMs: 2500,
            message: "Hạ chưa đủ sâu (Squat nông), rep không được tính.",
          });
        }
      }
      if (data.rep_incremented || (data.set_target_reached && this.targetReps > 0 && this.repCount >= this.targetReps)) {
        this.onRepCounted({ skipRepToast: alreadyAnnouncedBefore });
      }
    }).catch(() => {}).finally(() => {
      if (this.poseRequest === request) {
        this.poseRequest = null;
        this._onPoseRequestSettled?.();
      }
    });
    this.poseRequest = request;
    return true;
  },

  syncPoseExercise(exerciseId, exerciseName, targetReps, currentSet, totalSets, exerciseIndex = this.currentExerciseIdx) {
    if (this.poseSwitchRequest) return false;
    clearTimeout(this.setCompletionTimer);
    this.setCompletionTimer = null;
    this.setCompletionPending = false;
    const sessionId = this.sessionId, epoch = ++this.poseEpoch;
    this.stopVoice();
    if (!sessionId) return true;
    const request = Promise.resolve(this.poseRequest).then(async () => {
      if (sessionId !== this.sessionId || epoch !== this.poseEpoch) return false;
      const data = await API.session.switchExercise(
        sessionId, exerciseId, exerciseName, targetReps, currentSet, totalSets, exerciseIndex,
      );
      return sessionId === this.sessionId && data;
    }).catch(() => {
      if (sessionId === this.sessionId) Toast.error("Không thể đổi bài tập. Hãy thử lại.");
      return false;
    }).finally(() => {
      if (this.poseRequest === request) this.poseRequest = null;
      if (this.poseSwitchRequest === request) this.poseSwitchRequest = null;
    });
    this.poseRequest = this.poseSwitchRequest = request;
    return request;
  },

  resetPoseFeedback() {
    this.poseEpoch++;
    this.stopVoice();
    const sessionId = this.sessionId, epoch = this.poseEpoch, currentSet = this.currentSet;
    if (!sessionId || this.workoutMode !== "ai" || this.sessionClosed) return;
    const exerciseIndex = this.currentExerciseIdx;
    const request = Promise.resolve(this.poseRequest).then(() => {
      if (sessionId === this.sessionId && epoch === this.poseEpoch) {
        return API.session.sendAngle(sessionId, null, "knee", true, currentSet, exerciseIndex, ++this.frameId);
      }
    }).then(data => {
      if (data && sessionId === this.sessionId && epoch === this.poseEpoch) {
        this.repCount = data.rep_count;
        this.updateHUDDisplay(null, data.state, 0, null);
      }
    }).catch(() => {}).finally(() => {
      if (this.poseRequest === request) {
        this.poseRequest = null;
        this._onPoseRequestSettled?.();
      }
    });
    this.poseRequest = request;
  },

  queueSessionPause(paused) {
    const sessionId = this.sessionId;
    if (!sessionId || this.sessionClosed) return Promise.resolve(false);
    const pendingPoseRequest = this.poseRequest;
    const request = Promise.resolve(this.manualActivityRequest)
      .then(() => Promise.resolve(pendingPoseRequest))
      .then(async () => {
      const data = await API.session.setPaused(sessionId, paused);
      if (sessionId !== this.sessionId) return false;
      if (this.workoutMode === "ai" && data.current_set === this.currentSet &&
          data.exercise_index === this.currentExerciseIdx) {
        this.repCount = data.rep_count;
        this.updateSetsDisplay();
      }
      return true;
    }).catch(() => {
      if (sessionId === this.sessionId) Toast.error("Không thể cập nhật trạng thái phiên tập. Hãy thử lại.");
      return false;
    }).finally(() => {
      if (this.poseRequest === request) this.poseRequest = null;
    });
    this.poseRequest = request;
    return request;
  },

  updateHUDDisplay(angle, state, depthPct, cue) {
    this.currentAngle = angle;
    this.currentState = state;
    this.currentDepthPct = depthPct;

    setTextIfChanged(document.getElementById("hud-angle-val"), Number.isFinite(angle) ? `${Math.round(angle)}°` : "—");
    setTextIfChanged(document.getElementById("hud-fsm-badge"), state);

    const bar = document.getElementById("hud-depth-bar");
    const barPct = document.getElementById("hud-depth-percent");
    const safeDepth = Number.isFinite(Number(depthPct)) ? Math.max(0, Math.min(100, Number(depthPct))) : 0;
    const displayDepth = safeDepth >= 100 ? 100 : Math.floor(safeDepth);
    setStyleIfChanged(bar, "width", `${safeDepth}%`);
    setTextIfChanged(barPct, `${displayDepth}%`);

    const circle = document.getElementById("rep-progress-circle");
    if (circle && this.workoutMode !== "manual") {
      const pct = Math.min(1, this.repCount / this.targetReps);
      setStyleIfChanged(circle, "strokeDashoffset", `${440 - 440 * pct}`);
    }

    const countEl = document.getElementById("hud-rep-count");
    if (countEl && this.workoutMode !== "manual") setTextIfChanged(countEl, String(this.repCount));

    const banner = document.getElementById("hud-coach-banner");
    if (banner) {
      if (cue) {
        setTextIfChanged(banner, `📢 ${cue}`);
        setClassNameIfChanged(banner, "hud-coach-banner perfect");
      } else if (state === "STATE_DOWN") {
        setTextIfChanged(banner, "✨ Độ sâu rất chuẩn! Đẩy thẳng người lên!");
        setClassNameIfChanged(banner, "hud-coach-banner perfect");
      } else if (state === "STATE_GOING_DOWN") {
        setTextIfChanged(banner, "🔻 Hạ thấp người thêm nữa nào!");
        setClassNameIfChanged(banner, "hud-coach-banner warn");
      } else {
        setTextIfChanged(banner, "");
      }
    }
  },

  onRepCounted({ deferSetCompletion = false, skipRepToast = false } = {}) {
    if (this.setCompletionPending) return;
    if (!skipRepToast) {
      Toast.success(`+1 Rep! Hoàn thành rep thứ ${this.repCount}! 🔥`);

      const repDial = typeof document !== "undefined" ? document.querySelector?.(".rep-dial-card") : null;
      if (repDial) {
        repDial.style.transform = "scale(1.05)";
        repDial.style.borderColor = "var(--accent-emerald)";
        setTimeout(() => {
          repDial.style.transform = "";
          repDial.style.borderColor = "";
        }, 250);
      }
    }

    if (!deferSetCompletion && this.targetReps > 0 && this.repCount >= this.targetReps && !this.setCompletionTimer) {
      this.setCompletionPending = true;
      if (this.currentSet < this.totalSets) {
        this.speak(`Tuyệt vời! Đã hoàn thành hiệp ${this.currentSet}. Hãy nghỉ ngơi phục hồi.`);
        Toast.success(`Chúc mừng bạn đã đạt chỉ tiêu hiệp ${this.currentSet}/${this.totalSets}!`);
      } else {
        this.speak(`Tuyệt vời! Bạn đã hoàn thành toàn bộ ${this.totalSets} hiệp bài ${this.exerciseName}!`);
        Toast.success(`Chúc mừng bạn đã hoàn thành bài ${this.exerciseName}!`);
      }
      this.setCompletionTimer = setTimeout(() => {
        this.setCompletionTimer = null;
        if (!this.isResting && this.isWorkingOut) this.completeCurrentSet();
      }, 500);
    }
  },

  async runWorkoutAction(action, fromVoice = false) {
    const report = (message, succeeded = false) => {
      if (fromVoice && this.voiceCommands?.enabled) {
        this.voiceCommandFeedback = message;
        this.updateVoiceCommandUI();
        Toast.info(`🎙️ ${message}`);
        if (!this.statusSpeech && !this.voiceCoach?.busy) {
          this.speak(message, { allowWithVoiceCommands: true, tone: succeeded ? "ok" : "miss" });
        }
      } else if (!fromVoice && !succeeded) {
        Toast.info(message);
      }
      return succeeded;
    };
    if (this.hudActionPending || this.poseSwitchRequest || this.modeRequest || this.sessionClosing) {
      return report("Đang cập nhật buổi tập. Hãy thử lại sau khi thao tác xong.");
    }
    if (this.sessionClosed) return report("Phiên đã kết thúc. Hãy mở buổi tập mới.");

    this.hudActionPending = true;
    this.syncVoiceCommandBlock();
    try {
      switch (action) {
        case "start":
          if (this.isWorkingOut && this.isResting) {
            this.skipRestTimer();
            return report("Đã bỏ qua nghỉ, bắt đầu hiệp ngay!", true);
          }
          if (this.isWorkingOut && this.videoSourceType === "file" && this.videoEl?.paused && !this.videoEl?.ended) {
            this.videoEl.play?.().catch?.(() => {});
            return report("Đã tiếp tục phát video bài tập!", true);
          }
          if (this.isWorkingOut) return report("Buổi tập đang chạy.");
          return await this.startWorkout()
            ? report("Đã bắt đầu hoặc tiếp tục buổi tập.", true)
            : report("Chưa thể bắt đầu buổi tập. Hãy thử lại.");
        case "skip_rest":
          if (this.isResting) {
            if (!this.isWorkingOut && !await this.startWorkout()) {
              return report("Chưa thể bắt đầu buổi tập. Hãy thử lại.");
            }
            this.skipRestTimer();
            return report("Đã bỏ qua nghỉ, vào hiệp ngay!", true);
          }
          if (!this.isWorkingOut) {
            return await this.startWorkout()
              ? report("Đã bắt đầu hiệp ngay!", true)
              : report("Chưa thể bắt đầu buổi tập. Hãy thử lại.");
          }
          return report("Bạn đang tập rồi, không ở trong thời gian nghỉ.");
        case "pause":
          if (!this.isWorkingOut) return report("Buổi tập đang tạm dừng.");
          return await this.pauseWorkout()
            ? report("Đã tạm dừng và giữ số rep.", true)
            : report("Đã tạm dừng trên màn hình. Chưa đồng bộ được phiên tập.");
        case "rest":
          if (!this.isWorkingOut) return report("Bắt đầu hoặc tiếp tục buổi tập trước khi nghỉ.");
          if (this.isResting) return report("Đồng hồ nghỉ đang chạy.");
          if (this.workoutMode === "ai" && (this.setCompletionPending || (this.targetReps > 0 && this.repCount >= this.targetReps))) {
            this.completeCurrentSet();
            return report(`Đã hoàn thành hiệp và bật đồng hồ nghỉ ${this.restDurationSec} giây.`, true);
          }
          if (this.setCompletionTimer) return report("Đang chốt hiệp. Hãy chờ đồng hồ nghỉ.");
          if (this.restDurationSec <= 0) return report("Hiệp này được đặt nghỉ 0 giây.");
          this.startRestTimer(this.restDurationSec);
          return report(`Đã bật đồng hồ nghỉ ${this.restDurationSec} giây.`, true);
        case "rest_more":
          if (!this.isResting) return report("Hiện chưa ở trong đồng hồ nghỉ.");
          this.adjustRestTimer(15);
          return report(`Đã cộng thêm 15 giây nghỉ, còn ${this.restRemainingSec} giây.`, true);
        case "rest_less":
          if (!this.isResting) return report("Hiện chưa ở trong đồng hồ nghỉ.");
          this.adjustRestTimer(-15);
          return report(`Đã giảm 15 giây nghỉ, còn ${this.restRemainingSec} giây.`, true);
        case "finish_set":
          if (!this.isWorkingOut) return report("Hãy bắt đầu buổi tập trước khi chốt hiệp.");
          if (this.isResting) {
            this.skipRestTimer();
            return report("Đã kết thúc nghỉ và vào hiệp mới!", true);
          }
          this.completeCurrentSet();
          return report("Đã hoàn thành hiệp hiện tại!", true);
        case "next":
          if (this.currentExerciseIdx + 1 >= this.exerciseList.length) {
            return report("Đây là bài tập cuối cùng.");
          }
          return await this.skipToNextExercise()
            ? report("Đã chuyển sang bài tiếp theo.", true)
            : report("Chưa thể chuyển bài. Hãy thử lại.");
        case "prev":
          if (this.currentExerciseIdx <= 0) {
            return report("Bạn đang ở bài tập đầu tiên.");
          }
          return await this.jumpToExercise(this.currentExerciseIdx - 1)
            ? report("Đã quay lại bài tập trước.", true)
            : report("Chưa thể quay lại bài trước.");
        case "swap": {
          const cur = this.exerciseList?.[this.currentExerciseIdx];
          if (!cur?.substitute) return report("Bài tập này chưa có bài thay thế sẵn.");
          await this.swapCurrentExercise(cur.substitute, cur.substitute_id || null);
          return report(`Đã đổi sang bài thay thế: ${cur.substitute}.`, true);
        }
        case "camera_on":
          if (this.isCameraRunning) return report("Camera đang bật rồi.");
          await this.startCamera();
          return this.isCameraRunning
            ? report("Đã bật camera rảnh tay!", true)
            : report("Chưa thể bật camera.");
        case "camera_off":
          if (this.videoSourceType === "none") return report("Camera và video đang tắt.");
          this.stopVideoSource({ skipPoseReset: true });
          return report("Đã tắt camera.", true);
        case "voice_on":
          if (this.voiceCoach?.supported === false) return report("Trình duyệt không hỗ trợ HLV giọng nói.");
          if (!this.voiceCoach?.enabled) this.voiceCoach?.toggle?.();
          return report("Đã bật HLV giọng nói tiếng Việt.", true);
        case "voice_off":
          if (this.voiceCoach?.enabled) this.voiceCoach.toggle();
          return report("Đã tắt HLV giọng nói.", true);
        case "finish_workout":
          if (!this.sessionId) return report("Buổi tập chưa bắt đầu.");
          void this.finishWorkout("completed");
          return report("Đang mở bảng tổng kết buổi tập!", true);
        default:
          return false;
      }
    } finally {
      this.hudActionPending = false;
      this.syncVoiceCommandBlock();
    }
  },

  handleVoiceQuery(query) {
    if (!query) return "";
    const cur = this.exerciseList?.[this.currentExerciseIdx];
    let reply = "";
    switch (query) {
      case "next_info": {
        const nextEx = this.exerciseList?.[this.currentExerciseIdx + 1];
        if (!nextEx) {
          reply = `Đây là bài cuối cùng: ${this.exerciseName}, còn hiệp ${this.currentSet}/${this.totalSets}.`;
        } else {
          const isNextTimed = this.isTimedExercise(nextEx);
          const nextTarget = isNextTimed
            ? `${nextEx.hold_seconds ?? nextEx.reps ?? 30} giây`
            : `${nextEx.reps ?? 12} reps`;
          reply = `Bài tiếp theo là ${nextEx.name}, mục tiêu ${nextEx.sets || 3} hiệp mỗi hiệp ${nextTarget}.`;
        }
        break;
      }
      case "status": {
        if (this.isResting) {
          reply = `Bạn đang nghỉ, còn ${this.restRemainingSec} giây. Chuẩn bị hiệp ${this.currentSet}/${this.totalSets} bài ${this.exerciseName}.`;
        } else {
          const remaining = Math.max(0, (this.targetReps || 0) - (this.repCount || 0));
          reply = `Đang tập ${this.exerciseName}, hiệp ${this.currentSet}/${this.totalSets}. Đã được ${this.repCount} trên ${this.targetReps} reps, còn ${remaining} reps nữa.`;
        }
        break;
      }
      case "form_tip": {
        const tip = cur?.form_tip || "Giữ lưng thẳng, kiểm soát tốc độ xuống và thở đều.";
        const camHint = typeof usesElbowAngle === "function" && usesElbowAngle(this.exerciseId, this.exerciseName)
          ? "Đặt máy ngang thân để thấy rõ khuỷu tay."
          : "Đặt máy nghiêng 45 đến 90 độ để thấy rõ khớp gối.";
        reply = `Hướng dẫn ${this.exerciseName}: ${tip} ${camHint}`;
        break;
      }
      case "help":
        reply = "Bạn có thể nói: Bắt đầu, Vào hiệp ngay, Tạm dừng, Nghỉ hiệp, Thêm 15 giây, Hoàn thành hiệp, Bài tiếp theo, Đổi bài thay thế, hoặc hỏi Được mấy rep rồi, Bài tiếp theo là gì.";
        break;
      default:
        return "";
    }
    this.voiceCommandFeedback = reply;
    this.updateVoiceCommandUI();
    Toast.info(`🎙️ ${reply}`);
    this.speak(reply, { allowWithVoiceCommands: true, force: true });
    return reply;
  },

  isConversationalCoachPrompt(text) {
    const clean = String(text || "").trim();
    if (!clean) return false;
    const folded = clean.toLocaleLowerCase("vi-VN").normalize("NFD").replace(/\p{M}/gu, "").replace(/đ/g, "d");
    if (/(?:^|\s)(?:dung|khong muon|chua muon)(?:\s|$)/.test(folded)) return false;
    const words = folded.split(/\s+/).filter(Boolean);
    return /\?/.test(clean) ||
      words.length >= 4 ||
      /\b(?:dau|met|khoi dong|tho|an|uong|tu van|hoi|sao|bao lau|co nen|tai sao|luu y|ky thuat|giup|the nao)\b/.test(folded);
  },

  handleVoiceTranscript(text, meta = {}) {
    const spoken = typeof text === "string" ? text.trim() : "";
    if (!spoken) return;
    this.voiceLastTranscript = spoken;
    this.updateVoiceCommandUI();
    if (meta?.matched) return;
    if (this.isConversationalCoachPrompt(spoken) && typeof API?.capybara?.chat === "function") {
      if (!this._hudVoiceChatPending) {
        void this.askHudVoiceCoach(spoken);
      }
      return;
    }
    this.voiceCommandFeedback = `Chưa khớp khẩu lệnh cho “${spoken}”. Hãy thử: “Bắt đầu”, “Vào hiệp ngay”, “Nghỉ hiệp”, “Bài tiếp theo”, “Được mấy rep rồi?”.`;
    this.updateVoiceCommandUI();
    Toast.info(`🎙️ ${this.voiceCommandFeedback}`);
    this.playVoiceAckTone("miss");
  },

  async askHudVoiceCoach(text) {
    if (this._hudVoiceChatPending || typeof API?.capybara?.chat !== "function") return "";
    this._hudVoiceChatPending = true;
    this.voiceCommandFeedback = "🤖 Đang hỏi HLV AI…";
    this.updateVoiceCommandUI();
    try {
      const contextMsg = `[Đang tập HUD: ${this.exerciseName}, hiệp ${this.currentSet}/${this.totalSets}, ${this.repCount}/${this.targetReps} reps${this.isResting ? `, đang nghỉ còn ${this.restRemainingSec}s` : ""}] ${text}`;
      const res = await API.capybara.chat(contextMsg);
      const raw = String(res?.reply || res?.message || "").trim();
      const concise = trimCoachReply(raw, 220);
      const hasPreview = Boolean(res?.preview?.id && Array.isArray(res.preview.changes));
      const chatUi = typeof globalThis !== "undefined" ? globalThis.CapybaraChat : null;
      if (hasPreview && chatUi && Array.isArray(chatUi.messages)) {
        chatUi.pendingPlan = res.preview;
        chatUi.messages.push(
          { role: "user", content: text, time: chatUi.getCurrentTime?.() || "" },
          { role: "assistant", content: raw, time: chatUi.getCurrentTime?.() || "" },
        );
        chatUi.saveMessages?.(false);
        chatUi.renderMessages?.();
      }
      const reply = hasPreview
        ? `${concise || "Capy đã tạo đề xuất đổi lịch."} Mở trợ lý Capybara để bấm Áp dụng nhé!`
        : (concise || "Mình đã ghi nhận câu hỏi, hãy giữ đúng tư thế và nhịp thở đều nhé!");
      this.voiceCommandFeedback = reply;
      this.updateVoiceCommandUI();
      if (hasPreview) {
        Toast.warning(`🦫 ${reply}`);
      } else {
        Toast.info(`🤖 ${reply}`);
      }
      this.speak(reply, { allowWithVoiceCommands: true, force: true });
      return reply;
    } catch {
      const fallback = `Chưa kết nối được HLV AI lúc này. Bạn có thể hỏi nhanh “Được mấy rep rồi?” hoặc “Bài tiếp theo là gì?”.`;
      this.voiceCommandFeedback = fallback;
      this.updateVoiceCommandUI();
      this.playVoiceAckTone("miss");
      return fallback;
    } finally {
      this._hudVoiceChatPending = false;
    }
  },

  updateVoiceCommandUI() {
    const {supported = false, enabled = false} = this.voiceCommands ?? {};
    const button = document.getElementById("btn-toggle-voice-commands");
    if (button) {
      button.disabled = !supported;
      button.setAttribute("aria-pressed", String(enabled));
    }
    const tag = document.getElementById("voice-commands-tag");
    if (tag) {
      tag.textContent = enabled ? "BẬT" : "TẮT";
      tag.classList.toggle("badge-beginner", enabled);
    }
    const statusText = supported
      ? this.voiceCommandStatus
      : "Trình duyệt này chưa hỗ trợ khẩu lệnh. Bạn có thể dùng các nút điều khiển.";
    const status = document.getElementById("voice-commands-status");
    if (status) status.textContent = statusText;
    const feedback = document.getElementById("voice-commands-feedback");
    if (feedback) feedback.textContent = this.voiceCommandFeedback;

    const bar = document.getElementById("hud-voice-bar");
    if (bar) bar.classList.toggle("is-active", enabled);
    const quickBtn = document.getElementById("btn-hud-voice-quick");
    if (quickBtn) {
      quickBtn.disabled = !supported;
      quickBtn.setAttribute("aria-pressed", String(enabled));
      quickBtn.classList.toggle("is-active", enabled);
      quickBtn.textContent = enabled ? "🎙️ Khẩu lệnh: ĐANG NGHE" : "🎙️ Bật Khẩu lệnh 1-1";
    }
    const restBtn = document.getElementById("btn-rest-voice-toggle");
    if (restBtn) {
      restBtn.disabled = !supported;
      restBtn.setAttribute("aria-pressed", String(enabled));
      restBtn.classList.toggle("is-active", enabled);
      restBtn.textContent = enabled ? "🎙️ Đang nghe (Tắt)" : "🎙️ Bật Khẩu lệnh";
    }
    const barStatus = document.getElementById("hud-voice-bar-status");
    if (barStatus) {
      barStatus.textContent = !supported
        ? "Trình duyệt chưa hỗ trợ"
        : enabled
          ? (statusText || "Đang nghe khẩu lệnh tiếng Việt…")
          : "Đang tắt · Bấm để nói rảnh tay";
    }
    const clearBtn = document.getElementById("btn-hud-voice-clear");
    if (clearBtn) {
      clearBtn.hidden = !(this.voiceLastTranscript || this.voiceCommandFeedback);
    }
    const liveText = document.getElementById("hud-voice-live-text");
    if (liveText) {
      const setLiveDisplay = (html, plain) => {
        if ("innerHTML" in liveText) liveText.innerHTML = html;
        else liveText.textContent = plain;
      };
      if (!supported) {
        const msg = "Trình duyệt hiện tại chưa hỗ trợ Web Speech. Hãy dùng Chrome/Edge hoặc nút bấm.";
        setLiveDisplay(`<span class="hud-voice-hint-line">${escapeHtml(msg)}</span>`, msg);
      } else if (this.voiceLastTranscript || this.voiceCommandFeedback) {
        const rowsHtml = [];
        const plainParts = [];
        if (this.voiceLastTranscript) {
          rowsHtml.push(
            `<div class="hud-voice-heard-row"><span class="hud-voice-tag hud-voice-tag-user">🗣️ Bạn nói</span><span class="hud-voice-heard-text">“${escapeHtml(this.voiceLastTranscript)}”</span></div>`
          );
          plainParts.push(`🗣️ Bạn nói: “${this.voiceLastTranscript}”`);
        }
        if (this.voiceCommandFeedback) {
          rowsHtml.push(
            `<div class="hud-voice-reply-row"><span class="hud-voice-tag hud-voice-tag-ai">🤖 HLV</span><span class="hud-voice-reply-text">${escapeHtml(this.voiceCommandFeedback)}</span></div>`
          );
          plainParts.push(`🤖 ${this.voiceCommandFeedback}`);
        }
        setLiveDisplay(rowsHtml.join(""), plainParts.join(" · "));
      } else {
        const hint = "VD: “Bắt đầu”, “Vào hiệp ngay”, “Nghỉ hiệp”, hoặc hỏi “Được mấy rep rồi?”";
        setLiveDisplay(`<span class="hud-voice-hint-line">${escapeHtml(hint)}</span>`, hint);
      }
    }
  },

  syncVoiceCommandBlock() {
    const playing = this.voiceCoach?.busy || this.statusSpeech || this.activeRestBeeps > 0;
    this.voiceCommands?.setBlocked(
      this.capyVoiceLocked ? "Micro đang được Capybara sử dụng…"
        : playing ? "Đang chờ âm thanh FitSense phát xong…"
        : this.hudActionPending || this.modeRequest ? "Đang cập nhật buổi tập…" : "",
    );
  },

  updateVoiceToggle() {
    const enabled = this.voiceCoach.enabled;
    const button = document.getElementById("btn-toggle-voice");
    button?.setAttribute("aria-pressed", String(enabled));
    if (button) button.disabled = !this.voiceCoach.supported;
    const icon = document.getElementById("voice-toggle-icon");
    if (icon) icon.textContent = enabled ? "🔊" : "🔇";
    const tag = document.getElementById("voice-status-tag");
    if (tag) {
      tag.textContent = enabled ? "BẬT" : "TẮT";
      tag.classList.toggle("badge-beginner", enabled);
    }
  },

  playVoiceEvent(event) {
    if (!this.voiceCoach?.enabled) return;
    this.stopStatusSpeech();
    this.voiceCoach.receive(event);
  },

  stopStatusSpeech() {
    if (this.statusSpeechTimer) {
      clearTimeout(this.statusSpeechTimer);
      this.statusSpeechTimer = null;
    }
    if (!this.statusSpeech) return;
    this.statusSpeech = null;
    window.speechSynthesis.cancel();
    this.syncVoiceCommandBlock();
  },

  stopVoice() {
    this.voiceCoach?.stop();
    this.stopStatusSpeech();
  },

  async leave({keepVoiceCommands = false} = {}) {
    if (!keepVoiceCommands) {
      this.voiceCommandFeedback = "";
      this.voiceLastTranscript = "";
      this.voiceCommands?.stop();
    }
    this.isWorkingOut = false;
    this.syncActiveTimer();
    this.clearActiveTimeVisibilityListener();
    this.poseEpoch++;
    clearTimeout(this.setCompletionTimer);
    this.setCompletionTimer = null;
    this.setCompletionPending = false;
    this._videoPausedByRest = false;
    this.postureGateBlocked = false;
    this._lastMeasuredSide = null;
    this.poseSwitchRequest = null;
    clearInterval(this.sessionTimerInterval);
    clearInterval(this.restCountdownTimer);
    clearInterval(this.restTimerInterval);
    this.restTimerInterval = null;
    this.stopVoice();
    this._onPoseRequestSettled = null;
    this._hasPendingAngleSync = null;
    this._onServerFsmSync = null;
    this._replayAutoSyncFrames = null;
    this.stopVideoSource({ skipPoseReset: true });
    const button = document.getElementById("btn-toggle-workout");
    if (button) {
      button.innerHTML = "▶️ Tiếp tục tập";
      button.className = "btn btn-emerald";
    }
    await this.manualActivityRequest;
    return this.queueSessionPause(true);
  },

  speak(text, options = {}) {
    const synth = window.speechSynthesis;
    const canSpeak = Boolean(this.voiceCoach?.enabled || (options.allowWithVoiceCommands && this.voiceCommands?.enabled));
    if (!canSpeak || this.voiceCoach?.busy || !synth) return;
    if (options.force) this.stopStatusSpeech();
    if (this.statusSpeech) return;
    const voice = synth.getVoices().find(candidate => /^vi(?:[-_]|$)/i.test(candidate.lang));
    if (!voice) {
      if (options.allowWithVoiceCommands) this.playVoiceAckTone(options.tone || "ok");
      return;
    }
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = voice.lang;
    utterance.voice = voice;
    const clearPending = () => {
      if (this.statusSpeechTimer) {
        clearTimeout(this.statusSpeechTimer);
        this.statusSpeechTimer = null;
      }
      if (this.statusSpeech === utterance) {
        this.statusSpeech = null;
        this.syncVoiceCommandBlock();
      }
    };
    utterance.onend = utterance.onerror = clearPending;
    this.statusSpeech = utterance;
    this.syncVoiceCommandBlock();
    const timeoutMs = Math.min(10000, Math.max(2500, String(text || "").length * 115));
    const fallbackTimer = setTimeout(clearPending, timeoutMs);
    fallbackTimer?.unref?.();
    this.statusSpeechTimer = fallbackTimer;
    try {
      synth.speak(utterance);
    } catch {
      clearPending();
    }
  },

  async finishWorkout(outcome = "completed") {
    if (this.sessionClosing || this.sessionClosed || !this.sessionId) return;
    if (this.workoutMode === "manual" && outcome !== "abandoned" &&
        typeof document !== "undefined" && document.getElementById("manual-bulk-list")) {
      if (!this.validateManualBulkInputs()) return;
    }
    const sessionId = this.sessionId;
    this.sessionClosing = true;
    try {
      await this.leave();
      const elapsed = this.getActiveElapsedSeconds();
      const reps = this.workoutMode === "ai"
        ? (await API.session.summary(sessionId)).total_reps
        : [...this.manualSetReps.values()].reduce((total, count) => total + count, 0);
      if (sessionId !== this.sessionId) return;
      let timedHoldSec = 0;
      if (this.workoutMode === "manual") {
        timedHoldSec = this.buildCompletedExercisesPayload(reps, elapsed)
          .filter((item) => item?.is_timed)
          .reduce((sum, item) => sum + (Number(item.duration_sec) || 0), 0);
      } else if (this.isTimedExercise(this.getCurrentExerciseObj())) {
        timedHoldSec = elapsed;
      }
      this.openRPEEvaluationModal(reps, elapsed, outcome, timedHoldSec);
    } catch {
      Toast.error("Không thể lấy kết quả buổi tập. Hãy thử lại.");
    } finally {
      this.sessionClosing = false;
    }
  },

  buildCompletedExercisesPayload(totalReps, durationSeconds) {
    const repsByIdx = new Map();
    for (const [key, count] of this.manualSetReps.entries()) {
      const val = Math.max(0, parseInt(count, 10) || 0);
      if (val <= 0) continue;
      let exIdx = null;
      try {
        const parsed = JSON.parse(key);
        if (Array.isArray(parsed) && Number.isInteger(parsed[0])) exIdx = parsed[0];
      } catch {
        // Ignore malformed key
      }
      if (exIdx !== null) {
        repsByIdx.set(exIdx, (repsByIdx.get(exIdx) || 0) + val);
      }
    }

    const completed = [];
    (this.exerciseList || []).forEach((ex, idx) => {
      const defaults = this.getManualExerciseDefaults(ex);
      const entry = this.manualBulkEntries.get(idx);
      const isTimed = Boolean(entry?.isTimed ?? defaults.isTimed);
      if (isTimed) {
        const setsDone = entry ? Math.max(0, parseInt(entry.sets, 10) || 0) : defaults.sets;
        const secPerSet = entry ? Math.max(0, parseInt(entry.reps, 10) || 0) : defaults.reps;
        const totalTimedSec = setsDone * secPerSet;
        if (totalTimedSec <= 0) return;
        const item = {
          id: ex?.id || this.exerciseId,
          name: ex?.name || this.exerciseName,
          reps: 0,
          target_reps: 0,
          duration_sec: totalTimedSec,
          target_duration_sec: defaults.sets * defaults.reps,
          is_timed: true,
          primary_muscle: ex?.primary_muscle || "",
        };
        if (ex?.substitute) item.substitute = ex.substitute;
        completed.push(item);
        return;
      }

      const doneReps = repsByIdx.get(idx) || 0;
      if (doneReps <= 0) return;
      const item = {
        id: ex?.id || this.exerciseId,
        name: ex?.name || this.exerciseName,
        reps: doneReps,
        target_reps: defaults.sets * defaults.reps,
        primary_muscle: ex?.primary_muscle || "",
      };
      if (ex?.substitute) item.substitute = ex.substitute;
      completed.push(item);
    });

    if (completed.length === 0 && (totalReps > 0 || durationSeconds > 0)) {
      const curEx = this.exerciseList?.[this.currentExerciseIdx];
      const isTimed = this.isTimedExercise(curEx || { id: this.exerciseId, name: this.exerciseName, reps: this.targetReps });
      const sets = Math.max(1, parseInt(curEx?.sets, 10) || this.totalSets || 3);
      const targetPerSet = Math.max(1, parseInt(curEx?.reps, 10) || this.targetReps || (isTimed ? 30 : 10));
      const item = isTimed
        ? {
            id: curEx?.id || this.exerciseId,
            name: curEx?.name || this.exerciseName,
            reps: 0,
            target_reps: 0,
            duration_sec: Math.max(1, durationSeconds || sets * targetPerSet),
            target_duration_sec: sets * targetPerSet,
            is_timed: true,
            primary_muscle: curEx?.primary_muscle || "",
          }
        : {
            id: curEx?.id || this.exerciseId,
            name: curEx?.name || this.exerciseName,
            reps: totalReps,
            target_reps: sets * targetPerSet,
            primary_muscle: curEx?.primary_muscle || "",
          };
      if (curEx?.substitute) item.substitute = curEx.substitute;
      completed.push(item);
    }

    return completed;
  },

  async saveWorkoutResult(reps, durationSeconds, rpe, notes, outcome) {
    const sessionId = this.sessionId;
    const exercisesPayload = this.workoutMode === "manual"
      ? this.buildCompletedExercisesPayload(reps, durationSeconds)
      : undefined;
    const result = await API.session.finish({
      sessionId,
      exerciseId: this.exerciseId,
      completedReps: this.workoutMode === "manual" ? reps : undefined,
      durationSeconds, activeSeconds: durationSeconds, rpe, notes, day: this.day, outcome,
      exercises: exercisesPayload,
    });
    if (sessionId !== this.sessionId) return result;
    this.sessionClosed = true;
    this.hasExplicitSession = false;
    this.scheduleDirty = true;
    this.workoutMode = "ai";
    this.sessionId = null;
    this.exerciseList = [];
    this.completedExercises = new Set();
    this.exerciseNextSet = new Map();
    this.isResting = false;
    this.syncActiveTimer();
    const overlay = document.getElementById("hud-rest-overlay");
    if (overlay) overlay.style.display = "none";
    Toast.success(outcome === "abandoned" ? "Đã lưu buổi tập với trạng thái bỏ dở." : "Đã ghi nhận buổi tập vào nhật ký!");
    if (typeof document !== "undefined" && typeof document.dispatchEvent === "function" && typeof CustomEvent === "function") {
      document.dispatchEvent(new CustomEvent("capy:plan-updated"));
    }
    await window.navigateTo("progress", true);
    return result;
  },

  openRPEEvaluationModal(reps, durationSec, outcome = "completed", timedHoldSec = 0) {
    const sessionId = this.sessionId;
    const modal = document.getElementById("modal-rpe");
    const body = document.getElementById("rpe-modal-body");
    if (!modal || !body) return;
    const abandoned = outcome === "abandoned";
    const durText = `${Math.floor(durationSec / 60)}p ${durationSec % 60}s`;
    let summaryText = `Bạn đã hoàn thành buổi tập trong <b>${durText}</b>.`;
    if (reps > 0 && timedHoldSec > 0) {
      summaryText = `Bạn đã ghi nhận <b>${reps} reps</b> và <b>${timedHoldSec}s giữ tĩnh</b> trong <b>${durText}</b>.`;
    } else if (reps > 0) {
      summaryText = `Bạn đã ghi nhận <b>${reps} reps</b> trong <b>${durText}</b>.`;
    } else if (timedHoldSec > 0) {
      summaryText = `Bạn đã ghi nhận <b>${timedHoldSec}s giữ tĩnh</b> trong <b>${durText}</b>.`;
    }

    body.innerHTML = `
      <div style="text-align: center; margin-bottom: 1.5rem;">
        <h3 style="font-size: 1.4rem; font-weight: 800; color: var(--text-primary);">
          ${abandoned ? "Bỏ dở buổi tập?" : "Hoàn thành buổi tập"}
        </h3>
        <p style="font-size: 0.9rem; color: var(--text-secondary); margin-top: 0.2rem;">
          ${summaryText}
        </p>
      </div>

      ${abandoned ? "" : `<div style="margin-bottom: 1.5rem;">
        <label class="form-label" style="font-size: 0.95rem;">
          Đánh giá mức độ kiệt sức RPE (Borg Scale 1 - 10):
        </label>
        <div style="display: flex; align-items: center; gap: 1rem; margin-top: 0.5rem;">
          <input type="range" id="rpe-slider" min="1" max="10" value="5" style="flex: 1; accent-color: var(--accent-cyan);" />
          <span id="rpe-display-val" style="font-size: 1.5rem; font-weight: 800; color: var(--accent-cyan); width: 40px; text-align: center;">5</span>
        </div>
        <div id="rpe-modal-desc" style="font-size: 0.85rem; color: var(--accent-amber); font-weight: 600; margin-top: 0.35rem; text-align: center;">
          😤 Vừa sức lý tưởng (Nhịp tập ổn định)
        </div>
        <div style="display: flex; justify-content: space-between; font-size: 0.75rem; color: var(--text-muted); margin-top: 0.4rem;">
          <span>1: Rất nhẹ 😌</span>
          <span>5: Vừa sức 😤</span>
          <span>10: Kiệt sức 🤯</span>
        </div>
      </div>

      <div class="form-group">
        <label class="form-label">Ghi chú cảm nhận cơ bắp (tùy chọn):</label>
        <textarea class="form-input" id="rpe-notes" rows="2" placeholder="VD: Khớp gối êm, cơ đùi trước căng mỏi tốt..."></textarea>
      </div>`}

      <div style="display: flex; justify-content: flex-end; gap: 0.75rem;">
        ${abandoned ? '<button class="btn btn-outline" id="btn-cancel-abandon">Quay lại</button>' : ""}
        <button class="btn btn-emerald" id="btn-submit-rpe" style="width: 100%;">
          ${abandoned ? "Xác nhận bỏ dở" : "💾 Lưu kết quả & Mở Màn hình Đánh giá Phục hồi"}
        </button>
      </div>
    `;

    modal.classList.add("active");

    const slider = body.querySelector("#rpe-slider");
    const valDisp = body.querySelector("#rpe-display-val");
    const descDisp = body.querySelector("#rpe-modal-desc");
    const rpeDescs = {
      1: "😌 Rất nhẹ (Gần như không thấy mệt)",
      2: "🙂 Nhẹ nhàng, hít thở thoải mái",
      3: "😊 Vừa phải (Bắt đầu làm nóng cơ thể)",
      4: "😉 Hơi thử thách nhẹ, còn rất nhiều sức",
      5: "😤 Vừa sức lý tưởng (Nhịp tập ổn định)",
      6: "😅 Khá mệt nhưng vẫn kiểm soát kỹ thuật",
      7: "😓 Nặng (Cơ bắp bắt đầu mỏi rõ rệt)",
      8: "😫 Rất mệt (Thở dốc, cần tập trung cao)",
      9: "🥵 Cực kỳ nặng (Gần ngưỡng chịu đựng)",
      10: "🤯 Kiệt sức hoàn toàn (Không thể làm thêm 1 rep)"
    };
    slider?.addEventListener("input", (e) => {
      const v = parseInt(e.target.value) || 5;
      if (valDisp) valDisp.textContent = v;
      if (descDisp) descDisp.textContent = rpeDescs[v] || "";
    });
    body.querySelector("#btn-cancel-abandon")?.addEventListener("click", () => modal.classList.remove("active"));

    body.querySelector("#btn-submit-rpe")?.addEventListener("click", async () => {
      if (sessionId !== this.sessionId || this.sessionClosing || this.sessionClosed) return;
      this.sessionClosing = true;
      const rpeVal = parseInt(slider?.value) || 5;
      const notes = body.querySelector("#rpe-notes")?.value || "";

      try {
        await this.saveWorkoutResult(reps, durationSec, rpeVal, notes, outcome);
        modal.classList.remove("active");
      } catch (e) {
        Toast.error("Lỗi lưu kết quả: " + e.message);
      } finally {
        this.sessionClosing = false;
      }
    });
  },
};
