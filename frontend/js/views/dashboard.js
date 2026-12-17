/**
 * FitSense Dashboard View
 */

import { API } from "../api.js?v=3.0.4";
import { Store } from "../state.js?v=3.0.0";
import { resolveDisplayStreak } from "../streak_storage.js?v=1.0.0";

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function formatDashTargetMetric(ex) {
  const raw = String(ex?.reps ?? "12").trim();
  const text = `${ex?.id || ""} ${ex?.name || ""}`.toLowerCase();
  const isTimed = /^\d+\s*(s|giây|sec)\b/i.test(raw) || /\b(plank|side_plank|wall_sit|hold|tĩnh|march_in_place|superman)\b/i.test(text);
  if (isTimed) {
    const clean = /^\d+\s*(s|giây|sec)\b/i.test(raw) ? raw.replace(/\s*(giây|sec)\b/i, "s") : `${parseInt(raw, 10) || 30}s`;
    return `<span class="ex-metric">⏱️ <strong>${escapeHtml(clean)}</strong></span>`;
  }
  return `<span class="ex-metric">🎯 <strong>${escapeHtml(raw)}</strong> reps</span>`;
}

export const DashboardView = {
  lastRenderTime: 0,

  resetState() {
    this.lastRenderTime = 0;
    const container = document.getElementById("view-dashboard");
    if (container) container.innerHTML = "";
  },

  async render(forceRefresh = false) {
    const container = document.getElementById("view-dashboard");
    if (!container) return;

    const now = Date.now();
    if (!forceRefresh && container.children.length > 0 && (now - this.lastRenderTime < 30000)) {
      return;
    }

    try {
      const [apiStats, weekData, user, heatmapData] = await Promise.all([
        API.progress.stats(),
        API.planner.getWeek(),
        API.profile.get(),
        API.progress.heatmap().catch(() => null),
      ]);
      const stats = resolveDisplayStreak(
        apiStats,
        Store.get("user")?.email || user?.email,
      );
      this.lastRenderTime = Date.now();

      const todayName = weekData.today_name;
      const todaySchedule = weekData.schedule.find(
        (d) => d.day.toLowerCase() === todayName.toLowerCase()
      ) || weekData.schedule[0];

      const userName = user?.name || "Vận động viên";
      const userGoal = user?.goal || "Tăng cơ & Sức mạnh";

      const hmMuscles = Array.isArray(heatmapData?.muscles) ? heatmapData.muscles : [];
      const hmInjured = hmMuscles.filter((m) => m.is_injured || m.tier === "injured");
      const hmNonInjured = hmMuscles.filter((m) => !(m.is_injured || m.tier === "injured"));
      const hmReady = hmNonInjured.filter((m) => m.recovery_pct >= 85);
      const hmResting = hmNonInjured.filter((m) => m.recovery_pct < 85);
      const hmStillTicking = hmNonInjured.filter((m) => (m.remaining_seconds ?? 0) > 0);
      const hmFullyRecovered = hmMuscles.length > 0 && hmInjured.length === 0 && hmStillTicking.length === 0 && hmNonInjured.every((m) => m.recovery_pct >= 100);
      const todayTotalEx = Number.isFinite(todaySchedule?.total_exercise_count) ? todaySchedule.total_exercise_count : (todaySchedule?.exercises?.length || 0);
      const todayDoneEx = Number.isFinite(todaySchedule?.completed_exercise_count) ? todaySchedule.completed_exercise_count : 0;
      const isTodayFullyDone = !todaySchedule?.is_rest && Boolean(todaySchedule?.is_completed || (todayTotalEx > 0 && todayDoneEx >= todayTotalEx));

      const brandLogoSvg = (document.querySelector(".brand-logo")?.innerHTML || "")
        .replace(/hdrPinkG/g, "homeBannerPinkG")
        .replace(/hdrBlueG/g, "homeBannerBlueG");

      container.innerHTML = `
        <!-- Top Brand Hero Banner (Automatically adapts background to Light / Dark theme) -->
        <div class="home-hero-banner">
          <div class="home-banner-left">
            <div class="home-banner-emblem" title="FitSense Infinity Kinetic Flow">
              ${brandLogoSvg}
            </div>
            <div class="home-banner-text">
              <h1 class="home-banner-title">FitSense</h1>
              <div class="home-banner-subtitle">CALISTHENICS &amp; AI VISION</div>
              <div class="home-banner-tagline">Nền tảng Huấn luyện viên Thể thao Cá nhân hóa &amp; Thị giác Máy tính AI</div>
            </div>
          </div>
          <div class="home-banner-accents" aria-hidden="true">
            <span style="width: 9px; height: 9px; border-radius: 50%; background: #f472b6; opacity: 0.8; display: inline-block;"></span>
            <span style="width: 13px; height: 13px; border-radius: 50%; background: #38bdf8; opacity: 0.9; display: inline-block;"></span>
            <span style="width: 7px; height: 7px; border-radius: 50%; background: #a855f7; opacity: 0.7; display: inline-block;"></span>
          </div>
        </div>

        <div class="view-header">
          <div class="view-title-group">
            <h2>⚡ Xin chào, ${escapeHtml(userName)}!</h2>
            <p>Hôm nay là <b>${escapeHtml(todayName)}</b>. Mục tiêu hiện tại của bạn: <b>${escapeHtml(userGoal)}</b>.</p>
          </div>
          <div class="header-actions">
            <button class="btn btn-emerald" id="btn-dash-quick-workout">
              🚀 Vào phòng tập Live AI ngay
            </button>
          </div>
        </div>

        <!-- 4 Quick Stats (Reflects genuine user progress, starting from 0) -->
        <div class="stat-grid">
          <div class="stat-card">
            <div class="stat-icon amber">🔥</div>
            <div class="stat-info">
              <span class="stat-label">Chuỗi rèn luyện</span>
              <span class="stat-value">${stats.current_streak_days} ngày</span>
              <span class="stat-sub">${stats.has_worked_out_today ? "Đã hoàn thành hôm nay 🎉" : "Chưa hoàn thành hôm nay"}</span>
            </div>
          </div>

          <div class="stat-card">
            <div class="stat-icon cyan">🎯</div>
            <div class="stat-info">
              <span class="stat-label">Tổng số buổi đã ghi nhận</span>
              <span class="stat-value">${stats.total_workouts} buổi</span>
              <span class="stat-sub">${stats.total_reps} reps tích lũy</span>
            </div>
          </div>

          <div class="stat-card">
            <div class="stat-icon emerald">⏱️</div>
            <div class="stat-info">
              <span class="stat-label">Thời gian tập luyện</span>
              <span class="stat-value">${stats.total_duration_min} phút</span>
              <span class="stat-sub">${stats.total_workouts > 0 ? "Độ chuẩn xác cao" : "Chưa có buổi tập nào"}</span>
            </div>
          </div>

          <div class="stat-card">
            <div class="stat-icon purple">⚡</div>
            <div class="stat-info">
              <span class="stat-label">Năng lượng tiêu hao</span>
              <span class="stat-value">${stats.total_calories} kcal</span>
              <span class="stat-sub">${stats.average_rpe > 0 ? `RPE trung bình: ${stats.average_rpe}/10` : "Chưa có đánh giá RPE"}</span>
            </div>
          </div>
        </div>

        <!-- Today's Workout Focus -->
        <div class="fitsense-card" style="margin-bottom: 1.75rem;">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 1rem; flex-wrap: wrap; gap: 0.5rem;">
            <div>
              <span style="font-size: 0.78rem; text-transform: uppercase; font-weight: 700; color: var(--accent-cyan); letter-spacing: 0.5px;">
                Lịch trình hôm nay (${escapeHtml(todayName)})
              </span>
              <h3 style="font-size: 1.3rem; font-weight: 800; margin-top: 0.2rem;">
                ${escapeHtml(todaySchedule.focus)}
              </h3>
            </div>
            ${todaySchedule.is_rest
              ? `<span class="badge badge-beginner" style="font-size: 0.85rem; padding: 0.4rem 0.8rem;">🛌 Ngày nghỉ hồi phục</span>`
              : `<div style="display: flex; align-items: center; gap: 0.5rem; flex-wrap: wrap;">
                  ${isTodayFullyDone
                    ? `<span class="badge badge-completed-day">✅ Đã hoàn thành hôm nay</span>`
                    : (todayDoneEx > 0 ? `<span class="badge badge-partial-day">📊 Đã xong ${todayDoneEx}/${todayTotalEx} bài</span>` : "")}
                  <button class="btn btn-primary btn-sm" id="btn-start-today-session">${isTodayFullyDone ? "🔁 Tập lại buổi hôm nay" : "▶️ Bắt đầu trọn bộ hôm nay"}</button>
                </div>`
            }
          </div>

          <div class="ai-reason-box" style="margin-bottom: 1.25rem;">
            💡 <b>Ghi chú từ AI:</b> ${escapeHtml(todaySchedule.ai_reason)}
          </div>

          ${todaySchedule.exercises && todaySchedule.exercises.length > 0
            ? `
              <div class="planner-exercise-grid">
                ${todaySchedule.exercises.map((ex, index) => {
                  const doneResult = ex.is_completed
                    ? (ex.completed_is_timed && ex.completed_duration_sec > 0
                      ? `${ex.completed_duration_sec}s`
                      : (ex.completed_reps > 0 ? `${ex.completed_reps} reps` : (ex.completed_duration_sec > 0 ? `${ex.completed_duration_sec}s` : "")))
                    : "";
                  return `
                  <div class="planner-ex-card${ex.is_completed ? " is-completed" : ""}">
                    <div class="ex-card-top">
                      <div>
                        <div class="ex-card-title">${escapeHtml(ex.name)}</div>
                        ${ex.is_completed ? `<div class="ex-done-badge">✅ Đã hoàn thành${doneResult ? ` · ${escapeHtml(doneResult)}` : ""}</div>` : ""}
                        <div style="font-size: 0.8rem; color: var(--text-muted); margin-top: 0.15rem;">
                          Thiết bị: ${escapeHtml(ex.equipment || "Bodyweight")}
                        </div>
                      </div>
                      <span class="badge badge-intermediate">${escapeHtml(ex.difficulty || "Beginner")}</span>
                    </div>

                    <div class="ex-card-metrics">
                      <span class="ex-metric">🔢 <strong>${escapeHtml(ex.sets)}</strong> hiệp</span>
                      ${formatDashTargetMetric(ex)}
                      ${ex.hold_seconds > 0 ? `<span class="ex-metric">Giữ <strong>${escapeHtml(ex.hold_seconds)}s</strong> mỗi rep</span>` : ""}
                      <span class="ex-metric">⏱️ Nghỉ <strong>${escapeHtml(ex.rest_sec ?? 60)}s</strong></span>
                    </div>

                    <div class="ex-card-muscles">
                      <span class="muscle-pill">${escapeHtml(ex.primary_muscle || "Toàn thân")}</span>
                      ${ex.secondary_muscle ? `<span class="muscle-pill">${escapeHtml(ex.secondary_muscle)}</span>` : ""}
                    </div>

                    <div class="ex-card-actions">
                      <button class="btn btn-outline btn-sm btn-dash-start-single" data-ex-index="${index}" ${ex.id ? "" : "disabled"}>
                        ${ex.is_completed ? "🔁 Tập lại" : "▶️ Tập bài này"}
                      </button>
                    </div>
                  </div>
                `;
                }).join("")}
              </div>
            `
            : `
              <div style="text-align: center; padding: 2rem 1rem; color: var(--text-muted);">
                <div style="font-size: 2.5rem; margin-bottom: 0.5rem;">🧘</div>
                <div style="font-size: 1.1rem; font-weight: 700; color: var(--text-primary);">Hôm nay là Ngày Nghỉ Ngơi (Rest Day)</div>
                <p style="font-size: 0.9rem; margin-top: 0.3rem;">Hãy để cơ bắp hồi phục và nạp năng lượng cho các buổi rèn luyện tiếp theo nhé!</p>
              </div>
            `
          }
        </div>

        <!-- Muscle Recovery Quick Status (SCRUM-26) -->
        ${hmMuscles.length > 0 ? `
          <div class="fitsense-card mh-dash-widget" style="margin-bottom: 1.75rem;">
            <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 0.75rem; margin-bottom: 0.85rem;">
              <div>
                <h3 style="font-size: 1.1rem; font-weight: 800; margin: 0;">🔥 Trạng thái Phục hồi Cơ bắp (48h / 24h)</h3>
                <p style="font-size: 0.83rem; color: var(--text-secondary); margin: 0.2rem 0 0 0;">
                  ${hmReady.length}/${hmMuscles.length} nhóm cơ sẵn sàng tập · ${hmResting.length} nhóm đang hồi phục${hmInjured.length > 0 ? ` · ${hmInjured.length} nhóm đang bảo vệ chấn thương` : ""}
                </p>
              </div>
              <button class="btn btn-outline btn-sm" id="btn-dash-open-heatmap">
                🧍 Xem mô hình giải phẫu
              </button>
            </div>
            <div class="mh-pill-row">
              ${(hmInjured.length > 0 || hmResting.length > 0)
                ? hmInjured.slice(0, 6).map((m) => `
                    <span class="muscle-pill mh-pill-injured">
                      🛡️ ${escapeHtml(m.short_name || m.name)}: ${escapeHtml(m.status || "Chấn thương")} (${escapeHtml(m.countdown_text || "Đang bảo vệ")})
                    </span>
                  `).join("") +
                  hmResting.slice(0, Math.max(0, 6 - hmInjured.length)).map((m) => `
                    <span class="muscle-pill ${m.recovery_pct < 50 ? "mh-pill-fatigued" : "mh-pill-recovering"}">
                      ${escapeHtml(m.short_name || m.name)}: ${m.recovery_pct}% (${escapeHtml(m.countdown_text || `${m.hours_left}h`)})
                    </span>
                  `).join("")
                : hmFullyRecovered
                  ? `<span class="muscle-pill mh-pill-ready">✅ Toàn bộ ${hmMuscles.length} nhóm cơ đã phục hồi 100% — Sẵn sàng bứt phá!</span>`
                  : `<span class="muscle-pill mh-pill-ready">✅ Toàn bộ ${hmMuscles.length} nhóm cơ đã sẵn sàng tập (≥85%)</span>` +
                    hmStillTicking.slice(0, 4).map((m) => `
                      <span class="muscle-pill mh-pill-ready">
                        ${escapeHtml(m.short_name || m.name)}: ${m.recovery_pct}% (${escapeHtml(m.countdown_text || `${m.hours_left}h`)})
                      </span>
                    `).join("")
              }
            </div>
          </div>
        ` : ""}

        <!-- Quick Access Banners -->
        <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 1.25rem;">
          <div class="fitsense-card" style="cursor: pointer;" id="card-nav-planner">
            <h4 style="font-size: 1.1rem; font-weight: 700; display: flex; align-items: center; gap: 0.5rem; margin-bottom: 0.4rem;">
              📅 Kế hoạch & Tối ưu AI
            </h4>
            <p style="font-size: 0.88rem; color: var(--text-secondary);">
              Xem lịch tập 7 ngày, tạo giáo án mới bằng AI và đổi bài tập thông minh.
            </p>
          </div>

          <div class="fitsense-card" style="cursor: pointer;" id="card-nav-library">
            <h4 style="font-size: 1.1rem; font-weight: 700; display: flex; align-items: center; gap: 0.5rem; margin-bottom: 0.4rem;">
              📚 Thư viện
            </h4>
            <p style="font-size: 0.88rem; color: var(--text-secondary);">
              Tra cứu kỹ thuật chuẩn, nhóm cơ tham gia, lỗi sai cần tránh và minh họa động tác.
            </p>
          </div>

          <div class="fitsense-card" style="cursor: pointer;" id="card-nav-progress">
            <h4 style="font-size: 1.1rem; font-weight: 700; display: flex; align-items: center; gap: 0.5rem; margin-bottom: 0.4rem;">
              📊 Ma trận Phục hồi Cơ bắp
            </h4>
            <p style="font-size: 0.88rem; color: var(--text-secondary);">
              Theo dõi tình trạng hồi phục sinh học của 10 nhóm cơ và lịch sử các buổi tập.
            </p>
          </div>
        </div>
      `;

      // Event Listeners
      container.querySelector("#btn-dash-guest-login")?.addEventListener("click", () => {
        document.getElementById("modal-auth")?.classList.add("active");
      });

      container.querySelector("#btn-dash-quick-workout")?.addEventListener("click", () => {
        window.navigateTo("workout");
      });

      container.querySelector("#btn-start-today-session")?.addEventListener("click", () => {
        const firstEx = todaySchedule.exercises?.[0];
        if (firstEx) {
          window.startWorkoutSession(
            firstEx.id || "squat",
            firstEx.name,
            parseInt(firstEx.reps, 10) || 12,
            todaySchedule.day,
            todaySchedule.exercises || [],
            firstEx
          );
        } else {
          window.navigateTo("workout");
        }
      });

      container.querySelectorAll(".btn-dash-start-single").forEach((btn) => {
        btn.addEventListener("click", () => {
          const startIdx = Number(btn.dataset.exIndex);
          const allExercises = todaySchedule.exercises || [];
          const exercise = allExercises[startIdx];
          if (!exercise) return;
          window.startWorkoutSession(
            exercise.id || "custom",
            exercise.name,
            parseInt(exercise.reps, 10) || 12,
            todaySchedule.day,
            allExercises,
            { ...exercise, startIndex: startIdx }
          );
        });
      });

      container.querySelector("#card-nav-planner")?.addEventListener("click", () => window.navigateTo("planner"));
      container.querySelector("#card-nav-library")?.addEventListener("click", () => window.navigateTo("library"));
      container.querySelector("#card-nav-progress")?.addEventListener("click", () => window.navigateTo("progress"));
      container.querySelector("#btn-dash-open-heatmap")?.addEventListener("click", () => window.navigateTo("progress", true));
    } catch (err) {
      console.error("Dashboard render error:", err);
      container.innerHTML = "";
      const errDiv = document.createElement("div");
      errDiv.className = "fitsense-card";
      errDiv.style.color = "var(--accent-crimson)";
      errDiv.textContent = `Lỗi tải bảng điều khiển: ${err.message}`;
      container.appendChild(errDiv);
    }
  },
};