/**
 * FitSense Progress, Evaluation & Muscle Recovery Heatmap View
 * Fully integrates Post-Workout Survey (RPE Borg Scale, Adaptive AI Deload/Overload),
 * Personal Records (PRs), Weekly Volume Chart, and 7-Muscle Heatmap Matrix.
 */

import { API } from "../api.js?v=3.0.4";
import { Store } from "../state.js?v=3.0.0";
import { Toast } from "../components/toast.js?v=3.0.2";
import { resolveDisplayStreak } from "../streak_storage.js?v=1.0.0";
import {
  cleanupMuscleHeatmapTimer,
  mountMuscleHeatmapSection,
} from "../components/muscle_heatmap.js?v=3.0.4";

function parseCompletionRate(value, fallback = 0) {
  if (value === null || value === undefined || value === "") return fallback;
  const num = Number(value);
  return Number.isFinite(num) ? Math.min(100, Math.max(0, num)) : fallback;
}

function formatCompletionRate(value) {
  const num = parseCompletionRate(value, 0);
  // Truncate to 1 decimal so values like 69.96% never display as 70% across Deload/Streak thresholds.
  const truncated = Math.floor((num + 1e-9) * 10) / 10;
  return Number.isInteger(truncated) ? String(truncated) : truncated.toFixed(1);
}

const PR_DISPLAY_LABELS = {
  "Standard Push-up": "Hít đất chuẩn",
};

function isTimedHistoryExercise(ex) {
  if (ex?.is_timed) return true;
  const text = `${ex?.id || ex?.exercise_id || ""} ${ex?.name || ex?.exercise_name || ""}`.toLowerCase();
  return /\b(plank|side_plank|wall_sit|stretch|jumping_jacks?|march_in_place|superman|hold)\b|giãn cơ|tĩnh/.test(text);
}

function getTimedSeconds(ex) {
  const dur = Number(ex?.duration_sec ?? ex?.duration_seconds ?? 0);
  if (dur > 0) return dur;
  const reps = Number(ex?.reps ?? 0);
  return reps > 0 ? reps : 0;
}

function formatSubExerciseVolume(ex) {
  if (isTimedHistoryExercise(ex)) {
    return `${getTimedSeconds(ex)}s`;
  }
  return `${ex?.reps ?? 0} reps`;
}

function formatSessionVolumeText(item) {
  if (Array.isArray(item?.exercises) && item.exercises.length > 0) {
    let repTotal = 0;
    let timedTotalSec = 0;
    for (const ex of item.exercises) {
      if (isTimedHistoryExercise(ex)) {
        timedTotalSec += getTimedSeconds(ex);
      } else {
        repTotal += Number(ex?.reps ?? 0) || 0;
      }
    }
    if (repTotal > 0 && timedTotalSec > 0) return `${repTotal} reps · ${timedTotalSec}s`;
    if (timedTotalSec > 0 && repTotal === 0) return `${timedTotalSec}s`;
    return `${item.reps ?? repTotal} reps`;
  }
  if (isTimedHistoryExercise(item)) {
    return `${getTimedSeconds(item)}s`;
  }
  return `${item?.reps ?? 0} reps`;
}

function formatSessionVolumeCell(item) {
  const text = formatSessionVolumeText(item);
  return text.replace(/(\d+)(s|\sreps)/g, "<strong>$1</strong>$2");
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

let plotlyLoadPromise = null;

export function loadPlotly() {
  const timeoutMs = 6000;
  if (globalThis.Plotly || globalThis.window?.Plotly) {
    return Promise.resolve(globalThis.Plotly || globalThis.window.Plotly);
  }
  if (plotlyLoadPromise) return plotlyLoadPromise;

  plotlyLoadPromise = new Promise((resolve, reject) => {
    let settled = false;
    let timer = null;
    const finish = (err, plotlyApi = null) => {
      if (settled) return;
      settled = true;
      if (timer !== null) clearTimeout(timer);
      if (err) {
        plotlyLoadPromise = null;
        reject(err);
      } else {
        resolve(plotlyApi);
      }
    };

    if (typeof setTimeout === "function") {
      timer = setTimeout(() => {
        finish(new Error("Timed out loading the Plotly chart library."));
      }, timeoutMs);
      timer?.unref?.();
    }

    const script = document.createElement("script");
    script.src = "https://cdn.plot.ly/plotly-2.35.2.min.js";
    script.async = true;
    script.onload = () => {
      const plotly = globalThis.Plotly || globalThis.window?.Plotly;
      if (plotly) finish(null, plotly);
      else finish(new Error("Plotly loaded without exposing its chart API."));
    };
    script.onerror = () => {
      finish(new Error("Could not load the Plotly chart library."));
    };
    document.head.appendChild(script);
  });
  return plotlyLoadPromise;
}

export const ProgressView = {
  evalMeta: null,
  latestEvaluation: null,
  selectedSessionId: null,
  evalScope: "session",
  selectedExerciseId: null,
  evalsBySession: {},
  timeframe: "week",
  lastRenderTime: 0,
  _plotlyRenderId: 0,
  _themeListenerBound: false,
  _lastAnalyticsData: null,

  resetState() {
    cleanupMuscleHeatmapTimer();
    this.latestEvaluation = null;
    this.selectedSessionId = null;
    this.evalScope = "session";
    this.selectedExerciseId = null;
    this.evalsBySession = {};
    this.lastRenderTime = 0;
    const container = document.getElementById("view-progress");
    if (container) container.innerHTML = "";
  },

  async render(forceRefresh = false) {
    const container = document.getElementById("view-progress");
    if (!container) return;

    if (!this._themeListenerBound && typeof document !== "undefined" && typeof document.addEventListener === "function") {
      this._themeListenerBound = true;
      document.addEventListener("fitsense:theme-changed", () => {
        const sec = document.getElementById("view-progress");
        if (sec?.classList.contains("active") && this._lastAnalyticsData) {
          this.renderPlotlyCharts(this._lastAnalyticsData);
        }
      });
    }

    const now = Date.now();
    if (!forceRefresh && container.children.length > 0 && (now - this.lastRenderTime < 30000)) {
      return;
    }

    try {
      const [heatmapData, historyData, apiStats, evalMetaData, evalsData, weekData, analyticsData] = await Promise.all([
        API.progress.heatmap(),
        API.progress.history(),
        API.progress.stats(),
        API.progress.evaluationMeta(),
        API.progress.evaluations(),
        API.planner.getWeek().catch(() => null),
        API.progress.analytics(this.timeframe).catch((err) => {
          console.warn("Analytics API failed, falling back gracefully:", err);
          return { __error: err.message || "Không thể tải dữ liệu biểu đồ." };
        }),
      ]);
      const statsData = resolveDisplayStreak(
        apiStats,
        Store.get("user")?.email,
      );
      this.lastRenderTime = Date.now();

      this.evalMeta = evalMetaData;
      const muscles = heatmapData.muscles || [];
      const history = historyData.history || [];
      const hasHistory = history.length > 0;
      const latestHistoryComp = hasHistory
        ? parseCompletionRate(history[0].completion_rate, 0)
        : 0;
      const evals = evalsData?.evaluations || [];
      this.evalsBySession = {};
      // EVALUATION_HISTORY is newest-first; keep the newest evaluation when building the map
      evals.forEach((ev) => {
        if (ev.session_id) {
          const key = (ev.scope === "exercise" && ev.exercise_id)
            ? `${ev.session_id}_${ev.exercise_id}`
            : ev.session_id;
          if (!this.evalsBySession[key]) {
            this.evalsBySession[key] = ev;
          }
        }
      });
      if (this.latestEvaluation && this.latestEvaluation.session_id && history.some((h) => h.id === this.latestEvaluation.session_id)) {
        const latestKey = (this.latestEvaluation.scope === "exercise" && this.latestEvaluation.exercise_id)
          ? `${this.latestEvaluation.session_id}_${this.latestEvaluation.exercise_id}`
          : this.latestEvaluation.session_id;
        this.evalsBySession[latestKey] = this.latestEvaluation;
      } else {
        this.latestEvaluation = null;
      }

      // Xác định buổi tập / bài tập đang chọn và kiểm tra xem mục đó đã từng gửi khảo sát chưa
      const hasSelectedInHistory = this.selectedSessionId && history.some((h) => h.id === this.selectedSessionId);
      if (!hasSelectedInHistory) {
        this.selectedExerciseId = null;
      }
      const preferredDefault = history.find((h) => (h.status || "completed") !== "abandoned") || history[0] || null;
      const initialSelectedSessionId = hasSelectedInHistory
        ? this.selectedSessionId
        : (preferredDefault ? preferredDefault.id : null);
      this.selectedSessionId = initialSelectedSessionId;
      const selectedHistoryItem = history.find((h) => h.id === initialSelectedSessionId) || (history.length > 0 ? history[0] : null);
      const sessionExercises = selectedHistoryItem?.exercises || [];
      const hasMultipleExercises = sessionExercises.length > 1;
      if (!hasMultipleExercises && this.evalScope === "exercise") {
        this.evalScope = "session";
      }
      const isExerciseScope = this.evalScope === "exercise" && hasMultipleExercises;
      const hasSelectedEx = sessionExercises.some((e) => e.id === this.selectedExerciseId);
      const activeExerciseId = sessionExercises.length > 0
        ? (hasSelectedEx ? this.selectedExerciseId : sessionExercises[0].id)
        : null;
      if (isExerciseScope) {
        this.selectedExerciseId = activeExerciseId;
      }
      const activeExerciseObj = sessionExercises.find((e) => e.id === activeExerciseId) || null;
      const initialEvalKey = (isExerciseScope && initialSelectedSessionId && activeExerciseId)
        ? `${initialSelectedSessionId}_${activeExerciseId}`
        : initialSelectedSessionId;
      const initialEval = initialEvalKey ? this.evalsBySession[initialEvalKey] : null;
      const hasEvaluated = Boolean(initialEval);
      const initialCompRate = isExerciseScope
        ? (activeExerciseObj ? parseCompletionRate(activeExerciseObj.completion_rate, 0) : 0)
        : (selectedHistoryItem
          ? parseCompletionRate(selectedHistoryItem.completion_rate, latestHistoryComp)
          : latestHistoryComp);


      // Kiểm tra ngày nghỉ phục hồi (Rest Day) & điều kiện hiển thị khảo sát
      const schedule = weekData?.schedule || [];
      const todayName = weekData?.today_name || "";
      const todayPlan = schedule.find((d) => d.day === todayName);
      const isTodayRestDay = todayPlan
        ? Boolean(todayPlan.is_rest || !todayPlan.exercises || todayPlan.exercises.length === 0)
        : false;
      const localNow = new Date();
      const todayIso = `${localNow.getFullYear()}-${String(localNow.getMonth() + 1).padStart(2, "0")}-${String(localNow.getDate()).padStart(2, "0")}`;
      const todayDmy = `${String(localNow.getDate()).padStart(2, "0")}/${String(localNow.getMonth() + 1).padStart(2, "0")}/${localNow.getFullYear()}`;
      const hasWorkoutToday = history.some((h) => {
        if (h.actual_date) {
          return h.actual_date === todayIso;
        }
        return h.day === "Hôm nay" || String(h.timestamp || "").includes(todayDmy);
      }) || Boolean(statsData?.has_worked_out_today);
      const shouldShowSurvey = !isTodayRestDay || hasWorkoutToday;

      let recBadge = "badge-intermediate";
      let recStrategy = "Optimal Maintenance";
      let recTitle = "Khuyến nghị Giữ nguyên Nhịp độ (Optimal Maintenance) 😊";
      let recDesc = "Duy trì khối lượng và nhịp tập hiện tại để xây dựng nền tảng bền vững cho chu kỳ tuần tới!";
      let evalTime = "Vừa cập nhật";

      if (initialEval && initialEval.recommendation) {
        recBadge = initialEval.recommendation.badge || "badge-intermediate";
        recTitle = initialEval.recommendation.title || recTitle;
        recDesc = initialEval.recommendation.action || recDesc;
        const strat = initialEval.recommendation.strategy || initialEval.strategy || "maintenance";
        recStrategy = strat === "deload"
          ? "Deload -15%"
          : (strat === "overload" ? "Overload +10%" : (strat === "minor_deload" ? "Minor Deload -5%" : "Optimal Maintenance"));
        evalTime = initialEval.created_at || initialEval.timestamp || "Vừa cập nhật";
      }

      const prs = statsData.personal_records || {
        "Squat Thể dục": "Chưa ghi nhận",
        "Standard Push-up": "Chưa ghi nhận",
        "Plank Tĩnh": "Chưa ghi nhận",
        "Dips trên ghế": "Chưa ghi nhận",
      };
      const weeklyVolume = statsData.weekly_volume || [
        { week: "Tuần 1", reps: 0, minutes: 0 },
        { week: "Tuần 2", reps: 0, minutes: 0 },
        { week: "Tuần 3", reps: 0, minutes: 0 },
        { week: "Tuần 4", reps: 0, minutes: 0 },
        { week: "Tuần này", reps: 0, minutes: 0 },
      ];

      const totalWorkouts = statsData.total_workouts ?? history.filter((w) => (w.status || "completed") !== "abandoned").length;
      const curStreak = statsData.current_streak_days ?? 0;
      const longestStreak = statsData.longest_streak_days ?? 0;
      const hasWorkedOut = statsData.has_worked_out_today ?? false;
      const avgCompletionRate = totalWorkouts > 0
        ? (statsData.average_completion_rate !== undefined ? statsData.average_completion_rate : 100)
        : 0;

      // Classify ready vs fatigued muscles
      const readyMuscles = muscles.filter((m) => m.recovery_pct >= 85);
      const fatiguedMuscles = muscles.filter((m) => m.recovery_pct < 85);

      container.innerHTML = `
        <div class="view-header">
          <div class="view-title-group">
            <h2>📊 Đánh giá & Ma trận Phục hồi Sinh học</h2>
            <p>Khảo sát thể lực RPE, khuyến nghị thích ứng tải trọng AI và theo dõi chu kỳ phục hồi 10 nhóm cơ.</p>
          </div>
        </div>

        <!-- 1. Top Metrics Summary Cards -->
        <div class="stats-grid" style="margin-bottom: 1.5rem;">
          <div class="stat-card">
            <span class="stat-icon">🔥</span>
            <div>
              <div class="stat-val">${curStreak} Ngày</div>
              <div class="stat-label">Chuỗi ngày (Streak) ${hasWorkedOut ? "• +1 hôm nay" : ""}</div>
            </div>
          </div>
          <div class="stat-card">
            <span class="stat-icon">🏆</span>
            <div>
              <div class="stat-val">${longestStreak} Ngày</div>
              <div class="stat-label">Kỷ lục chuỗi dài nhất</div>
            </div>
          </div>
          <div class="stat-card">
            <span class="stat-icon">✅</span>
            <div>
              <div class="stat-val">${totalWorkouts} Buổi</div>
              <div class="stat-label">Tổng buổi rèn luyện</div>
            </div>
          </div>
          <div class="stat-card">
            <span class="stat-icon">⚡</span>
            <div>
              <div class="stat-val">${avgCompletionRate}%</div>
              <div class="stat-label">Tỉ lệ hoàn thành TB</div>
            </div>
          </div>
        </div>

        <!-- Fair Streak Rule Box -->
        <div class="ai-reason-box" style="margin-bottom: 1.75rem; border-color: var(--accent-cyan);">
          💡 <b>Quy tắc tính Streak thể thao công bằng:</b> Để tránh áp lực và bảo vệ sức khỏe khớp, bạn không bắt buộc phải hoàn thành 100% buổi tập. Chỉ cần hoàn thành từ <b>50% khối lượng bài tập trở lên</b> hoặc <b>tập đủ 10 phút</b>, hệ thống sẽ tự động ghi nhận duy trì Chuỗi ngày (Streak) thành công!
        </div>

        <!-- 2. Personal Records (PRs) Section -->
        <div style="margin-bottom: 2rem;">
          <h3 style="font-size: 1.25rem; font-weight: 800; margin-bottom: 1rem; display: flex; align-items: center; gap: 0.5rem;">
            🥇 Kỷ lục Động tác Tốt nhất (Personal Records - PRs)
          </h3>
          <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(165px, 1fr)); gap: 1rem;">
            ${Object.entries(prs).map(([name, val]) => `
              <div class="fitsense-card" style="padding: 1.1rem; text-align: center;">
                <div style="font-size: 0.88rem; color: var(--text-secondary); margin-bottom: 0.3rem;">${escapeHtml(PR_DISPLAY_LABELS[name] || name)}</div>
                <div style="font-size: 1.6rem; font-weight: 800; color: var(--accent-amber);">🥇 ${escapeHtml(val)}</div>
                <div style="font-size: 0.75rem; color: var(--text-muted); margin-top: 0.2rem;">Kỷ lục cao nhất ghi nhận</div>
              </div>
            `).join("")}
          </div>
        </div>

       <!-- 3. Interactive Plotly Progress Charts (SCRUM-21: Reps & Plank Hold) -->
        <div class="fitsense-card" style="margin-bottom: 2rem;">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 1rem; flex-wrap: wrap; gap: 0.75rem;">
            <div>
              <h3 style="font-size: 1.15rem; font-weight: 800;">📈 Biểu đồ Thể lực &amp; Tiến bộ (Pandas + Plotly)</h3>
              <p style="font-size: 0.82rem; color: var(--text-secondary);">
                Theo dõi số Reps và Thời gian giữ Plank trực quan theo khoảng thời gian
              </p>
            </div>
            <div style="display: flex; gap: 0.4rem; flex-wrap: wrap;" id="progress-timeframe-filters">
              <button type="button" class="btn ${this.timeframe === 'week' ? 'btn-primary' : 'btn-outline'}" data-tf="week" style="padding: 0.35rem 0.85rem; font-size: 0.82rem;">7 Ngày (Tuần)</button>
              <button type="button" class="btn ${this.timeframe === 'month' ? 'btn-primary' : 'btn-outline'}" data-tf="month" style="padding: 0.35rem 0.85rem; font-size: 0.82rem;">30 Ngày (Tháng)</button>
              <button type="button" class="btn ${this.timeframe === 'all' ? 'btn-primary' : 'btn-outline'}" data-tf="all" style="padding: 0.35rem 0.85rem; font-size: 0.82rem;">Tất cả</button>
            </div>
          </div>

          <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 1.25rem;">
            <div style="background: var(--bg-surface); border: 1px solid var(--border-subtle); border-radius: var(--radius-md); padding: 0.85rem;">
              <div style="font-size: 0.9rem; font-weight: 700; margin-bottom: 0.5rem; color: var(--accent-cyan);">💪 Tiến bộ Số Reps</div>
              <div id="plotly-reps-chart" style="width: 100%; height: 240px;"></div>
            </div>
            <div style="background: var(--bg-surface); border: 1px solid var(--border-subtle); border-radius: var(--radius-md); padding: 0.85rem;">
              <div style="font-size: 0.9rem; font-weight: 700; margin-bottom: 0.5rem; color: var(--accent-emerald);">⏱️ Thời gian Giữ Plank (giây)</div>
              <div id="plotly-plank-chart" style="width: 100%; height: 240px;"></div>
            </div>
          </div>
        </div>

       <!-- 4. Muscle Recovery Heatmap Matrix (SCRUM-26) -->
        <div id="scrum26-muscle-heatmap-root" style="margin-bottom: 2rem;"></div>

        <!-- 5. Rest Day Notice or Post-Workout Survey Section -->
        ${!shouldShowSurvey ? `
          <div class="fitsense-card" style="margin-bottom: 2rem; border-left: 4px solid var(--accent-cyan); background: rgba(56, 189, 248, 0.04);" id="section-rest-day-card">
            <div style="display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 1rem;">
              <div style="display: flex; align-items: center; gap: 1.15rem;">
                <span style="font-size: 2.2rem;">🛌</span>
                <div>
                  <h3 style="font-size: 1.15rem; font-weight: 800; margin: 0 0 0.35rem 0; color: var(--text-primary);">
                    Hôm nay là Ngày Nghỉ Phục Hồi Sinh Học (${escapeHtml(todayName || "Hôm nay")})
                  </h3>
                  <p style="font-size: 0.88rem; color: var(--text-secondary); margin: 0; line-height: 1.55;">
                    💡 <b>Bạn muốn tập hôm nay?</b> Hãy vào tab <b>Kế hoạch</b> để đổi giáo án sang có bài tập.
                  </p>
                </div>
              </div>
              <button class="btn btn-primary btn-sm" id="btn-goto-planner" style="white-space: nowrap; border-radius: var(--radius-full); padding: 0.5rem 1.25rem;">
                📅 Mở Kế hoạch Tuần
              </button>
            </div>
          </div>
        ` : `
          <!-- 5. Post-Workout Survey & Adaptive AI Recommendations Section -->
          <div class="fitsense-card" style="margin-bottom: 2rem;" id="section-evaluation-survey">
            <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 1.25rem; flex-wrap: wrap; gap: 0.5rem;">
              <div>
                <h3 style="font-size: 1.25rem; font-weight: 800;">📝 Khảo sát Đánh giá Sau Buổi tập & Tối ưu Thích ứng Thể lực</h3>
                <p style="font-size: 0.85rem; color: var(--text-secondary);">
                  AI tự động đối chiếu tỉ lệ hoàn thành của <b>buổi tập được chọn</b>, kết hợp thang đo Borg RPE (1-10) để tự động điều chỉnh giáo án kế tiếp (Deload hoặc Tăng tiến).
                </p>
              </div>
              <span class="badge badge-intermediate">Adaptive AI Engine</span>
            </div>

            <form id="form-post-workout-evaluation" onsubmit="return false;">
              <!-- Bước 1: Chọn buổi tập trong lịch sử & xem tỉ lệ AI đo -->
              <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 1.25rem; margin-bottom: 1.25rem;">
                <div class="form-group" style="margin-bottom: 0;">
                  <label class="form-label" style="font-weight: 700;">1. Chọn buổi tập trong lịch sử:</label>
                  <select class="form-control" id="eval-session-select">
                    ${hasHistory ? history.map((h, i) => {
                      const isSelected = initialSelectedSessionId ? (h.id === initialSelectedSessionId) : (i === 0);
                      const displayTitle = h.session_name || h.exercise_name;
                      return `
                      <option value="${escapeHtml(h.id)}" data-reps="${h.reps}" data-comp="${parseCompletionRate(h.completion_rate, 0)}" ${isSelected ? "selected" : ""}>
                        ${escapeHtml(displayTitle)}${h.status === "abandoned" ? " [Bỏ dở]" : ""} · 🕒 ${escapeHtml(h.timestamp || h.actual_date)} (${formatSessionVolumeText(h)} · AI: ${formatCompletionRate(h.completion_rate ?? 0)}%)
                      </option>
                    `;}).join("") : `<option value="none" data-comp="0">Chưa ghi nhận dữ liệu buổi tập (0%)</option>`}
                  </select>
                </div>

                <!-- AI Estimated Completion Rate (Cố định khách quan cho 1 buổi tập hoặc 1 bài tập được chọn) -->
                <div class="form-group" style="margin-bottom: 0;">
                  <label class="form-label" style="display: flex; justify-content: space-between; align-items: center; font-weight: 700;">
                    <span id="eval-comp-label">🤖 ${isExerciseScope ? 'Tỉ lệ hoàn thành của bài tập này:' : 'Tỉ lệ hoàn thành của buổi tập này:'}</span>
                    <div style="display: flex; align-items: center; gap: 0.5rem;">
                      <span class="badge ${hasHistory ? 'badge-intermediate' : 'badge-outline'}" style="font-size: 0.72rem; padding: 0.2rem 0.5rem;" id="eval-comp-badge">${hasHistory ? '🔒 AI Verified' : 'Chưa có dữ liệu'}</span>
                      <strong id="eval-comp-rate-val" style="color: var(--accent-cyan); font-size: 1.15rem;">${formatCompletionRate(initialCompRate)}%</strong>
                    </div>
                  </label>
                  <!-- Thanh tiến trình cố định - đo đạc riêng cho 1 buổi tập hoặc bài tập -->
                  <div style="background: var(--bg-card); border-radius: 999px; height: 10px; overflow: hidden; margin-top: 0.6rem; border: 1px solid var(--border-color); position: relative;">
                    <div id="eval-comp-progress-fill" style="width: ${initialCompRate}%; height: 100%; background: linear-gradient(90deg, var(--accent-cyan), var(--accent-emerald)); border-radius: 999px; transition: width 0.35s ease;"></div>
                  </div>
                  <input type="hidden" id="eval-comp-rate" value="${initialCompRate}" />
                  <div style="font-size: 0.78rem; color: var(--text-muted); margin-top: 0.4rem; display: flex; align-items: center; gap: 0.35rem;">
                    <span id="eval-comp-hint">${hasHistory ? "🔒 Đo đạc độc lập cho mục tiêu được chọn (không cộng dồn hay chia trung bình)." : "⚠️ Chưa ghi nhận dữ liệu buổi tập. Hãy hoàn thành buổi tập tại Phòng tập để AI đo đạc tỉ lệ thực tế."}</span>
                  </div>
                </div>
              </div>

              <!-- Bước 2: Phạm vi đánh giá bên trong buổi đã chọn (chỉ hiện khi buổi có >= 2 bài) -->
              <div id="eval-scope-container" style="display: ${hasMultipleExercises ? 'flex' : 'none'}; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 0.75rem; margin-bottom: 1.25rem; padding: 0.65rem 0.9rem; background: var(--bg-card); border-radius: var(--radius-md); border: 1px solid var(--border-color);">
                <div style="display: flex; align-items: center; gap: 0.65rem; flex-wrap: wrap;">
                  <span style="font-weight: 700; font-size: 0.88rem; color: var(--text-primary);">🎯 2. Phạm vi đánh giá buổi này:</span>
                  <div style="display: inline-flex; background: var(--bg-surface); padding: 3px; border-radius: 8px; border: 1px solid var(--border-color);">
                    <button type="button" id="eval-scope-session-btn" class="btn btn-sm ${!isExerciseScope ? 'btn-primary' : 'btn-ghost'}" style="font-size: 0.78rem; padding: 0.25rem 0.75rem; border-radius: 6px; font-weight: 700;">
                      📋 Cả buổi này
                    </button>
                    <button type="button" id="eval-scope-exercise-btn" class="btn btn-sm ${isExerciseScope ? 'btn-primary' : 'btn-ghost'}" style="font-size: 0.78rem; padding: 0.25rem 0.75rem; border-radius: 6px; font-weight: 700;">
                      🎯 Từng bài trong buổi này (${sessionExercises.length} bài)
                    </button>
                  </div>
                </div>

                <div id="eval-exercise-select-wrapper" style="display: ${isExerciseScope ? 'flex' : 'none'}; align-items: center; gap: 0.5rem; flex: 1; min-width: 260px; justify-content: flex-end;">
                  <label style="font-size: 0.82rem; font-weight: 700; color: var(--accent-cyan); white-space: nowrap;">Chọn bài tập:</label>
                  <select class="form-control" id="eval-exercise-select" style="padding: 0.35rem 0.65rem; font-size: 0.85rem; max-width: 340px;">
                    ${sessionExercises.length > 0 ? sessionExercises.map((ex, idx) => `
                      <option value="${escapeHtml(ex.id)}" data-name="${escapeHtml(ex.name)}" data-comp="${parseCompletionRate(ex.completion_rate, 100)}" data-reps="${ex.reps}" data-target="${ex.target_reps || ex.reps}" data-muscle="${escapeHtml(ex.primary_muscle || '')}" data-substitute="${escapeHtml(ex.substitute || '')}" ${ex.id === activeExerciseId ? 'selected' : ''}>
                        Bài ${idx + 1}: ${escapeHtml((ex.name || '').split('(')[0].trim())} (${formatSubExerciseVolume(ex)} · AI: ${formatCompletionRate(ex.completion_rate ?? 100)}%)
                      </option>
                    `).join("") : '<option value="" data-comp="0">Buổi này chưa có danh sách bài</option>'}
                  </select>
                </div>
              </div>


            <!-- Borg RPE Slider (1 - 10) & Interactive Stepper -->
            <div class="form-group">
              <label class="form-label" style="display: flex; justify-content: space-between; align-items: center; font-weight: 700;">
                <span>Thang đo Mức độ Gắng sức RPE (Borg Scale 1 - 10):</span>
                <strong id="eval-rpe-display" style="color: var(--accent-amber); font-size: 1.15rem;">5/10</strong>
              </label>
              
              <input type="range" class="form-control" id="eval-rpe-slider" min="1" max="10" value="5" step="1" style="padding: 0; margin-bottom: 0.6rem;" />
              
              <!-- Interactive RPE Number Pills -->
              <div class="rpe-pills-row" id="rpe-pills-container">
                <button type="button" class="rpe-pill-btn" data-rpe="1">1</button>
                <button type="button" class="rpe-pill-btn" data-rpe="2">2</button>
                <button type="button" class="rpe-pill-btn" data-rpe="3">3</button>
                <button type="button" class="rpe-pill-btn" data-rpe="4">4</button>
                <button type="button" class="rpe-pill-btn active" data-rpe="5">5</button>
                <button type="button" class="rpe-pill-btn" data-rpe="6">6</button>
                <button type="button" class="rpe-pill-btn" data-rpe="7">7</button>
                <button type="button" class="rpe-pill-btn" data-rpe="8">8</button>
                <button type="button" class="rpe-pill-btn" data-rpe="9">9</button>
                <button type="button" class="rpe-pill-btn" data-rpe="10">10</button>
              </div>

              <div class="ai-reason-box" id="eval-rpe-desc-box" style="margin-top: 0.75rem; padding: 0.75rem 1rem; font-size: 0.88rem;">
                😤 <b>Mức RPE 5/10:</b> Vừa sức lý tưởng (Nhịp tập ổn định)
              </div>
            </div>

            <!-- Muscle Soreness Interactive Card Grid -->
            <div class="form-group">
              <label class="form-label" style="margin-bottom: 0.6rem; font-weight: 700;">
                Bộ phận cảm thấy mỏi hoặc căng cơ nhiều nhất:
              </label>
              
              <div class="soreness-grid" id="eval-soreness-grid">
                <label class="soreness-card" data-val="Cơ đùi trước (Quads)">
                  <input type="checkbox" name="soreness_item" value="Cơ đùi trước (Quads)" style="display: none;" />
                  <span class="soreness-icon">🦵</span>
                  <div class="soreness-info">
                    <div class="soreness-title">Cơ đùi trước (Quads)</div>
                    <div class="soreness-sub">Căng mỏi sau Squat/Lunge</div>
                  </div>
                  <span class="soreness-check-indicator"></span>
                </label>

                <label class="soreness-card" data-val="Cơ mông (Glutes)">
                  <input type="checkbox" name="soreness_item" value="Cơ mông (Glutes)" style="display: none;" />
                  <span class="soreness-icon">🍑</span>
                  <div class="soreness-info">
                    <div class="soreness-title">Cơ mông (Glutes)</div>
                    <div class="soreness-sub">Kích hoạt sâu nhóm cơ đẩy</div>
                  </div>
                  <span class="soreness-check-indicator"></span>
                </label>

                <label class="soreness-card" data-val="Cơ ngực (Chest)">
                  <input type="checkbox" name="soreness_item" value="Cơ ngực (Chest)" style="display: none;" />
                  <span class="soreness-icon">🏋️</span>
                  <div class="soreness-info">
                    <div class="soreness-title">Cơ ngực (Chest)</div>
                    <div class="soreness-sub">Căng cơ ngực sau Push-up</div>
                  </div>
                  <span class="soreness-check-indicator"></span>
                </label>

                <label class="soreness-card" data-val="Lưng & Cột sống">
                  <input type="checkbox" name="soreness_item" value="Lưng & Cột sống" style="display: none;" />
                  <span class="soreness-icon">🧘</span>
                  <div class="soreness-info">
                    <div class="soreness-title">Lưng & Cột sống</div>
                    <div class="soreness-sub">Mỏi lưng xô / cơ cốt lõi</div>
                  </div>
                  <span class="soreness-check-indicator"></span>
                </label>

                <label class="soreness-card" data-val="Khớp gối">
                  <input type="checkbox" name="soreness_item" value="Khớp gối" style="display: none;" />
                  <span class="soreness-icon">🦴</span>
                  <div class="soreness-info">
                    <div class="soreness-title">Khớp gối</div>
                    <div class="soreness-sub">Chú ý góc gập và tải trọng</div>
                  </div>
                  <span class="soreness-check-indicator"></span>
                </label>

                <label class="soreness-card" data-val="Cổ tay">
                  <input type="checkbox" name="soreness_item" value="Cổ tay" style="display: none;" />
                  <span class="soreness-icon">🖐️</span>
                  <div class="soreness-info">
                    <div class="soreness-title">Cổ tay</div>
                    <div class="soreness-sub">Áp lực khi chống đẩy</div>
                  </div>
                  <span class="soreness-check-indicator"></span>
                </label>

                <label class="soreness-card" data-val="Khớp vai">
                  <input type="checkbox" name="soreness_item" value="Khớp vai" style="display: none;" />
                  <span class="soreness-icon">🦾</span>
                  <div class="soreness-info">
                    <div class="soreness-title">Khớp vai</div>
                    <div class="soreness-sub">Mỏi vai khi đẩy / giữ Plank</div>
                  </div>
                  <span class="soreness-check-indicator"></span>
                </label>

                <label class="soreness-card" data-val="Cổ / Vai gáy">
                  <input type="checkbox" name="soreness_item" value="Cổ / Vai gáy" style="display: none;" />
                  <span class="soreness-icon">🦒</span>
                  <div class="soreness-info">
                    <div class="soreness-title">Cổ / Vai gáy</div>
                    <div class="soreness-sub">Căng vùng gáy và cầu vai trên</div>
                  </div>
                  <span class="soreness-check-indicator"></span>
                </label>

                <label class="soreness-card" data-val="Cổ chân">
                  <input type="checkbox" name="soreness_item" value="Cổ chân" style="display: none;" />
                  <span class="soreness-icon">🦶</span>
                  <div class="soreness-info">
                    <div class="soreness-title">Cổ chân</div>
                    <div class="soreness-sub">Căng sau bật nhảy / nhón chân</div>
                  </div>
                  <span class="soreness-check-indicator"></span>
                </label>

                <label class="soreness-card active recovery-card" data-val="Không đau mỏi gì đặc biệt" style="grid-column: 1 / -1;">
                  <input type="checkbox" name="soreness_item" value="Không đau mỏi gì đặc biệt" checked style="display: none;" />
                  <span class="soreness-icon">✨</span>
                  <div class="soreness-info">
                    <div class="soreness-title">Không đau mỏi gì đặc biệt</div>
                    <div class="soreness-sub">Thể trạng hoàn toàn khỏe mạnh, phục hồi tối ưu</div>
                  </div>
                  <span class="soreness-check-indicator"></span>
                </label>
              </div>
            </div>

            <!-- DOMS Severity & Satisfaction Rating (SCRUM-22 Yêu cầu 69) -->
            <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 1.25rem; margin-bottom: 1.25rem;">
              <div class="form-group" style="margin-bottom: 0;">
                <label class="form-label" style="font-weight: 700;">Mức độ mỏi cơ cục bộ (DOMS):</label>
                <select class="form-control" id="eval-doms-severity">
                  <option value="normal">🟢 Bình thường (Căng cơ nhẹ, phục hồi nhanh)</option>
                  <option value="moderate" selected>🟡 Vừa phải (Mỏi rõ rệt sau bài tập, cần nghỉ ngơi)</option>
                  <option value="intense">🔴 Đau nhức (Căng cứng khó chịu, cần giãn cơ & chườm)</option>
                </select>
              </div>

              <div class="form-group" style="margin-bottom: 0;">
                <label class="form-label" style="font-weight: 700;">Mức độ hài lòng về buổi tập:</label>
                <select class="form-control" id="eval-satisfaction">
                  <option value="very_satisfied">🌟 Rất hài lòng (Đúng kế hoạch, thể lực sung mãn)</option>
                  <option value="satisfied" selected>👍 Hài lòng (Hoàn thành tốt các hiệp chính)</option>
                  <option value="neutral">😐 Bình thường (Đạt yêu cầu tối thiểu)</option>
                  <option value="unsatisfied">⚡ Cần cải thiện (Đuối sức hoặc đứt quãng)</option>
                </select>
              </div>
            </div>

            <!-- User Note -->
            <div class="form-group">
              <label class="form-label" style="font-weight: 700;">Ghi chú cảm xúc & thể trạng (tùy chọn):</label>
              <textarea class="form-control" id="eval-user-note" rows="2" placeholder="Ví dụ: Hôm nay cơ đùi đáp ứng rất tốt, nhịp thở đều 💪..."></textarea>
            </div>

            <!-- Auto Apply & Submit Button -->
            <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 1rem; margin-top: 1.25rem;">
              <label style="display: flex; align-items: center; gap: 0.55rem; font-size: 0.88rem; font-weight: 600; cursor: pointer; color: var(--text-secondary);">
                <input type="checkbox" id="eval-auto-apply" checked style="width: 18px; height: 18px; accent-color: var(--accent-cyan);" />
                <span>✨ Tự động áp dụng tối ưu hóa này vào Kế hoạch tuần tới</span>
              </label>

              <button type="button" class="btn btn-primary" id="btn-submit-evaluation" ${!hasHistory ? 'disabled title="Hãy hoàn thành ít nhất 1 buổi tập trước khi gửi khảo sát"' : ''} style="padding: 0.75rem 2.25rem; font-weight: 800; font-size: 0.95rem; border-radius: var(--radius-full); ${!hasHistory ? 'opacity: 0.55; cursor: not-allowed;' : ''}">
                💾 Gửi Khảo sát & Nhận Đề xuất AI
              </button>
            </div>
          </form>

          <!-- Adaptive AI Recommendation Result (Placed BELOW the survey; hidden until survey is completed) -->
          <div id="eval-recommendation-container" style="${hasEvaluated ? 'display: block;' : 'display: none;'} margin-top: 2rem; border-top: 1.5px dashed var(--border-color); padding-top: 1.75rem;">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.85rem; flex-wrap: wrap; gap: 0.5rem;">
              <h4 style="font-size: 1.15rem; font-weight: 800; color: var(--text-primary); display: flex; align-items: center; gap: 0.5rem; margin: 0;">
                💡 Khuyến nghị Tự động của Adaptive AI dành cho bạn
              </h4>
              <span class="badge ${escapeHtml(recBadge)}" id="badge-rec-status">${escapeHtml(recStrategy)}</span>
            </div>

            <div class="fitsense-card" id="box-adaptive-recommendation" style="background: var(--bg-surface); border: 1.5px solid var(--accent-cyan); padding: 1.35rem; border-radius: var(--radius-lg); box-shadow: var(--shadow-sm);">
              <h5 id="rec-title" style="font-size: 1.1rem; font-weight: 800; color: var(--accent-cyan); margin-bottom: 0.4rem;">
                ${escapeHtml(recTitle)}
              </h5>
              <p id="rec-desc" style="font-size: 0.92rem; color: var(--text-secondary); line-height: 1.6; margin-bottom: 1rem;">
                ${escapeHtml(recDesc)}
              </p>

              <!-- Cool-down Stretches & Hydration Box -->
              <div id="rec-cooldown-box" style="margin-top: 1rem; padding: 1rem; background: var(--bg-card); border-radius: var(--radius-md); border-left: 3px solid var(--accent-emerald);">
                <div style="font-weight: 700; color: var(--accent-emerald); font-size: 0.92rem; margin-bottom: 0.4rem;">
                  🧘 Lời khuyên Phục hồi Sinh học (Cool-down & Bù nước)
                </div>
                <div id="rec-stretches-list" style="font-size: 0.86rem; color: var(--text-secondary); line-height: 1.6;">
                  ${initialEval?.recovery_items?.length ? initialEval.recovery_items.map(it => `<div>• <b>${escapeHtml(it.target || it.muscle || "Vùng cơ")}:</b> ${escapeHtml(it.stretch_name)} (${escapeHtml(it.guide)}) - Nghỉ khuyến nghị: ${it.rest_hours}h</div>`).join("") : "<div>• <b>Toàn thân:</b> Giãn cơ thả lỏng nhẹ nhàng và hít thở sâu 3–5 phút.</div>"}
                </div>
                <div id="rec-hydration-text" style="font-size: 0.84rem; color: var(--accent-cyan); margin-top: 0.5rem; font-weight: 600;">
                  💧 ${escapeHtml(initialEval?.hydration_advice || "Uống từng ngụm nhỏ 350ml–500ml nước lọc hoặc bù điện giải trong 30 phút sau khi tập.")}
                </div>
              </div>

              <div style="padding-top: 0.75rem; border-top: 1px solid var(--border-color); display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 0.5rem; font-size: 0.82rem; color: var(--text-muted); margin-top: 1rem;">
                <span style="color: var(--accent-emerald); font-weight: 600;">
                  ✨ Đã đồng bộ vào Kế hoạch tuần & Ma trận phục hồi sinh học
                </span>
                <span id="rec-timestamp">
                  🕒 ${escapeHtml(evalTime)}
                </span>
              </div>
            </div>
          </div>
        </div>
        `}

        <!-- 6. Detailed Workout History Table -->
        <div class="fitsense-card">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 1.25rem; flex-wrap: wrap; gap: 0.5rem;">
            <div>
              <h3 style="font-size: 1.25rem; font-weight: 800;">📜 Nhật ký Rèn luyện Chi tiết</h3>
              <p style="font-size: 0.85rem; color: var(--text-secondary);">Ghi nhận toàn bộ các buổi tập với chỉ số RPE và calo tiêu hao</p>
            </div>
            <span class="badge badge-intermediate" style="font-size: 0.82rem; padding: 0.35rem 0.75rem;">
              Tổng: ${history.length} buổi ghi nhận
            </span>
          </div>

          <div class="table-wrapper">
            <table class="fitsense-table">
              <thead>
                <tr>
                  <th>Thời gian</th>
                  <th>Bài tập</th>
                  <th>Lịch tuần</th>
                  <th>Trạng thái</th>
                  <th>Reps / Giữ</th>
                  <th>Thời lượng</th>
                  <th>Calo tiêu hao</th>
                  <th style="text-align: center; min-width: 75px;">RPE</th>
                  <th>Ghi chú</th>
                </tr>
              </thead>
              <tbody>
                ${history.length > 0 ? history.map((item) => `
                  <tr>
                    <td><b>${escapeHtml(item.timestamp || item.actual_date)}</b></td>
                    <td>
                      <div style="font-weight: 700; color: var(--accent-cyan); display: flex; align-items: center; gap: 0.4rem; flex-wrap: wrap;">
                        <span>${escapeHtml(item.session_name || item.exercise_name)}</span>
                        ${item.exercises && item.exercises.length > 0 ? `<span class="badge badge-outline" style="font-size: 0.68rem; padding: 0.1rem 0.4rem;">${item.exercises.length} bài</span>` : ''}
                      </div>
                      ${item.exercises && item.exercises.length > 0 ? `
                        <div style="display: flex; flex-wrap: wrap; gap: 0.3rem; margin-top: 0.35rem;">
                          ${item.exercises.map(ex => `
                            <span style="font-size: 0.72rem; background: var(--bg-card); border: 1px solid var(--border-color); padding: 0.15rem 0.45rem; border-radius: 4px; color: var(--text-secondary); display: inline-flex; align-items: center; gap: 0.3rem;">
                              <span>${escapeHtml((ex.name || '').split('(')[0].trim())}</span>
                              <b style="color: var(--accent-emerald); font-weight: 700;">${formatSubExerciseVolume(ex)}</b>
                              ${ex.rpe ? `<span class="badge ${ex.rpe >= 8 ? 'badge-advanced' : ex.rpe >= 6 ? 'badge-intermediate' : 'badge-beginner'}" style="font-size: 0.65rem; padding: 0.05rem 0.25rem;">RPE ${ex.rpe}</span>` : ''}
                            </span>
                          `).join("")}
                        </div>
                      ` : ''}
                    </td>
                    <td><span class="badge badge-beginner">${escapeHtml(item.day || "Tập tự do")}</span></td>
                    <td>${item.status === "abandoned" ? "Bỏ dở" : "Hoàn thành"}</td>
                    <td>${formatSessionVolumeCell(item)}</td>
                    <td>${Math.floor(((item.duration_sec ?? item.duration_seconds) || 0) / 60)}p ${((item.duration_sec ?? item.duration_seconds) || 0) % 60}s</td>
                    <td><span style="color: var(--accent-emerald); font-weight: 700;">${item.calories || 0} kcal</span></td>
                    <td style="text-align: center; white-space: nowrap;">
                      ${item.rpe === null || item.rpe === undefined ? `<span style="color: var(--text-muted); font-size: 1.1rem; font-weight: 500;">—</span>` : `<span class="badge ${item.rpe >= 8 ? 'badge-advanced' : item.rpe >= 6 ? 'badge-intermediate' : 'badge-beginner'}" style="white-space: nowrap; display: inline-flex; align-items: center; justify-content: center; padding: 0.2rem 0.55rem; font-weight: 700;" title="Thang đo mức độ gắng sức: RPE ${item.rpe}/10">${item.rpe}/10</span>`}
                    </td>
                    <td style="color: var(--text-secondary); font-size: 0.82rem;">${item.notes ? escapeHtml(item.notes) : "—"}</td>
                  </tr>
                `).join("") : `
                  <tr>
                    <td colspan="9" style="text-align: center; padding: 2rem; color: var(--text-muted);">
                      Chưa có dữ liệu buổi tập nào. Hãy vào phòng tập Live AI để ghi nhận buổi đầu tiên nhé!
                    </td>
                  </tr>
                `}
              </tbody>
            </table>
          </div>
        </div>
      `;

      const heatmapRoot = document.getElementById("scrum26-muscle-heatmap-root");
      if (heatmapRoot) {
        mountMuscleHeatmapSection(heatmapRoot, heatmapData);
      }
      this.bindEvaluationEvents(container, history);
      this.renderPlotlyCharts(analyticsData);
      this.bindTimeframeEvents(container);
    } catch (err) {
      console.error("Progress render error:", err);
      if (container) {
        container.innerHTML = "";
        const errDiv = document.createElement("div");
        errDiv.className = "fitsense-card";
        errDiv.style.color = "var(--accent-crimson)";
        errDiv.textContent = `Lỗi tải bảng đánh giá: ${err.message}`;
        container.appendChild(errDiv);
      }
    }
  },

  bindEvaluationEvents(container, history = []) {
    if (!container) container = document.getElementById("view-progress");
    if (!container) return;

    container.querySelector("#btn-goto-planner")?.addEventListener("click", () => {
      if (window.navigateTo) window.navigateTo("planner");
    });

    const rpeSlider = document.getElementById("eval-rpe-slider");
    if (!rpeSlider) return;
    const rpeDisplay = document.getElementById("eval-rpe-display");
    const rpeDescBox = document.getElementById("eval-rpe-desc-box");
    const compSlider = document.getElementById("eval-comp-rate");
    const compDisplay = document.getElementById("eval-comp-rate-val");

    const rpeDescriptions = this.evalMeta?.rpe_descriptions || {
      1: "😌 Rất nhẹ (Gần như không thấy mệt)",
      2: "🙂 Nhẹ nhàng, hít thở rất thoải mái",
      3: "😊 Vừa phải (Bắt đầu làm nóng cơ thể)",
      4: "😉 Hơi thử thách nhẹ, còn rất nhiều sức",
      5: "😤 Vừa sức lý tưởng (Nhịp tập ổn định)",
      6: "😅 Khá mệt nhưng vẫn kiểm soát kỹ thuật tốt",
      7: "😓 Nặng (Cơ bắp bắt đầu mỏi rõ rệt)",
      8: "😫 Rất mệt (Cần tập trung cao độ, thở dốc)",
      9: "🥵 Cực kỳ nặng (Gần ngưỡng chịu đựng tối đa)",
      10: "🤯 Kiệt sức hoàn toàn (Không thể làm thêm 1 rep)",
    };

    const updateAdaptivePreview = () => {
      const recContainer = document.getElementById("eval-recommendation-container");
      if (!recContainer || recContainer.style.display === "none") return;

      const rpe = parseInt(rpeSlider?.value || 5, 10);
      const comp = parseCompletionRate(compSlider?.value, 90);
      const compText = formatCompletionRate(comp);

      const titleEl = document.getElementById("rec-title");
      const descEl = document.getElementById("rec-desc");
      const badgeEl = document.getElementById("badge-rec-status");

      if (comp < 70 || rpe >= 9) {
        if (badgeEl) { badgeEl.className = "badge badge-advanced"; badgeEl.textContent = "Deload -15%"; }
        if (titleEl) { titleEl.textContent = "🩹 Khuyến nghị Giảm tải (Deload Strategy -15%) 📉"; titleEl.style.color = "var(--accent-crimson)"; }
        if (descEl) { descEl.textContent = `AI ghi nhận mức hoàn thành ${compText}% với độ gắng sức ${rpe}/10 😮‍💨. Hành động: Tự động giảm 15% số reps hoặc tăng thời gian nghỉ giữa hiệp thêm 15 giây cho buổi kế tiếp để bảo vệ khớp!`; }
      } else if ((comp >= 70 && comp < 85) || (rpe === 8 && comp < 90)) {
        if (badgeEl) { badgeEl.className = "badge badge-intermediate"; badgeEl.textContent = "Minor Deload -5%"; }
        if (titleEl) { titleEl.textContent = "🛡️ Khuyến nghị Giảm nhẹ Củng cố Thể lực (-5%) 📉"; titleEl.style.color = "var(--accent-amber)"; }
        if (descEl) { descEl.textContent = `Khối lượng tập vừa qua hơi vượt ngưỡng nhẹ (${compText}%, RPE ${rpe}/10) 😐. Hành động: Tự động tinh chỉnh giảm nhẹ -5% số reps và chuẩn hóa form động tác!`; }
      } else if (comp >= 90 && rpe <= 6) {
        if (badgeEl) { badgeEl.className = "badge badge-emerald"; badgeEl.textContent = "Overload +10%"; }
        if (titleEl) { titleEl.textContent = "🚀 Khuyến nghị Tăng tiến Tải trọng (Progressive Overload +10%) 🔥"; titleEl.style.color = "var(--accent-emerald)"; }
        if (descEl) { descEl.textContent = `Xuất sắc! Bạn đạt ${compText}% giáo án mà vẫn giữ nhịp độ rất tốt (RPE ${rpe}/10) 💪. Hành động: Buổi sau sẽ tự động tăng 2 reps/set hoặc gợi ý biến thể nâng cao để bứt phá giới hạn!`; }
      } else {
        if (badgeEl) { badgeEl.className = "badge badge-intermediate"; badgeEl.textContent = "Optimal Maintenance"; }
        if (titleEl) { titleEl.textContent = "⚖️ Khuyến nghị Giữ nguyên Nhịp độ (Optimal Maintenance) 😊"; titleEl.style.color = "var(--accent-cyan)"; }
        if (descEl) { descEl.textContent = `Hiệu suất cân bằng tuyệt vời (${compText}% giáo án, RPE ${rpe}/10) ✨. Hành động: Duy trì khối lượng và nhịp tập hiện tại để xây dựng nền tảng bền vững cho chu kỳ tuần tới! 🦫`; }
      }
    };

    // Interactive RPE Stepper Pills
    const rpePills = container.querySelectorAll(".rpe-pill-btn");
    const updateRpePillActive = (val) => {
      rpePills.forEach((p) => {
        p.classList.toggle("active", parseInt(p.getAttribute("data-rpe"), 10) === val);
      });
    };

    rpePills.forEach((btn) => {
      btn.addEventListener("click", () => {
        const val = parseInt(btn.getAttribute("data-rpe"), 10);
        if (rpeSlider) rpeSlider.value = val;
        if (rpeDisplay) rpeDisplay.textContent = `${val}/10`;
        if (rpeDescBox) rpeDescBox.innerHTML = `<b>Mức RPE ${val}/10:</b> ${escapeHtml(rpeDescriptions[val] || "")}`;
        updateRpePillActive(val);
        updateAdaptivePreview();
      });
    });

    rpeSlider?.addEventListener("input", (e) => {
      const val = parseInt(e.target.value, 10);
      if (rpeDisplay) rpeDisplay.textContent = `${val}/10`;
      if (rpeDescBox) rpeDescBox.innerHTML = `<b>Mức RPE ${val}/10:</b> ${escapeHtml(rpeDescriptions[val] || "")}`;
      updateRpePillActive(val);
      updateAdaptivePreview();
    });

    // Soreness Cards Interactive Selection Logic
    const sorenessCards = container.querySelectorAll(".soreness-card");
    sorenessCards.forEach((card) => {
      card.addEventListener("click", (e) => {
        e.preventDefault();
        const checkbox = card.querySelector("input[type='checkbox']");
        const val = card.getAttribute("data-val");

        if (val === "Không đau mỏi gì đặc biệt") {
          // Deselect all specific muscle cards
          sorenessCards.forEach((c) => {
            if (c !== card) {
              c.classList.remove("active");
              const chk = c.querySelector("input[type='checkbox']");
              if (chk) chk.checked = false;
            }
          });
          card.classList.add("active");
          if (checkbox) checkbox.checked = true;
        } else {
          // Deselect "Không đau mỏi gì đặc biệt"
          const noneCard = container.querySelector(".soreness-card[data-val='Không đau mỏi gì đặc biệt']");
          if (noneCard) {
            noneCard.classList.remove("active");
            const noneChk = noneCard.querySelector("input[type='checkbox']");
            if (noneChk) noneChk.checked = false;
          }

          // Toggle current card
          const isNowActive = !card.classList.contains("active");
          card.classList.toggle("active", isNowActive);
          if (checkbox) checkbox.checked = isNowActive;

          // If no cards are selected, re-activate "Không đau mỏi gì đặc biệt"
          const anyActive = Array.from(sorenessCards).some(
            (c) => c.getAttribute("data-val") !== "Không đau mỏi gì đặc biệt" && c.classList.contains("active")
          );
          if (!anyActive && noneCard) {
            noneCard.classList.add("active");
            const noneChk = noneCard.querySelector("input[type='checkbox']");
            if (noneChk) noneChk.checked = true;
          }
        }
      });
    });

    const sessionSelect = document.getElementById("eval-session-select");
    const scopeContainer = document.getElementById("eval-scope-container");
    const scopeSessionBtn = document.getElementById("eval-scope-session-btn");
    const scopeExerciseBtn = document.getElementById("eval-scope-exercise-btn");
    const exSelectWrapper = document.getElementById("eval-exercise-select-wrapper");
    const exSelect = document.getElementById("eval-exercise-select");

    const syncScopeVisibilityForSelectedSession = () => {
      const selectedId = sessionSelect?.value;
      const selectedSession = history.find((h) => h.id === selectedId);
      const exCount = selectedSession?.exercises?.length || 0;
      const hasMulti = exCount > 1;
      if (scopeContainer) {
        scopeContainer.style.display = hasMulti ? "flex" : "none";
      }
      if (scopeExerciseBtn) {
        scopeExerciseBtn.textContent = `🎯 Từng bài trong buổi này (${exCount} bài)`;
      }
      if (!hasMulti && this.evalScope === "exercise") {
        this.evalScope = "session";
        if (scopeSessionBtn) scopeSessionBtn.className = "btn btn-sm btn-primary";
        if (scopeExerciseBtn) scopeExerciseBtn.className = "btn btn-sm btn-ghost";
        if (exSelectWrapper) exSelectWrapper.style.display = "none";
      }
    };

    const refreshExerciseSelectOptions = () => {
      const selectedId = sessionSelect?.value;
      const selectedSession = history.find((h) => h.id === selectedId);
      if (!exSelect) return;
      if (selectedSession?.exercises && selectedSession.exercises.length > 0) {
        const hasCurrentEx = selectedSession.exercises.some((e) => e.id === this.selectedExerciseId);
        const activeExId = hasCurrentEx ? this.selectedExerciseId : selectedSession.exercises[0].id;
        this.selectedExerciseId = activeExId;
        exSelect.innerHTML = selectedSession.exercises.map((ex, idx) => `
          <option value="${escapeHtml(ex.id)}" data-name="${escapeHtml(ex.name)}" data-comp="${parseCompletionRate(ex.completion_rate, 100)}" data-reps="${ex.reps}" data-target="${ex.target_reps || ex.reps}" data-muscle="${escapeHtml(ex.primary_muscle || '')}" data-substitute="${escapeHtml(ex.substitute || '')}" ${ex.id === activeExId ? 'selected' : ''}>
            Bài ${idx + 1}: ${escapeHtml((ex.name || '').split('(')[0].trim())} (${formatSubExerciseVolume(ex)} · AI: ${formatCompletionRate(ex.completion_rate ?? 100)}%)
          </option>
        `).join("");
      } else {
        this.selectedExerciseId = null;
        exSelect.innerHTML = `<option value="" data-comp="0">(Không có bài tập con)</option>`;
      }
    };

    const updateEvaluationViewForCurrentScope = () => {
      const selectedId = sessionSelect?.value;
      const selectedSession = history.find((h) => h.id === selectedId);
      const isExerciseScope = this.evalScope === "exercise";
      const currentExId = isExerciseScope ? (exSelect?.value || null) : null;

      // Update completion rate progress
      const opt = (isExerciseScope ? exSelect : sessionSelect)?.selectedOptions?.[0];
      const val = opt?.getAttribute("data-comp");
      const compNum = (opt && opt.value && opt.value !== "none")
        ? parseCompletionRate(val, 0)
        : 0;
      const labelText = isExerciseScope
        ? "🤖 Tỉ lệ hoàn thành của bài tập này:"
        : "🤖 Tỉ lệ hoàn thành của buổi tập này:";

      const compLabel = document.getElementById("eval-comp-label");
      if (compLabel) compLabel.textContent = labelText;
      if (compSlider) compSlider.value = String(compNum);
      if (compDisplay) compDisplay.textContent = `${formatCompletionRate(compNum)}%`;
      const fillBar = document.getElementById("eval-comp-progress-fill");
      if (fillBar) fillBar.style.width = `${compNum}%`;

      // Determine target evaluation key
      const targetEvalKey = isExerciseScope && currentExId ? `${selectedId}_${currentExId}` : selectedId;
      const targetEval = this.evalsBySession ? this.evalsBySession[targetEvalKey] : null;
      const recContainer = document.getElementById("eval-recommendation-container");

      if (targetEval) {
        if (recContainer) recContainer.style.display = "block";
        const badgeEl = document.getElementById("badge-rec-status");
        const titleEl = document.getElementById("rec-title");
        const descEl = document.getElementById("rec-desc");
        const stretchesList = document.getElementById("rec-stretches-list");
        const hydrationText = document.getElementById("rec-hydration-text");
        const timeEl = document.getElementById("rec-timestamp");

        const strat = targetEval.recommendation?.strategy || targetEval.strategy || "maintenance";
        const badgeClass = targetEval.recommendation?.badge || (strat === "deload" ? "badge-advanced" : (strat === "overload" ? "badge-emerald" : (strat === "minor_deload" ? "badge-warning" : "badge-intermediate")));
        const stratLabel = strat === "deload" ? "Deload -15%" : (strat === "overload" ? "Overload +10%" : (strat === "minor_deload" ? "Minor Deload -5%" : "Optimal Maintenance"));

        if (badgeEl) {
          badgeEl.className = `badge ${badgeClass}`;
          badgeEl.textContent = stratLabel;
        }
        if (titleEl) {
          titleEl.textContent = targetEval.recommendation?.title || "Khuyến nghị Adaptive AI";
          titleEl.style.color = strat === "deload" ? "var(--accent-crimson)" : (strat === "overload" ? "var(--accent-emerald)" : (strat === "minor_deload" ? "var(--accent-amber)" : "var(--accent-cyan)"));
        }
        if (descEl) {
          descEl.textContent = targetEval.recommendation?.action || "Duy trì khối lượng và nhịp tập hiện tại!";
        }
        if (stretchesList) {
          const items = targetEval.recovery_items || [];
          stretchesList.innerHTML = items.length > 0
            ? items.map(it => `<div>• <b>${escapeHtml(it.target || it.muscle || "Vùng cơ")}:</b> ${escapeHtml(it.stretch_name)} (${escapeHtml(it.guide)}) - Nghỉ khuyến nghị: ${it.rest_hours}h</div>`).join("")
            : "<div>• <b>Toàn thân:</b> Giãn cơ thả lỏng nhẹ nhàng và hít thở sâu 3–5 phút.</div>";
        }
        if (hydrationText) {
          hydrationText.textContent = `💧 ${targetEval.hydration_advice || "Uống từng ngụm nhỏ 350ml–500ml nước lọc hoặc bù điện giải trong 30 phút sau khi tập."}`;
        }
        if (timeEl) {
          timeEl.textContent = `🕒 ${targetEval.created_at || targetEval.timestamp || "Đã ghi nhận"}`;
        }

        if (rpeSlider && targetEval.rpe) {
          rpeSlider.value = targetEval.rpe;
          if (rpeDisplay) rpeDisplay.textContent = `${targetEval.rpe}/10`;
          if (rpeDescBox) rpeDescBox.innerHTML = `<b>Mức RPE ${targetEval.rpe}/10:</b> ${escapeHtml(rpeDescriptions[targetEval.rpe] || "")}`;
          updateRpePillActive(targetEval.rpe);
        }
        if (targetEval.doms_severity) {
          const domsSelect = document.getElementById("eval-doms-severity");
          if (domsSelect) domsSelect.value = targetEval.doms_severity;
        }
        if (targetEval.satisfaction) {
          const satSelect = document.getElementById("eval-satisfaction");
          if (satSelect) satSelect.value = targetEval.satisfaction;
        }
        if (targetEval.note !== undefined) {
          const noteArea = document.getElementById("eval-user-note");
          if (noteArea) noteArea.value = targetEval.note || "";
        }
        const targetSoreness = targetEval.soreness || targetEval.muscle_soreness || [];
        sorenessCards.forEach(card => {
          const val = card.getAttribute("data-val");
          const shouldBeActive = targetSoreness.includes(val);
          card.classList.toggle("active", shouldBeActive);
          const chk = card.querySelector("input[type='checkbox']");
          if (chk) chk.checked = shouldBeActive;
        });
      } else {
        // Chưa đánh giá: ẩn khuyến nghị
        if (recContainer) recContainer.style.display = "none";

        let defaultRpe = 5;
        let defaultMuscle = "Không đau mỏi gì đặc biệt";
        if (isExerciseScope && selectedSession?.exercises) {
          const exObj = selectedSession.exercises.find((e) => e.id === currentExId);
          if (exObj) {
            defaultRpe = exObj.rpe || 5;
            defaultMuscle = exObj.primary_muscle || defaultMuscle;
          }
        }
        if (rpeSlider) {
          rpeSlider.value = defaultRpe;
          if (rpeDisplay) rpeDisplay.textContent = `${defaultRpe}/10`;
          if (rpeDescBox) rpeDescBox.innerHTML = `<b>Mức RPE ${defaultRpe}/10:</b> ${escapeHtml(rpeDescriptions[defaultRpe] || "")}`;
          updateRpePillActive(defaultRpe);
        }
        const domsSelect = document.getElementById("eval-doms-severity");
        if (domsSelect) domsSelect.value = "moderate";
        const satSelect = document.getElementById("eval-satisfaction");
        if (satSelect) satSelect.value = "satisfied";
        const noteArea = document.getElementById("eval-user-note");
        if (noteArea) noteArea.value = "";

        sorenessCards.forEach(card => {
          const val = card.getAttribute("data-val");
          const isMatch = val === defaultMuscle || (defaultMuscle === "Không đau mỏi gì đặc biệt" && val === "Không đau mỏi gì đặc biệt");
          card.classList.toggle("active", isMatch);
          const chk = card.querySelector("input[type='checkbox']");
          if (chk) chk.checked = isMatch;
        });
      }
    };

    scopeSessionBtn?.addEventListener("click", () => {
      this.evalScope = "session";
      scopeSessionBtn.className = "btn btn-sm btn-primary";
      scopeExerciseBtn.className = "btn btn-sm btn-ghost";
      if (exSelectWrapper) exSelectWrapper.style.display = "none";
      updateEvaluationViewForCurrentScope();
    });

    scopeExerciseBtn?.addEventListener("click", () => {
      this.evalScope = "exercise";
      scopeExerciseBtn.className = "btn btn-sm btn-primary";
      scopeSessionBtn.className = "btn btn-sm btn-ghost";
      if (exSelectWrapper) exSelectWrapper.style.display = "flex";
      refreshExerciseSelectOptions();
      updateEvaluationViewForCurrentScope();
    });

    exSelect?.addEventListener("change", () => {
      this.selectedExerciseId = exSelect.value;
      updateEvaluationViewForCurrentScope();
    });

    sessionSelect?.addEventListener("change", () => {
      const selectedId = sessionSelect.value;
      this.selectedSessionId = selectedId;
      syncScopeVisibilityForSelectedSession();
      if (this.evalScope === "exercise") {
        refreshExerciseSelectOptions();
      }
      updateEvaluationViewForCurrentScope();
    });

    // Sync form controls and recommendation box with current session/exercise selection on load
    if (history.length > 0) {
      syncScopeVisibilityForSelectedSession();
      updateEvaluationViewForCurrentScope();
    }

    document.getElementById("btn-submit-evaluation")?.addEventListener("click", async () => {
      const sessionId = sessionSelect?.value;
      if (!sessionId || sessionId === "none") {
        Toast.warning("Chưa có buổi tập nào để gửi khảo sát. Hãy hoàn thành 1 buổi tập trước nhé!");
        return;
      }
      const selectedSession = history.find((h) => h.id === sessionId);
      const sessionLabel = sessionSelect?.options[sessionSelect.selectedIndex]?.text || "Buổi tập vừa thực hiện";
      const isExerciseScope = this.evalScope === "exercise";
      const exerciseId = isExerciseScope ? exSelect?.value : null;
      const exerciseOpt = exSelect?.selectedOptions?.[0];
      const exerciseName = isExerciseScope ? (exerciseOpt?.getAttribute("data-name") || exerciseOpt?.text || "") : null;
      const durationSec = selectedSession?.duration_sec ?? selectedSession?.duration_seconds ?? 0;
      const activeSeconds = selectedSession?.active_seconds ?? null;

      const comp = parseCompletionRate(compSlider?.value, 90);
      const rpe = parseInt(rpeSlider?.value || 5, 10);
      const domsSeverity = document.getElementById("eval-doms-severity")?.value || "moderate";
      const satisfaction = document.getElementById("eval-satisfaction")?.value || "satisfied";
      const note = document.getElementById("eval-user-note")?.value || "";
      const autoApply = document.getElementById("eval-auto-apply")?.checked ?? true;

      const checkedSoreness = [];
      document.querySelectorAll("input[name='soreness_item']:checked").forEach((chk) => {
        checkedSoreness.push(chk.value);
      });

      try {
        const res = await API.progress.submitEvaluation({
          session_id: sessionId,
          session_label: sessionLabel,
          scope: isExerciseScope ? "exercise" : "session",
          exercise_id: exerciseId,
          exercise_name: exerciseName,
          completion_rate: comp,
          rpe,
          duration_sec: durationSec,
          ...(activeSeconds !== null ? { active_seconds: activeSeconds } : {}),
          soreness: checkedSoreness,
          doms_severity: domsSeverity,
          satisfaction: satisfaction,
          note,
          auto_apply: autoApply,
        });

        this.latestEvaluation = res.evaluation;
        if (!this.evalsBySession) this.evalsBySession = {};
        const evalKey = isExerciseScope && exerciseId ? `${sessionId}_${exerciseId}` : sessionId;
        this.evalsBySession[evalKey] = res.evaluation;
        this.selectedSessionId = sessionId;
        if (isExerciseScope) this.selectedExerciseId = exerciseId;
        Toast.success(res.message || "🎉 Đã ghi nhận đánh giá thành công!");
        document.dispatchEvent(new CustomEvent("capy:plan-updated", {
          detail: { source: "progress", autoApplied: Boolean(autoApply) },
        }));
        import("../components/capybara.js?v=3.0.14").then((m) => m.Capybara.refresh());
        await this.render(true);

        const recContainer = document.getElementById("eval-recommendation-container");
        if (recContainer) {
          recContainer.scrollIntoView({ behavior: "smooth", block: "nearest" });
        }
      } catch (err) {
        Toast.error("Lỗi gửi đánh giá: " + err.message);
      }
    });
  },

  bindTimeframeEvents(container) {
    container.querySelectorAll("#progress-timeframe-filters button[data-tf]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const nextTf = btn.getAttribute("data-tf");
        if (nextTf && nextTf !== this.timeframe) {
          this.timeframe = nextTf;
          await this.render(true);
        }
      });
    });
  },

  renderPlotlyCharts(analyticsData) {
    this._lastAnalyticsData = analyticsData;
    const repsEl = document.getElementById("plotly-reps-chart");
    const plankEl = document.getElementById("plotly-plank-chart");
    if (!repsEl || !plankEl) return;
    const renderId = ++this._plotlyRenderId;

    if (analyticsData?.__error) {
      const safeText = "⚠️ Tạm thời chưa tải được dữ liệu biểu đồ. Các mục khác vẫn hoạt động bình thường.";
      [repsEl, plankEl].forEach((el) => {
        el.innerHTML = "";
        const msgDiv = document.createElement("div");
        msgDiv.style.cssText = "height: 100%; display: flex; align-items: center; justify-content: center; color: var(--accent-amber); font-size: 0.85rem; text-align: center; padding: 1rem;";
        msgDiv.textContent = safeText;
        el.appendChild(msgDiv);
      });
      return;
    }

    const labels = analyticsData?.labels || [];
    const repsSeries = analyticsData?.reps_series || [];
    const plankSeries = analyticsData?.plank_series || [];

    if (labels.length === 0) {
      const emptyMsg = `<div style="height: 100%; display: flex; align-items: center; justify-content: center; color: var(--text-muted); font-size: 0.85rem; text-align: center;">Chưa có dữ liệu trong khoảng thời gian này.</div>`;
      repsEl.innerHTML = emptyMsg;
      plankEl.innerHTML = emptyMsg;
      return;
    }

    if (!window.Plotly) {
      [repsEl, plankEl].forEach((el) => {
        el.textContent = "Đang tải thư viện biểu đồ…";
      });
      loadPlotly().then(() => {
        if (renderId !== this._plotlyRenderId ||
            document.getElementById("plotly-reps-chart") !== repsEl ||
            document.getElementById("plotly-plank-chart") !== plankEl) return;
        this.renderPlotlyCharts(analyticsData);
      }).catch((err) => {
        if (renderId !== this._plotlyRenderId ||
            document.getElementById("plotly-reps-chart") !== repsEl ||
            document.getElementById("plotly-plank-chart") !== plankEl) return;
        console.warn("Plotly CDN unavailable, rendering SVG fallback charts:", err);
        this.renderFallbackSvgCharts(repsEl, plankEl, labels, repsSeries, plankSeries);
      });
      return;
    }

    const isDark = document.documentElement.getAttribute("data-theme") !== "light";
    const textColor = isDark ? "#cbd5e1" : "#334155";
    const gridColor = isDark ? "rgba(148, 163, 184, 0.15)" : "rgba(15, 23, 42, 0.1)";

    const baseLayout = {
      paper_bgcolor: "rgba(0,0,0,0)",
      plot_bgcolor: "rgba(0,0,0,0)",
      font: { color: textColor, family: "Inter, sans-serif", size: 11 },
      margin: { t: 16, r: 16, b: 36, l: 42 },
      xaxis: { gridcolor: gridColor },
      yaxis: { gridcolor: gridColor, rangemode: "tozero" },
    };

    repsEl.innerHTML = "";
    plankEl.innerHTML = "";

    window.Plotly.newPlot(
      repsEl,
      [{
        x: labels,
        y: repsSeries,
        type: "bar",
        name: "Reps",
        marker: { color: "#38bdf8", borderRadius: 4 },
      }],
      { ...baseLayout, yaxis: { ...baseLayout.yaxis, title: "Reps" } },
      { responsive: true, displayModeBar: false }
    );

    window.Plotly.newPlot(
      plankEl,
      [{
        x: labels,
        y: plankSeries,
        type: "scatter",
        mode: "lines+markers",
        fill: "tozeroy",
        name: "Plank (s)",
        line: { color: "#10b981", width: 2.5 },
        marker: { size: 7, color: "#34d399" },
      }],
      { ...baseLayout, yaxis: { ...baseLayout.yaxis, title: "Giây (s)" } },
      { responsive: true, displayModeBar: false }
    );
  },

  renderFallbackSvgCharts(repsEl, plankEl, labels, repsSeries, plankSeries) {
    const isDark = document.documentElement.getAttribute("data-theme") !== "light";
    const textColor = isDark ? "#cbd5e1" : "#334155";
    const gridColor = isDark ? "rgba(148, 163, 184, 0.18)" : "rgba(15, 23, 42, 0.12)";
    const buildSvgChart = (values, kind, unitSuffix, accent) => {
      const w = 440;
      const h = 220;
      const padL = 40;
      const padR = 16;
      const padT = 18;
      const padB = 32;
      const plotW = w - padL - padR;
      const plotH = h - padT - padB;
      const maxVal = Math.max(1, ...values.map((v) => Number(v) || 0));
      const n = Math.max(1, labels.length);
      const gridLines = [0, 0.5, 1].map((frac) => {
        const y = padT + plotH * (1 - frac);
        const tickVal = Math.round(maxVal * frac);
        return `
          <line x1="${padL}" y1="${y.toFixed(1)}" x2="${w - padR}" y2="${y.toFixed(1)}" stroke="${gridColor}" stroke-width="1" />
          <text x="${padL - 6}" y="${(y + 4).toFixed(1)}" text-anchor="end" fill="${textColor}" font-size="10">${tickVal}</text>
        `;
      }).join("");

      let seriesMarkup = "";
      if (kind === "bar") {
        const slot = plotW / n;
        const barW = Math.min(38, Math.max(12, slot * 0.56));
        seriesMarkup = values.map((raw, i) => {
          const val = Math.max(0, Number(raw) || 0);
          const barH = (val / maxVal) * plotH;
          const x = padL + i * slot + (slot - barW) / 2;
          const y = padT + plotH - barH;
          const cx = x + barW / 2;
          return `
            <rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${Math.max(2, barH).toFixed(1)}" rx="4" fill="${accent}" opacity="0.9" />
            <text x="${cx.toFixed(1)}" y="${Math.max(12, y - 4).toFixed(1)}" text-anchor="middle" fill="${textColor}" font-size="10" font-weight="700">${val}</text>
            <text x="${cx.toFixed(1)}" y="${h - 10}" text-anchor="middle" fill="${textColor}" font-size="10">${escapeHtml(labels[i] || "")}</text>
          `;
        }).join("");
      } else {
        const coords = values.map((raw, i) => {
          const val = Math.max(0, Number(raw) || 0);
          const x = n === 1 ? padL + plotW / 2 : padL + (i / (n - 1)) * plotW;
          const y = padT + plotH - (val / maxVal) * plotH;
          return { x, y, val, label: labels[i] || "" };
        });
        const linePts = coords.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");
        const areaPts = coords.length > 1
          ? `${coords[0].x.toFixed(1)},${padT + plotH} ${linePts} ${coords[coords.length - 1].x.toFixed(1)},${padT + plotH}`
          : "";
        seriesMarkup = `
          ${areaPts ? `<polygon points="${areaPts}" fill="${accent}" opacity="0.18" />` : ""}
          ${coords.length > 1 ? `<polyline points="${linePts}" fill="none" stroke="${accent}" stroke-width="2.5" stroke-linejoin="round" />` : ""}
          ${coords.map((p) => `
            <circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="4.5" fill="${accent}" />
            <text x="${p.x.toFixed(1)}" y="${Math.max(12, p.y - 7).toFixed(1)}" text-anchor="middle" fill="${textColor}" font-size="10" font-weight="700">${p.val}${unitSuffix}</text>
            <text x="${p.x.toFixed(1)}" y="${h - 10}" text-anchor="middle" fill="${textColor}" font-size="10">${escapeHtml(p.label)}</text>
          `).join("")}
        `;
      }

      return `<svg viewBox="0 0 ${w} ${h}" width="100%" height="230" role="img" aria-label="Biểu đồ tiến độ">${gridLines}${seriesMarkup}</svg>`;
    };

    repsEl.innerHTML = buildSvgChart(repsSeries, "bar", "", "#38bdf8");
    plankEl.innerHTML = buildSvgChart(plankSeries, "line", "s", "#10b981");
  },
};

