let detector = null;
let initializing = false;
let lastTimestamp = -1;

async function loadWasmModuleFactory(loaderUrl) {
  const response = await fetch(loaderUrl);
  if (!response.ok) {
    throw new Error(`Failed to fetch WASM loader (${response.status}): ${loaderUrl}`);
  }
  const scriptText = await response.text();
  const factory = new Function(`${scriptText}\nreturn ModuleFactory;`)();
  if (typeof factory !== "function") {
    throw new Error("ModuleFactory is missing from WASM loader.");
  }
  return factory;
}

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
      // Module workers cannot call importScripts(); preload Emscripten ModuleFactory via fetch.
      const moduleFactory = wasmFiles.wasmLoaderPath
        ? await loadWasmModuleFactory(wasmFiles.wasmLoaderPath)
        : null;
      const workerWasmFiles = moduleFactory
        ? { ...wasmFiles, wasmLoaderPath: "" }
        : wasmFiles;

      const createDetector = async (useGPU) => {
        if (moduleFactory) self.ModuleFactory = moduleFactory;
        const canvas = new OffscreenCanvas(1, 1);
        const baseOptions = {
          modelAssetBuffer: new Uint8Array(data.modelBuffer.slice(0)),
        };
        if (useGPU) baseOptions.delegate = "GPU";
        return PoseLandmarker.createFromOptions(workerWasmFiles, {
          baseOptions,
          runningMode: "VIDEO",
          numPoses: 1,
          canvas,
        });
      };

      if (data.forceCPU) {
        console.info("Using CPU delegate for mobile pose inference.");
        detector = await createDetector(false);
      } else {
        try {
          detector = await createDetector(true);
        } catch (gpuError) {
          console.warn("Worker GPU delegate unavailable; falling back to CPU:", gpuError);
          detector = await createDetector(false);
        }
      }
      lastTimestamp = -1;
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

  if (data?.type !== "frame" || !data.bitmap) return;
  if (!detector) {
    data.bitmap.close();
    return;
  }
  try {
    const ts = Math.max(lastTimestamp + 1, Math.floor(data.timestamp || 0));
    lastTimestamp = ts;
    const result = detector.detectForVideo(data.bitmap, ts);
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
