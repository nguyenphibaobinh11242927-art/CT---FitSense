/**
 * FitSense Orbital Pulse Animated Space Background
 * Renders 3D-tilted gyro rings, twinkling starfield, shooting stars,
 * rising kinetic sparks, and cosmic ECG heartbeat waves.
 */

const LIGHT_PALETTE = {
  isLight: true,
  bgTop: "#f8fafc",
  bgMid: "#fdf2f8",
  bgBot: "#eef6ff",
  cyan: "2, 132, 199",
  purple: "236, 72, 153", // Cosmic Pink
  sky: "2, 132, 199",
  indigo: "245, 158, 11", // Warm Solar Gold
  amber: "217, 119, 6",
  starCore: "71, 85, 105",
  nebulaAlphas: [0.13, 0.11, 0.10],
  nebulaKeys: ["purple", "indigo", "cyan"],
  ringCore: "purple",
  ringTones: ["cyan", "purple", "amber"],
  secondaryTone: "purple",
  wavePrimary: "purple",
  waveHarmonic: "cyan",
  shootFrom: "purple",
  shootMid: "indigo",
  sparkTones: ["purple", "amber", "cyan"],
};

const DARK_PALETTE = {
  isLight: false,
  bgTop: "#050811",
  bgMid: "#070a13",
  bgBot: "#0d1527",
  cyan: "56, 189, 248",
  purple: "129, 140, 248",
  sky: "96, 165, 250",
  starSky: "147, 197, 253",
  indigo: "99, 102, 241",
  amber: "245, 158, 11",
  starCore: "248, 250, 252",
  nebulaAlphas: [0.17, 0.15, 0.12],
  nebulaKeys: ["cyan", "purple", "indigo"],
  ringCore: "cyan",
  ringTones: ["cyan", "purple", "sky"],
  secondaryTone: "purple",
  wavePrimary: "cyan",
  waveHarmonic: "purple",
  shootFrom: "cyan",
  shootMid: "purple",
  sparkTones: ["cyan", "purple", "amber"],
};

function createPrng(initialSeed) {
  let seed = initialSeed;
  return () => {
    seed = (seed * 1664525 + 1013904223) % 4294967296;
    return seed / 4294967296;
  };
}

export const SpaceBg = {
  canvas: null,
  ctx: null,
  width: 1280,
  height: 720,
  dpr: 1,
  rafId: null,
  lastTs: 0,
  lastDrawTs: 0,
  elapsed: 0,
  reduceMotion: false,
  pausedByView: false,
  stars: [],
  sparks: [],
  shootingStars: [],
  nextShootAt: 1.8,
  pointer: { targetX: 0, targetY: 0, curX: 0, curY: 0 },
  _handlers: null,
  _motionQuery: null,

  init() {
    this.canvas = document.getElementById("space-bg-canvas");
    if (!this.canvas) return;
    this.ctx = this.canvas.getContext("2d");
    if (!this.ctx) return;

    // Clean up prior listeners if re-initialized
    this.destroy();
    globalThis.__FitSenseSpaceBg = this;

    const rand = createPrng(4219);
    this.stars = Array.from({ length: 110 }, (_, i) => {
      const layer = i % 3;
      const pick = rand();
      let tint = "core";
      if (pick > 0.72) tint = "primary";
      else if (pick > 0.52) tint = "secondary";
      else if (pick > 0.36) tint = "accent";
      return {
        x: rand(),
        y: rand(),
        r: (0.7 + rand() * 1.15) * (1 + layer * 0.35),
        depth: 0.35 + layer * 0.45,
        phase: rand() * Math.PI * 2,
        speed: 0.8 + rand() * 1.7,
        tint,
      };
    });

    this.sparks = Array.from({ length: 34 }, () => {
      const pick = rand();
      const toneIdx = pick > 0.6 ? 0 : pick > 0.25 ? 1 : 2;
      return {
        x: rand(),
        y: rand(),
        vy: 0.025 + rand() * 0.055,
        vx: (rand() - 0.5) * 0.014,
        r: 1.1 + rand() * 1.8,
        phase: rand() * Math.PI * 2,
        toneIdx,
      };
    });

    this.shootingStars = [];
    this.nextShootAt = 1.8;

    this._motionQuery = window.matchMedia("(prefers-reduced-motion: reduce)");
    this.reduceMotion = this._motionQuery.matches;

    const onMotionChange = (e) => {
      this.reduceMotion = e.matches;
      if (this.reduceMotion || this.pausedByView) {
        this.stopLoop();
        this.drawFrame(this.elapsed);
      } else {
        this.startLoop();
      }
    };

    const onResize = () => this.resize();
    const onPointerMove = (e) => {
      if (this.pausedByView) return;
      this.pointer.targetX = (e.clientX / Math.max(1, window.innerWidth) - 0.5) * 2;
      this.pointer.targetY = (e.clientY / Math.max(1, window.innerHeight) - 0.5) * 2;
    };
    const onPointerReset = () => {
      this.pointer.targetX = 0;
      this.pointer.targetY = 0;
    };
    const onMouseOut = (e) => {
      if (!e.relatedTarget) onPointerReset();
    };
    const onVisibility = () => {
      if (document.hidden || this.pausedByView) this.stopLoop();
      else this.startLoop();
    };

    this._motionQuery.addEventListener("change", onMotionChange);
    window.addEventListener("resize", onResize);
    window.addEventListener("pointermove", onPointerMove, { passive: true });
    window.addEventListener("blur", onPointerReset);
    document.addEventListener("mouseout", onMouseOut);
    document.addEventListener("visibilitychange", onVisibility);

    this._handlers = {
      onMotionChange,
      onResize,
      onPointerMove,
      onPointerReset,
      onMouseOut,
      onVisibility,
    };

    this.resize();
    this.startLoop();
  },

  syncTheme() {
    if (!this.ctx) return;
    this.drawFrame(this.elapsed);
  },

  destroy() {
    this.stopLoop();
    if (this._handlers) {
      if (this._motionQuery) {
        this._motionQuery.removeEventListener("change", this._handlers.onMotionChange);
      }
      window.removeEventListener("resize", this._handlers.onResize);
      window.removeEventListener("pointermove", this._handlers.onPointerMove);
      window.removeEventListener("blur", this._handlers.onPointerReset);
      document.removeEventListener("mouseout", this._handlers.onMouseOut);
      document.removeEventListener("visibilitychange", this._handlers.onVisibility);
      this._handlers = null;
    }
  },

  getPalette() {
    const isLight = document.documentElement.getAttribute("data-theme") === "light";
    return isLight ? LIGHT_PALETTE : DARK_PALETTE;
  },

  resize() {
    if (!this.canvas || !this.ctx) return;
    this.width = Math.max(320, window.innerWidth || 1280);
    this.height = Math.max(320, window.innerHeight || 720);
    this.dpr = 1;
    this.canvas.width = Math.round(this.width * this.dpr);
    this.canvas.height = Math.round(this.height * this.dpr);
    this.ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    if (!this.pausedByView) this.drawFrame(this.elapsed);
  },

  setPaused(paused) {
    this.pausedByView = Boolean(paused);
    if (this.canvas) {
      this.canvas.style.visibility = this.pausedByView ? "hidden" : "visible";
    }
    if (this.pausedByView) {
      this.stopLoop();
    } else if (!document.hidden) {
      this.drawFrame(this.elapsed);
      if (!this.reduceMotion) this.startLoop();
    }
  },

  startLoop() {
    if (this.rafId !== null || !this.ctx || this.pausedByView) return;
    this.lastTs = performance.now();
    this.lastDrawTs = 0;
    if (this.reduceMotion) {
      this.drawFrame(this.elapsed);
      return;
    }
    const FRAME_INTERVAL_MS = 1000 / 24;
    const tick = (now) => {
      if (this.lastDrawTs === 0 || now - this.lastDrawTs >= FRAME_INTERVAL_MS) {
        const dt = Math.min(0.08, Math.max(0, (now - this.lastTs) / 1000));
        this.lastTs = now;
        this.lastDrawTs = now;
        this.elapsed += dt;

        for (const st of this.shootingStars) {
          st.x += st.vx * dt;
          st.y += st.vy * dt;
          st.life += dt;
        }

        this.drawFrame(this.elapsed);
      }
      if (!document.hidden && !this.reduceMotion && !this.pausedByView) {
        this.rafId = requestAnimationFrame(tick);
      } else {
        this.rafId = null;
      }
    };
    this.rafId = requestAnimationFrame(tick);
  },

  stopLoop() {
    if (this.rafId !== null) {
      cancelAnimationFrame(this.rafId);
      this.rafId = null;
    }
  },

  drawFrame(t) {
    const ctx = this.ctx;
    if (!ctx) return;

    const pal = this.getPalette();
    const w = this.width;
    const h = this.height;
    this.pointer.curX += (this.pointer.targetX - this.pointer.curX) * 0.08;
    this.pointer.curY += (this.pointer.targetY - this.pointer.curY) * 0.08;
    const px = this.pointer.curX;
    const py = this.pointer.curY;

    // 1. Deep cosmic backdrop gradient
    const bgGrad = ctx.createLinearGradient(0, 0, w * 0.35, h);
    bgGrad.addColorStop(0, pal.bgTop);
    bgGrad.addColorStop(0.55, pal.bgMid);
    bgGrad.addColorStop(1, pal.bgBot);
    ctx.fillStyle = bgGrad;
    ctx.fillRect(0, 0, w, h);

    // 2. Three drifting nebula clouds
    const maxDim = Math.max(w, h);
    const nebulaConfigs = [
      { cx: w * (0.18 + Math.sin(t * 0.14) * 0.03) + px * 12, cy: h * (0.24 + Math.cos(t * 0.11) * 0.03) + py * 10, r: maxDim * 0.45 },
      { cx: w * (0.82 + Math.cos(t * 0.12) * 0.03) + px * 16, cy: h * (0.76 + Math.sin(t * 0.15) * 0.03) + py * 12, r: maxDim * 0.42 },
      { cx: w * (0.52 + Math.sin(t * 0.09 + 1.5) * 0.04) + px * 10, cy: h * (0.48 + Math.cos(t * 0.1 + 0.8) * 0.04) + py * 8, r: maxDim * 0.38 },
    ];
    nebulaConfigs.forEach((nb, idx) => {
      const rgb = pal[pal.nebulaKeys[idx]];
      const alpha = pal.nebulaAlphas[idx];
      const g = ctx.createRadialGradient(nb.cx, nb.cy, 0, nb.cx, nb.cy, nb.r);
      g.addColorStop(0, `rgba(${rgb}, ${alpha})`);
      g.addColorStop(0.55, `rgba(${rgb}, ${alpha * 0.35})`);
      g.addColorStop(1, `rgba(${rgb}, 0)`);
      ctx.fillStyle = g;
      ctx.fillRect(0, 0, w, h);
    });

    // 3. Multi-depth twinkling starfield
    for (const s of this.stars) {
      const driftX = (s.x + t * 0.0022 * s.depth) % 1;
      const sx = driftX * w + px * s.depth * 14;
      const sy = s.y * h + py * s.depth * 10;
      const twinkle = 0.45 + 0.55 * Math.sin(t * s.speed + s.phase);
      let rgb = pal.starCore;
      if (s.tint === "primary") rgb = pal.cyan;
      else if (s.tint === "secondary") rgb = pal.purple;
      else if (s.tint === "accent") rgb = pal.isLight ? pal.amber : pal.starSky;

      const alpha = (pal.isLight ? 0.36 : 0.72) * twinkle;
      ctx.fillStyle = `rgba(${rgb}, ${alpha})`;
      ctx.beginPath();
      ctx.arc(sx, sy, s.r, 0, Math.PI * 2);
      ctx.fill();

      if (s.r > 1.75 && twinkle > 0.75) {
        ctx.fillStyle = `rgba(${rgb}, ${alpha * 0.25})`;
        ctx.beginPath();
        ctx.arc(sx, sy, s.r * 2.7, 0, Math.PI * 2);
        ctx.fill();
      }
    }

    // 4. Periodic diagonal shooting stars
    if (!this.reduceMotion && t >= this.nextShootAt) {
      this.nextShootAt = t + 3.4 + (t % 2.2);
      this.shootingStars.push({
        x: w * (0.25 + ((t * 0.37) % 0.6)),
        y: h * (0.06 + ((t * 0.19) % 0.28)),
        vx: -280 - ((t * 40) % 90),
        vy: 130 + ((t * 25) % 45),
        life: 0,
        maxLife: 0.78,
      });
    }

    for (let i = this.shootingStars.length - 1; i >= 0; i--) {
      const st = this.shootingStars[i];
      const p = st.life / st.maxLife;
      const fade = Math.sin(Math.min(1, p) * Math.PI);
      const tx = st.x - st.vx * 0.14;
      const ty = st.y - st.vy * 0.14;

      const grad = ctx.createLinearGradient(st.x, st.y, tx, ty);
      grad.addColorStop(0, `rgba(${pal[pal.shootFrom]}, ${0.88 * fade})`);
      grad.addColorStop(0.5, `rgba(${pal[pal.shootMid]}, ${0.42 * fade})`);
      grad.addColorStop(1, `rgba(${pal[pal.shootFrom]}, 0)`);

      ctx.strokeStyle = grad;
      ctx.lineWidth = 2;
      ctx.lineCap = "round";
      ctx.beginPath();
      ctx.moveTo(st.x, st.y);
      ctx.lineTo(tx, ty);
      ctx.stroke();

      if (p >= 1) this.shootingStars.splice(i, 1);
    }

    // 5. Primary 3D-tilted Gyro Rings + Secondary Orbital Ring
    const gx = w * 0.74 + px * 16;
    const gy = h * 0.42 + py * 12;
    const baseR = Math.min(w, h) * 0.29;
    const coreRgb = pal[pal.ringCore];

    const coreGlow = ctx.createRadialGradient(gx, gy, 0, gx, gy, baseR * 0.72);
    coreGlow.addColorStop(0, `rgba(${coreRgb}, ${pal.isLight ? 0.16 : 0.24})`);
    coreGlow.addColorStop(1, `rgba(${coreRgb}, 0)`);
    ctx.fillStyle = coreGlow;
    ctx.beginPath();
    ctx.arc(gx, gy, baseR * 0.72, 0, Math.PI * 2);
    ctx.fill();

    this.drawGyroRing(gx, gy, baseR, baseR * 0.36, -0.35 + Math.sin(t * 0.4) * 0.06, 0.85, t, pal[pal.ringTones[0]], 2, pal);
    this.drawGyroRing(gx, gy, baseR * 0.84, baseR * 0.32, 0.55 + Math.cos(t * 0.35) * 0.06, -1.08, t, pal[pal.ringTones[1]], 1, pal);
    this.drawGyroRing(gx, gy, baseR * 1.12, baseR * 0.42, 0.12, 0.52, t, pal[pal.ringTones[2]], 1, pal);

    this.drawGyroRing(
      w * 0.18 + px * 12,
      h * 0.68 + py * 8,
      baseR * 0.55,
      baseR * 0.22,
      -0.25,
      1.0,
      t,
      pal[pal.secondaryTone],
      1,
      pal
    );

    // 6. Rising kinetic sparks
    for (const sp of this.sparks) {
      const yPos = ((sp.y - t * sp.vy) % 1 + 1) % 1;
      const xPos = (sp.x + Math.sin(t * 1.2 + sp.phase) * 0.02 + t * sp.vx + 1) % 1;
      const fade = Math.sin(yPos * Math.PI);
      const rgb = pal[pal.sparkTones[sp.toneIdx]];
      ctx.fillStyle = `rgba(${rgb}, ${(pal.isLight ? 0.48 : 0.52) * fade})`;
      ctx.beginPath();
      ctx.arc(xPos * w, yPos * h, sp.r, 0, Math.PI * 2);
      ctx.fill();
    }

    // 7. Cosmic Heartbeat / ECG Pulse Wave along lower horizon
    const waveY = h * 0.82 + py * 6;
    this.drawPulseWave(waveY, t, pal[pal.wavePrimary], 0, 1, 2, pal.isLight);
    this.drawPulseWave(waveY, t, pal[pal.waveHarmonic], 0.12, 0.7, 1.3, pal.isLight);
  },

  drawGyroRing(cx, cy, rx, ry, tilt, speed, t, rgb, orbs, pal) {
    const ctx = this.ctx;
    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(tilt);

    ctx.strokeStyle = `rgba(${rgb}, ${pal.isLight ? 0.24 : 0.3})`;
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.ellipse(0, 0, rx, ry, 0, 0, Math.PI * 2);
    ctx.stroke();

    const arcStart = t * speed;
    ctx.strokeStyle = `rgba(${rgb}, ${pal.isLight ? 0.72 : 0.82})`;
    ctx.lineWidth = 2.6;
    ctx.beginPath();
    ctx.ellipse(0, 0, rx, ry, 0, arcStart, arcStart + 1.15);
    ctx.stroke();

    for (let k = 0; k < orbs; k++) {
      const theta = arcStart + (k * Math.PI * 2) / orbs;
      for (let s = 5; s >= 1; s--) {
        const a = theta - s * 0.08 * Math.sign(speed);
        const tx = Math.cos(a) * rx;
        const ty = Math.sin(a) * ry;
        ctx.fillStyle = `rgba(${rgb}, ${(6 - s) * 0.09})`;
        ctx.beginPath();
        ctx.arc(tx, ty, 3.2 - s * 0.4, 0, Math.PI * 2);
        ctx.fill();
      }

      const ox = Math.cos(theta) * rx;
      const oy = Math.sin(theta) * ry;
      const og = ctx.createRadialGradient(ox, oy, 0, ox, oy, 11);
      og.addColorStop(0, `rgba(${rgb}, 0.82)`);
      og.addColorStop(1, `rgba(${rgb}, 0)`);
      ctx.fillStyle = og;
      ctx.beginPath();
      ctx.arc(ox, oy, 11, 0, Math.PI * 2);
      ctx.fill();

      ctx.fillStyle = pal.isLight ? `rgb(${rgb})` : "#ffffff";
      ctx.beginPath();
      ctx.arc(ox, oy, 2.5, 0, Math.PI * 2);
      ctx.fill();
    }

    ctx.restore();
  },

  drawPulseWave(waveY, t, rgb, phaseShift, ampScale, lineW, isLight) {
    const ctx = this.ctx;
    const w = this.width;
    ctx.strokeStyle = `rgba(${rgb}, ${isLight ? 0.52 : 0.72})`;
    ctx.lineWidth = lineW;
    ctx.beginPath();

    for (let x = 0; x <= w; x += 4) {
      const nx = (x / w) * 3.2 - t * 0.65 + phaseShift;
      const cycle = ((nx % 1) + 1) % 1;
      let spike = 0;
      if (cycle > 0.42 && cycle < 0.48) {
        spike = -Math.sin(((cycle - 0.42) / 0.06) * Math.PI) * 10;
      } else if (cycle >= 0.48 && cycle < 0.54) {
        spike = Math.sin(((cycle - 0.48) / 0.06) * Math.PI) * 28;
      } else if (cycle >= 0.54 && cycle < 0.61) {
        spike = -Math.sin(((cycle - 0.54) / 0.07) * Math.PI) * 14;
      }
      const flow = Math.sin(x * 0.018 + t * 2.0 + phaseShift) * 4;
      const y = waveY + (spike + flow) * ampScale;
      if (x === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }

    ctx.stroke();
  },
};
