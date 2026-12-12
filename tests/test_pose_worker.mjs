import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";
import {runInNewContext} from "node:vm";

test("mobile camera profile caps resolution and limits pose inference to 15 FPS", () => {
  const source = readFileSync(new URL("../frontend/js/views/workout.js", import.meta.url), "utf8")
    .replace(/import\.meta\.url/g, '"http://localhost/js/views/workout.js"')
    .replace(/^import .*;\r?$/gm, "")
    .replace("export const WorkoutView", "const WorkoutView");
  const helpers = runInNewContext(source + "\n({isMobileDevice, getCameraConstraints, getPoseInferenceIntervalMs})", {
    navigator: {userAgent: "Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X)", platform: "iPhone"},
  });

  assert.equal(helpers.isMobileDevice(), true);
  assert.deepEqual(JSON.parse(JSON.stringify(helpers.getCameraConstraints())), {
    width: {ideal: 640, max: 640},
    height: {ideal: 480, max: 480},
    frameRate: {ideal: 25, max: 30},
    facingMode: "user",
  });
  assert.equal(helpers.getPoseInferenceIntervalMs(), 67);
  assert.equal(helpers.getPoseInferenceIntervalMs(false), 50);
});

test("camera startup delays AI initialization and requests CPU inference on iPhone", async () => {
  const timers = [];
  let initMessage = null;
  let nextTimerId = 0;
  class PoseWorker {
    constructor() {}
    postMessage(message) {
      if (message.type === "init") {
        initMessage = message;
        queueMicrotask(() => this.onmessage({data: {type: "ready"}}));
      }
    }
    terminate() {}
  }
  const source = readFileSync(new URL("../frontend/js/views/workout.js", import.meta.url), "utf8")
    .replace(/import\.meta\.url/g, '"http://localhost/js/views/workout.js"')
    .replace(/^import .*;\r?$/gm, "")
    .replace("export const WorkoutView", "const WorkoutView");
  const view = runInNewContext(source + "\nWorkoutView", {
    API: {session: {}},
    Toast: {success() {}, error() {}, info() {}},
    Worker: PoseWorker,
    URL,
    OffscreenCanvas: class {},
    createImageBitmap: async () => ({}),
    fetch: async () => ({ok: true, arrayBuffer: async () => new ArrayBuffer(16)}),
    navigator: {userAgent: "Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X)", platform: "iPhone"},
    window: {location: {origin: "http://localhost"}},
    document: {getElementById: () => null},
    performance: {now: () => 0},
    requestAnimationFrame() { return 1; },
    cancelAnimationFrame() {},
    queueMicrotask,
    setTimeout(callback, delay) {
      const timer = {id: ++nextTimerId, callback, delay};
      timers.push(timer);
      return timer.id;
    },
    clearTimeout(id) {
      const index = timers.findIndex((timer) => timer.id === id);
      if (index >= 0) timers.splice(index, 1);
    },
    console: {warn() {}, error() {}, debug() {}, log() {}},
  });

  view.videoSourceType = "none";
  view.startFrameAnalysisLoop(500);
  assert.equal(timers[0].delay, 500);
  timers[0].callback();
  await new Promise((resolve) => setTimeout(resolve, 0));
  await new Promise((resolve) => setTimeout(resolve, 0));

  assert.equal(initMessage.forceCPU, true);
});

test("unsupported browsers disable pose AI instead of falling back to main-thread inference", async () => {
  const status = {textContent: ""};
  let modelRequested = false;
  const source = readFileSync(new URL("../frontend/js/views/workout.js", import.meta.url), "utf8")
    .replace(/import\.meta\.url/g, '"http://localhost/js/views/workout.js"')
    .replace(/^import .*;\r?$/gm, "")
    .replace("export const WorkoutView", "const WorkoutView");
  const view = runInNewContext(source + "\nWorkoutView", {
    API: {session: {}},
    Toast: {success() {}, error() {}, info() {}},
    fetch: async () => {
      modelRequested = true;
      return {ok: true, arrayBuffer: async () => new ArrayBuffer(16)};
    },
    document: {getElementById: (id) => id === "tech-ai-status" ? status : null},
    performance: {now: () => 0},
    requestAnimationFrame() { return 1; },
    cancelAnimationFrame() {},
    console: {warn() {}, error() {}, debug() {}, log() {}},
  });

  view.videoSourceType = "none";
  view.startFrameAnalysisLoop();
  await new Promise((resolve) => setTimeout(resolve, 0));
  await new Promise((resolve) => setTimeout(resolve, 0));

  assert.equal(modelRequested, false);
  assert.match(status.textContent, /chế độ tập thủ công/);
  assert.doesNotMatch(source, /createMainThreadDetector|\.detectForVideo\s*\(/);
});

test("technical HUD values are only written when their displayed value changes", () => {
  const source = readFileSync(new URL("../frontend/js/views/workout.js", import.meta.url), "utf8")
    .replace(/import\.meta\.url/g, '"http://localhost/js/views/workout.js"')
    .replace(/^import .*;\r?$/gm, "")
    .replace("export const WorkoutView", "const WorkoutView");
  const view = runInNewContext(source + "\nWorkoutView", {
    API: {session: {}},
    Toast: {success() {}, error() {}, info() {}},
    document: {getElementById() { throw new Error("Expected cached HUD elements."); }},
    console,
  });
  const trackedElement = () => {
    let value = "initial";
    let writes = 0;
    return {
      get textContent() { return value; },
      set textContent(next) { writes++; value = next; },
      get writes() { return writes; },
    };
  };
  const ui = {
    elbowLeft: trackedElement(),
    elbowRight: trackedElement(),
    kneeLeft: trackedElement(),
    kneeRight: trackedElement(),
  };
  const points = Array.from({length: 33}, () => ({x: 0.5, y: 0.5}));

  view.updateTechnicalMetrics(points, ui);
  view.updateTechnicalMetrics(points, ui);

  assert.deepEqual(
    [ui.elbowLeft.writes, ui.elbowRight.writes, ui.kneeLeft.writes, ui.kneeRight.writes],
    [1, 1, 1, 1],
  );
});

test("workout transfers scaled ImageBitmap frames to the worker at 20 FPS", async () => {
  const frameRequests = [];
  const initRequests = [];
  const transferredBitmaps = [];
  const createdBitmaps = [];
  const rafQueue = [];
  const video = {
    readyState: 2,
    paused: false,
    ended: false,
    currentTime: 0,
    videoWidth: 1280,
    videoHeight: 720,
  };
  let now = 0;
  let imageBitmapClosed = false;

  class PoseWorker {
    constructor(url, options) {
      this.url = url.href;
      this.options = options;
      PoseWorker.instance = this;
    }
    postMessage(message, transfer = []) {
      if (message.type === "init") {
        initRequests.push(message);
        queueMicrotask(() => this.onmessage({data: {type: "ready"}}));
      } else if (message.type === "frame") {
        frameRequests.push(message);
        transferredBitmaps.push(transfer[0]);
        transfer[0].close();
        queueMicrotask(() => this.onmessage({
          data: {type: "result", id: message.id, landmarks: null},
        }));
      }
    }
    terminate() {}
  }

  const source = readFileSync(new URL("../frontend/js/views/workout.js", import.meta.url), "utf8")
    .replace(/import\.meta\.url/g, '"http://localhost/js/views/workout.js"')
    .replace(/^import .*;\r?$/gm, "")
    .replace("export const WorkoutView", "const WorkoutView");
  const view = runInNewContext(source + "\nWorkoutView", {
    API: {session: {}},
    Toast: {success() {}, error() {}, info() {}},
    Worker: PoseWorker,
    URL,
    OffscreenCanvas: class {},
    createImageBitmap: async (_video, options) => {
      assert.deepEqual(JSON.parse(JSON.stringify(options)), {
        resizeWidth: 640,
        resizeHeight: 360,
        resizeQuality: "medium",
      });
      const bitmap = {close() { imageBitmapClosed = true; }};
      createdBitmaps.push(bitmap);
      return bitmap;
    },
    fetch: async () => ({ok: true, arrayBuffer: async () => new ArrayBuffer(16)}),
    navigator: {userAgent: "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", platform: "Win32", maxTouchPoints: 0},
    window: {location: {origin: "http://localhost"}},
    document: {getElementById: () => null},
    performance: {now: () => now},
    requestAnimationFrame(callback) { rafQueue.push(callback); return rafQueue.length; },
    cancelAnimationFrame() {},
    queueMicrotask,
    setTimeout,
    clearTimeout,
    console,
  });
  view.videoSourceType = "file";
  view.videoEl = video;
  view.canvasEl = {width: 0, height: 0};
  view.ctx = {drawImage() {}};
  view.dispatchAngleToFSM = () => true;
  view.evaluatePosePositioning = () => false;
  view.resetXGesture = () => {};
  view.startFrameAnalysisLoop();

  const flush = () => new Promise((resolve) => setTimeout(resolve, 0));
  const tick = (time) => {
    now = time;
    video.currentTime += 1 / 30;
    rafQueue.shift()();
  };

  await flush();
  await flush();
  assert.equal(PoseWorker.instance.options.type, "module");
  assert.equal(initRequests[0].forceCPU, false);
  tick(100);
  await flush();
  await flush();
  assert.equal(frameRequests.length, 1);
  assert.equal(transferredBitmaps[0], createdBitmaps[0]);
  assert.equal(imageBitmapClosed, true);

  tick(120);
  await flush();
  assert.equal(frameRequests.length, 1);
  tick(151);
  await flush();
  await flush();
  assert.equal(frameRequests.length, 2);
});
