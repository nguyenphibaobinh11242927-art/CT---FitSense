import test from "node:test";
import assert from "node:assert/strict";

import {
  RECOVERY_COLORS,
  classifyRecoveryTier,
  formatCountdown,
  computeLiveMuscleState,
  createAnatomicalHeatmapSvg,
  mountMuscleHeatmapSection,
  cleanupMuscleHeatmapTimer,
} from "../frontend/js/components/muscle_heatmap.js";

function createMockDom() {
  class MockNode {
    constructor(tag, ns = null) {
      this.tagName = ns ? tag : tag.toUpperCase();
      this.ns = ns;
      this.className = "";
      this.style = {};
      this.attributes = new Map();
      this.children = [];
      this.listeners = new Map();
      this._textContent = "";
      this._innerHTML = "";
      this.innerHTMLWriteCount = 0;
    }

    get textContent() {
      return this._textContent;
    }

    set textContent(v) {
      this._textContent = String(v);
    }

    get innerHTML() {
      return this._innerHTML;
    }

    set innerHTML(v) {
      this.innerHTMLWriteCount += 1;
      this._innerHTML = String(v);
      if (v === "") this.children = [];
    }

    setAttribute(k, v) {
      this.attributes.set(k, String(v));
      if (k === "class") this.className = String(v);
    }

    getAttribute(k) {
      return this.attributes.get(k) ?? null;
    }

    appendChild(child) {
      this.children.push(child);
      return child;
    }

    addEventListener(ev, fn) {
      if (!this.listeners.has(ev)) this.listeners.set(ev, []);
      this.listeners.get(ev).push(fn);
    }

    trigger(ev, payload = {}) {
      for (const fn of this.listeners.get(ev) || []) fn(payload);
    }

    findAll(pred, out = []) {
      if (pred(this)) out.push(this);
      for (const c of this.children) c.findAll(pred, out);
      return out;
    }
  }

  return {
    createElement(tag) {
      return new MockNode(tag, null);
    },
    createElementNS(ns, tag) {
      return new MockNode(tag, ns);
    },
  };
}

test("classifyRecoveryTier and formatCountdown match CT 48h/24h recovery tiers", () => {
  assert.deepEqual(classifyRecoveryTier(0), {
    tier: "fatigued",
    status: "Mỏi cơ / Cần nghỉ",
    color: RECOVERY_COLORS.fatigued,
  });
  assert.deepEqual(classifyRecoveryTier(49), {
    tier: "fatigued",
    status: "Mỏi cơ / Cần nghỉ",
    color: RECOVERY_COLORS.fatigued,
  });
  assert.deepEqual(classifyRecoveryTier(50), {
    tier: "recovering",
    status: "Đang hồi phục",
    color: RECOVERY_COLORS.recovering,
  });
  assert.deepEqual(classifyRecoveryTier(84), {
    tier: "recovering",
    status: "Đang hồi phục",
    color: RECOVERY_COLORS.recovering,
  });
  assert.deepEqual(classifyRecoveryTier(85), {
    tier: "ready",
    status: "Sẵn sàng tập",
    color: RECOVERY_COLORS.ready,
  });
  assert.equal(formatCountdown(0), "Đã phục hồi 100%");
  assert.equal(formatCountdown(30), "Còn < 1p");
  assert.equal(formatCountdown(3600 * 48), "Còn 48h");
  assert.equal(formatCountdown(3600 * 23 + 1800), "Còn 23h 30p");
});

test("computeLiveMuscleState ticks countdown and upgrades color tier dynamically", () => {
  const t0 = 1_700_000_000_000;
  const largeMuscle = {
    muscle_key: "quads",
    name: "Đùi trước (Quads)",
    size_group: "large",
    recovery_hours_needed: 48,
    recovery_pct: 0,
    remaining_seconds: 48 * 3600,
  };

  // At t0 -> 0% Red
  const s0 = computeLiveMuscleState(largeMuscle, t0, t0);
  assert.equal(s0.recovery_pct, 0);
  assert.equal(s0.color, RECOVERY_COLORS.fatigued);
  assert.equal(s0.countdown_text, "Còn 48h");

  // After 24h -> 50% Amber
  const s24 = computeLiveMuscleState(largeMuscle, t0, t0 + 24 * 3600 * 1000);
  assert.equal(s24.recovery_pct, 50);
  assert.equal(s24.color, RECOVERY_COLORS.recovering);
  assert.equal(s24.countdown_text, "Còn 24h");

  // After 48h -> 100% Ready Emerald
  const s48 = computeLiveMuscleState(largeMuscle, t0, t0 + 48 * 3600 * 1000);
  assert.equal(s48.recovery_pct, 100);
  assert.equal(s48.color, RECOVERY_COLORS.ready);
  assert.equal(s48.countdown_text, "Đã phục hồi 100%");
});

test("computeLiveMuscleState handles partial consolidated active_loads and soreness max", () => {
  const t0 = 1_700_000_000_000;
  // 5 push-ups -> 11.11% fatigue -> remaining_seconds = 19200s (~5h 20m) on 48h chest
  const partialChest = {
    muscle_key: "chest",
    name: "Ngực (Chest)",
    size_group: "large",
    recovery_hours_needed: 48,
    active_loads: [
      { kind: "workout", remaining_seconds: 19200, recovery_hours: 48 },
      { kind: "soreness", remaining_seconds: 9600, recovery_hours: 48 },
    ],
  };

  const at0 = computeLiveMuscleState(partialChest, t0, t0);
  assert.equal(at0.recovery_pct, 89);
  assert.equal(at0.tier, "ready");
  assert.equal(at0.countdown_text, "Còn 5h 20p");

  // Halfway through 19200s -> 9600s left -> 94%
  const mid = computeLiveMuscleState(partialChest, t0, t0 + 9600 * 1000);
  assert.equal(mid.recovery_pct, 94);
  assert.equal(mid.countdown_text, "Còn 2h 40p");

  const done = computeLiveMuscleState(partialChest, t0, t0 + 19200 * 1000);
  assert.equal(done.recovery_pct, 100);
  assert.equal(done.countdown_text, "Đã phục hồi 100%");
});

test("createAnatomicalHeatmapSvg renders all 10 muscles with dynamic colors and click selection", () => {
  const doc = createMockDom();
  const selected = [];
  const muscles = [
    { muscle_key: "chest", name: "Ngực", recovery_pct: 20, recovery_hours_needed: 48, countdown_text: "Còn 38h", tier: "fatigued", color: RECOVERY_COLORS.fatigued },
    { muscle_key: "core", name: "Bụng & Core", recovery_pct: 60, recovery_hours_needed: 24, countdown_text: "Còn 9h 36p", tier: "recovering", color: RECOVERY_COLORS.recovering },
  ];

  const svg = createAnatomicalHeatmapSvg(muscles, {
    document: doc,
    selectedKey: "chest",
    onSelect: (k) => selected.push(k),
  });
  assert.equal(svg.tagName, "svg");
  const regions = svg.findAll((n) => n.getAttribute("data-muscle") !== null);
  const keys = new Set(regions.map((n) => n.getAttribute("data-muscle")));
  for (const key of ["chest", "back", "quads", "hamstrings", "glutes", "shoulders", "biceps", "triceps", "core", "calves"]) {
    assert.ok(keys.has(key), `Missing anatomical region: ${key}`);
  }

  const chestRegion = regions.find((n) => n.getAttribute("data-muscle") === "chest");
  assert.equal(chestRegion.getAttribute("fill"), RECOVERY_COLORS.fatigued);
  assert.ok(chestRegion.className.includes("is-selected"));
  chestRegion.trigger("click");
  assert.deepEqual(selected, ["chest"]);
});

test("mountMuscleHeatmapSection renders XSS-safely and updates inspector on card click", () => {
  const doc = createMockDom();
  const root = doc.createElement("div");
  const xss = '<img src=x onerror="alert(1)">';

  const heatmapData = {
    muscles: [
      {
        muscle_key: "quads",
        name: "Đùi trước (Quads)",
        short_name: "Đùi trước",
        size_group: "large",
        recovery_hours_needed: 48,
        recovery_pct: 25,
        remaining_seconds: 36 * 3600,
        last_exercise: xss,
        last_trained_at: "2026-12-05T02:00:00",
      },
      {
        muscle_key: "core",
        name: "Bụng & Core",
        short_name: "Bụng & Core",
        size_group: "small",
        recovery_hours_needed: 24,
        recovery_pct: 100,
        remaining_seconds: 0,
        last_exercise: null,
      },
    ],
    recommendation: xss,
  };

  mountMuscleHeatmapSection(root, heatmapData, { document: doc, disableTimer: true, nowMs: 1_700_000_000_000 });

  // No untrusted string ever injected via innerHTML
  const inspectorFoot = root.findAll((n) => n.className === "mh-inspector-foot")[0];
  assert.ok(inspectorFoot.textContent.includes(xss));
  assert.equal(inspectorFoot.innerHTMLWriteCount, 0);

  // Clicking "core" card updates selected muscle inspector to Bụng & Core
  const coreCard = root.findAll((n) => n.getAttribute("data-muscle-card") === "core")[0];
  assert.ok(coreCard);
  coreCard.trigger("click");

  const updatedName = root.findAll((n) => n.className === "mh-inspector-name")[0];
  assert.equal(updatedName.textContent, "Bụng & Core");
  cleanupMuscleHeatmapTimer();
});

test("injured muscles stay gray protected across live ticks and never appear in ready pills", () => {
  const t0 = 1_700_000_000_000;
  const injuredShoulder = {
    muscle_key: "shoulders",
    name: "Vai (Shoulders)",
    short_name: "Vai",
    size_group: "small",
    recovery_hours_needed: 24,
    recovery_pct: 0,
    remaining_seconds: 0,
    countdown_text: "Đang bảo vệ",
    tier: "injured",
    status: "Chấn thương",
    color: RECOVERY_COLORS.injured,
    is_injured: true,
    injury_reasons: ["Khớp vai"],
    active_loads: [],
  };

  // Even 72h later, injured muscle remains gray protected (never auto-recovers to 100%)
  const later = computeLiveMuscleState(injuredShoulder, t0, t0 + 72 * 3600 * 1000);
  assert.equal(later.tier, "injured");
  assert.equal(later.color, RECOVERY_COLORS.injured);
  assert.equal(later.recovery_pct, 0);
  assert.equal(later.countdown_text, "Đang bảo vệ");

  const doc = createMockDom();
  const root = doc.createElement("div");
  mountMuscleHeatmapSection(
    root,
    {
      muscles: [
        injuredShoulder,
        {
          muscle_key: "core",
          name: "Bụng & Core",
          short_name: "Bụng & Core",
          size_group: "small",
          recovery_hours_needed: 24,
          recovery_pct: 100,
          remaining_seconds: 0,
          is_injured: false,
          injury_reasons: [],
        },
      ],
      recommendation: "Vai đang ở trạng thái Chấn thương (Đang bảo vệ).",
    },
    { document: doc, disableTimer: true, nowMs: t0 },
  );

  const readyPills = root.findAll((n) => n.className.includes("mh-pill-ready"));
  assert.equal(readyPills.length, 1);
  assert.ok(!readyPills[0].textContent.includes("Vai"));

  const injuredPills = root.findAll((n) => n.className.includes("mh-pill-injured"));
  assert.equal(injuredPills.length, 1);
  assert.ok(injuredPills[0].textContent.includes("Vai"));

  const injuryNotes = root.findAll((n) => n.className === "mh-inspector-injury-note");
  assert.equal(injuryNotes.length, 1);
  cleanupMuscleHeatmapTimer();
});