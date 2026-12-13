let detector = null;
let initializing = false;
let switchingDelegate = false;
let lastTimestamp = -1;

let activeDelegate = "CPU";
let PoseLandmarkerClass = null;
let cachedWasmFiles = null;
let cachedModuleFactory = null;
let cachedModelBytes = null;

let resizeCanvas = null;
let resizeCtx = null;

const WARMUP_FRAMES = 2;
const BENCHMARK_FRAMES = 5;
const SLOW_GPU_THRESHOLD_MS = 28;
const LIVE_CAMERA_SLOW_GPU_MS = 45;
let benchmarkDone = false;
let warmupFrames = 0;
let samples = [];
let gpuAvgMs = null;
let forceCpuMode = false;
let preferCpuMode = false;
let gpuBenchmarkedSlow = false;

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

function probeHardwareWebGL() {
  try {
    const probeCanvas = new OffscreenCanvas(1, 1);
    const gl = probeCanvas.getContext("webgl2", {
      powerPreference: "high-performance",
      failIfMajorPerformanceCaveat: true,
    });
    if (!gl) {
      return { ok: false, renderer: "unavailable" };
    }
    const debugInfo = gl.getExtension("WEBGL_debug_renderer_info");
    const renderer = String(
      (debugInfo ? gl.getParameter(debugInfo.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER)) || ""
    );
    const isSoftware = /swiftshader|llvmpipe|softpipe|software|basic render driver|mesa offscreen/i.test(renderer);
    gl.getExtension("WEBGL_lose_context")?.loseContext();
    return { ok: !isSoftware, renderer };
  } catch {
    return { ok: false, renderer: "probe-error" };
  }
}

async function createDetector(useGPU) {
  const moduleFactory = cachedModuleFactory;
  if (moduleFactory) self.ModuleFactory = moduleFactory;
  const canvas = new OffscreenCanvas(1, 1);
  if (useGPU) {
    canvas.getContext("webgl2", {
      powerPreference: "high-performance",
      alpha: false,
      antialias: false,
      preserveDrawingBuffer: false,
    });
  }
  const baseOptions = {
    modelAssetBuffer: new Uint8Array(cachedModelBytes.slice(0)),
  };
  if (useGPU) baseOptions.delegate = "GPU";
  return PoseLandmarkerClass.createFromOptions(cachedWasmFiles, {
    baseOptions,
    runningMode: "VIDEO",
    numPoses: 1,
    canvas,
  });
}

function prepareInferenceInput(source, isVideoFrame = false, maxDim = 384) {
  if (activeDelegate === "GPU") {
    // Zero-copy ImageBitmap passthrough for WebGL2 GPU inference.
    if (!isVideoFrame) return source;
  }
  const bw = source.displayWidth || source.codedWidth || source.width || 0;
  const bh = source.displayHeight || source.codedHeight || source.height || 0;
  const targetMaxDim = Math.max(128, Number(maxDim) || 384);
  if (!bw || !bh || (!isVideoFrame && bw <= targetMaxDim && bh <= targetMaxDim)) {
    return source;
  }
  const scale = Math.min(1, targetMaxDim / Math.max(bw, bh));
  const tw = Math.max(2, Math.round(bw * scale));
  const th = Math.max(2, Math.round(bh * scale));
  if (!resizeCanvas || resizeCanvas.width !== tw || resizeCanvas.height !== th) {
    resizeCanvas = new OffscreenCanvas(tw, th);
    resizeCtx = resizeCanvas.getContext("2d", { alpha: false, willReadFrequently: true });
    if (resizeCtx) {
      resizeCtx.imageSmoothingEnabled = true;
      resizeCtx.imageSmoothingQuality = "low";
    }
  }
  if (!resizeCtx) return source;
  resizeCtx.drawImage(source, 0, 0, tw, th);
  return resizeCanvas;
}

async function switchDelegate(useGPU) {
  if (switchingDelegate || !cachedModelBytes) return;
  switchingDelegate = true;
  const prevDetector = detector;
  detector = null;
  try {
    try {
      prevDetector?.close?.();
    } catch {}
    detector = await createDetector(useGPU);
    activeDelegate = useGPU ? "GPU" : "CPU";
    warmupFrames = 0;
    samples = [];
    self.postMessage({ type: "delegate-change", delegate: activeDelegate });
  } finally {
    switchingDelegate = false;
  }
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
      PoseLandmarkerClass = PoseLandmarker;
      const wasmFiles = await FilesetResolver.forVisionTasks(data.wasmUrl);
      // Module workers cannot call importScripts(); preload Emscripten ModuleFactory via fetch.
      const moduleFactory = wasmFiles.wasmLoaderPath
        ? await loadWasmModuleFactory(wasmFiles.wasmLoaderPath)
        : null;
      cachedModuleFactory = moduleFactory;
      cachedWasmFiles = moduleFactory
        ? { ...wasmFiles, wasmLoaderPath: "" }
        : wasmFiles;
      cachedModelBytes = new Uint8Array(data.modelBuffer);

      benchmarkDone = false;
      warmupFrames = 0;
      samples = [];
      gpuAvgMs = null;
      forceCpuMode = Boolean(data.forceCPU);
      preferCpuMode = Boolean(data.forceCPU || data.preferCPU);
      gpuBenchmarkedSlow = false;

      if (data.forceCPU || data.preferCPU) {
        console.info(data.forceCPU ? "Using CPU delegate for mobile pose inference." : "Using CPU delegate for smooth video playback.");
        detector = await createDetector(false);
        activeDelegate = "CPU";
        benchmarkDone = true;
      } else {
        const probe = probeHardwareWebGL();
        if (!probe.ok) {
          console.info(`Worker hardware WebGL unavailable (${probe.renderer}); using CPU delegate.`);
          detector = await createDetector(false);
          activeDelegate = "CPU";
          benchmarkDone = true;
          gpuBenchmarkedSlow = true;
        } else {
          try {
            detector = await createDetector(true);
            activeDelegate = "GPU";
          } catch (gpuError) {
            console.warn("Worker GPU delegate unavailable; falling back to CPU:", gpuError);
            detector = await createDetector(false);
            activeDelegate = "CPU";
            benchmarkDone = true;
            gpuBenchmarkedSlow = true;
          }
        }
      }
      lastTimestamp = -1;
      self.postMessage({ type: "ready", delegate: activeDelegate });
    } catch (error) {
      cachedModelBytes = null;
      self.postMessage({
        type: "error",
        message: error?.message || "Could not initialize the pose worker.",
      });
    } finally {
      initializing = false;
    }
    return;
  }

  if (data?.type === "prefer-cpu") {
    benchmarkDone = true;
    preferCpuMode = true;
    if (activeDelegate !== "CPU" && !switchingDelegate && cachedModelBytes) {
      try {
        await switchDelegate(false);
      } catch (cpuErr) {
        console.warn("Prefer-CPU switch failed:", cpuErr);
      }
    }
    return;
  }

  if (data?.type === "prefer-gpu") {
    preferCpuMode = false;
    if (!forceCpuMode && !gpuBenchmarkedSlow && activeDelegate !== "GPU" && !switchingDelegate && cachedModelBytes) {
      const probe = probeHardwareWebGL();
      if (probe.ok) {
        benchmarkDone = false;
        warmupFrames = 0;
        samples = [];
        gpuAvgMs = null;
        try {
          await switchDelegate(true);
        } catch (gpuErr) {
          console.warn("Prefer-GPU switch failed:", gpuErr);
          benchmarkDone = true;
          gpuBenchmarkedSlow = true;
        }
      } else {
        gpuBenchmarkedSlow = true;
      }
    }
    return;
  }

  if (data?.type !== "frame" || (!data.bitmap && !data.videoFrame)) return;
  if (switchingDelegate) {
    (data.videoFrame || data.bitmap).close();
    self.postMessage({
      type: "result",
      id: data.id,
      landmarks: null,
      skipped: true,
      delegate: activeDelegate,
    });
    return;
  }
  if (data.videoFrame && !detector) {
    data.videoFrame.close();
    return;
  }
  if (!detector) {
    data.bitmap.close();
    return;
  }

  const isVideoFrame = Boolean(data.videoFrame);
  const frameSource = isVideoFrame ? data.videoFrame : data.bitmap;
  let closed = false;
  const closeSource = () => {
    if (closed) return;
    closed = true;
    try { frameSource.close(); } catch {}
  };

  let inferMs = 0;
  try {
    const ts = Math.max(lastTimestamp + 1, Math.floor(data.timestamp || 0));
    lastTimestamp = ts;
    const t0 = performance.now();
    const input = prepareInferenceInput(frameSource, isVideoFrame, data.maxDim || 384);
    // Release VideoFrame immediately once copied to resizeCanvas so hardware decoder surfaces never back up.
    if (isVideoFrame && input !== frameSource) closeSource();
    const result = detector.detectForVideo(input, ts);
    inferMs = performance.now() - t0;
    self.postMessage({
      type: "result",
      id: data.id,
      capturedAt: data.timestamp,
      landmarks: result?.landmarks?.[0] || null,
      delegate: activeDelegate,
      inferMs: Math.round(inferMs),
    });
  } catch (error) {
    self.postMessage({
      type: "frame-error",
      id: data.id,
      message: error?.message || "Pose inference failed.",
    });
    return;
  } finally {
    closeSource();
  }

  if (!benchmarkDone && !switchingDelegate) {
    if (warmupFrames < WARMUP_FRAMES) {
      warmupFrames++;
    } else {
      samples.push(inferMs);
      if (samples.length >= BENCHMARK_FRAMES) {
        const avgMs = samples.reduce((sum, val) => sum + val, 0) / samples.length;
        if (activeDelegate === "GPU") {
          const slowThresholdMs = preferCpuMode ? SLOW_GPU_THRESHOLD_MS : LIVE_CAMERA_SLOW_GPU_MS;
          if (avgMs <= slowThresholdMs) {
            benchmarkDone = true;
          } else {
            gpuAvgMs = avgMs;
            console.warn(
              `Pose GPU delegate averaged ${avgMs.toFixed(1)} ms/frame; testing CPU delegate.`
            );
            try {
              await switchDelegate(false);
            } catch (cpuErr) {
              console.warn("CPU benchmark switch failed:", cpuErr);
              benchmarkDone = true;
              gpuBenchmarkedSlow = true;
            }
          }
        } else if (gpuAvgMs !== null) {
          const restoreRatio = preferCpuMode ? 1.35 : 1.05;
          if (avgMs > gpuAvgMs * restoreRatio) {
            console.info(
              `GPU (${gpuAvgMs.toFixed(1)} ms) outperformed CPU (${avgMs.toFixed(1)} ms); restoring GPU delegate.`
            );
            try {
              await switchDelegate(true);
            } catch (gpuErr) {
              console.warn("GPU restore failed; keeping CPU:", gpuErr);
              gpuBenchmarkedSlow = true;
            }
          } else {
            console.info(
              `Using CPU delegate (${avgMs.toFixed(1)} ms vs GPU ${gpuAvgMs.toFixed(1)} ms) for optimal responsiveness.`
            );
            gpuBenchmarkedSlow = true;
          }
          benchmarkDone = true;
        } else {
          benchmarkDone = true;
        }
      }
    }
  }
};
