/**
 * FitSense Weekly Planner View
 */

import { API } from "../api.js?v=3.0.4";
import { Toast } from "../components/toast.js?v=3.0.2";
import { showConfirmModal } from "../components/modal.js?v=3.0.1";

const MUSCLE_LABELS_VI = {
  chest: "Ngực",
  back: "Lưng / xô",
  shoulders: "Vai",
  triceps: "Tay sau",
  biceps: "Tay trước",
  core: "Bụng / core",
  glutes: "Mông",
  quads: "Đùi trước",
  hamstrings: "Đùi sau",
  calves: "Bắp chân",
  hip_flexors: "Cơ gập hông",
};

const EQUIPMENT_LABELS_VI = {
  mat: "Thảm",
  chair: "Ghế / Điểm tựa",
  band: "Dây kháng lực",
  wall: "Tường",
  pullup_bar: "Xà đơn",
};

const CATEGORY_LABELS_VI = {
  Bodyweight: "Trọng lượng cơ thể",
  Calisthenics: "Thể hình tự do",
  Cardio: "Tim mạch",
  Core: "Cốt lõi",
  Mobility: "Linh hoạt & Phục hồi",
  Strength: "Sức mạnh",
};

const DIFFICULTY_LABELS_VI = {
  Beginner: "Cơ bản",
  Intermediate: "Trung cấp",
  Advanced: "Nâng cao",
};

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function normalizeSearchText(value) {
  return String(value || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/đ/gi, "d")
    .trim()
    .toLowerCase();
}

function parseStrictInt(raw) {
  const s = String(raw ?? "").trim();
  if (!/^-?\d+$/.test(s)) return NaN;
  return Number(s);
}

function validateRepsInput(raw) {
  const s = String(raw ?? "").trim();
  if (/^\d+$/.test(s)) {
    const n = Number(s);
    return n >= 1 && n <= 100 ? { valid: true, value: String(n) } : { valid: false };
  }
  const match = /^(\d+)\s*s$/i.exec(s);
  if (match) {
    const n = Number(match[1]);
    return n >= 5 && n <= 300 ? { valid: true, value: `${n}s` } : { valid: false };
  }
  return { valid: false };
}

export const PlannerView = {
  scheduleData: null,
  activeDayIndex: 0,
  catalog: [],
  generationGoal: "",
  _dropdownState: null,
  _dropdownListenersBound: false,
  _catalogLoading: false,

  findCatalogMatch(name) {
    if (!name) return null;
    const clean = name.trim().toLowerCase();
    if (!clean) return null;
    if (clean.includes("bài tập tự do") || clean.includes("tu_do") || clean === "custom") {
      return null;
    }
    return (this.catalog || []).find((c) =>
      c.name.toLowerCase() === clean ||
      (c.name_en && c.name_en.toLowerCase() === clean) ||
      c.id.toLowerCase() === clean ||
      clean.includes(c.name.toLowerCase()) ||
      c.name.toLowerCase().includes(clean)
    );
  },

  getPrimaryMuscleLabel(ex, matched) {
    const key = matched?.primary_muscles?.[0];
    return MUSCLE_LABELS_VI[key] || key || ex?.primary_muscle || "Toàn thân";
  },

  filterCatalogExercises(query) {
    const q = normalizeSearchText(query);
    const catalog = this.catalog || [];
    if (!q) return catalog;
    return catalog.filter((c) => {
      const muscleKey = c.primary_muscles?.[0] || "";
      const muscleLabel = MUSCLE_LABELS_VI[muscleKey] || "";
      const haystack = normalizeSearchText(
        `${c.name || ""} ${c.name_en || ""} ${c.id || ""} ${muscleKey} ${muscleLabel}`
      );
      return haystack.includes(q);
    });
  },

  ensureExerciseDropdown() {
    let menu = document.getElementById("planner-ex-dropdown");
    if (!menu) {
      menu = document.createElement("div");
      menu.id = "planner-ex-dropdown";
      menu.className = "ex-combobox-menu";
      menu.setAttribute("role", "listbox");
      menu.hidden = true;
      menu.addEventListener("mousedown", (e) => e.preventDefault());
      document.body.appendChild(menu);
    }

    if (!this._dropdownListenersBound) {
      this._dropdownListenersBound = true;
      document.addEventListener("mousedown", (e) => {
        if (!this._dropdownState) return;
        const activeMenu = document.getElementById("planner-ex-dropdown");
        if (activeMenu && (activeMenu === e.target || activeMenu.contains(e.target))) return;
        if (this._dropdownState.combobox?.contains(e.target)) return;
        this.closeExerciseDropdown();
      });
      const reposition = (e) => {
        if (!this._dropdownState) return;
        const activeMenu = document.getElementById("planner-ex-dropdown");
        if (e?.type === "scroll" && activeMenu && (e.target === activeMenu || activeMenu.contains(e.target))) {
          return;
        }
        this.positionExerciseDropdown();
      };
      window.addEventListener("scroll", reposition, { capture: true, passive: true });
      window.addEventListener("resize", reposition, { passive: true });
    }

    return menu;
  },

  positionExerciseDropdown() {
    const state = this._dropdownState;
    const menu = document.getElementById("planner-ex-dropdown");
    if (!state || !menu || menu.hidden) return;
    const rect = state.input.getBoundingClientRect();
    if (!state.input.isConnected || (rect.width === 0 && rect.height === 0)) {
      this.closeExerciseDropdown();
      return;
    }

    const gap = 4;
    const maxMenuHeight = 280;
    const viewportW = window.innerWidth;
    const viewportH = window.innerHeight;
    const menuWidth = Math.min(Math.max(rect.width, 280), viewportW - 16);
    const left = Math.max(8, Math.min(rect.left, viewportW - menuWidth - 8));
    const spaceBelow = viewportH - rect.bottom - gap - 12;
    const spaceAbove = rect.top - gap - 12;
    const openUpward = spaceBelow < 180 && spaceAbove > spaceBelow;
    const availableHeight = openUpward ? spaceAbove : spaceBelow;

    menu.style.left = `${left}px`;
    menu.style.width = `${menuWidth}px`;
    menu.style.maxHeight = `${Math.max(120, Math.min(maxMenuHeight, availableHeight))}px`;
    if (openUpward) {
      menu.style.top = "auto";
      menu.style.bottom = `${viewportH - rect.top + gap}px`;
    } else {
      menu.style.bottom = "auto";
      menu.style.top = `${rect.bottom + gap}px`;
    }
  },

  closeExerciseDropdown() {
    const menu = document.getElementById("planner-ex-dropdown");
    if (menu) {
      menu.hidden = true;
      menu.innerHTML = "";
    }
    if (this._dropdownState) {
      this._dropdownState.input?.setAttribute("aria-expanded", "false");
      this._dropdownState.toggleBtn?.classList.remove("is-open");
      this._dropdownState = null;
    }
  },

  setDropdownActiveIndex(nextIndex) {
    const menu = document.getElementById("planner-ex-dropdown");
    if (!menu || !this._dropdownState) return;
    const options = Array.from(menu.querySelectorAll(".ex-combobox-option"));
    if (options.length === 0) {
      this._dropdownState.activeIndex = -1;
      return;
    }
    const clamped = ((nextIndex % options.length) + options.length) % options.length;
    options.forEach((opt, idx) => opt.classList.toggle("is-active", idx === clamped));
    this._dropdownState.activeIndex = clamped;
    options[clamped].scrollIntoView({ block: "nearest" });
  },

  selectDropdownOption(optionEl) {
    const state = this._dropdownState;
    if (!state || !optionEl) return;
    const optType = optionEl.getAttribute("data-option-type");
    const exId = optionEl.getAttribute("data-ex-id") || "custom";
    const { input, tr, updateMatch } = state;
    const muscleInput = tr.querySelector(".ex-row-muscle");

    if (optType === "catalog") {
      const item = (this.catalog || []).find((c) => c.id === exId);
      if (item) {
        input.value = item.name;
        tr.setAttribute("data-ex-id", item.id);
        if (muscleInput) {
          const muscleText = this.getPrimaryMuscleLabel(null, item);
          muscleInput.value = muscleText;
          tr.dataset.lastAutoMuscle = muscleText;
          tr.dataset.muscleCustomized = "0";
        }
      }
      updateMatch();
      this.closeExerciseDropdown();
    } else if (optType === "custom-empty") {
      input.value = "";
      tr.setAttribute("data-ex-id", "custom");
      updateMatch();
      this.closeExerciseDropdown();
      input.focus();
    } else if (optType === "custom-typed") {
      tr.setAttribute("data-ex-id", "custom");
      updateMatch();
      this.closeExerciseDropdown();
    }
  },

  openExerciseDropdown(inputEl, tr, { showAll = false, updateMatch = () => {} } = {}) {
    const menu = this.ensureExerciseDropdown();
    if ((!this.catalog || this.catalog.length === 0) && !this._catalogLoading) {
      this._catalogLoading = true;
      API.exercises.list()
        .then((res) => {
          this.catalog = res?.exercises || [];
          if (this._dropdownState?.input === inputEl && inputEl.isConnected) {
            this.openExerciseDropdown(inputEl, tr, { showAll: this._dropdownState.showAll, updateMatch });
          }
        })
        .catch(() => {})
        .finally(() => {
          this._catalogLoading = false;
        });
    }

    if (this._dropdownState && this._dropdownState.input !== inputEl) {
      this._dropdownState.input?.setAttribute("aria-expanded", "false");
      this._dropdownState.toggleBtn?.classList.remove("is-open");
    }

    const rawQuery = inputEl.value.trim();
    const listAll = showAll || !rawQuery;
    const matches = listAll ? (this.catalog || []) : this.filterCatalogExercises(rawQuery);
    const currentMatchedId = this.findCatalogMatch(rawQuery)?.id || null;

    let optionsHtml = matches.map((c) => {
      const muscleKey = c.primary_muscles?.[0] || "";
      const muscleText = MUSCLE_LABELS_VI[muscleKey] || muscleKey || "Toàn thân";
      const isSelected = currentMatchedId === c.id;
      return `
        <button type="button" class="ex-combobox-option${isSelected ? " is-selected" : ""}" role="option" aria-selected="${isSelected ? "true" : "false"}" data-option-type="catalog" data-ex-id="${escapeHtml(c.id)}">
          <span class="ex-combobox-option-title">${escapeHtml(c.name)}</span>
          <span class="ex-combobox-option-sub">${escapeHtml(c.name_en || c.id)} · ${escapeHtml(muscleText)}</span>
        </button>
      `;
    }).join("");

    if (listAll) {
      optionsHtml += `
        <button type="button" class="ex-combobox-option ex-combobox-option-custom" role="option" aria-selected="false" data-option-type="custom-empty" data-ex-id="custom">
          <span class="ex-combobox-option-title">Bài tập tự do (Tự nhập tên)</span>
          <span class="ex-combobox-option-sub">Ngoài thư viện 28 bài · Chế độ Không Camera AI</span>
        </button>
      `;
    } else if (matches.length === 0) {
      optionsHtml = `
        <button type="button" class="ex-combobox-option ex-combobox-option-custom" role="option" aria-selected="false" data-option-type="custom-typed" data-ex-id="custom">
          <span class="ex-combobox-option-title">Dùng bài tập tự do: "${escapeHtml(rawQuery)}"</span>
          <span class="ex-combobox-option-sub">Không có trong thư viện 28 bài · Chế độ Không Camera AI</span>
        </button>
      `;
    }

    menu.innerHTML = optionsHtml;
    menu.querySelectorAll(".ex-combobox-option").forEach((opt) => {
      opt.addEventListener("click", () => this.selectDropdownOption(opt));
    });

    const combobox = inputEl.closest(".ex-combobox");
    const toggleBtn = tr.querySelector(".ex-combobox-toggle");
    this._dropdownState = {
      input: inputEl,
      tr,
      combobox,
      toggleBtn,
      showAll: listAll,
      activeIndex: -1,
      updateMatch,
    };

    inputEl.setAttribute("aria-expanded", "true");
    toggleBtn?.classList.add("is-open");
    menu.hidden = false;
    this.positionExerciseDropdown();

    if (showAll) {
      const selectedOpt = menu.querySelector(".ex-combobox-option.is-selected");
      selectedOpt?.scrollIntoView({ block: "nearest" });
    }
  },

  buildEditExerciseRowHtml(ex, rowIdx) {
    const matched = this.findCatalogMatch(ex.name) || (this.catalog || []).find((c) => c.id === ex.id);
    const exId = matched?.id || ex.id || "custom";
    const isKnown = Boolean(exId && exId !== "custom");
    const muscleLabel = this.getPrimaryMuscleLabel(ex, matched);
    const badgeHtml = isKnown
      ? `<div class="ex-match-status" style="font-size: 0.72rem; color: var(--accent-amber); margin-top: 3px; display: none; align-items: center; gap: 4px;"></div>`
      : `<div class="ex-match-status" style="font-size: 0.72rem; color: var(--accent-amber); margin-top: 3px; display: flex; align-items: center; gap: 4px;"><span>🎯</span> <span>Tự do (Không dùng Camera AI)</span></div>`;

    const rowIdxAttr = rowIdx !== undefined && rowIdx !== null ? ` data-row-idx="${escapeHtml(rowIdx)}"` : "";
    const muscleValue = ex.primary_muscle || muscleLabel;
    const isTimedReps = /^\d+\s*(s|giây|sec)\b/i.test(String(ex.reps ?? "").trim());
    const holdTitle = isTimedReps
      ? "Bài tính theo giây đã nhập ở cột Reps / Thời lượng (đặt 0)"
      : "Thời gian giữ mỗi rep (giây)";

    return `
      <tr${rowIdxAttr} data-ex-id="${escapeHtml(exId)}">
        <td>
          <div class="ex-combobox">
            <input type="text" class="form-control ex-row-name" value="${escapeHtml(ex.name || "")}" placeholder="Chọn bài từ 28 bài chuẩn hoặc tự gõ..." autocomplete="off" role="combobox" aria-autocomplete="list" aria-expanded="false" />
            <button type="button" class="ex-combobox-toggle" aria-label="Mở danh sách bài tập" title="Chọn từ thư viện 28 bài tập" tabindex="-1">
              <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M4 6l4 4 4-4" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>
            </button>
          </div>
          ${badgeHtml}
        </td>
        <td class="col-num"><input type="number" inputmode="numeric" class="form-control ex-num-input ex-row-sets" value="${escapeHtml(ex.sets ?? 3)}" min="1" max="10" /></td>
        <td class="col-num"><input type="text" class="form-control ex-num-input ex-row-reps" value="${escapeHtml(ex.reps ?? "12")}" title="Nhập số reps (vd: 12) hoặc thời lượng giữ tĩnh (vd: 45s)" /></td>
        <td class="col-num"><input type="number" inputmode="numeric" class="form-control ex-num-input ex-row-hold${isTimedReps && Number(ex.hold_seconds ?? 0) === 0 ? " is-timed-hold-na" : ""}" value="${escapeHtml(ex.hold_seconds ?? 0)}" min="0" max="180" title="${holdTitle}" /></td>
        <td class="col-num"><input type="number" inputmode="numeric" class="form-control ex-num-input ex-row-rest" value="${escapeHtml(ex.rest_sec ?? 60)}" min="10" max="300" /></td>
        <td><input type="text" class="form-control ex-row-muscle" value="${escapeHtml(muscleValue)}" /></td>
        <td class="col-num"><button type="button" class="btn btn-icon btn-sm btn-del-ex-row" style="color: var(--accent-crimson);">🗑️</button></td>
      </tr>
    `;
  },

  resetState() {
    this.scheduleData = null;
    this.catalog = [];
    this.activeDayIndex = 0;
    const container = document.getElementById("view-planner");
    if (container) container.innerHTML = "";
  },

  async render(forceRefresh = false) {
    const container = document.getElementById("view-planner");
    if (!container) return;

    if (!forceRefresh && this.scheduleData && container.children.length > 0) {
      return;
    }

    try {
      const [schedule, catalogRes] = await Promise.all([
        API.planner.getWeek(),
        API.exercises.list().catch(() => ({ exercises: [] })),
      ]);
      this.scheduleData = schedule;
      this.catalog = catalogRes?.exercises || [];
      this.activeDayIndex = this.scheduleData.today_weekday_index ?? 0;
      this.renderContent();
    } catch (err) {
      console.error("Planner load error:", err);
      container.innerHTML = `<div class="fitsense-card" style="color: var(--accent-crimson);">Lỗi tải lịch tập: ${escapeHtml(err.message)}</div>`;
    }
  },

  renderContent() {
    const container = document.getElementById("view-planner");
    if (!container || !this.scheduleData) return;
    this.closeExerciseDropdown();

    const schedule = this.scheduleData.schedule || [];
    const todayName = this.scheduleData.today_name || "Thứ 2";
    const warnings = this.scheduleData.warnings || {};
    const activeDay = schedule[this.activeDayIndex] || schedule[0];
    const dayWarnings = warnings[activeDay.day] || [];
    const isTodayActive = activeDay.day.toLowerCase() === todayName.toLowerCase();
    const activeTotalEx = Number.isFinite(activeDay.total_exercise_count)
      ? activeDay.total_exercise_count
      : (activeDay.exercises?.filter((ex) => !ex.paused).length || 0);
    const activeDoneEx = Number.isFinite(activeDay.completed_exercise_count)
      ? activeDay.completed_exercise_count
      : 0;
    const isActiveDayDone = !activeDay.is_rest && Boolean(activeDay.is_completed || (activeTotalEx > 0 && activeDoneEx >= activeTotalEx));
    const isActiveDayPartial = !activeDay.is_rest && !isActiveDayDone && activeDoneEx > 0;
    const formatCompletedSummary = (ex) => {
      if (!ex?.is_completed) return "";
      const sec = Number(ex.completed_duration_sec) || 0;
      const reps = Number(ex.completed_reps) || 0;
      if (ex.completed_is_timed && sec > 0) {
        if (sec >= 60 && sec % 60 !== 0) return `${Math.floor(sec / 60)}p ${String(sec % 60).padStart(2, "0")}s`;
        return `${sec}s`;
      }
      if (reps > 0) return `${reps} reps`;
      if (sec > 0) return `${sec}s`;
      return "";
    };

    container.innerHTML = `
      <div class="view-header">
        <div class="view-title-group">
          <h2>📅 Kế hoạch Tuần & Trợ lý AI <span class="badge badge-primary" style="font-size: 0.82rem; vertical-align: middle; margin-left: 0.5rem; font-weight: 600;" title="Tự động chuyển sang tuần mới & AI tái cấu trúc mỗi Thứ 2">Tuần ${this.scheduleData.week_number || 1}</span></h2>
          <p>Lịch phân bổ nhóm cơ tối ưu phục hồi sinh học · Tự động chuyển tuần &amp; AI tái cấu trúc mỗi Thứ 2.</p>
        </div>
        <div class="planner-toolbar">
          <button class="btn btn-outline" id="btn-toggle-upload-plan" title="Nhập giáo án cá nhân từ file JSON hoặc CSV">
            📤 Tải lên file giáo án
          </button>
          <button class="btn btn-outline" id="btn-download-sample-plan" title="Tải về file JSON mẫu để tham khảo cấu trúc giáo án">
            ⬇️ Tải JSON mẫu
          </button>
          <select class="form-select" id="planner-goal" aria-label="Mục tiêu giáo án AI">
            <option value="">Theo hồ sơ</option>
            <option value="endurance" ${this.generationGoal === "endurance" ? "selected" : ""}>Sức bền</option>
            <option value="flexibility" ${this.generationGoal === "flexibility" ? "selected" : ""}>Dẻo dai</option>
            <option value="fat_loss" ${this.generationGoal === "fat_loss" ? "selected" : ""}>Đốt mỡ</option>
          </select>
          <button class="btn btn-primary" id="btn-generate-ai" title="AI tự động phân tích và tạo lịch tập tối ưu">
            🤖 Tạo lịch bằng AI
          </button>
          <button class="btn btn-outline" id="btn-reset-planner" title="Khôi phục về giáo án chuẩn ban đầu">
            🔄 Đặt lại mẫu
          </button>
        </div>
      </div>

      ${this.scheduleData.week_restructure_summary?.volume_note ? `
        <div class="fitsense-card" id="planner-auto-restructure-banner" style="margin-bottom: 1.25rem; border-left: 4px solid var(--accent-emerald); background: rgba(16, 185, 129, 0.06);">
          <div style="display: flex; align-items: flex-start; gap: 0.75rem; flex-wrap: wrap;">
            <span style="font-size: 1.25rem;">🤖</span>
            <div style="flex: 1; min-width: 240px;">
              <div style="font-size: 0.92rem; font-weight: 800; color: var(--text-primary); margin-bottom: 0.2rem;">
                AI đã tự động chuyển sang Tuần ${escapeHtml(this.scheduleData.week_number || 1)} &amp; tái cấu trúc giáo án
              </div>
              <div style="font-size: 0.85rem; color: var(--text-secondary);">
                ${escapeHtml(this.scheduleData.week_restructure_summary.volume_note)}
              </div>
              ${(this.scheduleData.week_restructure_summary.fatigued_muscles_avoided?.length || this.scheduleData.week_restructure_summary.swapped_exercises?.length) ? `
                <div style="display: flex; flex-wrap: wrap; gap: 0.4rem; margin-top: 0.45rem;">
                  ${this.scheduleData.week_restructure_summary.fatigued_muscles_avoided?.length ? `<span class="badge badge-outline" style="font-size: 0.74rem;">Tránh đầu tuần: ${escapeHtml(this.scheduleData.week_restructure_summary.fatigued_muscles_avoided.join(", "))}</span>` : ""}
                  ${this.scheduleData.week_restructure_summary.swapped_exercises?.length ? `<span class="badge badge-outline" style="font-size: 0.74rem;">Điều chỉnh bài: ${escapeHtml(this.scheduleData.week_restructure_summary.swapped_exercises.slice(0, 3).join("; "))}</span>` : ""}
                </div>
              ` : ""}
            </div>
          </div>
        </div>
      ` : ""}

      <!-- Upload Custom Plan Collapsible Box -->
      <div class="fitsense-card" id="box-upload-plan" style="display: none; margin-bottom: 1.5rem; border-color: var(--accent-cyan); background: rgba(56, 189, 248, 0.04);">
        <h4 style="font-size: 1.05rem; font-weight: 700; margin-bottom: 0.5rem; display: flex; align-items: center; gap: 0.5rem;">
          📤 Nạp Kế hoạch Cá nhân từ File (.JSON hoặc .CSV)
        </h4>
        <p style="font-size: 0.85rem; color: var(--text-secondary); margin-bottom: 1rem;">
          Hệ thống hỗ trợ nạp giáo án tự thiết kế từ file JSON hoặc CSV. Bạn cũng có thể tải file JSON mẫu về để chỉnh sửa rồi nạp lại.
        </p>
        <div class="custom-file-upload-wrap" style="display: flex; gap: 0.75rem; align-items: center; flex-wrap: wrap;">
          <input type="file" id="file-plan-upload-input" accept=".json,.csv" style="display: none;" />
          <label for="file-plan-upload-input" class="btn btn-outline btn-sm custom-file-trigger" style="cursor: pointer; display: inline-flex; align-items: center; gap: 0.5rem; user-select: none;">
            <span>📁</span>
            <span>Chọn tệp tin (.JSON / .CSV)</span>
          </label>
          <span id="file-plan-upload-name" class="custom-file-name" style="font-size: 0.85rem; color: var(--text-secondary); max-width: 280px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; padding: 0.4rem 0.85rem; background: var(--bg-surface); border: 1px dashed var(--border-color); border-radius: var(--radius-sm); transition: all var(--transition-fast);">
            Chưa có tệp nào được chọn
          </span>
          <button class="btn btn-primary btn-sm" id="btn-apply-uploaded-plan">
            ✅ Nạp kế hoạch từ file này
          </button>
        </div>
      </div>

      <!-- 7-Day Interactive Tabs -->
      <div class="day-tabs">
        ${schedule.map((d, idx) => {
          const isToday = d.day.toLowerCase() === todayName.toLowerCase();
          const isActive = idx === this.activeDayIndex;
          const totalEx = Number.isFinite(d.total_exercise_count)
            ? d.total_exercise_count
            : (d.exercises?.filter((ex) => !ex.paused).length || 0);
          const doneEx = Number.isFinite(d.completed_exercise_count) ? d.completed_exercise_count : 0;
          const isDayDone = !d.is_rest && Boolean(d.is_completed || (totalEx > 0 && doneEx >= totalEx));
          const isDayPartial = !d.is_rest && !isDayDone && doneEx > 0;
          const dayStatusText = d.is_rest
            ? "Nghỉ ngơi"
            : isDayDone
              ? "✅ Đã xong"
              : isDayPartial
                ? `${doneEx}/${totalEx} bài xong`
                : `${d.exercises?.length || 0} bài tập`;
          return `
            <div class="day-tab ${isActive ? 'active' : ''} ${isToday ? 'today' : ''} ${d.is_rest ? 'is-rest' : ''} ${isDayDone ? 'is-completed' : ''} ${isDayPartial ? 'is-partial' : ''}" data-idx="${idx}">
              <span class="day-name">${escapeHtml(d.day)}</span>
              <span class="day-status">${dayStatusText}</span>
            </div>
          `;
        }).join("")}
      </div>

      <!-- Active Day Detail Card -->
      <div class="fitsense-card day-content-card">
        <div class="day-content-header">
          <div>
            <span style="font-size: 0.8rem; font-weight: 700; color: var(--accent-cyan); text-transform: uppercase;">
              Buổi tập ${escapeHtml(activeDay.day)} ${isTodayActive ? '(Hôm nay)' : ''}
            </span>
            <div class="day-focus-badge" style="display: flex; align-items: center; gap: 0.5rem; flex-wrap: wrap;">
              <span>${escapeHtml(activeDay.focus)}</span>
              ${isActiveDayDone
                ? `<span class="badge badge-completed-day">✅ Đã hoàn thành buổi tập${activeTotalEx > 0 ? ` (${activeDoneEx}/${activeTotalEx})` : ""}</span>`
                : (isActiveDayPartial
                  ? `<span class="badge badge-partial-day">📊 Đã xong ${activeDoneEx}/${activeTotalEx} bài</span>`
                  : "")}
            </div>
          </div>
          ${activeDay.exercises?.some(ex => ex.paused) ? `<span class="badge">⚠️ Có bài tạm ngừng; hãy đổi bài trước khi tập.</span>` : activeDay.is_rest
            ? `<span class="badge badge-beginner" style="font-size: 0.9rem; padding: 0.4rem 0.9rem;">🛌 Nghỉ ngơi hồi phục (Rest Day)</span>`
            : (isTodayActive
                ? `<button class="btn btn-emerald btn-sm" id="btn-start-day-workout">${isActiveDayDone ? `🔁 Tập lại buổi hôm nay (${escapeHtml(activeDay.day)})` : `🚀 Bắt đầu tập buổi hôm nay (${escapeHtml(activeDay.day)})`}</button>`
                : `<button class="btn btn-primary btn-sm" id="btn-start-day-workout" style="background: linear-gradient(135deg, #0284c7, #0ea5e9); border: none;" title="Tập giáo án ${escapeHtml(activeDay.day)} thay cho hôm nay, AI sẽ tự động phân bổ lại các ngày còn lại">${isActiveDayDone ? `🔁 Tập lại buổi ${escapeHtml(activeDay.day)}` : `🔀 Tập buổi ${escapeHtml(activeDay.day)} thay cho hôm nay`}</button>`
              )
          }
        </div>

        <div class="ai-reason-box">
          💡 <b>Cơ sở khoa học / Gợi ý AI:</b> ${escapeHtml(activeDay.ai_reason)}
        </div>

        ${dayWarnings.length > 0 ? `
          <div class="recovery-warning-box">
            <span>⚠️</span>
            <div>
              <strong>Cảnh báo phục hồi cơ bắp:</strong>
              <div>${dayWarnings.map((w) => escapeHtml(w)).join(" • ")}</div>
            </div>
          </div>
        ` : ""}

        ${activeDay.exercises && activeDay.exercises.length > 0 ? `
          <div class="planner-exercise-grid">
            ${activeDay.exercises.map((ex, exIdx) => {
              const completedSummary = formatCompletedSummary(ex);
              return `
              <div class="planner-ex-card${ex.is_completed ? " is-completed" : ""}">
                <div class="ex-card-top">
                  <div>
                    <div class="ex-card-title">${escapeHtml(ex.name)}${ex.paused ? " – Tạm ngừng" : ""}</div>
                    ${ex.is_completed ? `<div class="ex-done-badge">✅ Đã hoàn thành${completedSummary ? ` · ${escapeHtml(completedSummary)}` : ""}</div>` : ""}
                    <div style="font-size: 0.78rem; color: var(--text-muted); margin-top: 0.2rem;">
                      Thiết bị: ${escapeHtml(ex.equipment || "Bodyweight")}
                    </div>
                  </div>
                  <span class="badge ${ex.difficulty === 'Advanced' ? 'badge-advanced' : ex.difficulty === 'Intermediate' ? 'badge-intermediate' : 'badge-beginner'}">
                    ${escapeHtml(DIFFICULTY_LABELS_VI[ex.difficulty] || ex.difficulty || 'Cơ bản')}
                  </span>
                </div>

                <div class="ex-card-metrics">
                  <span class="ex-metric">🔢 <strong>${ex.sets}</strong> hiệp</span>
                  <span class="ex-metric">🎯 <strong>${escapeHtml(ex.reps)}</strong>${/^\d+\s*(s|giây|sec)\b/i.test(String(ex.reps || "")) ? "" : " reps"}</span>
                  ${ex.hold_seconds > 0 ? `<span class="ex-metric">Giữ <strong>${ex.hold_seconds}s</strong> mỗi rep</span>` : ""}
                  <span class="ex-metric">⏱️ Nghỉ <strong>${ex.rest_sec ?? 60}s</strong></span>
                </div>

                <div class="ex-card-muscles">
                  <span class="muscle-pill">${escapeHtml(ex.primary_muscle || "Toàn thân")}</span>
                  ${ex.secondary_muscle ? `<span class="muscle-pill">${escapeHtml(ex.secondary_muscle)}</span>` : ""}
                </div>

                <div class="ex-card-actions">
                  <button class="btn btn-outline btn-sm btn-swap-exercise" data-ex-index="${exIdx}" ${ex.id ? "" : "disabled"}>
                    🔄 Đổi bài tập
                  </button>
                  <button class="btn ${ex.is_completed ? "btn-outline" : "btn-primary"} btn-sm btn-start-planner-ex" data-ex-index="${exIdx}" ${ex.id && !activeDay.exercises.some(item => item.paused) ? "" : 'disabled title="Buổi tập có bài tạm ngừng hoặc bài không có trong thư viện"'}>
                    ${ex.is_completed ? "🔁 Tập lại" : "▶️ Tập bài này"}
                  </button>
                </div>
              </div>
            `;
            }).join("")}
          </div>
        ` : `
          <div style="text-align: center; padding: 3rem 1rem; color: var(--text-muted);">
            <div style="font-size: 3rem; margin-bottom: 0.5rem;">🛌</div>
            <h3 style="font-size: 1.25rem; font-weight: 700; color: var(--text-primary); margin-bottom: 0.3rem;">Ngày Nghỉ Phục Hồi Toàn Diện</h3>
            <p style="font-size: 0.9rem; max-width: 480px; margin: 0 auto;">
              Nghỉ ngơi 48-72h giữa các nhóm cơ giúp sợi cơ tổng hợp protein, phục hồi lượng glycogen dự trữ và ngăn ngừa chấn thương.
            </p>
          </div>
        `}

        <!-- Day Plan Editor Collapsible Box -->
        <div style="margin-top: 1.5rem; border-top: 1px solid var(--border-subtle); padding-top: 1.25rem;">
          <details id="details-edit-day" style="cursor: pointer;">
            <summary style="font-size: 0.95rem; font-weight: 700; color: var(--accent-cyan); display: flex; align-items: center; gap: 0.5rem;">
              ✏️ Tự chỉnh sửa giáo án ${activeDay.day}
            </summary>
            <div style="margin-top: 1rem; cursor: default;">
              <div class="form-group">
                <label class="form-label">Trọng tâm buổi tập:</label>
                <input type="text" class="form-control" id="edit-day-focus" value="${escapeHtml(activeDay.focus)}" />
              </div>

              <div class="form-group" style="display: flex; align-items: center; gap: 0.5rem; margin-bottom: 1rem;">
                <input type="checkbox" id="edit-day-is-rest" ${activeDay.is_rest ? "checked" : ""} style="width: 18px; height: 18px;" />
                <label for="edit-day-is-rest" style="font-size: 0.88rem; font-weight: 600;">Đặt ngày này thành Ngày nghỉ phục hồi (Rest Day)</label>
              </div>

              <div id="edit-day-exercises-container" style="${activeDay.is_rest ? "display: none;" : ""}">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.5rem;">
                  <h5 style="font-size: 0.88rem; font-weight: 700;">Danh sách bài tập trong ngày:</h5>
                  <button class="btn btn-outline btn-sm" id="btn-add-exercise-row" type="button">➕ Thêm bài tập</button>
                </div>

                <div class="table-wrapper">
                  <table class="fitsense-table" id="table-edit-day-exercises">
                    <thead>
                      <tr>
                        <th style="width: 31%;">Tên bài tập (28 bài / tự nhập)</th>
                        <th class="col-num" style="width: 8.5%;">Sets</th>
                        <th class="col-num" style="width: 10.5%;" title="Số reps (vd: 12) hoặc thời lượng giữ (vd: 45s)">Reps / Thời lượng</th>
                        <th class="col-num" style="width: 9%;" title="Thời gian giữ mỗi rep (để 0 nếu bài tính theo giây)">Giữ/rep (s)</th>
                        <th class="col-num" style="width: 9%;">Nghỉ (s)</th>
                        <th style="width: 24%;">Nhóm cơ</th>
                        <th class="col-num" style="width: 8%;">Xóa</th>
                      </tr>
                    </thead>
                    <tbody>
                      ${(activeDay.exercises || []).map((ex, i) => this.buildEditExerciseRowHtml(ex, i)).join("")}
                    </tbody>
                  </table>
                </div>
              </div>

              <div style="margin-top: 1rem; display: flex; justify-content: flex-end;">
                <button class="btn btn-primary btn-sm" id="btn-save-day-edit">
                  💾 Lưu chỉnh sửa ${activeDay.day}
                </button>
              </div>
            </div>
          </details>
        </div>
      </div>
    `;

    // Tab switcher events
    container.querySelectorAll(".day-tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        const idx = parseInt(tab.getAttribute("data-idx"), 10);
        this.activeDayIndex = idx;
        this.renderContent();
      });
    });

    // Generate AI button
    container.querySelector("#planner-goal")?.addEventListener("change", event => {
      this.generationGoal = event.target.value;
    });
    container.querySelector("#btn-generate-ai")?.addEventListener("click", async () => {
      const btn = container.querySelector("#btn-generate-ai");
      btn.disabled = true;
      btn.innerHTML = `⏳ AI đang phân tích thể trạng...`;
      try {
        const result = await API.planner.generate(this.generationGoal || undefined);
        Toast.success(result.message || "Tạo lịch tập thành công!");
        document.dispatchEvent(new CustomEvent("capy:schedule-changed", {
          detail: {source: "planner", message: result.message || "Đã tạo lịch tập mới."},
        }));
        this.scheduleData = await API.planner.getWeek();
        this.renderContent();
      } catch (e) {
        Toast.error("Không thể tạo lịch: " + e.message);
      } finally {
        btn.disabled = false;
        btn.innerHTML = `🤖 Tạo lịch bằng AI`;
      }
    });

    // Reset button
    container.querySelector("#btn-reset-planner")?.addEventListener("click", async () => {
      const confirmed = await showConfirmModal({
        title: "Đặt Lại Kế Hoạch Tuần",
        subtitle: "Khôi phục giáo án mặc định",
        icon: "🔄",
        message: "Bạn có chắc chắn muốn đặt lại kế hoạch tuần về cấu trúc mặc định chuẩn khoa học ban đầu không?",
        confirmText: "Đặt lại ngay",
        cancelText: "Hủy bỏ",
        confirmClass: "btn btn-primary",
      });
      if (confirmed) {
        try {
          await API.planner.reset();
          Toast.info("Đã đặt lại lịch tập tuần.");
          document.dispatchEvent(new CustomEvent("capy:schedule-changed", {
            detail: {source: "planner", message: "Đã đặt lại lịch tập tuần."},
          }));
          this.scheduleData = await API.planner.getWeek();
          this.renderContent();
        } catch (e) {
          Toast.error(e.message);
        }
      }
    });

    // Toggle upload custom plan box
    container.querySelector("#btn-toggle-upload-plan")?.addEventListener("click", () => {
      const box = container.querySelector("#box-upload-plan");
      if (box) box.style.display = box.style.display === "none" ? "block" : "none";
    });

    // Download sample template plan JSON
    container.querySelector("#btn-download-sample-plan")?.addEventListener("click", async () => {
      try {
        const data = await API.planner.template();
        const jsonStr = JSON.stringify(data.template, null, 2);
        const blob = new Blob([jsonStr], { type: "application/json" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = data.filename || "fitsense_plan_template.json";
        a.click();
        URL.revokeObjectURL(url);
        Toast.success("Đã tải file JSON mẫu thành công!");
      } catch (e) {
        Toast.error("Không thể tải file mẫu: " + e.message);
      }
    });

    // Sync custom file input label & filename
    const filePlanInput = container.querySelector("#file-plan-upload-input");
    const filePlanName = container.querySelector("#file-plan-upload-name");
    filePlanInput?.addEventListener("change", (e) => {
      const file = e.target.files?.[0];
      if (file && filePlanName) {
        filePlanName.textContent = `📄 ${file.name}`;
        filePlanName.style.color = "var(--accent-cyan)";
        filePlanName.style.borderColor = "var(--accent-cyan)";
        filePlanName.style.borderStyle = "solid";
        filePlanName.style.background = "rgba(56, 189, 248, 0.08)";
      } else if (filePlanName) {
        filePlanName.textContent = "Chưa có tệp nào được chọn";
        filePlanName.style.color = "var(--text-secondary)";
        filePlanName.style.borderColor = "var(--border-color)";
        filePlanName.style.borderStyle = "dashed";
        filePlanName.style.background = "var(--bg-surface)";
      }
    });

    // Apply uploaded plan
    container.querySelector("#btn-apply-uploaded-plan")?.addEventListener("click", async () => {
      const fileInput = container.querySelector("#file-plan-upload-input");
      const file = fileInput?.files?.[0];
      if (!file) {
        Toast.warning("Vui lòng chọn 1 file .json hoặc .csv trước!");
        return;
      }
      const reader = new FileReader();
      reader.onload = async (e) => {
        try {
          const content = e.target.result;
          const res = await API.planner.upload(content, file.name);
          Toast.success(res.message);
          document.dispatchEvent(new CustomEvent("capy:schedule-changed", {
            detail: {source: "planner", message: res.message || "Đã nạp giáo án mới."},
          }));
          this.scheduleData = await API.planner.getWeek();
          this.renderContent();
        } catch (err) {
          Toast.error(err.message);
        }
      };
      reader.readAsText(file);
    });

    // Toggle rest day in editor
    const isRestCheckbox = container.querySelector("#edit-day-is-rest");
    isRestCheckbox?.addEventListener("change", (e) => {
      if (e.target.checked) this.closeExerciseDropdown();
      const exContainer = container.querySelector("#edit-day-exercises-container");
      if (exContainer) exContainer.style.display = e.target.checked ? "none" : "block";
    });

    const editDayDetails = container.querySelector("#details-edit-day");
    editDayDetails?.addEventListener("toggle", () => {
      if (!editDayDetails.open) this.closeExerciseDropdown();
    });

    // Helper to dynamically update row metadata, combobox dropdown, and delete action
    const attachEditRowListeners = (tr) => {
      const nameInput = tr.querySelector(".ex-row-name");
      const repsInput = tr.querySelector(".ex-row-reps");
      const holdInput = tr.querySelector(".ex-row-hold");
      const toggleBtn = tr.querySelector(".ex-combobox-toggle");
      const statusDiv = tr.querySelector(".ex-match-status");
      const muscleInput = tr.querySelector(".ex-row-muscle");
      const delBtn = tr.querySelector(".btn-del-ex-row");

      const syncTimedHoldHint = () => {
        if (!holdInput) return;
        const timed = /^\d+\s*(s|giây|sec)\b/i.test(String(repsInput?.value || "").trim());
        const holdVal = Number(holdInput.value || 0);
        holdInput.classList.toggle("is-timed-hold-na", timed && holdVal === 0);
        holdInput.title = timed
          ? "Bài tính theo giây đã nhập ở cột Reps / Thời lượng (đặt 0)"
          : "Thời gian giữ mỗi rep (giây)";
      };
      repsInput?.addEventListener("input", syncTimedHoldHint);
      holdInput?.addEventListener("input", syncTimedHoldHint);

      tr.dataset.lastAutoMuscle = muscleInput?.value.trim() || "";
      tr.dataset.muscleCustomized = "0";

      muscleInput?.addEventListener("input", () => {
        const cur = muscleInput.value.trim();
        tr.dataset.muscleCustomized = (cur && cur !== tr.dataset.lastAutoMuscle) ? "1" : "0";
      });

      const updateMatch = () => {
        const val = nameInput?.value.trim() || "";
        const matched = this.findCatalogMatch(val);
        if (matched) {
          const muscleText = this.getPrimaryMuscleLabel(null, matched);
          tr.setAttribute("data-ex-id", matched.id);
          if (statusDiv) {
            statusDiv.innerHTML = "";
            statusDiv.style.display = "none";
          }
          const currentMuscle = muscleInput?.value.trim() || "";
          const canAutoUpdate =
            tr.dataset.muscleCustomized !== "1" ||
            !currentMuscle ||
            currentMuscle === "Toàn thân" ||
            currentMuscle === tr.dataset.lastAutoMuscle;
          if (muscleInput && canAutoUpdate) {
            muscleInput.value = muscleText;
            tr.dataset.lastAutoMuscle = muscleText;
            tr.dataset.muscleCustomized = "0";
          }
        } else {
          tr.setAttribute("data-ex-id", "custom");
          if (statusDiv) {
            statusDiv.innerHTML = `<span>🎯</span> <span>Tự do (Không dùng Camera AI)</span>`;
            statusDiv.style.color = "var(--accent-amber)";
            statusDiv.style.display = "flex";
          }
        }
      };

      nameInput?.addEventListener("input", () => {
        updateMatch();
        this.openExerciseDropdown(nameInput, tr, { showAll: false, updateMatch });
      });
      nameInput?.addEventListener("change", updateMatch);
      nameInput?.addEventListener("focus", () => {
        if (!nameInput.value.trim()) {
          this.openExerciseDropdown(nameInput, tr, { showAll: true, updateMatch });
        }
      });
      nameInput?.addEventListener("keydown", (e) => {
        const isOpenForInput = this._dropdownState?.input === nameInput;
        if (e.key === "ArrowDown") {
          e.preventDefault();
          if (!isOpenForInput) {
            this.openExerciseDropdown(nameInput, tr, { showAll: !nameInput.value.trim(), updateMatch });
            this.setDropdownActiveIndex(0);
          } else {
            this.setDropdownActiveIndex((this._dropdownState.activeIndex ?? -1) + 1);
          }
        } else if (e.key === "ArrowUp" && isOpenForInput) {
          e.preventDefault();
          this.setDropdownActiveIndex((this._dropdownState.activeIndex ?? 0) - 1);
        } else if (e.key === "Enter" && isOpenForInput && this._dropdownState.activeIndex >= 0) {
          e.preventDefault();
          const menu = document.getElementById("planner-ex-dropdown");
          const activeOpt = menu?.querySelectorAll(".ex-combobox-option")?.[this._dropdownState.activeIndex];
          if (activeOpt) this.selectDropdownOption(activeOpt);
        } else if (e.key === "Escape" && isOpenForInput) {
          e.preventDefault();
          e.stopPropagation();
          this.closeExerciseDropdown();
        } else if (e.key === "Tab" && isOpenForInput) {
          this.closeExerciseDropdown();
        }
      });

      toggleBtn?.addEventListener("mousedown", (e) => e.preventDefault());
      toggleBtn?.addEventListener("click", () => {
        if (this._dropdownState?.input === nameInput && this._dropdownState?.showAll) {
          this.closeExerciseDropdown();
        } else if (nameInput) {
          nameInput.focus();
          this.openExerciseDropdown(nameInput, tr, { showAll: true, updateMatch });
        }
      });

      delBtn?.addEventListener("click", () => {
        if (this._dropdownState?.tr === tr) this.closeExerciseDropdown();
        tr.remove();
      });

      tr.querySelectorAll(".ex-num-input").forEach((numInput) => {
        numInput.addEventListener("input", () => {
          numInput.classList.remove("is-invalid");
        });
      });
    };

    // Attach to existing rows
    container.querySelectorAll("#table-edit-day-exercises tbody tr").forEach((tr) => {
      attachEditRowListeners(tr);
    });

    // Add new exercise row
    container.querySelector("#btn-add-exercise-row")?.addEventListener("click", () => {
      const tbody = container.querySelector("#table-edit-day-exercises tbody");
      if (!tbody) return;
      const firstCat = this.catalog?.[0] || {
        id: "squat",
        name: "Squat thể dục",
        primary_muscles: ["quads"],
      };
      const rowHtml = this.buildEditExerciseRowHtml({
        id: firstCat.id || "squat",
        name: firstCat.name,
        sets: 3,
        reps: "12",
        hold_seconds: 0,
        rest_sec: 60,
        primary_muscle: this.getPrimaryMuscleLabel(null, firstCat),
      });
      const template = document.createElement("template");
      template.innerHTML = rowHtml.trim();
      const tr = template.content.firstElementChild;
      if (tr) {
        attachEditRowListeners(tr);
        tbody.appendChild(tr);
      }
    });

    // Save day edit
    container.querySelector("#btn-save-day-edit")?.addEventListener("click", async () => {
      const focus = container.querySelector("#edit-day-focus")?.value.trim() || "";
      const isRest = container.querySelector("#edit-day-is-rest")?.checked || false;
      const exercises = [];

      container.querySelectorAll("#table-edit-day-exercises .is-invalid").forEach((el) => {
        el.classList.remove("is-invalid");
      });

      if (!isRest) {
        const rows = Array.from(container.querySelectorAll("#table-edit-day-exercises tbody tr"));
        for (const tr of rows) {
          const nameInput = tr.querySelector(".ex-row-name");
          const name = nameInput?.value.trim();
          if (!name) continue;

          const setsInput = tr.querySelector(".ex-row-sets");
          const repsInput = tr.querySelector(".ex-row-reps");
          const holdInput = tr.querySelector(".ex-row-hold");
          const restInput = tr.querySelector(".ex-row-rest");

          const failField = (inputEl, msg) => {
            inputEl?.classList.add("is-invalid");
            inputEl?.focus();
            inputEl?.scrollIntoView({ block: "nearest" });
            Toast.error(`Bài "${name}": ${msg}`);
          };

          const sets = parseStrictInt(setsInput?.value);
          if (!Number.isInteger(sets) || sets < 1 || sets > 10) {
            failField(setsInput, "Sets phải là số nguyên từ 1 đến 10.");
            return;
          }

          const repsCheck = validateRepsInput(repsInput?.value);
          if (!repsCheck.valid) {
            failField(repsInput, "Reps phải từ 1–100 hoặc dạng thời gian 5s–300s (vd: 45s).");
            return;
          }

          const holdValue = parseStrictInt(holdInput?.value);
          if (!Number.isInteger(holdValue) || holdValue < 0 || holdValue > 180) {
            failField(holdInput, "Thời gian giữ (s) phải là số nguyên từ 0 đến 180.");
            return;
          }

          const restValue = parseStrictInt(restInput?.value);
          if (!Number.isInteger(restValue) || restValue < 10 || restValue > 300) {
            failField(restInput, "Thời gian nghỉ (s) phải là số nguyên từ 10 đến 300.");
            return;
          }

          const matched = this.findCatalogMatch(name);
          const exId = tr.getAttribute("data-ex-id") || matched?.id || "custom";
          const previous = activeDay.exercises?.[Number(tr.dataset.rowIdx)];
          const muscle = tr.querySelector(".ex-row-muscle")?.value.trim() || this.getPrimaryMuscleLabel(null, matched) || "Toàn thân";
          const eqList = Array.isArray(matched?.equipment) ? matched.equipment : [];
          const equipmentLabel = eqList.length > 0
            ? eqList.map((e) => EQUIPMENT_LABELS_VI[e] || e).join(", ")
            : "Bodyweight";
          const secList = Array.isArray(matched?.secondary_muscles) ? matched.secondary_muscles : [];
          const secondaryLabel = secList.length > 0
            ? secList.map((m) => MUSCLE_LABELS_VI[m] || m).join(", ")
            : "Core";
          exercises.push({
            ...(previous?.name === name ? previous : {}),
            id: exId,
            name,
            sets,
            reps: repsCheck.value,
            hold_seconds: holdValue,
            rest_sec: restValue,
            primary_muscle: muscle,
            secondary_muscle: secondaryLabel,
            equipment: equipmentLabel,
            difficulty: matched?.difficulty || "Beginner",
          });
        }
      }

      try {
        const res = await API.planner.updateDay(activeDay.day, focus, isRest, exercises);
        Toast.success(res.message);
        document.dispatchEvent(new CustomEvent("capy:schedule-changed", {
          detail: {source: "planner", message: res.message || "Đã cập nhật giáo án tập luyện."},
        }));
        this.scheduleData = await API.planner.getWeek();
        this.renderContent();
      } catch (err) {
        Toast.error("Lỗi lưu giáo án: " + err.message);
      }
    });

    // Helper for safe workout start with recovery warning check
    const startWorkoutWithSafetyCheck = async (
      exercise,
      workoutDay = activeDay.day,
      exerciseList = [exercise]
    ) => {
      if (!exercise?.id) {
        Toast.error("Bài tập này chưa có trong thư viện. Hãy chọn bài có thể mở trong HUD.");
        return;
      }
      if (dayWarnings.length > 0) {
        const confirmed = await showConfirmModal({
          title: `Cảnh Báo Phục Hồi Cơ Bắp (${activeDay.day})`,
          subtitle: "Bảo vệ nhóm cơ khỏi quá tải",
          icon: "⚠️",
          message: `
            <div style="background: rgba(245, 158, 11, 0.1); border-left: 3px solid var(--accent-amber); padding: 0.75rem 1rem; border-radius: 6px; margin-bottom: 0.85rem;">
              <ul style="margin: 0; padding-left: 1.2rem; color: var(--accent-amber); font-size: 0.9rem;">
                ${dayWarnings.map(w => `<li style="margin-bottom: 0.25rem;">${w}</li>`).join("")}
              </ul>
            </div>
            <p style="font-size: 0.9rem; margin-bottom: 0;">Nhóm cơ này có thể chưa phục hồi đủ 48 giờ. Bạn có muốn tiếp tục tập không?</p>
          `,
          confirmText: "Vẫn tiếp tục",
          cancelText: "Hủy bỏ",
          confirmClass: "btn btn-primary",
        });
        if (!confirmed) return;
      }
      window.startWorkoutSession(
        exercise.id,
        exercise.name,
        parseInt(exercise.reps, 10) || 12,
        workoutDay,
        exerciseList,
        exercise
      );
    };

    // Start entire day workout
    container.querySelector("#btn-start-day-workout")?.addEventListener("click", async (e) => {
      if (this._startingWorkout) return;
      const startDayBtn = e.currentTarget;
      this._startingWorkout = true;
      if (startDayBtn) startDayBtn.disabled = true;

      try {
        const isToday = activeDay.day.toLowerCase() === todayName.toLowerCase();
        if (!isToday) {
          const confirmed = await showConfirmModal({
            title: "Xác Nhận Đổi Buổi Tập",
            subtitle: "FitSense Adaptive Assistant",
            icon: "🔀",
            message: `
              <div style="background: rgba(56, 189, 248, 0.08); border-left: 3px solid var(--accent-cyan); padding: 0.75rem 1rem; border-radius: 6px; margin-bottom: 0.85rem;">
                Bạn đang chọn tập giáo án của <b>${activeDay.day}</b> thay cho buổi hôm nay (<b>${todayName}</b>).
              </div>
              <p style="margin-bottom: 0.5rem;">FitSense AI sẽ tự động chuyển buổi tập này về hôm nay và sắp xếp lại các ngày còn lại trong tuần để cân bằng nhóm cơ & ngày nghỉ.</p>
              <p style="color: var(--text-muted); font-size: 0.85rem; margin-bottom: 0;">Bạn có muốn tiếp tục không?</p>
            `,
            confirmText: "Đồng ý",
            cancelText: "Hủy bỏ",
            confirmClass: "btn btn-cyan",
          });
          if (!confirmed) return;
        }

        try {
          const res = await API.planner.startDayWorkout(activeDay.day, true);
          if (res.rearranged) {
            Toast.success(`✨ ${res.message}`);
            document.dispatchEvent(new CustomEvent("capy:schedule-changed", {
              detail: {source: "planner", message: res.message || "Đã đổi lịch tập xong rồi nhé!"},
            }));
            this.scheduleData = await API.planner.getWeek();
            const newTodayIdx = this.scheduleData.schedule.findIndex(d => d.day.toLowerCase() === todayName.toLowerCase());
            if (newTodayIdx !== -1) this.activeDayIndex = newTodayIdx;
            this.renderContent();
          } else {
            Toast.success(`🚀 Bắt đầu buổi tập ${activeDay.day}!`);
          }

          const currentActive = res.active_workout || activeDay;
          const firstEx = currentActive.exercises?.[0];
          if (firstEx) {
            await startWorkoutWithSafetyCheck(
              firstEx,
              res.rearranged ? todayName : activeDay.day,
              currentActive.exercises || [firstEx]
            );
          }
        } catch (err) {
          Toast.error("Lỗi khởi động buổi tập: " + err.message);
        }
      } finally {
        this._startingWorkout = false;
        if (startDayBtn?.isConnected) startDayBtn.disabled = false;
      }
    });

    // Start single exercise
    container.querySelectorAll(".btn-start-planner-ex").forEach((b) => {
      b.addEventListener("click", async () => {
        if (this._startingWorkout) return;
        this._startingWorkout = true;
        b.disabled = true;

        try {
          const startIdx = Number(b.dataset.exIndex);
          const dayExercises = activeDay.exercises || [];
          const exercise = dayExercises[startIdx];
          if (!exercise) return;
          let workoutDay = activeDay.day;
          const isToday = activeDay.day.toLowerCase() === todayName.toLowerCase();
          if (!isToday) {
            const confirmed = await showConfirmModal({
              title: "Xác Nhận Đổi Buổi Tập",
              subtitle: "FitSense Adaptive Assistant",
              icon: "🔀",
              message: `
                <div style="background: rgba(56, 189, 248, 0.08); border-left: 3px solid var(--accent-cyan); padding: 0.75rem 1rem; border-radius: 6px; margin-bottom: 0.85rem;">
                  Bạn đang chọn bài tập thuộc <b>${activeDay.day}</b> thay cho hôm nay (<b>${todayName}</b>).
                </div>
                <p style="margin-bottom: 0.5rem;">FitSense AI sẽ tự động sắp xếp lại giáo án tuần này để tối ưu chu kỳ hồi phục cơ bắp.</p>
                <p style="color: var(--text-muted); font-size: 0.85rem; margin-bottom: 0;">Bạn có muốn tiếp tục không?</p>
              `,
              confirmText: "Đồng ý",
              cancelText: "Hủy bỏ",
              confirmClass: "btn btn-cyan",
            });
            if (!confirmed) return;
            try {
              const res = await API.planner.startDayWorkout(activeDay.day, true);
              if (res.rearranged) {
                workoutDay = todayName;
                Toast.success(`✨ ${res.message}`);
                document.dispatchEvent(new CustomEvent("capy:schedule-changed", {
                  detail: {source: "planner", message: res.message || "Đã đổi lịch tập xong rồi nhé!"},
                }));
                this.scheduleData = await API.planner.getWeek();
                const newTodayIdx = this.scheduleData.schedule.findIndex(d => d.day.toLowerCase() === todayName.toLowerCase());
                if (newTodayIdx !== -1) this.activeDayIndex = newTodayIdx;
                this.renderContent();
              }
            } catch (e) {
              console.warn("Could not reschedule:", e);
            }
          }
          await startWorkoutWithSafetyCheck(
            { ...exercise, startIndex: startIdx },
            workoutDay,
            dayExercises
          );
        } finally {
          this._startingWorkout = false;
          if (b.isConnected) b.disabled = false;
        }
      });
    });

    // Swap exercise modal opener
    container.querySelectorAll(".btn-swap-exercise").forEach((b) => {
      b.addEventListener("click", async () => {
        const index = Number(b.dataset.exIndex);
        await this.openSwapModal(activeDay.day, activeDay.exercises[index], index);
      });
    });
  },

  async openSwapModal(day, exercise, index) {
    const {id: exId, name: exName, ai_alternative: prescribed} = exercise;
    const modalBackdrop = document.getElementById("modal-swap");
    const modalBody = document.getElementById("swap-modal-body");
    if (!modalBackdrop || !modalBody) return;

    modalBody.innerHTML = `<div style="text-align: center; padding: 2rem;">⏳ Đang tìm bài tập thay thế tương đương từ AI...</div>`;
    modalBackdrop.classList.add("active");

    try {
      const data = await API.exercises.alternatives(exId, prescribed?.id);
      const alternatives = data.alternatives || [];
      const currentSchedule = this.scheduleData?.schedule || [];
      const activeDayObj = currentSchedule.find((d) => d.day.toLowerCase() === day.toLowerCase());
      const otherScheduledIds = new Set(
        (activeDayObj?.exercises || [])
          .filter((_, i) => i !== index)
          .map((e) => e.id)
          .filter(Boolean)
      );

      if (alternatives.length === 0) {
        modalBody.innerHTML = `
          <div style="text-align: center; padding: 2rem; color: var(--text-secondary);">
            <div style="font-size: 2rem; margin-bottom: 0.5rem;">ℹ️</div>
            <p>Không có bài tập thay thế trực tiếp nào phù hợp với hạn chế thể chất hiện tại trong hồ sơ của bạn.</p>
          </div>
        `;
        return;
      }

      modalBody.innerHTML = `
        <div style="margin-bottom: 1.25rem;">
          <p style="font-size: 0.88rem; color: var(--text-secondary);">
            Đổi bài <b>"${exName}"</b> trong <b>${day}</b> sang bài tập có cùng cơ chế vận động và tác động nhóm cơ tương ứng:
          </p>
        </div>

        <div style="display: flex; flex-direction: column; gap: 0.75rem; max-height: 400px; overflow-y: auto;">
          ${alternatives.map((alt) => {
            const isAlreadyInDay = otherScheduledIds.has(alt.id);
            return `
            <div class="stat-card" style="justify-content: space-between; cursor: ${isAlreadyInDay ? "default" : "pointer"}; padding: 1rem; ${isAlreadyInDay ? "opacity: 0.72;" : ""}" data-alt-id="${alt.id}">
              <div>
                <div style="font-weight: 700; font-size: 1rem; color: var(--text-primary);">${alt.name}</div>
                <div style="font-size: 0.8rem; color: var(--text-muted);">${alt.name_en} • ${CATEGORY_LABELS_VI[alt.category] || alt.category}</div>
                <div style="display: flex; flex-wrap: wrap; gap: 0.4rem; margin-top: 0.4rem;">
                  <span class="badge ${alt.difficulty === "Advanced" ? "badge-advanced" : alt.difficulty === "Intermediate" ? "badge-intermediate" : "badge-beginner"}">${DIFFICULTY_LABELS_VI[alt.difficulty] || alt.difficulty}</span>
                  <span class="muscle-pill">${(alt.primary_muscles || []).map((m) => MUSCLE_LABELS_VI[m] || m).join(", ")}</span>
                  ${isAlreadyInDay ? `<span class="badge badge-outline" style="font-size: 0.72rem;">Đã có trong buổi</span>` : ""}
                  ${alt.id === prescribed?.id ? `<span class="muscle-pill">${prescribed.sets} hiệp × ${prescribed.reps} rep · Nghỉ ${prescribed.rest_sec}s</span>` : ""}
                </div>
              </div>
              <button
                class="btn ${isAlreadyInDay ? "btn-outline" : "btn-primary"} btn-sm btn-select-swap"
                data-day="${day}"
                data-curr="${exId}"
                data-new="${alt.id}"
                ${isAlreadyInDay ? 'disabled title="Bài tập này đã có trong buổi tập"' : ""}
              >
                ${isAlreadyInDay ? "Đã có trong buổi" : "Chọn bài này"}
              </button>
            </div>
          `;
          }).join("")}
        </div>
      `;

      modalBody.querySelectorAll(".btn-select-swap").forEach((btn) => {
        btn.addEventListener("click", async () => {
          if (btn.disabled) return;
          const d = btn.getAttribute("data-day");
          const c = btn.getAttribute("data-curr");
          const n = btn.getAttribute("data-new");

          try {
            const res = await API.planner.swap(d, c, n, index);
            Toast.success(res.message);
            document.dispatchEvent(new CustomEvent("capy:schedule-changed", {
              detail: {source: "planner", message: res.message || "Đã đổi bài tập trong giáo án."},
            }));
            modalBackdrop.classList.remove("active");
            this.scheduleData = await API.planner.getWeek();
            this.renderContent();
          } catch (e) {
            Toast.error(e.message);
          }
        });
      });
    } catch (err) {
      modalBody.innerHTML = `<div style="color: var(--accent-crimson); padding: 1.5rem;">Lỗi tìm bài thay thế: ${escapeHtml(err.message)}</div>`;
    }
  },
};

if (typeof document !== "undefined") {
  document.addEventListener("capy:plan-updated", () => {
    PlannerView.scheduleData = null;
    const viewEl = document.getElementById("view-planner");
    if (viewEl?.classList.contains("active")) {
      void PlannerView.render(true);
    }
  });
}
