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

test("workout captures 384px bitmaps via OffscreenCanvas without createImageBitmap and honors adaptive cooldown", async () => {
  const frameRequests = [];
  const offscreenDims = [];
  const drawCalls = [];
  const rafQueue = [];
  let createImageBitmapCalls = 0;
  let now = 0;

  const video = {
    readyState: 2,
    paused: false,
    ended: false,
    currentTime: 0,
    videoWidth: 720,
    videoHeight: 1280,
  };

  class MockOffscreenCanvas {
    constructor(width, height) {
      this.width = width;
      this.height = height;
      offscreenDims.push([width, height]);
    }
    getContext(kind, opts) {
      if (kind !== "2d") return null;
      this.ctxOpts = opts;
      return {
        imageSmoothingEnabled: true,
        imageSmoothingQuality: "high",
        drawImage(src, x, y, w, h) {
          drawCalls.push([src, x, y, w, h]);
        },
      };
    }
    transferToImageBitmap() {
      return { close() {}, viaOffscreen: true };
    }
  }

  class PoseWorker {
    postMessage(message, transfer = []) {
      if (message.type === "init") {
        queueMicrotask(() => this.onmessage({data: {type: "ready", delegate: "CPU"}}));
      } else if (message.type === "frame") {
        frameRequests.push({ message, bitmap: transfer[0] });
        transfer[0].close();
        queueMicrotask(() => this.onmessage({
          data: {type: "result", id: message.id, landmarks: null, inferMs: 120},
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
    OffscreenCanvas: MockOffscreenCanvas,
    createImageBitmap: async () => {
      createImageBitmapCalls++;
      return { close() {} };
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
    video.currentTime += 1 / 25;
    rafQueue.shift()();
  };

  await flush();
  await flush();
  tick(100);
  await flush();
  await flush();

  assert.equal(createImageBitmapCalls, 0);
  assert.deepEqual(offscreenDims[0], [216, 384]);
  assert.equal(drawCalls.length, 1);
  assert.equal(frameRequests.length, 1);
  assert.equal(frameRequests[0].bitmap.viaOffscreen, true);

  // inferMs = 120 -> adaptive cooldown = 60ms. At t=151, base 50ms passed but cooldown (51ms < 60ms) blocks.
  tick(151);
  await flush();
  assert.equal(frameRequests.length, 1);

  tick(165);
  await flush();
  await flush();
  assert.equal(frameRequests.length, 2);
});

test("video frame drop watchdog sends prefer-cpu when GPU inference causes sustained dropped frames", async () => {
  const sentMessages = [];
  const rafQueue = [];
  let now = 0;
  let quality = { droppedVideoFrames: 0, totalVideoFrames: 0 };

  const video = {
    readyState: 2,
    paused: false,
    ended: false,
    currentTime: 0,
    videoWidth: 720,
    videoHeight: 1280,
    getVideoPlaybackQuality: () => quality,
  };

  class PoseWorker {
    postMessage(message, transfer = []) {
      sentMessages.push(message);
      if (message.type === "init") {
        queueMicrotask(() => this.onmessage({data: {type: "ready", delegate: "GPU"}}));
      } else if (message.type === "frame") {
        transfer[0].close();
        queueMicrotask(() => this.onmessage({
          data: {type: "result", id: message.id, landmarks: null, delegate: "GPU", inferMs: 18},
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
    createImageBitmap: async () => ({ close() {} }),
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
    console: {info() {}, warn() {}, error() {}, debug() {}, log() {}},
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
    video.currentTime += 1 / 25;
    rafQueue.shift()();
  };

  await flush();
  await flush();

  tick(1050);
  await flush();
  quality = { droppedVideoFrames: 5, totalVideoFrames: 25 };
  tick(2100);
  await flush();
  assert.equal(sentMessages.some((m) => m.type === "prefer-cpu"), false);

  quality = { droppedVideoFrames: 10, totalVideoFrames: 50 };
  tick(3200);
  await flush();
  assert.equal(sentMessages.filter((m) => m.type === "prefer-cpu").length, 1);
});

test("workout prefers zero-copy VideoFrame transfer when VideoFrame is supported and honors preferCPU for video files", async () => {
  const initRequests = [];
  const frameMessages = [];
  const rafQueue = [];
  let now = 0;
  let videoFrameClosed = false;

  class MockVideoFrame {
    constructor(src) {
      this.src = src;
      this.displayWidth = src.videoWidth;
      this.displayHeight = src.videoHeight;
    }
    close() {
      videoFrameClosed = true;
    }
  }

  const video = {
    readyState: 2,
    paused: false,
    ended: false,
    currentTime: 0,
    videoWidth: 720,
    videoHeight: 1280,
  };

  class PoseWorker {
    postMessage(message, transfer = []) {
      if (message.type === "init") {
        initRequests.push(message);
        queueMicrotask(() => this.onmessage({data: {type: "ready", delegate: "CPU"}}));
      } else if (message.type === "frame") {
        frameMessages.push({message, transfer});
        transfer[0].close();
        queueMicrotask(() => this.onmessage({
          data: {type: "result", id: message.id, landmarks: null, delegate: "CPU", inferMs: 18},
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
    VideoFrame: MockVideoFrame,
    OffscreenCanvas: class {},
    createImageBitmap: async () => { throw new Error("Should not call createImageBitmap when VideoFrame succeeds"); },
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
    console: {info() {}, warn() {}, error() {}, debug() {}, log() {}},
  });

  view._preferCpuDetector = true;
  view.videoSourceType = "file";
  view.videoEl = video;
  view.canvasEl = {width: 0, height: 0};
  view.ctx = {drawImage() {}};
  view.dispatchAngleToFSM = () => true;
  view.evaluatePosePositioning = () => false;
  view.resetXGesture = () => {};
  view.startFrameAnalysisLoop();

  const flush = () => new Promise((resolve) => setTimeout(resolve, 0));
  await flush();
  await flush();

  assert.equal(initRequests[0].forceCPU, false);
  assert.equal(initRequests[0].preferCPU, true);

  now = 100;
  video.currentTime += 1 / 25;
  rafQueue.shift()();
  await flush();
  await flush();

  assert.equal(frameMessages.length, 1);
  assert.ok(frameMessages[0].message.videoFrame instanceof MockVideoFrame);
  assert.equal(frameMessages[0].message.bitmap, undefined);
  assert.equal(videoFrameClosed, true);
});

test("requestVideoFrameCallback uses event-driven pacing without scheduling busy requestAnimationFrame loops", async () => {
  let rafCalls = 0;
  let vfcCallback = null;
  let frameSent = 0;
  let now = 0;

  const video = {
    readyState: 2,
    paused: false,
    ended: false,
    currentTime: 0,
    videoWidth: 720,
    videoHeight: 1280,
    requestVideoFrameCallback(cb) {
      vfcCallback = cb;
      return 1;
    },
    cancelVideoFrameCallback() {},
  };

  class PoseWorker {
    postMessage(message, transfer = []) {
      if (message.type === "init") {
        queueMicrotask(() => this.onmessage({data: {type: "ready", delegate: "CPU"}}));
      } else if (message.type === "frame") {
        frameSent++;
        transfer[0].close();
        queueMicrotask(() => this.onmessage({
          data: {type: "result", id: message.id, landmarks: null, delegate: "CPU", inferMs: 100},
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
    createImageBitmap: async () => ({ close() {} }),
    fetch: async () => ({ok: true, arrayBuffer: async () => new ArrayBuffer(16)}),
    navigator: {userAgent: "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", platform: "Win32", maxTouchPoints: 0},
    window: {location: {origin: "http://localhost"}},
    document: {getElementById: () => null},
    performance: {now: () => now},
    requestAnimationFrame() { rafCalls++; return rafCalls; },
    cancelAnimationFrame() {},
    queueMicrotask,
    setTimeout,
    clearTimeout,
    console: {info() {}, warn() {}, error() {}, debug() {}, log() {}},
  });

  view.videoSourceType = "file";
  view.videoEl = video;
  view.canvasEl = {width: 0, height: 0};
  view.ctx = {drawImage() {}, clearRect() {}};
  view.dispatchAngleToFSM = () => true;
  view.evaluatePosePositioning = () => false;
  view.resetXGesture = () => {};
  view.startFrameAnalysisLoop();

  const flush = () => new Promise((resolve) => setTimeout(resolve, 0));
  await flush();
  await flush();

  assert.equal(rafCalls, 0);
  assert.equal(typeof vfcCallback, "function");

  now = 150;
  vfcCallback();
  await flush();
  await flush();
  assert.equal(rafCalls, 0);
  assert.equal(frameSent, 1);

  // Adaptive CPU cooldown for file+VFC (1.1 * 100ms = 110ms) and base 125ms gate blocks too-frequent frames
  now = 240;
  vfcCallback();
  await flush();
  assert.equal(frameSent, 1);

  now = 280;
  vfcCallback();
  await flush();
  assert.equal(frameSent, 2);
});
