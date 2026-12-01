let detector = null;
let initializing = false;

self.onmessage = async ({ data }) => {
  if (data?.type === "init") {
    if (initializing || detector) return;
    initializing = true;
    try {
      if (typeof OffscreenCanvas !== "function") {
        throw new Error("OffscreenCanvas is not supported in this worker.");
      }

      const { FilesetResolver, PoseLandmarker } = await import(
        "/assets/webcam/vendor/mediapipe/vision_bundle.mjs"
      );
      const wasmFiles = await FilesetResolver.forVisionTasks(data.wasmUrl);
      const canvas = new OffscreenCanvas(1, 1);
      const baseOptions = {
        modelAssetBuffer: new Uint8Array(data.modelBuffer),
      };
      if (!data.forceCPU) baseOptions.delegate = "GPU";
      const options = {
        baseOptions,
        runningMode: "VIDEO",
        numPoses: 1,
        canvas,
      };

      if (data.forceCPU) {
        console.info("Using CPU delegate for mobile pose inference.");
        detector = await PoseLandmarker.createFromOptions(wasmFiles, options);
      } else {
        try {
          detector = await PoseLandmarker.createFromOptions(wasmFiles, options);
        } catch (gpuError) {
          console.warn("Worker GPU delegate unavailable; falling back to CPU:", gpuError);
          delete options.baseOptions.delegate;
          detector = await PoseLandmarker.createFromOptions(wasmFiles, options);
        }
      }
      self.postMessage({ type: "ready" });
    } catch (error) {
      self.postMessage({
        type: "error",
        message: error?.message || "Could not initialize the pose worker.",
      });
    } finally {
      initializing = false;
    }
    return;
  }

  if (data?.type !== "frame" || !detector || !data.bitmap) return;
  try {
    const result = detector.detectForVideo(data.bitmap, data.timestamp);
    self.postMessage({
      type: "result",
      id: data.id,
      landmarks: result?.landmarks?.[0] || null,
    });
  } catch (error) {
    self.postMessage({
      type: "frame-error",
      id: data.id,
      message: error?.message || "Pose inference failed.",
    });
  } finally {
    data.bitmap.close();
  }
};
