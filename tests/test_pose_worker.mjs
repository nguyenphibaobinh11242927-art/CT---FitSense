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

test("Live HUD prefers the integrated webcam over the phone and honors an explicit source", async () => {
  const source = readFileSync(new URL("../frontend/js/views/workout.js", import.meta.url), "utf8")
    .replace(/import\.meta\.url/g, '"http://localhost/js/views/workout.js"')
    .replace(/^import .*;\r?$/gm, "")
    .replace("export const WorkoutView", "const WorkoutView");
  const selector = {value: ""};
  const requests = [];
  const view = runInNewContext(source + "\nWorkoutView", {
    document: {getElementById: id => id === "hud-camera-device" ? selector : null},
    navigator: {mediaDevices: {
      async enumerateDevices() {
        return [
          {kind: "videoinput", label: "Windows Virtual Camera (Phone Link)", deviceId: "phone"},
          {kind: "videoinput", label: "Integrated IR Camera", deviceId: "ir"},
          {kind: "videoinput", label: "Integrated Camera", deviceId: "laptop"},
        ];
      },
      async getUserMedia(constraints) { requests.push(constraints); return {}; },
    }},
    Toast: {success() {}},
  });
  Object.assign(view, {
    workoutMode: "ai", isWorkingOut: true,
    async selectWorkoutMode() { return true; },
    stopVideoSource() { this.poseEpoch++; },
    refreshCameraInputs() {}, startFrameAnalysisLoop() {}, speak() {},
  });

  await view.startCamera();
  selector.value = "phone";
  await view.startCamera();
  assert.deepEqual(requests.map(({video}) => video.deviceId.exact), ["laptop", "phone"]);
  assert.equal(requests[0].video.frameRate.min, undefined);
  assert.equal(requests[0].audio, false);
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

test("live camera uses 256px capture, dispatches immediately on worker completion without cooldown, and requests prefer-gpu", async () => {
  const sentMessages = [];
  const offscreenDims = [];
  let vfcCallback = null;
  let now = 0;

  const video = {
    readyState: 2,
    paused: false,
    ended: false,
    currentTime: 0,
    videoWidth: 640,
    videoHeight: 480,
    requestVideoFrameCallback(cb) {
      vfcCallback = cb;
      return 1;
    },
    cancelVideoFrameCallback() {},
  };

  class MockOffscreenCanvas {
    constructor(width, height) {
      this.width = width;
      this.height = height;
      offscreenDims.push([width, height]);
    }
    getContext() {
      return {
        imageSmoothingEnabled: true,
        imageSmoothingQuality: "high",
        drawImage() {},
      };
    }
    transferToImageBitmap() {
      return { close() {}, viaOffscreen: true };
    }
  }

  let finishFrame = null;
  class PoseWorker {
    postMessage(message, transfer = []) {
      sentMessages.push(message);
      if (message.type === "init") {
        queueMicrotask(() => this.onmessage({data: {type: "ready", delegate: "CPU"}}));
      } else if (message.type === "frame") {
        transfer[0].close();
        finishFrame = (resultNow) => {
          now = resultNow;
          this.onmessage({
            data: {type: "result", id: message.id, capturedAt: message.timestamp, landmarks: null, delegate: "CPU", inferMs: 120},
          });
        };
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
    createImageBitmap: async () => ({ close() {} }),
    fetch: async () => ({ok: true, arrayBuffer: async () => new ArrayBuffer(16)}),
    navigator: {userAgent: "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", platform: "Win32", maxTouchPoints: 0},
    window: {location: {origin: "http://localhost"}},
    document: {getElementById: () => null},
    performance: {now: () => now},
    requestAnimationFrame() { return 1; },
    cancelAnimationFrame() {},
    queueMicrotask,
    setTimeout,
    clearTimeout,
    console: {info() {}, warn() {}, error() {}, debug() {}, log() {}},
  });

  view.videoSourceType = "camera";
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
  assert.equal(sentMessages.some((m) => m.type === "prefer-gpu"), true);

  // Frame 1 captured at t=100 (256x192)
  now = 100;
  vfcCallback();
  await flush();
  assert.deepEqual(offscreenDims[0], [256, 192]);
  assert.equal(sentMessages.filter((m) => m.type === "frame").length, 1);

  // New camera frame arrives at t=135 while worker is still busy -> queued in hasNewVideoFrame
  now = 135;
  vfcCallback();
  await flush();
  assert.equal(sentMessages.filter((m) => m.type === "frame").length, 1);

  // Worker completes at t=140 -> live camera dispatches Frame 2 immediately WITHOUT adaptiveCooldown or waiting for next VFC
  finishFrame(140);
  await flush();
  assert.equal(sentMessages.filter((m) => m.type === "frame").length, 2);
});

test("live camera extremum queue preserves 88->165 transition across in-flight HTTP request and flushes immediately on settle", async () => {
  const sentToBackend = [];
  let pendingResolve = null;
  const rafQueue = [];
  let now = 0;

  const video = {
    readyState: 2,
    paused: false,
    ended: false,
    currentTime: 0,
    videoWidth: 640,
    videoHeight: 480,
  };

  const makeSquatLandmarks = (kneeAngleDeg) => {
    const pose = Array.from({length: 33}, () => ({x: 0.5, y: 0.5, visibility: 0.0, presence: 0.0}));
    const rad = (kneeAngleDeg * Math.PI) / 180;
    // Knee at (0.5, 0.5), hip up (0.5, 0.3), ankle rotated by kneeAngleDeg around knee
    pose[11] = {x: 0.5, y: 0.2, visibility: 0.99, presence: 0.99};
    pose[23] = {x: 0.5, y: 0.3, visibility: 0.99, presence: 0.99};
    pose[25] = {x: 0.5, y: 0.5, visibility: 0.99, presence: 0.99};
    pose[27] = {
      x: 0.5 + 0.2 * Math.sin(Math.PI - rad),
      y: 0.5 + 0.2 * Math.cos(Math.PI - rad),
      visibility: 0.99,
      presence: 0.99,
    };
    return pose;
  };

  let workerInstance = null;
  class PoseWorker {
    constructor() { workerInstance = this; }
    postMessage(message, transfer = []) {
      if (message.type === "init") {
        queueMicrotask(() => this.onmessage({data: {type: "ready", delegate: "GPU"}}));
      } else if (message.type === "frame") {
        transfer[0].close();
      }
    }
    terminate() {}
  }

  const source = readFileSync(new URL("../frontend/js/views/workout.js", import.meta.url), "utf8")
    .replace(/import\.meta\.url/g, '"http://localhost/js/views/workout.js"')
    .replace(/^import .*;\r?$/gm, "")
    .replace("export const WorkoutView", "const WorkoutView");
  const view = runInNewContext(source + "\nWorkoutView", {
    API: {
      session: {
        sendAngle(_sid, angle) {
          sentToBackend.push({angle, seq: sentToBackend.length + 1});
          return new Promise((resolve) => {
            pendingResolve = resolve;
          });
        },
      },
    },
    Toast: {success() {}, error() {}, info() {}},
    Worker: PoseWorker,
    URL,
    OffscreenCanvas: class {
      constructor(w, h) { this.width = w; this.height = h; }
      getContext() { return { drawImage() {} }; }
      transferToImageBitmap() { return { close() {} }; }
    },
    createImageBitmap: async () => ({ close() {} }),
    fetch: async () => ({ok: true, arrayBuffer: async () => new ArrayBuffer(16)}),
    navigator: {userAgent: "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", platform: "Win32", maxTouchPoints: 0},
    window: {location: {origin: "http://localhost"}, speechSynthesis: {getVoices: () => [], cancel() {}, speak() {}}},
    document: {getElementById: () => null, querySelector: () => null},
    performance: {now: () => now},
    requestAnimationFrame(cb) { rafQueue.push(cb); return rafQueue.length; },
    cancelAnimationFrame() {},
    queueMicrotask,
    setTimeout,
    clearTimeout,
    console: {info() {}, warn() {}, error() {}, debug() {}, log() {}},
  });

  Object.assign(view, {
    sessionId: "live-cam-sess",
    workoutMode: "ai",
    isWorkingOut: true,
    isResting: false,
    exerciseId: "squat",
    exerciseName: "Squat thể dục",
    targetReps: 10,
    currentSet: 1,
    totalSets: 3,
    currentState: "STATE_GOING_DOWN",
    videoSourceType: "camera",
    videoEl: video,
    canvasEl: {width: 0, height: 0},
    ctx: {drawImage() {}, clearRect() {}},
    evaluatePosePositioning() { return true; },
    resetXGesture() {},
    updateHUDDisplay(_a, state) { this.currentState = state; },
  });

  view.startFrameAnalysisLoop();
  const flush = () => new Promise((resolve) => setTimeout(resolve, 0));
  await flush();
  await flush();

  const pushPoseResult = (id, capturedAt, angleDeg, tickNow) => {
    now = tickNow;
    video.currentTime += 1 / 30;
    workerInstance.onmessage({
      data: {type: "result", id, capturedAt, landmarks: makeSquatLandmarks(angleDeg), delegate: "GPU", inferMs: 15},
    });
    rafQueue.shift()();
  };

  // Frame 1: 120° going down -> dispatched immediately, stays in flight
  pushPoseResult(1, 100, 120, 115);
  assert.equal(sentToBackend.length, 1);

  // While Frame 1 HTTP request is STILL in flight and currentState is still "STATE_GOING_DOWN":
  // Frame 2 hits bottom 85°, Frame 3 rises to completion 168°
  pushPoseResult(2, 133, 85, 148);
  pushPoseResult(3, 166, 168, 181);
  assert.equal(sentToBackend.length, 1);

  // Settle Frame 1 -> _onPoseRequestSettled immediately flushes 85° (WITHOUT waiting for another worker frame!)
  pendingResolve({rep_count: 0, state: "STATE_GOING_DOWN", depth_pct: 55, angle: 120});
  await flush();
  assert.equal(sentToBackend.length, 2);
  assert.ok(sentToBackend[1].angle <= 90, `expected bottom angle <= 90, got ${sentToBackend[1].angle}`);

  // Settle bottom 85° -> _onPoseRequestSettled immediately flushes completion peak 168°
  pendingResolve({rep_count: 0, state: "STATE_DOWN", depth_pct: 100, angle: sentToBackend[1].angle});
  await flush();
  assert.equal(sentToBackend.length, 3);
  assert.ok(sentToBackend[2].angle >= 160, `expected completion angle >= 160, got ${sentToBackend[2].angle}`);

  // Settle 168° -> rep incremented!
  pendingResolve({rep_count: 1, rep_incremented: true, state: "STATE_UP", depth_pct: 0, angle: sentToBackend[2].angle});
  await flush();
  assert.equal(view.repCount, 1);
});

function createInstantRepHarness({targetReps = 10, initialState = "STATE_UP", exerciseId = "squat"} = {}) {
  const sentToBackend = [];
  const resolveQueue = [];
  const voiceEvents = [];
  const toasts = [];
  const rafQueue = [];
  let now = 0;

  const elements = new Map([
    ["hud-rep-count", {textContent: "0", style: {}}],
    ["rep-progress-circle", {style: {strokeDashoffset: "440"}}],
    ["hud-angle-val", {textContent: "—", style: {}}],
    ["hud-fsm-badge", {textContent: initialState, style: {}}],
    ["hud-depth-bar", {style: {width: "0%"}}],
    ["hud-depth-percent", {textContent: "0%", style: {}}],
    ["hud-coach-banner", {textContent: "", className: "hud-coach-banner", classList: {contains: () => false}}],
  ]);

  const video = {
    readyState: 2,
    paused: false,
    ended: false,
    currentTime: 0,
    videoWidth: 640,
    videoHeight: 480,
  };

  let workerInstance = null;
  class PoseWorker {
    constructor() { workerInstance = this; }
    postMessage(message, transfer = []) {
      if (message.type === "init") {
        queueMicrotask(() => this.onmessage({data: {type: "ready", delegate: "GPU"}}));
      } else if (message.type === "frame") {
        transfer[0].close();
      }
    }
    terminate() {}
  }

  const source = readFileSync(new URL("../frontend/js/views/workout.js", import.meta.url), "utf8")
    .replace(/import\.meta\.url/g, '"http://localhost/js/views/workout.js"')
    .replace(/^import .*;\r?$/gm, "")
    .replace("export const WorkoutView", "const WorkoutView");
  const view = runInNewContext(source + "\nWorkoutView", {
    API: {
      session: {
        sendAngle(_sid, angle) {
          sentToBackend.push({angle, seq: sentToBackend.length + 1});
          return new Promise((resolve) => {
            resolveQueue.push(resolve);
          });
        },
      },
    },
    Toast: {success(m) { toasts.push(m); }, error() {}, info() {}},
    Worker: PoseWorker,
    URL,
    OffscreenCanvas: class {
      constructor(w, h) { this.width = w; this.height = h; }
      getContext() { return { drawImage() {} }; }
      transferToImageBitmap() { return { close() {} }; }
    },
    createImageBitmap: async () => ({ close() {} }),
    fetch: async () => ({ok: true, arrayBuffer: async () => new ArrayBuffer(16)}),
    navigator: {userAgent: "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", platform: "Win32", maxTouchPoints: 0},
    window: {location: {origin: "http://localhost"}, speechSynthesis: {getVoices: () => [], cancel() {}, speak() {}}},
    document: {
      getElementById: (id) => elements.get(id) || null,
      querySelector: () => null,
    },
    performance: {now: () => now},
    requestAnimationFrame(cb) { rafQueue.push(cb); return rafQueue.length; },
    cancelAnimationFrame() {},
    queueMicrotask,
    setTimeout,
    clearTimeout,
    console: {info() {}, warn() {}, error() {}, debug() {}, log() {}},
  });

  view.voiceCoach = {
    enabled: true,
    busy: false,
    receive(event) { voiceEvents.push(event); },
    stop() {},
  };
  Object.assign(view, {
    sessionId: "instant-rep-sess",
    workoutMode: "ai",
    isWorkingOut: true,
    isResting: false,
    exerciseId,
    exerciseName: "Squat thể dục",
    targetReps,
    currentSet: 1,
    totalSets: 3,
    currentState: initialState,
    videoSourceType: "camera",
    videoEl: video,
    canvasEl: {width: 0, height: 0},
    ctx: {drawImage() {}, clearRect() {}},
    evaluatePosePositioning() { return true; },
    resetXGesture() {},
    startRestTimer() { this.isResting = true; },
    updateSetsDisplay() {},
    renderUpNextListUI() {},
  });

  const makeSquatLandmarks = (kneeAngleDeg) => {
    const pose = Array.from({length: 33}, () => ({x: 0.5, y: 0.5, visibility: 0.0, presence: 0.0}));
    const rad = (kneeAngleDeg * Math.PI) / 180;
    pose[11] = {x: 0.5, y: 0.2, visibility: 0.99, presence: 0.99};
    pose[23] = {x: 0.5, y: 0.3, visibility: 0.99, presence: 0.99};
    pose[25] = {x: 0.5, y: 0.5, visibility: 0.99, presence: 0.99};
    pose[27] = {
      x: 0.5 + 0.2 * Math.sin(Math.PI - rad),
      y: 0.5 + 0.2 * Math.cos(Math.PI - rad),
      visibility: 0.99,
      presence: 0.99,
    };
    return pose;
  };

  const pushPoseResult = (id, capturedAt, angleDeg, tickNow) => {
    now = tickNow;
    video.currentTime += 1 / 30;
    workerInstance.onmessage({
      data: {type: "result", id, capturedAt, landmarks: makeSquatLandmarks(angleDeg), delegate: "GPU", inferMs: 12},
    });
    rafQueue.shift()();
  };

  return {view, elements, sentToBackend, resolveQueue, voiceEvents, toasts, pushPoseResult};
}

test("optimistic FSM updates #hud-rep-count and voiceCoach immediately without HTTP flicker or duplicates", async () => {
  const {view, elements, sentToBackend, resolveQueue, voiceEvents, toasts, pushPoseResult} = createInstantRepHarness({
    targetReps: 10,
    initialState: "STATE_GOING_DOWN",
  });
  view.startFrameAnalysisLoop();
  const flush = () => new Promise((resolve) => setTimeout(resolve, 0));
  await flush();
  await flush();

  // 120° in flight -> 85° bottom -> 168° top completes rep #1 locally BEFORE HTTP resolves
  pushPoseResult(1, 100, 120, 112);
  pushPoseResult(2, 133, 85, 145);
  pushPoseResult(3, 166, 168, 178);

  assert.equal(sentToBackend.length, 1);
  assert.equal(view.repCount, 1);
  assert.equal(elements.get("hud-rep-count").textContent, "1");
  assert.equal(voiceEvents.length, 1);
  assert.deepEqual({kind: voiceEvents[0].kind, count: voiceEvents[0].count}, {kind: "rep", count: 1});
  assert.equal(toasts.length, 1);

  // Settle in-flight 120° (rep 0) -> must NOT flicker back to 0!
  resolveQueue.shift()({rep_count: 0, rep_incremented: false, state: "STATE_GOING_DOWN", depth_pct: 55, angle: 120});
  await flush();
  assert.equal(view.repCount, 1);
  assert.equal(elements.get("hud-rep-count").textContent, "1");

  // Settle 85° (rep 0) -> still stays 1!
  resolveQueue.shift()({rep_count: 0, rep_incremented: false, state: "STATE_DOWN", depth_pct: 100, angle: sentToBackend[1].angle});
  await flush();
  assert.equal(view.repCount, 1);
  assert.equal(elements.get("hud-rep-count").textContent, "1");

  // Settle 168° (server confirms rep 1 + voice_event) -> must NOT duplicate voice or toast!
  resolveQueue.shift()({
    rep_count: 1,
    rep_incremented: true,
    set_target_reached: false,
    state: "STATE_UP",
    depth_pct: 0,
    angle: sentToBackend[2].angle,
    voice_event: {kind: "rep", count: 1},
  });
  await flush();
  assert.equal(view.repCount, 1);
  assert.equal(elements.get("hud-rep-count").textContent, "1");
  assert.equal(voiceEvents.length, 1);
  assert.equal(toasts.length, 1);
});

test("final rep updates UI/voice immediately while still sending peak angle and blocking rep 6", async () => {
  const {view, elements, sentToBackend, resolveQueue, voiceEvents, toasts, pushPoseResult} = createInstantRepHarness({
    targetReps: 5,
    initialState: "STATE_UP",
  });
  view.repCount = 4;
  view.startFrameAnalysisLoop();
  const flush = () => new Promise((resolve) => setTimeout(resolve, 0));
  await flush();
  await flush();

  // Complete rep 5: 85° down then 168° up while 85° request is in flight
  pushPoseResult(1, 100, 85, 112);
  pushPoseResult(2, 133, 168, 145);
  assert.equal(view.repCount, 5);
  assert.equal(elements.get("hud-rep-count").textContent, "5");
  assert.equal(view.setCompletionPending, false);
  assert.equal(voiceEvents.length, 1);
  assert.equal(voiceEvents[0].count, 5);

  // Additional movement before server confirmation must NOT count rep 6
  pushPoseResult(3, 166, 85, 178);
  pushPoseResult(4, 199, 168, 211);
  assert.equal(view.repCount, 5);
  assert.equal(voiceEvents.length, 1);

  // Settle 85° -> peak 168° MUST still be flushed to backend (confirmed rep was 4 < 5)
  resolveQueue.shift()({rep_count: 4, rep_incremented: false, state: "STATE_DOWN", depth_pct: 100, angle: 85});
  await flush();
  assert.equal(sentToBackend.length, 2);
  assert.ok(sentToBackend[1].angle >= 160);

  // Settle 168° -> triggers set completion without duplicating "+1 Rep" toast or rep 5 voice
  resolveQueue.shift()({
    rep_count: 5,
    rep_incremented: true,
    set_target_reached: true,
    state: "STATE_UP",
    depth_pct: 0,
    angle: sentToBackend[1].angle,
    voice_event: {kind: "rep", count: 5},
  });
  await flush();
  assert.equal(view.setCompletionPending, true);
  clearTimeout(view.setCompletionTimer);
  assert.equal(voiceEvents.length, 1);
  // 1 "+1 Rep" toast from optimistic rep 5 + 1 set-completion congratulation toast (no duplicate "+1 Rep"!)
  assert.equal(toasts.filter((t) => t.includes("+1 Rep")).length, 1);
});

test("upright steady hold deduplicates HTTP extremum flood while shallow squat peak dispatches immediately", async () => {
  const {view, sentToBackend, resolveQueue, pushPoseResult} = createInstantRepHarness({
    targetReps: 10,
    initialState: "STATE_UP",
  });
  view.startFrameAnalysisLoop();
  const flush = () => new Promise((resolve) => setTimeout(resolve, 0));
  await flush();
  await flush();

  // Hold upright 170°–174° for 8 consecutive frames (every 33ms) -> only 1 immediate HTTP POST!
  for (let i = 1; i <= 8; i++) {
    const angle = i % 2 === 0 ? 174 : 171;
    pushPoseResult(i, i * 33, angle, i * 33 + 10);
    while (resolveQueue.length > 0) {
      resolveQueue.shift()({rep_count: 0, state: "STATE_UP", depth_pct: 0, angle});
      await flush();
    }
  }
  assert.equal(sentToBackend.length, 1);

  // Shallow squat: dip to 125° then return to 172° -> must immediately dispatch returning 172°
  pushPoseResult(9, 300, 125, 310);
  resolveQueue.shift()({rep_count: 0, state: "STATE_GOING_DOWN", depth_pct: 50, angle: 125});
  await flush();
  assert.equal(sentToBackend.length, 2);

  pushPoseResult(10, 333, 172, 343);
  assert.equal(sentToBackend.length, 3);
  assert.ok(sentToBackend[2].angle >= 160);
});

test("server reconciliation corrects optimistic repCount if server disagrees after queue drains", async () => {
  const {view, elements, resolveQueue, pushPoseResult} = createInstantRepHarness({
    targetReps: 10,
    initialState: "STATE_GOING_DOWN",
  });
  view.startFrameAnalysisLoop();
  const flush = () => new Promise((resolve) => setTimeout(resolve, 0));
  await flush();
  await flush();

  pushPoseResult(1, 100, 85, 110);
  pushPoseResult(2, 133, 168, 145);
  assert.equal(view.repCount, 1);
  assert.equal(elements.get("hud-rep-count").textContent, "1");

  // Resolve 85° (pendingExtrema still has 168° -> keeps 1)
  resolveQueue.shift()({rep_count: 0, state: "STATE_DOWN", depth_pct: 100, angle: 85});
  await flush();
  assert.equal(view.repCount, 1);

  // Queue now drained; server rejects and returns rep_count=0 -> reconciles to 0
  resolveQueue.shift()({rep_count: 0, rep_incremented: false, state: "WAITING_FOR_UP", depth_pct: 0, angle: 168});
  await flush();
  assert.equal(view.repCount, 0);
  assert.equal(elements.get("hud-rep-count").textContent, "0");
});
