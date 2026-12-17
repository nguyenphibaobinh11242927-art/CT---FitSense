/**
 * SCRUM-26: Interactive Anatomical Muscle Heatmap & Recovery Matrix Component
 * - Front & Back anatomical SVG built via createElementNS (100% XSS-safe, no DOM IDs)
 * - 48h recovery window for large muscles, 24h for small/core muscles
 * - Color-coded tiers: Red (<50%), Amber (50-84%), Emerald (>=85%)
 * - Real-time client-side countdown synced from backend remaining_seconds
 * - Interactive muscle selection syncing SVG regions, inspector card & matrix grid
 */

const SVG_NS = "http://www.w3.org/2000/svg";

export const RECOVERY_COLORS = Object.freeze({
  fatigued: "#EF4444",
  recovering: "#F59E0B",
  ready: "#22C55E",
  injured: "#64748B",
});

export function isInjuredMuscle(muscle) {
  return Boolean(muscle?.is_injured || muscle?.tier === "injured");
}

export const STRETCH_TIPS = Object.freeze({
  chest: "Giãn ngực khung cửa (Doorway Chest Stretch): giữ cẳng tay vuông góc mép cửa, xoay thân 30s mỗi bên.",
  back: "Giãn lưng tư thế em bé (Child's Pose): vươn dài hai tay về trước, hít thở sâu 30–45s.",
  quads: "Giãn đùi trước đứng (Standing Quad Stretch): gập gót về mông, giữ cổ chân 30s mỗi bên.",
  hamstrings: "Giãn đùi sau ngồi gập người (Seated Hamstring Stretch): giữ lưng thẳng, gập từ hông 30s.",
  glutes: "Giãn mông chữ 4 (Figure-4 Stretch): nằm ngửa bắt chéo cổ chân lên đùi, kéo nhẹ 30–45s mỗi bên.",
  shoulders: "Giãn vai chéo ngực (Cross-Body Shoulder Stretch): kéo nhẹ khuỷu tay qua ngực 25–30s mỗi bên.",
  biceps: "Giãn tay trước tựa tường (Wall Biceps Stretch): áp lòng bàn tay lên tường phía sau, xoay vai nhẹ 30s.",
  triceps: "Giãn tay sau qua đầu (Overhead Triceps Stretch): gập cẳng tay sau gáy, tay kia ấn nhẹ khuỷu 30s.",
  core: "Giãn bụng tư thế rắn hổ mang (Cobra Stretch): chống tay nâng ngực, giữ hông áp sàn 25–30s.",
  calves: "Giãn bắp chân tựa tường (Wall Calf Stretch): bước lùi một chân giữ gót chạm sàn 30s mỗi bên.",
});

export const ANATOMICAL_SHAPES = Object.freeze({
  front: [
    {
      key: "shoulders",
      shapes: [
        { tag: "ellipse", attrs: { cx: "89", cy: "126", rx: "15", ry: "18" } },
        { tag: "ellipse", attrs: { cx: "181", cy: "126", rx: "15", ry: "18" } },
      ],
    },
    {
      key: "chest",
      shapes: [
        { tag: "rect", attrs: { x: "101", y: "120", width: "68", height: "40", fill: "transparent", stroke: "none", "pointer-events": "all" } },
        { tag: "path", attrs: { d: "M101 124 Q118 118 133 128 L133 158 Q114 166 99 152 Z" } },
        { tag: "path", attrs: { d: "M169 124 Q152 118 137 128 L137 158 Q156 166 171 152 Z" } },
      ],
    },
    {
      key: "biceps",
      shapes: [
        { tag: "ellipse", attrs: { cx: "77", cy: "170", rx: "10", ry: "24", transform: "rotate(14 77 170)" } },
        { tag: "ellipse", attrs: { cx: "193", cy: "170", rx: "10", ry: "24", transform: "rotate(-14 193 170)" } },
      ],
    },
    {
      key: "core",
      shapes: [
        { tag: "rect", attrs: { x: "115", y: "166", width: "40", height: "84", rx: "14" } },
      ],
    },
    {
      key: "quads",
      shapes: [
        { tag: "ellipse", attrs: { cx: "114", cy: "328", rx: "17", ry: "48" } },
        { tag: "ellipse", attrs: { cx: "156", cy: "328", rx: "17", ry: "48" } },
      ],
    },
    {
      key: "calves",
      shapes: [
        { tag: "ellipse", attrs: { cx: "115", cy: "416", rx: "10", ry: "30" } },
        { tag: "ellipse", attrs: { cx: "155", cy: "416", rx: "10", ry: "30" } },
      ],
    },
  ],
  back: [
    {
      key: "shoulders",
      shapes: [
        { tag: "ellipse", attrs: { cx: "339", cy: "126", rx: "15", ry: "18" } },
        { tag: "ellipse", attrs: { cx: "431", cy: "126", rx: "15", ry: "18" } },
      ],
    },
    {
      key: "back",
      shapes: [
        { tag: "path", attrs: { d: "M352 114 Q385 104 418 114 L424 162 Q408 214 385 224 Q362 214 346 162 Z" } },
      ],
    },
    {
      key: "triceps",
      shapes: [
        { tag: "ellipse", attrs: { cx: "327", cy: "170", rx: "10", ry: "25", transform: "rotate(14 327 170)" } },
        { tag: "ellipse", attrs: { cx: "443", cy: "170", rx: "10", ry: "25", transform: "rotate(-14 443 170)" } },
      ],
    },
    {
      key: "glutes",
      shapes: [
        { tag: "ellipse", attrs: { cx: "367", cy: "264", rx: "20", ry: "22" } },
        { tag: "ellipse", attrs: { cx: "403", cy: "264", rx: "20", ry: "22" } },
      ],
    },
    {
      key: "hamstrings",
      shapes: [
        { tag: "ellipse", attrs: { cx: "364", cy: "336", rx: "16", ry: "44" } },
        { tag: "ellipse", attrs: { cx: "406", cy: "336", rx: "16", ry: "44" } },
      ],
    },
    {
      key: "calves",
      shapes: [
        { tag: "ellipse", attrs: { cx: "365", cy: "416", rx: "12", ry: "33" } },
        { tag: "ellipse", attrs: { cx: "405", cy: "416", rx: "12", ry: "33" } },
      ],
    },
  ],
});

let _countdownTimerId = null;

export function cleanupMuscleHeatmapTimer() {
  if (_countdownTimerId !== null) {
    clearInterval(_countdownTimerId);
    _countdownTimerId = null;
  }
}

export function classifyRecoveryTier(recoveryPct) {
  const pct = Math.max(0, Math.min(100, Math.round(Number(recoveryPct) || 0)));
  if (pct < 50) {
    return { tier: "fatigued", status: "Mỏi cơ / Cần nghỉ", color: RECOVERY_COLORS.fatigued };
  }
  if (pct < 85) {
    return { tier: "recovering", status: "Đang hồi phục", color: RECOVERY_COLORS.recovering };
  }
  return { tier: "ready", status: "Sẵn sàng tập", color: RECOVERY_COLORS.ready };
}

export function formatCountdown(remainingSeconds) {
  const sec = Math.max(0, Math.floor(Number(remainingSeconds) || 0));
  if (sec <= 0) return "Đã phục hồi 100%";
  if (sec < 60) return "Còn < 1p";
  const totalMinutes = Math.ceil(sec / 60);
  const hours = Math.floor(totalMinutes / 60);
  const minutes = totalMinutes % 60;
  if (hours === 0) return `Còn ${minutes}p`;
  if (minutes === 0) return `Còn ${hours}h`;
  return `Còn ${hours}h ${String(minutes).padStart(2, "0")}p`;
}

export function computeLiveMuscleState(muscle, syncedAtMs, nowMs = Date.now()) {
  const totalHours = Number(muscle?.recovery_hours_needed) || (muscle?.size_group === "large" ? 48 : 24);
  if (isInjuredMuscle(muscle)) {
    const reasons = Array.isArray(muscle?.injury_reasons) ? muscle.injury_reasons : [];
    return {
      ...muscle,
      recovery_hours_needed: totalHours,
      remaining_seconds: 0,
      hours_left: 0,
      recovery_pct: 0,
      fatigue_pct: 100,
      countdown_text: muscle?.countdown_text || "Đang bảo vệ",
      tier: "injured",
      status: muscle?.status || "Chấn thương",
      color: muscle?.color || RECOVERY_COLORS.injured,
      is_injured: true,
      injury_reasons: reasons,
    };
  }
  const totalSec = totalHours * 3600;
  const elapsedSec = Math.max(0, Math.floor((nowMs - syncedAtMs) / 1000));
  const activeLoads = Array.isArray(muscle?.active_loads) ? muscle.active_loads : null;

  let remainingSeconds;
  let recoveryPct;

  if (activeLoads && activeLoads.length > 0) {
    let workoutFatigue = 0;
    let sorenessFatigue = 0;
    let maxRemSec = 0;

    for (const load of activeLoads) {
      const loadHours = Number(load?.recovery_hours) || totalHours;
      const loadTotalSec = loadHours * 3600;
      const baseLoadRem = Math.max(0, Math.round(Number(load?.remaining_seconds ?? 0)));
      const liveLoadRem = Math.max(0, baseLoadRem - elapsedSec);
      if (liveLoadRem <= 0) continue;

      if (liveLoadRem > maxRemSec) maxRemSec = liveLoadRem;
      const residual = liveLoadRem / loadTotalSec;
      if (load?.kind === "soreness") {
        sorenessFatigue = Math.max(sorenessFatigue, residual);
      } else {
        workoutFatigue = Math.min(1, workoutFatigue + residual);
      }
    }

    remainingSeconds = maxRemSec;
    if (remainingSeconds <= 0) {
      recoveryPct = 100;
    } else {
      const totalFatigue = Math.min(1, Math.max(workoutFatigue, sorenessFatigue));
      recoveryPct = Math.max(0, Math.min(99, Math.round((1 - totalFatigue) * 100)));
    }
  } else {
    const baseRemSec = Math.max(0, Math.round(Number(muscle?.remaining_seconds ?? (muscle?.hours_left || 0) * 3600)));
    remainingSeconds = Math.max(0, baseRemSec - elapsedSec);
    if (remainingSeconds <= 0) {
      recoveryPct = 100;
    } else if (elapsedSec === 0 && muscle?.recovery_pct !== undefined && muscle?.recovery_pct !== null) {
      recoveryPct = Math.max(0, Math.min(99, Math.round(Number(muscle.recovery_pct))));
    } else {
      recoveryPct = Math.max(0, Math.min(99, Math.round((1 - remainingSeconds / totalSec) * 100)));
    }
  }

  const tierInfo = classifyRecoveryTier(recoveryPct);
  const hoursLeft = remainingSeconds <= 0 ? 0 : Math.round((remainingSeconds / 3600) * 10) / 10;

  return {
    ...muscle,
    recovery_hours_needed: totalHours,
    remaining_seconds: remainingSeconds,
    hours_left: hoursLeft,
    recovery_pct: recoveryPct,
    countdown_text: formatCountdown(remainingSeconds),
    tier: tierInfo.tier,
    status: tierInfo.status,
    color: tierInfo.color,
  };
}

function formatTrainedTime(isoStr) {
  if (!isoStr) return "Chưa có dữ liệu gần đây";
  const dt = new Date(isoStr);
  if (Number.isNaN(dt.getTime())) return String(isoStr);
  return dt.toLocaleString("vi-VN", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function createSvgEl(doc, tag, attrs = {}) {
  const el = doc.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    el.setAttribute(k, String(v));
  }
  return el;
}

function appendBodySilhouette(doc, parent, cx) {
  const g = createSvgEl(doc, "g", { class: "mh-body-silhouette", "pointer-events": "none" });
  g.appendChild(createSvgEl(doc, "ellipse", { cx, cy: "64", rx: "22", ry: "27" }));
  g.appendChild(createSvgEl(doc, "path", { d: `M${cx - 12} 87 L${cx - 12} 108 L${cx + 12} 108 L${cx + 12} 87 Z` }));
  g.appendChild(createSvgEl(doc, "path", {
    d: `M${cx - 32} 106 Q${cx} 98 ${cx + 32} 106 L${cx + 44} 138 Q${cx + 36} 182 ${cx + 30} 214 L${cx + 36} 266 Q${cx} 288 ${cx - 36} 266 L${cx - 30} 214 Q${cx - 36} 182 ${cx - 44} 138 Z`,
  }));
  g.appendChild(createSvgEl(doc, "path", {
    d: `M${cx - 34} 108 Q${cx - 60} 112 ${cx - 66} 152 L${cx - 82} 240 Q${cx - 84} 254 ${cx - 73} 258 Q${cx - 64} 258 ${cx - 60} 244 L${cx - 40} 174 L${cx - 32} 140 Z`,
  }));
  g.appendChild(createSvgEl(doc, "path", {
    d: `M${cx + 34} 108 Q${cx + 60} 112 ${cx + 66} 152 L${cx + 82} 240 Q${cx + 84} 254 ${cx + 73} 258 Q${cx + 64} 258 ${cx + 60} 244 L${cx + 40} 174 L${cx + 32} 140 Z`,
  }));
  g.appendChild(createSvgEl(doc, "path", {
    d: `M${cx - 35} 264 Q${cx - 44} 296 ${cx - 40} 348 L${cx - 28} 454 Q${cx - 24} 472 ${cx - 11} 470 L${cx - 6} 454 L${cx - 6} 352 Q${cx - 3} 312 ${cx} 290 Z`,
  }));
  g.appendChild(createSvgEl(doc, "path", {
    d: `M${cx + 35} 264 Q${cx + 44} 296 ${cx + 40} 348 L${cx + 28} 454 Q${cx + 24} 472 ${cx + 11} 470 L${cx + 6} 454 L${cx + 6} 352 Q${cx + 3} 312 ${cx} 290 Z`,
  }));
  parent.appendChild(g);
}

/**
 * Create the interactive Front/Back anatomical SVG element.
 */
export function createAnatomicalHeatmapSvg(muscles, options = {}) {
  const doc = options.document || (typeof document !== "undefined" ? document : null);
  if (!doc) return null;

  const byKey = new Map((muscles || []).map((m) => [m.muscle_key, m]));
  const selectedKey = options.selectedKey || null;
  const onSelect = typeof options.onSelect === "function" ? options.onSelect : null;

  const svg = createSvgEl(doc, "svg", {
    viewBox: "0 0 520 520",
    class: "mh-anatomy-svg",
    role: "img",
    "aria-label": "Mô hình giải phẫu bảng nhiệt phục hồi 10 nhóm cơ",
  });

  svg.appendChild(createSvgEl(doc, "rect", {
    x: "1",
    y: "1",
    width: "518",
    height: "518",
    rx: "18",
    class: "mh-svg-bg",
  }));

  const subtitle = createSvgEl(doc, "text", {
    x: "260",
    y: "24",
    "text-anchor": "middle",
    class: "mh-svg-sub",
  });
  subtitle.textContent = "Cơ lớn: 48h · Cơ nhỏ & Core: 24h";
  svg.appendChild(subtitle);

  appendBodySilhouette(doc, svg, 135);
  appendBodySilhouette(doc, svg, 385);

  const allRegions = [...ANATOMICAL_SHAPES.front, ...ANATOMICAL_SHAPES.back];
  for (const reg of allRegions) {
    const info = byKey.get(reg.key);
    const injured = isInjuredMuscle(info);
    const pct = info ? info.recovery_pct : 100;
    const color = injured
      ? (info?.color || RECOVERY_COLORS.injured)
      : (info ? info.color : RECOVERY_COLORS.ready);
    const fillOpacity = injured ? "0.78" : (pct < 50 ? "0.88" : (pct < 85 ? "0.78" : "0.56"));
    const isSelected = selectedKey === reg.key;
    const reasonsText = injured && Array.isArray(info?.injury_reasons) && info.injury_reasons.length > 0
      ? `: ${info.injury_reasons.join(", ")}`
      : "";

    const group = createSvgEl(doc, "g", {
      class: `mh-muscle-region${isSelected ? " is-selected" : ""}${injured ? " is-injured" : ""}`,
      "data-muscle": reg.key,
      "data-tier": injured ? "injured" : (info?.tier || "ready"),
      fill: color,
      "fill-opacity": fillOpacity,
      stroke: color,
      "stroke-width": isSelected ? "2.6" : "1.5",
      tabindex: "0",
      role: "button",
      "aria-label": info
        ? (injured
          ? `${info.name}: Chấn thương (${info.countdown_text || "Đang bảo vệ"}${reasonsText})`
          : `${info.name}: phục hồi ${pct}%, ${info.countdown_text}`)
        : `${reg.key}: 100%`,
    });

    const titleEl = createSvgEl(doc, "title");
    titleEl.textContent = info
      ? (injured
        ? `${info.name} — Chấn thương (${info.countdown_text || "Đang bảo vệ"}${reasonsText})`
        : `${info.name} — ${pct}% (${info.countdown_text} · chu kỳ ${info.recovery_hours_needed}h)`)
      : `${reg.key} — 100%`;
    group.appendChild(titleEl);

    for (const shape of reg.shapes) {
      group.appendChild(createSvgEl(doc, shape.tag, shape.attrs));
    }

    if (onSelect) {
      group.addEventListener("click", () => onSelect(reg.key));
      group.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onSelect(reg.key);
        }
      });
    }

    svg.appendChild(group);
  }

  const frontLabel = createSvgEl(doc, "text", {
    x: "135",
    y: "498",
    "text-anchor": "middle",
    class: "mh-svg-label",
  });
  frontLabel.textContent = "Mặt trước (Front)";
  svg.appendChild(frontLabel);

  const backLabel = createSvgEl(doc, "text", {
    x: "385",
    y: "498",
    "text-anchor": "middle",
    class: "mh-svg-label",
  });
  backLabel.textContent = "Mặt sau (Back)";
  svg.appendChild(backLabel);

  return svg;
}

function pickDefaultSelectedMuscle(muscles) {
  if (!Array.isArray(muscles) || muscles.length === 0) return null;
  const sorted = [...muscles].sort((a, b) => {
    const injDiff = Number(isInjuredMuscle(b)) - Number(isInjuredMuscle(a));
    if (injDiff !== 0) return injDiff;
    return a.recovery_pct - b.recovery_pct;
  });
  return sorted[0].muscle_key;
}

/**
 * Mount the full interactive SCRUM-26 Muscle Heatmap & Recovery Matrix inside `rootEl`.
 */
export function mountMuscleHeatmapSection(rootEl, heatmapData, options = {}) {
  const doc = options.document || (typeof document !== "undefined" ? document : null);
  if (!rootEl || !doc) return null;

  cleanupMuscleHeatmapTimer();

  const rawMuscles = Array.isArray(heatmapData?.muscles) ? heatmapData.muscles : [];
  const syncedAtMs = options.nowMs ?? Date.now();
  let filterGroup = "all"; // "all" | "large" | "small"
  let selectedKey = pickDefaultSelectedMuscle(rawMuscles);

  const getLiveMuscles = (nowMs = Date.now()) =>
    rawMuscles.map((m) => computeLiveMuscleState(m, syncedAtMs, nowMs));

  const renderSection = (nowMs = Date.now()) => {
    const muscles = getLiveMuscles(nowMs);
    if (!muscles.some((m) => m.muscle_key === selectedKey)) {
      selectedKey = pickDefaultSelectedMuscle(muscles);
    }

    const injuredMuscles = muscles.filter((m) => isInjuredMuscle(m));
    const nonInjuredMuscles = muscles.filter((m) => !isInjuredMuscle(m));
    const readyMuscles = nonInjuredMuscles.filter((m) => m.recovery_pct >= 85);
    const recoveringMuscles = nonInjuredMuscles.filter((m) => m.recovery_pct >= 50 && m.recovery_pct < 85);
    const fatiguedMuscles = nonInjuredMuscles.filter((m) => m.recovery_pct < 50);
    const needRestMuscles = [...injuredMuscles, ...fatiguedMuscles, ...recoveringMuscles];
    const selectedMuscle = muscles.find((m) => m.muscle_key === selectedKey) || muscles[0] || null;

    rootEl.innerHTML = "";

    // Section Header
    const headerRow = doc.createElement("div");
    headerRow.className = "mh-section-header";

    const titleWrap = doc.createElement("div");
    const h3 = doc.createElement("h3");
    h3.className = "mh-section-title";
    h3.textContent = "🔥 Bảng nhiệt Phục hồi 10 Nhóm cơ (Muscle Heatmap & Recovery Matrix)";
    const sub = doc.createElement("p");
    sub.className = "mh-section-sub";
    sub.textContent = "Mô hình giải phẫu & đếm ngược sinh lý tự động (48h nhóm cơ lớn · 24h nhóm cơ nhỏ/core). Nhấp vào từng vùng cơ để xem chi tiết.";
    titleWrap.appendChild(h3);
    titleWrap.appendChild(sub);

    const summaryPills = doc.createElement("div");
    summaryPills.className = "mh-summary-pills";

    const pillDefs = [
      { cls: "is-ready", text: `🟢 Sẵn sàng: ${readyMuscles.length}` },
      { cls: "is-recovering", text: `🟡 Đang hồi phục: ${recoveringMuscles.length}` },
      { cls: "is-fatigued", text: `🔴 Cần nghỉ: ${fatiguedMuscles.length}` },
    ];
    if (injuredMuscles.length > 0) {
      pillDefs.push({ cls: "is-injured", text: `🛡️ Chấn thương: ${injuredMuscles.length}` });
    }
    for (const p of pillDefs) {
      const span = doc.createElement("span");
      span.className = `mh-summary-pill ${p.cls}`;
      span.textContent = p.text;
      summaryPills.appendChild(span);
    }

    headerRow.appendChild(titleWrap);
    headerRow.appendChild(summaryPills);
    rootEl.appendChild(headerRow);

    // Main 2-column layout: Left = Anatomical SVG + Inspector | Right = Filter + 10 Cards
    const layout = doc.createElement("div");
    layout.className = "mh-layout";

    // LEFT COLUMN: Anatomical Model Card
    const anatomyCard = doc.createElement("div");
    anatomyCard.className = "fitsense-card mh-anatomy-card";

    const svgEl = createAnatomicalHeatmapSvg(muscles, {
      document: doc,
      selectedKey,
      onSelect: (key) => {
        selectedKey = key;
        renderSection(Date.now());
      },
    });
    if (svgEl) anatomyCard.appendChild(svgEl);

    // Legend Row
    const legend = doc.createElement("div");
    legend.className = "mh-legend";
    const legendItems = [
      { color: RECOVERY_COLORS.ready, label: "85–100% Sẵn sàng" },
      { color: RECOVERY_COLORS.recovering, label: "50–84% Đang hồi phục" },
      { color: RECOVERY_COLORS.fatigued, label: "0–49% Mỏi / Cần nghỉ" },
      { color: RECOVERY_COLORS.injured, label: "Chấn thương / Đang bảo vệ" },
    ];
    for (const item of legendItems) {
      const entry = doc.createElement("span");
      entry.className = "mh-legend-item";
      const dot = doc.createElement("span");
      dot.className = "mh-legend-dot";
      dot.style.background = item.color;
      const lbl = doc.createElement("span");
      lbl.textContent = item.label;
      entry.appendChild(dot);
      entry.appendChild(lbl);
      legend.appendChild(entry);
    }
    anatomyCard.appendChild(legend);

    // Selected Muscle Detail Inspector
    if (selectedMuscle) {
      const selInjured = isInjuredMuscle(selectedMuscle);
      const inspector = doc.createElement("div");
      inspector.className = `mh-inspector${selInjured ? " is-injured" : ""}`;
      inspector.style.borderLeftColor = selectedMuscle.color;

      const inspTop = doc.createElement("div");
      inspTop.className = "mh-inspector-top";

      const inspName = doc.createElement("strong");
      inspName.className = "mh-inspector-name";
      inspName.textContent = selectedMuscle.name;

      const inspSize = doc.createElement("span");
      inspSize.className = "mh-size-badge";
      inspSize.textContent = selectedMuscle.size_group === "large"
        ? `Cơ lớn · ${selectedMuscle.recovery_hours_needed}h`
        : `Cơ nhỏ · ${selectedMuscle.recovery_hours_needed}h`;

      inspTop.appendChild(inspName);
      inspTop.appendChild(inspSize);

      const inspMeta = doc.createElement("div");
      inspMeta.className = "mh-inspector-meta";

      const pctSpan = doc.createElement("span");
      pctSpan.style.color = selectedMuscle.color;
      pctSpan.style.fontWeight = "800";
      pctSpan.textContent = selInjured
        ? `🛡️ ${selectedMuscle.status}`
        : `${selectedMuscle.recovery_pct}% · ${selectedMuscle.status}`;

      const cdSpan = doc.createElement("span");
      cdSpan.className = "mh-countdown-chip";
      cdSpan.textContent = selInjured
        ? `🔒 ${selectedMuscle.countdown_text}`
        : `⏱️ ${selectedMuscle.countdown_text}`;

      inspMeta.appendChild(pctSpan);
      inspMeta.appendChild(cdSpan);

      const inspFoot = doc.createElement("div");
      inspFoot.className = "mh-inspector-foot";
      if (selInjured) {
        const reasons = Array.isArray(selectedMuscle.injury_reasons) && selectedMuscle.injury_reasons.length > 0
          ? selectedMuscle.injury_reasons.join(", ")
          : "Hạn chế vận động trong Hồ sơ";
        inspFoot.textContent = `Nguồn bảo vệ từ Hồ sơ: ${reasons}. Nhóm cơ này đang bị khóa tải trực tiếp và không đưa vào khuyến nghị tập hôm nay.`;
      } else {
        const exText = selectedMuscle.last_exercise
          ? `Bài tập gần nhất: ${selectedMuscle.last_exercise} (${formatTrainedTime(selectedMuscle.last_trained_at)})`
          : "Chưa kích hoạt trong chu kỳ hồi phục gần đây.";
        inspFoot.textContent = selectedMuscle.soreness_reported
          ? `${exText} · Có ghi nhận mỏi cơ (DOMS).`
          : exText;
      }

      inspector.appendChild(inspTop);
      inspector.appendChild(inspMeta);
      inspector.appendChild(inspFoot);

      if (selInjured) {
        const injuryNoteEl = doc.createElement("div");
        injuryNoteEl.className = "mh-inspector-injury-note";
        injuryNoteEl.textContent = "🛡️ Lưu ý an toàn: Tránh tạo áp lực trực tiếp lên vùng đang đau. Khi đã hồi phục hoàn toàn, hãy bỏ chọn hạn chế trong Hồ sơ hoặc báo với Capybara để mở lại trạng thái sẵn sàng.";
        inspector.appendChild(injuryNoteEl);
      } else {
        const stretchTip = STRETCH_TIPS[selectedMuscle.muscle_key];
        if (stretchTip) {
          const stretchEl = doc.createElement("div");
          stretchEl.className = "mh-inspector-stretch";
          stretchEl.style.cssText = "margin-top: 0.45rem; font-size: 0.8rem; color: var(--accent-cyan); line-height: 1.45;";
          stretchEl.textContent = `🧘 Gợi ý giãn cơ: ${stretchTip}`;
          inspector.appendChild(stretchEl);
        }
      }
      anatomyCard.appendChild(inspector);
    }

    layout.appendChild(anatomyCard);

    // RIGHT COLUMN: Filter Controls + Recovery Matrix Cards
    const matrixWrap = doc.createElement("div");
    matrixWrap.className = "mh-matrix-wrap";

    const filterBar = doc.createElement("div");
    filterBar.className = "mh-filter-bar";
    const filterDefs = [
      { id: "all", label: `Tất cả (${muscles.length})` },
      { id: "large", label: `Cơ lớn · 48h (${muscles.filter((m) => m.size_group === "large").length})` },
      { id: "small", label: `Cơ nhỏ & Core · 24h (${muscles.filter((m) => m.size_group === "small").length})` },
    ];
    for (const f of filterDefs) {
      const btn = doc.createElement("button");
      btn.type = "button";
      btn.className = `btn btn-sm ${filterGroup === f.id ? "btn-primary" : "btn-outline"} mh-filter-btn`;
      btn.textContent = f.label;
      btn.addEventListener("click", () => {
        filterGroup = f.id;
        renderSection(Date.now());
      });
      filterBar.appendChild(btn);
    }
    matrixWrap.appendChild(filterBar);

    const visibleMuscles = filterGroup === "all"
      ? muscles
      : muscles.filter((m) => m.size_group === filterGroup);

    const grid = doc.createElement("div");
    grid.className = "mh-cards-grid";

    for (const m of visibleMuscles) {
      const mInjured = isInjuredMuscle(m);
      const card = doc.createElement("button");
      card.type = "button";
      card.className = `heatmap-card mh-muscle-card${m.muscle_key === selectedKey ? " is-selected" : ""}${mInjured ? " is-injured" : ""}`;
      card.setAttribute("data-muscle-card", m.muscle_key);

      const top = doc.createElement("div");
      top.className = "heatmap-header";

      const titleGroup = doc.createElement("div");
      titleGroup.className = "mh-card-title-group";
      const nameEl = doc.createElement("span");
      nameEl.className = "heatmap-title";
      nameEl.textContent = m.name;
      const cycleEl = doc.createElement("span");
      cycleEl.className = "mh-card-cycle";
      cycleEl.textContent = mInjured
        ? "Bảo vệ khớp"
        : (m.size_group === "large" ? "Cơ lớn · 48h" : "Cơ nhỏ · 24h");
      titleGroup.appendChild(nameEl);
      titleGroup.appendChild(cycleEl);

      const pctEl = doc.createElement("span");
      pctEl.className = "heatmap-pct";
      pctEl.style.color = m.color;
      pctEl.textContent = mInjured ? "🛡️ Khóa" : `${m.recovery_pct}%`;

      top.appendChild(titleGroup);
      top.appendChild(pctEl);

      const barBg = doc.createElement("div");
      barBg.className = "progress-bar-bg";
      const barFill = doc.createElement("div");
      barFill.className = `progress-bar-fill${mInjured ? " is-injured-bar" : ""}`;
      barFill.style.width = mInjured ? "100%" : `${m.recovery_pct}%`;
      barFill.style.background = m.color;
      barBg.appendChild(barFill);

      const foot = doc.createElement("div");
      foot.className = "heatmap-footer";
      const statusEl = doc.createElement("span");
      statusEl.style.fontWeight = "600";
      statusEl.style.color = m.color;
      statusEl.textContent = m.status;
      const cdEl = doc.createElement("span");
      cdEl.className = "mh-card-countdown";
      cdEl.textContent = m.countdown_text;
      foot.appendChild(statusEl);
      foot.appendChild(cdEl);

      card.appendChild(top);
      card.appendChild(barBg);
      card.appendChild(foot);

      card.addEventListener("click", () => {
        selectedKey = m.muscle_key;
        renderSection(Date.now());
      });

      grid.appendChild(card);
    }
    matrixWrap.appendChild(grid);
    layout.appendChild(matrixWrap);
    rootEl.appendChild(layout);

    // Recommendation Summary Strip
    if (heatmapData?.recommendation) {
      const recBanner = doc.createElement("div");
      recBanner.className = "ai-reason-box mh-rec-banner";
      recBanner.textContent = `💡 Khuyến nghị sinh lý: ${heatmapData.recommendation}`;
      rootEl.appendChild(recBanner);
    }

    // Ready vs Rest boxes
    const recGrid = doc.createElement("div");
    recGrid.className = "mh-rec-grid";

    const readyCard = doc.createElement("div");
    readyCard.className = "fitsense-card mh-rec-card is-ready";
    const readyTitle = doc.createElement("h5");
    readyTitle.className = "mh-rec-title is-ready";
    readyTitle.textContent = "✅ Nhóm cơ đã sẵn sàng (≥85%) — NÊN TẬP HÔM NAY:";
    const readyPills = doc.createElement("div");
    readyPills.className = "mh-pill-row";
    if (readyMuscles.length > 0) {
      for (const m of readyMuscles) {
        const pill = doc.createElement("span");
        pill.className = "muscle-pill mh-pill-ready";
        pill.textContent = `${m.short_name || m.name} (${m.recovery_pct}%)`;
        readyPills.appendChild(pill);
      }
    } else {
      const empty = doc.createElement("span");
      empty.className = "mh-empty-note";
      empty.textContent = "Chưa có nhóm cơ nào đạt ≥85%. Hãy ưu tiên ngày nghỉ chủ động!";
      readyPills.appendChild(empty);
    }
    readyCard.appendChild(readyTitle);
    readyCard.appendChild(readyPills);

    const restCard = doc.createElement("div");
    restCard.className = "fitsense-card mh-rec-card is-rest";
    const restTitle = doc.createElement("h5");
    restTitle.className = "mh-rec-title is-rest";
    restTitle.textContent = injuredMuscles.length > 0
      ? "⚠️ Nhóm cơ đang bảo vệ chấn thương / cần nghỉ:"
      : "⚠️ Nhóm cơ đang hồi phục / mỏi (<85%) — CẦN NGHỈ:";
    const restPills = doc.createElement("div");
    restPills.className = "mh-pill-row";
    if (needRestMuscles.length > 0) {
      for (const m of needRestMuscles) {
        const pill = doc.createElement("span");
        if (isInjuredMuscle(m)) {
          pill.className = "muscle-pill mh-pill-injured";
          pill.textContent = `🛡️ ${m.short_name || m.name} · ${m.status} (${m.countdown_text})`;
        } else {
          pill.className = `muscle-pill ${m.recovery_pct < 50 ? "mh-pill-fatigued" : "mh-pill-recovering"}`;
          pill.textContent = `${m.short_name || m.name} · ${m.countdown_text}`;
        }
        restPills.appendChild(pill);
      }
    } else {
      const empty = doc.createElement("span");
      empty.className = "mh-empty-note";
      empty.textContent = "Tất cả 10 nhóm cơ đều đã phục hồi sẵn sàng!";
      restPills.appendChild(empty);
    }
    restCard.appendChild(restTitle);
    restCard.appendChild(restPills);

    recGrid.appendChild(readyCard);
    recGrid.appendChild(restCard);
    rootEl.appendChild(recGrid);
  };

  renderSection(syncedAtMs);

  // Live minute-by-minute countdown tick (only while any muscle is recovering and mounted)
  if (!options.disableTimer && rawMuscles.some((m) => (m.remaining_seconds || 0) > 0)) {
    _countdownTimerId = setInterval(() => {
      if (typeof document !== "undefined" && !document.body.contains(rootEl)) {
        cleanupMuscleHeatmapTimer();
        return;
      }
      renderSection(Date.now());
    }, 60000);
  }

  return { refresh: () => renderSection(Date.now()) };
}