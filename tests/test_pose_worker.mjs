import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";
import {runInNewContext} from "node:vm";

test("workout transfers scaled ImageBitmap frames to the worker at 20 FPS", async () => {
  const frameRequests = [];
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
