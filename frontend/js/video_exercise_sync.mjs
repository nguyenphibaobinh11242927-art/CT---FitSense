/**
 * FitSense Uploaded Video Auto-Sync & Shallow-Rep Tracker
 * Pure, zero-DOM biomechanical feature extractor and windowed exercise detector.
 */

export const PROFILE_LABELS = {
  standing_lower: "Squat / Thân dưới đứng",
  standing_lunge: "Lunge / Tách chân",
  jumping_jack: "Jumping Jack",
  march_in_place: "Đi bộ tại chỗ",
  calf_raise: "Nhón bắp chân",
  standing_upper: "Bài tập tay / vai đứng",
  prone_push: "Hít đất / Chống đẩy",
  knee_push: "Hít đất quỳ gối",
  incline_push: "Hít đất điểm tựa / tường",
  prone_hold: "Plank giữ tĩnh",
  superman: "Superman giữ tĩnh",
  bird_dog: "Bird Dog",
  dead_bug: "Dead Bug",
  supine_bridge: "Nâng hông / Cầu mông",
  seated_dip: "Dips trên ghế",
  unknown: "Bài tập khác",
};

export function formatVideoTime(seconds) {
  const safe = Number.isFinite(Number(seconds)) ? Math.max(0, Math.floor(Number(seconds))) : 0;
  const mins = Math.floor(safe / 60);
  const secs = safe % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

function normalizeText(value) {
  return String(value ?? "")
    .normalize("NFD")
    .replace(/[đĐ]/g, "d")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .trim();
}

export function classifyExerciseProfile(exercise) {
  const raw = normalizeText(
    `${exercise?.id || ""} ${exercise?.name || ""} ${exercise?.name_en || ""}`
  );
  if (!raw) return "unknown";

  if (/knee[_ ]?push|hit dat quy|chong day quy/.test(raw)) return "knee_push";
  if (/wall[_ ]?push|incline[_ ]?push|hit dat vao tuong|diem tua cao/.test(raw)) return "incline_push";
  if (/push[_ ]?up|pushup|hit dat|chong day|shoulder[_ ]?tap|cham vai/.test(raw)) return "prone_push";
  if (/superman/.test(raw)) return "superman";
  if (/bird[_ ]?dog/.test(raw)) return "bird_dog";
  if (/dead[_ ]?bug/.test(raw)) return "dead_bug";
  if (/plank/.test(raw)) return "prone_hold";
  if (/glute[_ ]?bridge|single[_ ]?leg[_ ]?bridge|hamstring[_ ]?walkout|nang hong|cau mong|buoc got/.test(raw)) {
    return "supine_bridge";
  }
  if (/bench[_ ]?dip|\bdip/.test(raw)) return "seated_dip";
  if (/jumping[_ ]?jack|bat nhay/.test(raw)) return "jumping_jack";
  if (/march[_ ]?in[_ ]?place|di bo tai cho/.test(raw)) return "march_in_place";
  if (/calf[_ ]?raise|nhon bap chan/.test(raw)) return "calf_raise";
  if (/lunge|split[_ ]?squat|chung chan|tach chan/.test(raw)) return "standing_lunge";
  if (/squat/.test(raw)) return "standing_lower";
  if (/w[_ ]?raise|chu w|curl|gap tay|tricep|duoi tay|row|keo day|pull[_ ]?apart|face[_ ]?pull/.test(raw)) {
    return "standing_upper";
  }
  return "unknown";
}

function angleAt(a, b, c) {
  if (!a || !b || !c) return null;
  const ux = a.x - b.x;
  const uy = a.y - b.y;
  const vx = c.x - b.x;
  const vy = c.y - b.y;
  if ((!ux && !uy) || (!vx && !vy)) return null;
  return Math.atan2(Math.abs(ux * vy - uy * vx), ux * vx + uy * vy) * (180 / Math.PI);
}

function minFinite(a, b) {
  const va = Number.isFinite(a) ? a : null;
  const vb = Number.isFinite(b) ? b : null;
  if (va !== null && vb !== null) return Math.min(va, vb);
  return va ?? vb;
}

function midPoint(a, b) {
  if (a && b) return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
  return a || b || null;
}

export function extractPoseFeatures(pose, width = 640, height = 480) {
  if (!Array.isArray(pose) || pose.length < 27) return null;
  const w = Math.max(1, Number(width) || 640);
  const h = Math.max(1, Number(height) || 480);

  const pt = (idx) => {
    const p = pose[idx];
    if (!p || !Number.isFinite(p.x) || !Number.isFinite(p.y)) return null;
    if ((p.visibility ?? 1) < 0.45 || (p.presence ?? 1) < 0.45) return null;
    return { x: p.x * w, y: p.y * h };
  };

  const lShoulder = pt(11);
  const rShoulder = pt(12);
  const lElbow = pt(13);
  const rElbow = pt(14);
  const lWrist = pt(15);
  const rWrist = pt(16);
  const lHip = pt(23);
  const rHip = pt(24);
  const lKnee = pt(25);
  const rKnee = pt(26);
  const lAnkle = pt(27);
  const rAnkle = pt(28);

  const shoulder = midPoint(lShoulder, rShoulder);
  const elbow = midPoint(lElbow, rElbow);
  const wrist = midPoint(lWrist, rWrist);
  const hip = midPoint(lHip, rHip);
  const knee = midPoint(lKnee, rKnee);
  const ankle = midPoint(lAnkle, rAnkle);

  if (!shoulder || !hip || (!knee && !elbow)) return null;
  const torsoLen = Math.hypot(shoulder.x - hip.x, shoulder.y - hip.y);
  if (!Number.isFinite(torsoLen) || torsoLen < 18) return null;

  const torsoDx = Math.abs(shoulder.x - hip.x);
  const torsoDy = Math.abs(shoulder.y - hip.y);
  const torsoAngleDeg = Math.atan2(torsoDy, Math.max(1e-3, torsoDx)) * (180 / Math.PI);

  const bodyEnd = ankle || knee || hip;
  const bodyDx = Math.abs(shoulder.x - bodyEnd.x);
  const bodyDy = Math.abs(shoulder.y - bodyEnd.y);
  const bodyAngleDeg = Math.atan2(bodyDy, Math.max(1e-3, bodyDx)) * (180 / Math.PI);

  const kneeAngle = minFinite(angleAt(lHip, lKnee, lAnkle), angleAt(rHip, rKnee, rAnkle));
  const elbowAngle = minFinite(angleAt(lShoulder, lElbow, lWrist), angleAt(rShoulder, rElbow, rWrist));

  return {
    torsoAngleDeg,
    bodyAngleDeg,
    shoulderAboveHip: (hip.y - shoulder.y) / torsoLen,
    kneeAngle,
    elbowAngle,
    wristBelowShoulder: wrist ? (wrist.y - shoulder.y) / torsoLen : null,
    elbowBelowShoulder: elbow ? (elbow.y - shoulder.y) / torsoLen : null,
    forearmHorizontal: wrist && elbow ? Math.abs(wrist.y - elbow.y) / torsoLen : null,
    kneeAboveHip: knee ? (hip.y - knee.y) / torsoLen : null,
    kneeAboveAnkle: knee && ankle ? (ankle.y - knee.y) / torsoLen : null,
    kneeAboveShoulder: knee ? (shoulder.y - knee.y) / torsoLen : null,
    ankleSpreadNorm: lAnkle && rAnkle ? Math.abs(lAnkle.x - rAnkle.x) / torsoLen : 0,
    kneeHeightDiffNorm: lKnee && rKnee ? Math.abs(lKnee.y - rKnee.y) / torsoLen : 0,
    shoulderYNorm: shoulder.y / h,
    hipYNorm: hip.y / h,
    wristSpanNorm: lWrist && rWrist ? Math.abs(lWrist.x - rWrist.x) / torsoLen : 0,
  };
}

function finiteValues(samples, key) {
  const out = [];
  for (const s of samples) {
    if (s && Number.isFinite(s[key])) out.push(s[key]);
  }
  return out.sort((a, b) => a - b);
}

function medianSorted(sorted) {
  if (!sorted.length) return null;
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 === 1 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}

function quantileSorted(sorted, q) {
  if (!sorted.length) return null;
  if (sorted.length === 1) return sorted[0];
  const pos = (sorted.length - 1) * q;
  const lo = Math.floor(pos);
  const hi = Math.ceil(pos);
  if (lo === hi) return sorted[lo];
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo);
}

function rangeP10P90(sorted) {
  if (sorted.length < 2) return 0;
  return Math.max(0, quantileSorted(sorted, 0.9) - quantileSorted(sorted, 0.1));
}

export function summarizeFeatureWindow(samples) {
  if (!Array.isArray(samples) || samples.length === 0) return null;
  const torsoAngles = finiteValues(samples, "torsoAngleDeg");
  const bodyAngles = finiteValues(samples, "bodyAngleDeg");
  const shoulderAboveHips = finiteValues(samples, "shoulderAboveHip");
  const kneeAngles = finiteValues(samples, "kneeAngle");
  const elbowAngles = finiteValues(samples, "elbowAngle");
  const wristBelowShoulders = finiteValues(samples, "wristBelowShoulder");
  const elbowBelowShoulders = finiteValues(samples, "elbowBelowShoulder");
  const forearmHorizontals = finiteValues(samples, "forearmHorizontal");
  const kneeAboveHips = finiteValues(samples, "kneeAboveHip");
  const kneeAboveAnkles = finiteValues(samples, "kneeAboveAnkle");
  const kneeAboveShoulders = finiteValues(samples, "kneeAboveShoulder");
  const ankleSpreads = finiteValues(samples, "ankleSpreadNorm");
  const kneeHeightDiffs = finiteValues(samples, "kneeHeightDiffNorm");
  const shoulderYs = finiteValues(samples, "shoulderYNorm");
  const hipYs = finiteValues(samples, "hipYNorm");
  const wristSpans = finiteValues(samples, "wristSpanNorm");

  return {
    count: samples.length,
    medTorsoAngle: medianSorted(torsoAngles) ?? 0,
    medBodyAngle: medianSorted(bodyAngles) ?? 0,
    medShoulderAboveHip: medianSorted(shoulderAboveHips) ?? 0,
    medKneeAngle: medianSorted(kneeAngles),
    minKneeAngle: kneeAngles.length ? quantileSorted(kneeAngles, 0.1) : null,
    kneeRange: rangeP10P90(kneeAngles),
    medElbowAngle: medianSorted(elbowAngles),
    minElbowAngle: elbowAngles.length ? quantileSorted(elbowAngles, 0.1) : null,
    elbowRange: rangeP10P90(elbowAngles),
    medWristBelowShoulder: medianSorted(wristBelowShoulders),
    minWristBelowShoulder: wristBelowShoulders.length ? quantileSorted(wristBelowShoulders, 0.1) : null,
    medElbowBelowShoulder: medianSorted(elbowBelowShoulders),
    medForearmHorizontal: medianSorted(forearmHorizontals),
    medKneeAboveHip: medianSorted(kneeAboveHips),
    medKneeAboveAnkle: medianSorted(kneeAboveAnkles),
    medKneeAboveShoulder: medianSorted(kneeAboveShoulders),
    maxAnkleSpread: ankleSpreads.length ? quantileSorted(ankleSpreads, 0.9) : 0,
    ankleSpreadRange: rangeP10P90(ankleSpreads),
    maxKneeHeightDiff: kneeHeightDiffs.length ? quantileSorted(kneeHeightDiffs, 0.9) : 0,
    shoulderYRange: rangeP10P90(shoulderYs),
    hipYRange: rangeP10P90(hipYs),
    wristSpanRange: rangeP10P90(wristSpans),
  };
}

function clamp01(val) {
  return Math.max(0, Math.min(1, val));
}

export function scoreProfile(profile, stats) {
  if (!stats || !profile || profile === "unknown") return 0;

  const {
    medTorsoAngle,
    medBodyAngle,
    medShoulderAboveHip,
    medKneeAngle,
    minKneeAngle,
    kneeRange,
    medElbowAngle,
    minElbowAngle,
    elbowRange,
    medWristBelowShoulder,
    minWristBelowShoulder,
    medElbowBelowShoulder,
    medForearmHorizontal,
    medKneeAboveHip,
    medKneeAboveAnkle,
    medKneeAboveShoulder,
    maxAnkleSpread,
    ankleSpreadRange,
    maxKneeHeightDiff,
    shoulderYRange,
    hipYRange,
    wristSpanRange,
  } = stats;

  const isUpright = medTorsoAngle >= 40 && medShoulderAboveHip >= 0.45;
  const isStrictUpright = medTorsoAngle >= 58 && medShoulderAboveHip >= 0.60;
  const isHorizontal = medBodyAngle < 42;
  const isNotSupine = medKneeAboveHip === null || medKneeAboveHip <= 0.05;
  const handsOverheadJacks =
    minWristBelowShoulder !== null && minWristBelowShoulder < -0.55 && ankleSpreadRange >= 0.45;
  const lungeAsymmetry = maxAnkleSpread >= 0.65 || maxKneeHeightDiff >= 0.16;

  switch (profile) {
    case "standing_lower": {
      if (isHorizontal || medShoulderAboveHip < 0.25) return 0.05;
      if (!isUpright) return 0.15;
      let score = 0.36;
      if (minKneeAngle !== null && (minKneeAngle <= 145 || kneeRange >= 22)) {
        score = 0.88;
      } else if (minKneeAngle !== null && (minKneeAngle <= 155 || kneeRange >= 14)) {
        score = 0.62;
      }
      if (lungeAsymmetry) score -= 0.08;
      if (handsOverheadJacks) score -= 0.35;
      return clamp01(score);
    }

    case "standing_lunge": {
      if (isHorizontal || medShoulderAboveHip < 0.25) return 0.05;
      if (!isUpright) return 0.15;
      let score = 0.25;
      if (minKneeAngle !== null && (minKneeAngle <= 145 || kneeRange >= 22)) {
        score = 0.74;
        if (lungeAsymmetry) score += 0.16;
      } else if (minKneeAngle !== null && (minKneeAngle <= 155 || kneeRange >= 14)) {
        score = 0.55;
        if (lungeAsymmetry) score += 0.12;
      }
      if (handsOverheadJacks) score -= 0.30;
      return clamp01(score);
    }

    case "standing_upper": {
      if (medBodyAngle < 45 || medShoulderAboveHip < 0.45) return 0.05;
      if (!isStrictUpright) return 0.18;
      if ((minKneeAngle !== null && minKneeAngle < 138) || kneeRange >= 25) return 0.18;
      let score = elbowRange >= 20 || wristSpanRange >= 0.25 ? 0.86 : 0.34;
      if (minWristBelowShoulder !== null && minWristBelowShoulder < -0.50 && ankleSpreadRange >= 0.45) {
        score -= 0.35;
      }
      return clamp01(score);
    }

    case "jumping_jack": {
      if (!isStrictUpright) return 0.08;
      if (
        minWristBelowShoulder !== null &&
        minWristBelowShoulder <= -0.35 &&
        (ankleSpreadRange >= 0.35 || maxAnkleSpread >= 0.45 || wristSpanRange >= 0.40)
      ) {
        return 0.90;
      }
      if (minWristBelowShoulder !== null && minWristBelowShoulder <= -0.25 && elbowRange >= 15) {
        return 0.45;
      }
      return 0.12;
    }

    case "march_in_place": {
      if (!isStrictUpright) return 0.10;
      if (
        maxKneeHeightDiff >= 0.18 &&
        minKneeAngle !== null &&
        minKneeAngle <= 145 &&
        maxAnkleSpread < 0.55
      ) {
        return 0.84;
      }
      return 0.15;
    }

    case "calf_raise": {
      if (
        medTorsoAngle >= 62 &&
        medShoulderAboveHip >= 0.65 &&
        (minKneeAngle === null || minKneeAngle >= 158) &&
        kneeRange < 12 &&
        elbowRange < 15 &&
        shoulderYRange >= 0.03 &&
        shoulderYRange <= 0.14
      ) {
        return 0.78;
      }
      return 0.15;
    }

    case "prone_push": {
      if (medBodyAngle > 56 || medTorsoAngle > 54 || !isNotSupine) return 0.08;
      if (medWristBelowShoulder === null || medWristBelowShoulder < 0.04) return 0.12;
      let score = 0.58;
      if (
        (medElbowAngle !== null && medElbowAngle >= 132) ||
        (medForearmHorizontal !== null && medForearmHorizontal >= 0.30)
      ) {
        score += 0.18;
      }
      if (
        elbowRange >= 18 ||
        shoulderYRange >= 0.08 ||
        (minElbowAngle !== null && minElbowAngle <= 130 && elbowRange >= 10)
      ) {
        score += 0.14;
      }
      if (medKneeAngle === null || medKneeAngle >= 142) {
        score += 0.10;
      } else if (medKneeAngle <= 135) {
        score -= 0.08;
      }
      const isStaticForearmPlank =
        medForearmHorizontal !== null &&
        medForearmHorizontal < 0.26 &&
        medElbowAngle !== null &&
        medElbowAngle >= 60 &&
        medElbowAngle <= 122 &&
        elbowRange < 14 &&
        shoulderYRange < 0.08;
      if (isStaticForearmPlank) score -= 0.30;
      return clamp01(score);
    }

    case "knee_push": {
      if (medBodyAngle > 56 || medTorsoAngle > 54 || !isNotSupine) return 0.08;
      if (medWristBelowShoulder === null || medWristBelowShoulder < 0.04) return 0.12;
      let score = 0.55;
      if (
        (medElbowAngle !== null && medElbowAngle >= 130) ||
        (medForearmHorizontal !== null && medForearmHorizontal >= 0.30)
      ) {
        score += 0.16;
      }
      if (elbowRange >= 16 || shoulderYRange >= 0.08) {
        score += 0.14;
      }
      if (medKneeAngle !== null && medKneeAngle <= 135) {
        score += 0.12;
      } else if (medKneeAngle !== null && medKneeAngle >= 148) {
        score -= 0.12;
      }
      const isStaticForearmPlank =
        medForearmHorizontal !== null &&
        medForearmHorizontal < 0.26 &&
        medElbowAngle !== null &&
        medElbowAngle >= 60 &&
        medElbowAngle <= 122 &&
        elbowRange < 14 &&
        shoulderYRange < 0.08;
      if (isStaticForearmPlank) score -= 0.30;
      return clamp01(score);
    }

    case "incline_push": {
      if (
        medBodyAngle >= 36 &&
        medBodyAngle <= 78 &&
        medShoulderAboveHip >= 0.35 &&
        (minKneeAngle === null || minKneeAngle >= 145) &&
        kneeRange <= 18 &&
        (elbowRange >= 18 || (minElbowAngle !== null && minElbowAngle <= 135)) &&
        (medWristBelowShoulder === null || medWristBelowShoulder >= -0.35)
      ) {
        return 0.90;
      }
      return 0.10;
    }

    case "prone_hold": {
      if (medBodyAngle > 38 || medTorsoAngle > 35 || !isNotSupine) return 0.08;
      let score = 0.48;
      if (
        medElbowBelowShoulder !== null &&
        medElbowBelowShoulder >= 0.05 &&
        medWristBelowShoulder !== null &&
        medWristBelowShoulder >= 0.05
      ) {
        score += 0.18;
      }
      if (
        medElbowAngle !== null &&
        medElbowAngle >= 55 &&
        medElbowAngle <= 125 &&
        (medForearmHorizontal === null || medForearmHorizontal <= 0.32)
      ) {
        score += 0.18;
      }
      if (elbowRange <= 14 && shoulderYRange <= 0.08 && kneeRange <= 16) {
        score += 0.14;
      }
      if (elbowRange >= 20 || shoulderYRange >= 0.12) {
        score -= 0.40;
      }
      return clamp01(score);
    }

    case "superman": {
      if (
        medBodyAngle <= 28 &&
        medTorsoAngle <= 25 &&
        (medKneeAboveHip === null || medKneeAboveHip <= 0.12) &&
        (medWristBelowShoulder === null || medWristBelowShoulder <= 0.12) &&
        (medKneeAboveAnkle === null || medKneeAboveAnkle <= 0.15)
      ) {
        return 0.85;
      }
      return 0.10;
    }

    case "bird_dog": {
      if (
        medTorsoAngle <= 35 &&
        medWristBelowShoulder !== null &&
        medWristBelowShoulder >= 0.15 &&
        (maxKneeHeightDiff >= 0.14 || ankleSpreadRange >= 0.25) &&
        (medKneeAngle === null || medKneeAngle <= 135)
      ) {
        return 0.84;
      }
      return 0.10;
    }

    case "dead_bug": {
      if (
        medTorsoAngle <= 42 &&
        medWristBelowShoulder !== null &&
        medWristBelowShoulder <= -0.12 &&
        medKneeAboveHip !== null &&
        medKneeAboveHip >= 0.10
      ) {
        return 0.90;
      }
      return 0.10;
    }

    case "supine_bridge": {
      if (
        medTorsoAngle <= 42 &&
        medKneeAboveAnkle !== null &&
        medKneeAboveAnkle >= 0.10 &&
        ((medKneeAboveHip !== null && medKneeAboveHip >= 0.05) ||
          (medKneeAboveShoulder !== null && medKneeAboveShoulder >= -0.05)) &&
        minKneeAngle !== null &&
        minKneeAngle <= 138
      ) {
        let score = 0.86;
        if (medWristBelowShoulder !== null && medWristBelowShoulder <= -0.18) {
          score -= 0.25;
        }
        return clamp01(score);
      }
      return 0.10;
    }

    case "seated_dip": {
      if (
        medTorsoAngle >= 42 &&
        medTorsoAngle <= 85 &&
        hipYRange >= 0.05 &&
        elbowRange >= 18 &&
        (minKneeAngle === null || minKneeAngle <= 130)
      ) {
        return 0.82;
      }
      return 0.10;
    }

    default:
      return 0;
  }
}

export function createVideoExerciseSync(options = {}) {
  const windowMs = options.windowMs ?? 1800;
  const minSamples = options.minSamples ?? 6;
  const minWindowSpanMs = options.minWindowSpanMs ?? 650;
  const holdMs = options.holdMs ?? 650;
  const cooldownMs = options.cooldownMs ?? 1800;
  const minTargetScore = options.minTargetScore ?? 0.72;
  const maxCurrentScore = options.maxCurrentScore ?? 0.48;
  const minMargin = options.minMargin ?? 0.25;
  const mismatchHoldMs = options.mismatchHoldMs ?? 2200;
  const mismatchCooldownMs = options.mismatchCooldownMs ?? 12000;

  let samples = [];
  let candidateIdx = null;
  let candidateSince = 0;
  let mismatchProfile = null;
  let mismatchSince = 0;
  let cooldownUntil = 0;
  let mismatchCooldownUntil = 0;

  function reset() {
    samples = [];
    candidateIdx = null;
    candidateSince = 0;
    mismatchProfile = null;
    mismatchSince = 0;
  }

  function notifySwitched(now = 0) {
    reset();
    cooldownUntil = Number(now || 0) + cooldownMs;
  }

  function suppressFor(now = 0, durationMs = cooldownMs) {
    reset();
    cooldownUntil = Math.max(cooldownUntil, Number(now || 0) + Math.max(0, Number(durationMs) || 0));
  }

  function update({ pose, width = 640, height = 480, now = 0, exerciseList = [], currentIdx = 0, completedIndices = null } = {}) {
    const t = Number(now) || 0;
    const features = extractPoseFeatures(pose, width, height);
    if (features) {
      samples.push({ t, features, pose, width, height });
    }
    const cutoff = t - windowMs;
    while (samples.length > 0 && samples[0].t < cutoff) {
      samples.shift();
    }

    if (t < cooldownUntil || samples.length < minSamples) {
      return { action: "none" };
    }
    const windowSpan = samples[samples.length - 1].t - samples[0].t;
    if (windowSpan < minWindowSpanMs) {
      return { action: "none" };
    }

    const currentExercise = Array.isArray(exerciseList) ? exerciseList[currentIdx] : null;
    const currentProfile = classifyExerciseProfile(currentExercise);

    const isCompleted = (idx) => (
      typeof completedIndices?.has === "function"
        ? completedIndices.has(idx)
        : Array.isArray(completedIndices)
          ? completedIndices.includes(idx)
          : false
    );

    const evaluateWindow = (winSamples) => {
      const stats = summarizeFeatureWindow(winSamples.map((s) => s.features));
      const curScore = scoreProfile(currentProfile, stats);
      const scored = [];
      if (Array.isArray(exerciseList) && exerciseList.length > 1) {
        for (let idx = 0; idx < exerciseList.length; idx++) {
          if (idx === currentIdx || isCompleted(idx)) continue;
          const prof = classifyExerciseProfile(exerciseList[idx]);
          if (prof === "unknown") continue;
          const sc = scoreProfile(prof, stats);
          scored.push({ idx, profile: prof, score: sc });
        }
        scored.sort((a, b) => {
          const diff = b.score - a.score;
          if (Math.abs(diff) > 0.08) return diff;
          const aIsNext = a.idx === currentIdx + 1 ? 1 : 0;
          const bIsNext = b.idx === currentIdx + 1 ? 1 : 0;
          if (aIsNext !== bIsNext) return bIsNext - aIsNext;
          const aAfter = a.idx > currentIdx ? 1 : 0;
          const bAfter = b.idx > currentIdx ? 1 : 0;
          if (aAfter !== bAfter) return bAfter - aAfter;
          return a.idx - b.idx;
        });
      }
      const best = scored[0] || null;
      const matches = Boolean(
        best &&
        best.score >= minTargetScore &&
        curScore <= maxCurrentScore &&
        best.score - curScore >= minMargin
      );
      return {
        stats,
        currentScore: curScore,
        best,
        matches,
        margin: best ? best.score - curScore : -Infinity,
      };
    };

    const fullEval = evaluateWindow(samples);
    let activeEval = fullEval;
    const recentSamples = samples.filter((s) => s.t >= t - 1200);
    if (recentSamples.length >= minSamples) {
      const recentSpan = recentSamples[recentSamples.length - 1].t - recentSamples[0].t;
      if (recentSpan >= minWindowSpanMs) {
        const recentEval = evaluateWindow(recentSamples);
        if (recentEval.matches && (!fullEval.matches || recentEval.margin > fullEval.margin)) {
          activeEval = recentEval;
        }
      }
    }

    const { stats, currentScore, best, matches } = activeEval;

    if (Array.isArray(exerciseList) && exerciseList.length > 1) {
      if (matches && best) {
        if (candidateIdx !== best.idx) {
          candidateIdx = best.idx;
          candidateSince = t;
        }
        if (t - candidateSince >= holdMs) {
          const targetExercise = exerciseList[best.idx];
          const bufferedFrames = samples
            .filter((s) => s.t >= candidateSince - 900 && Array.isArray(s.pose))
            .slice(-24)
            .map((s) => ({ t: s.t, pose: s.pose, width: s.width, height: s.height }));
          return {
            action: "switch",
            targetIdx: best.idx,
            targetExercise,
            detectedProfile: best.profile,
            currentScore: Number(currentScore.toFixed(2)),
            targetScore: Number(best.score.toFixed(2)),
            reason: `Phát hiện chuyển động thuộc "${targetExercise?.name || PROFILE_LABELS[best.profile]}"`,
            bufferedFrames,
          };
        }
      } else {
        candidateIdx = null;
        candidateSince = 0;
      }
      return { action: "none" };
    }

    // Single-exercise session: detect obvious movement mismatch without switching lists.
    if (t >= mismatchCooldownUntil && currentProfile !== "unknown") {
      let bestProf = null;
      let bestScore = 0;
      for (const prof of Object.keys(PROFILE_LABELS)) {
        if (prof === "unknown" || prof === currentProfile) continue;
        const sc = scoreProfile(prof, stats);
        if (sc > bestScore) {
          bestScore = sc;
          bestProf = prof;
        }
      }
      if (bestProf && bestScore >= 0.80 && currentScore <= 0.35 && bestScore - currentScore >= 0.40) {
        if (mismatchProfile !== bestProf) {
          mismatchProfile = bestProf;
          mismatchSince = t;
        }
        if (t - mismatchSince >= mismatchHoldMs) {
          mismatchCooldownUntil = t + mismatchCooldownMs;
          mismatchProfile = null;
          mismatchSince = 0;
          return {
            action: "mismatch",
            detectedProfile: bestProf,
            detectedLabel: PROFILE_LABELS[bestProf] || bestProf,
            currentScore: Number(currentScore.toFixed(2)),
            targetScore: Number(bestScore.toFixed(2)),
          };
        }
      } else {
        mismatchProfile = null;
        mismatchSince = 0;
      }
    }

    return { action: "none" };
  }

  return { update, notifySwitched, suppressFor, reset };
}

export function createShallowRepTracker(options = {}) {
  const upThresh = options.upThresh ?? 158;
  const goingDownThresh = options.goingDownThresh ?? 142;
  const downThresh = options.downThresh ?? 95;
  const shallowCeiling = options.shallowCeiling ?? 138;

  let minAngle = null;
  let lastRepCount = null;
  let attemptCounted = false;

  function reset() {
    minAngle = null;
    attemptCounted = false;
  }

  function update({ angle, repCount = 0, isTimed = false, isUpper = false } = {}) {
    if (isTimed) {
      reset();
      lastRepCount = repCount;
      return null;
    }
    if (lastRepCount !== null && repCount > lastRepCount) {
      attemptCounted = true;
      minAngle = null;
    }
    lastRepCount = repCount;

    if (!Number.isFinite(angle)) {
      reset();
      return null;
    }

    const effUp = isUpper ? Math.min(upThresh, 142) : upThresh;
    const effGoingDown = isUpper ? Math.min(goingDownThresh, 135) : goingDownThresh;
    const effDown = isUpper ? Math.max(downThresh, 110) : downThresh;
    const effCeiling = isUpper ? Math.min(shallowCeiling, 132) : shallowCeiling;
    const targetAngle = isUpper ? 110 : 90;

    if (angle >= effUp) {
      const lowest = minAngle;
      const wasCounted = attemptCounted;
      reset();
      if (!wasCounted && lowest !== null && lowest > effDown && lowest <= effCeiling) {
        return { shallow: true, minAngle: Math.round(lowest), targetAngle };
      }
      return null;
    }

    if (angle < effGoingDown) {
      attemptCounted = false;
      minAngle = minAngle === null ? angle : Math.min(minAngle, angle);
    } else if (minAngle !== null) {
      minAngle = Math.min(minAngle, angle);
    }

    return null;
  }

  return { update, reset };
}
