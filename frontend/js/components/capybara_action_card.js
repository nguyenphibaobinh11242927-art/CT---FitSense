/**
 * SCRUM-32: Capybara Chat Action Card Component
 * - Renders schedule change diff (old strikethrough red -> new emerald green + workout day)
 * - Reads nested (action_result/changes/diff, object or array), top-level fields, and params
 * - Uses DOM API + textContent exclusively (immune to XSS)
 * - Instant SPA navigation via App.navigate("planner") without page reload
 */

const JOINT_SWAP_FALLBACKS = Object.freeze({
  knee: {
    old: "Squat (Gánh đùi)",
    new: "Glute Bridge (Cầu mông)",
    note: "Giảm áp lực tối đa lên khớp gối",
  },
  wrist: {
    old: "Standard Push-up (Chống đẩy)",
    new: "Forearm Plank (Plank cẳng tay)",
    note: "Tránh dồn trọng lượng gập cổ tay",
  },
  shoulder: {
    old: "Pike Push-up (Đẩy vai dốc)",
    new: "Incline Push-up (Chống đẩy dốc)",
    note: "Giảm tải áp lực góc xoay của khớp vai",
  },
  lower_back: {
    old: "Leg Raise (Nâng chân)",
    new: "Dead Bug (Bọ chết siết bụng)",
    note: "Bảo vệ đĩa đệm và cơ thắt lưng dưới",
  },
  neck: {
    old: "Superman / Face Pull",
    new: "Glute Bridge (Cầu mông)",
    note: "Giảm áp lực căng mỏi vùng cổ và vai gáy",
  },
  ankle: {
    old: "Jumping Jacks / Calf Raise",
    new: "Glute Bridge (Cầu mông)",
    note: "Tránh bật nhảy và tải trọng lên cổ chân",
  },
  elbow: {
    old: "Bench Dips (Dips trên ghế)",
    new: "Glute Bridge / Core an toàn",
    note: "Giảm áp lực gập duỗi lên khớp khuỷu tay",
  },
  hip: {
    old: "Reverse Lunge / Squat",
    new: "Self-Resisted Curl / Core nhẹ",
    note: "Giảm áp lực gập duỗi sâu tại khớp hông",
  },
});

function cleanText(value, fallback = "") {
  if (value === null || value === undefined) return fallback;
  const trimmed = String(value).trim();
  return trimmed || fallback;
}

function extractExerciseLabel(value) {
  if (value === null || value === undefined) return "";
  if (typeof value === "object") {
    return cleanText(value.name ?? value.name_vi ?? value.title ?? value.id ?? "");
  }
  return cleanText(value);
}

function firstText(candidates, fallback = "") {
  for (const val of candidates) {
    const cleaned = extractExerciseLabel(val);
    if (cleaned) return cleaned;
  }
  return fallback;
}

function normalizePercentage(rawPct) {
  const num = Number(rawPct);
  if (!Number.isFinite(num) || num <= 0) return 30;
  const pct = num > 0 && num < 1 ? Math.round(num * 100) : Math.round(num);
  if (pct <= 0 || pct >= 100) return 30;
  return Math.max(5, Math.min(90, pct));
}

function extractPrimaryResult(source) {
  const candidates = [source.action_result, source.changes, source.diff];
  for (const candidate of candidates) {
    if (Array.isArray(candidate)) {
      const firstObj = candidate.find(
        (item) => item && typeof item === "object" && !Array.isArray(item)
      );
      if (firstObj) return firstObj;
    } else if (candidate && typeof candidate === "object") {
      const nested = candidate.changes ?? candidate.diff;
      if (Array.isArray(nested)) {
        const firstNested = nested.find(
          (item) => item && typeof item === "object" && !Array.isArray(item)
        );
        if (firstNested) return { ...candidate, ...firstNested };
      }
      return candidate;
    }
  }
  return {};
}

/**
 * Normalize either a raw API response (SCRUM-29 / SCRUM-30) or a stored card object
 * into a clean Action Card model. Returns null when no concrete schedule change exists.
 */
export function normalizeActionCard(source) {
  if (!source || typeof source !== "object") return null;

  const hasRawAction = Boolean(
    cleanText(source.action) || (typeof source.action_required === "string" && cleanText(source.action_required))
  );

  // Case 1: Already-normalized Action Card object (e.g. restored from localStorage)
  if (!hasRawAction && (source.old || source.oldExercise) && (source.new || source.newExercise)) {
    const oldVal = cleanText(source.old ?? source.oldExercise);
    const newVal = cleanText(source.new ?? source.newExercise);
    if (!oldVal || !newVal) return null;

    return {
      actionType: cleanText(source.actionType, "custom_update"),
      title: cleanText(source.title, "Cập nhật Kế hoạch Tập luyện"),
      badge: cleanText(source.badge, "🛡️ Điều chỉnh lịch tập"),
      old: oldVal,
      new: newVal,
      day: cleanText(source.day, "Lịch tuần hiện tại"),
      note: cleanText(source.note, ""),
      navigateTarget: cleanText(
        source.navigateTarget,
        cleanText(source.actionType) === "update_profile" ? "profile" : "planner"
      ),
    };
  }

  // Case 2: Raw API response from /api/capybara/chat
  if (
    source.action_required === false
    && !(cleanText(source.skill).toLowerCase() === "rest_days" && source.applied === true)
  ) {
    return null;
  }

  const result = extractPrimaryResult(source);
  if (
    source.applied === false ||
    source.success === false ||
    result.applied === false ||
    result.success === false
  ) {
    return null;
  }

  const isApplied =
    source.applied === true ||
    source.success === true ||
    result.applied === true ||
    result.success === true;

  let action = cleanText(
    source.action ?? (typeof source.action_required === "string" ? source.action_required : "")
  );
  if (!action && cleanText(source.skill).toLowerCase() === "rest_days" && isApplied) {
    action = "update_rest_days";
  }
  if (!action) return null;

  const params = source.params && typeof source.params === "object" ? source.params : {};

  if (action === "swap_exercise_for_injury") {
    const joint = firstText([result.joint, source.joint, params.joint]).toLowerCase();
    const fallback = Object.prototype.hasOwnProperty.call(JOINT_SWAP_FALLBACKS, joint)
      ? JOINT_SWAP_FALLBACKS[joint]
      : null;

    const oldCandidates = [
      result.old_exercise,
      result.oldExercise,
      result.from_exercise,
      source.old_exercise,
      source.oldExercise,
      source.from_exercise,
      params.old_exercise,
    ];
    const newCandidates = [
      result.new_exercise,
      result.newExercise,
      result.to_exercise,
      source.new_exercise,
      source.newExercise,
      source.to_exercise,
      params.new_exercise,
    ];
    const status = firstText([result.status, source.status]).toLowerCase();
    const hasExplicitNullNew =
      newCandidates.some((item) => item === null) && !firstText(newCandidates);
    const isPausedSwap = status === "paused" || hasExplicitNullNew;

    const oldEx = firstText(oldCandidates, fallback ? fallback.old : "");
    const newEx = isPausedSwap
      ? "Tạm ngừng (chưa có bài thay thế an toàn)"
      : firstText(newCandidates, fallback ? fallback.new : "");

    // Do not fabricate a wrong swap when joint is unrecognized and API gave no exercises
    if (!oldEx || !newEx) return null;

    const day = firstText(
      [
        result.target_day,
        result.day,
        source.target_day,
        source.day,
        params.target_day,
        params.day,
        params.from_day,
      ],
      "Hôm nay"
    );

    const defaultNote = isPausedSwap
      ? "Chưa có bài thay thế an toàn hoàn toàn cho vùng đang đau nên tạm ngừng để tránh chấn thương"
      : fallback
        ? `${isApplied ? "Đã thay bài giúp" : "Đề xuất thay bài giúp"} ${fallback.note.charAt(0).toLowerCase()}${fallback.note.slice(1)}`
        : isApplied
          ? "Đã cập nhật bài tập thay thế an toàn hơn trong giáo án"
          : "Đề xuất bài tập thay thế an toàn hơn cho vùng đang khó chịu";

    const note = firstText([result.note, result.reason, source.note, source.reason], defaultNote);

    return {
      actionType: action,
      title: isPausedSwap
        ? isApplied
          ? "Đã tạm ngừng bài tập an toàn"
          : "Đề xuất tạm ngừng bài tập"
        : isApplied
          ? "Đã đổi bài tập an toàn"
          : "Đề xuất đổi bài tập an toàn",
      badge: isPausedSwap ? "⏸️ Tạm ngừng an toàn" : "🛡️ Bảo vệ khớp",
      old: oldEx,
      new: newEx,
      day,
      note,
    };
  }

  if (action === "update_rest_days") {
    const oldLabel = firstText([result.old_label, source.old_label], "Lịch ngày tập trước đó");
    const newLabel = firstText([result.new_label, source.new_label], "Đã cập nhật ngày tập & nghỉ");
    const day = firstText([result.target_day, result.day, source.target_day, source.day], "Kế hoạch tuần");
    const note = firstText(
      [result.note, result.reason, source.note, source.reason],
      "Đã đồng bộ số ngày tập & ngày nghỉ mới vào Kế hoạch tuần"
    );
    return {
      actionType: action,
      title: "Đã cập nhật lịch tập & ngày nghỉ",
      badge: "📅 Đồng bộ lịch tuần",
      old: oldLabel,
      new: newLabel,
      day,
      note,
    };
  }

  if (action === "remove_injury_restriction") {
    const oldEx = firstText(
      [result.old_exercise, source.old_exercise, params.old_exercise],
      "Hạn chế chấn thương cũ"
    );
    const newEx = firstText(
      [result.new_exercise, source.new_exercise, params.new_exercise],
      "Đã gỡ khỏi Hồ sơ & Khôi phục"
    );
    const day = firstText(
      [result.target_day, result.day, source.target_day, source.day],
      "Hồ sơ thể chất"
    );
    const note = firstText(
      [result.note, result.reason, source.note, source.reason],
      "Đã gỡ hạn chế khỏi Hồ sơ sau khi bạn xác nhận hết đau"
    );
    return {
      actionType: action,
      title: isApplied ? "Đã cập nhật Hồ sơ & Hồi phục" : "Đề xuất gỡ hạn chế Hồ sơ",
      badge: "🌿 Phục hồi an toàn",
      old: oldEx,
      new: newEx,
      day,
      note,
    };
  }

  if (action === "move_workout_day") {
    const fromDay = firstText([result.from_day, source.from_day, params.from_day], "Hôm nay");
    const toDay = firstText([result.to_day, source.to_day, params.to_day], "Ngày mai");
    if (fromDay.toLowerCase() === toDay.toLowerCase()) return null;

    const defaultNote = isApplied
      ? `Đã dời buổi tập từ ${fromDay} sang ${toDay} trong giáo án tuần`
      : `Đề xuất dời buổi tập từ ${fromDay} sang ${toDay} trong giáo án tuần`;

    return {
      actionType: action,
      title: isApplied ? "Đã dời lịch tập luyện" : "Đề xuất dời lịch tập luyện",
      badge: "⚡ Hoán đổi lịch tuần",
      old: firstText([result.old_label, source.old_label], `Buổi tập ${fromDay}`),
      new: firstText([result.new_label, source.new_label], `Chuyển sang ${toDay}`),
      day: firstText([result.target_day, result.day, source.target_day, source.day], `${fromDay} → ${toDay}`),
      note: firstText([result.note, result.reason, source.note, source.reason], defaultNote),
    };
  }

  if (action === "apply_instant_deload") {
    const pct = normalizePercentage(result.percentage ?? source.percentage ?? params.percentage);
    const day = firstText(
      [result.target_day, result.day, source.target_day, source.day, params.target_day, params.day],
      "Buổi tập kế tiếp"
    );

    const defaultNote = isApplied
      ? `Đã giảm ${pct}% số reps (giữ nguyên số hiệp) để cơ thể phục hồi tốt hơn`
      : `Đề xuất giảm ${pct}% số reps (giữ nguyên số hiệp) để cơ thể phục hồi tốt hơn`;

    return {
      actionType: action,
      title: isApplied ? "Đã giảm tải cường độ (Deload)" : "Đề xuất giảm tải (Deload)",
      badge: "🌿 Hồi phục cơ bắp",
      old: firstText([result.old_label, source.old_label], "100% Khối lượng"),
      new: firstText([result.new_label, source.new_label], `${100 - pct}% (Giảm ${pct}%)`),
      day,
      note: firstText([result.note, result.reason, source.note, source.reason], defaultNote),
    };
  }

  if (action === "update_profile") {
    const oldLabel = firstText([result.old_label, source.old_label], "Hồ sơ trước đó");
    const newLabel = firstText([result.new_label, source.new_label], "Đã cập nhật Hồ sơ");
    const day = firstText([result.target_day, result.day, source.target_day, source.day], "Hồ sơ thể chất");
    const note = firstText(
      [result.note, result.reason, source.note, source.reason],
      "Đã lưu thay đổi vào Hồ sơ thể chất sau khi bạn xác nhận"
    );
    return {
      actionType: action,
      title: isApplied ? "Đã cập nhật Hồ sơ thể chất" : "Đề xuất cập nhật Hồ sơ",
      badge: "👤 Đồng bộ Hồ sơ",
      old: oldLabel,
      new: newLabel,
      day,
      note,
      navigateTarget: firstText([result.navigate_target, source.navigate_target], "profile"),
    };
  }

  if (action === "adjust_exercise") {
    const oldEx = firstText([result.old_exercise, source.old_exercise], "Bài tập trước đó");
    const newEx = firstText([result.new_exercise, source.new_exercise], "Đã điều chỉnh theo yêu cầu");
    const day = firstText([result.target_day, result.day, source.target_day, source.day], "Lịch tuần hiện tại");
    const note = firstText(
      [result.note, result.reason, source.note, source.reason],
      "Đã cập nhật bài tập trong kế hoạch theo yêu cầu"
    );
    return {
      actionType: action,
      title: isApplied ? "Đã điều chỉnh bài tập" : "Đề xuất điều chỉnh bài tập",
      badge: "✨ Điều chỉnh bài tập",
      old: oldEx,
      new: newEx,
      day,
      note,
    };
  }

  return null;
}

/**
 * Trigger instant SPA navigation to a target view without reloading the page.
 * Prefers App.navigate(viewName), with safe fallbacks.
 */
export function navigateToView(viewName, options = {}) {
  const target = cleanText(viewName, "planner");
  if (typeof options.onBeforeNavigate === "function") {
    options.onBeforeNavigate();
  }

  const root = options.globalObj || (typeof window !== "undefined" ? window : null);
  if (!root) return null;

  if (typeof root.App?.navigate === "function") {
    root.App.navigate(target);
    return "App.navigate";
  }

  if (typeof root.navigateTo === "function") {
    root.navigateTo(target, true);
    return "navigateTo";
  }

  if (root.location) {
    root.location.hash = `#${target}`;
    return "hash";
  }

  return null;
}

/**
 * Trigger instant SPA navigation to the Planner view without reloading the page.
 * Prefers App.navigate("planner"), with safe fallbacks.
 */
export function navigateToPlanner(options = {}) {
  return navigateToView("planner", options);
}

/**
 * Build a secure, XSS-safe DOM element for the Action Card.
 * Returns null if cardInput does not represent a valid action.
 */
export function createActionCardElement(cardInput, options = {}) {
  const card = normalizeActionCard(cardInput);
  if (!card) return null;

  const doc = options.document || (typeof document !== "undefined" ? document : null);
  if (!doc) return null;

  const container = doc.createElement("div");
  container.className = "capy-action-card";
  container.setAttribute("data-action-type", card.actionType);

  // 1. Header: Badge + Workout Day Pill
  const header = doc.createElement("div");
  header.className = "action-card-header";

  const badgeEl = doc.createElement("span");
  badgeEl.className = "action-badge";
  badgeEl.textContent = card.badge;

  const dayEl = doc.createElement("span");
  dayEl.className = "action-day-pill";
  dayEl.textContent = `📅 ${card.day}`;

  header.appendChild(badgeEl);
  header.appendChild(dayEl);
  container.appendChild(header);

  // 2. Title
  const titleEl = doc.createElement("div");
  titleEl.className = "action-card-title";
  titleEl.textContent = card.title;
  container.appendChild(titleEl);

  // 3. Diff Row: Old (red strikethrough <del>) -> New (emerald green <ins>)
  const swapRow = doc.createElement("div");
  swapRow.className = "action-swap-row";

  const isProfileTarget = card.navigateTarget === "profile" || card.actionType === "update_profile";

  const oldEl = doc.createElement("del");
  oldEl.className = "action-old";
  oldEl.setAttribute("aria-label", `${isProfileTarget ? "Giá trị cũ" : "Bài cũ"}: ${card.old}`);
  oldEl.textContent = card.old;

  const arrowEl = doc.createElement("span");
  arrowEl.className = "action-arrow";
  arrowEl.setAttribute("aria-hidden", "true");
  arrowEl.textContent = "➔";

  const newEl = doc.createElement("ins");
  newEl.className = "action-new";
  newEl.setAttribute("aria-label", `${isProfileTarget ? "Giá trị mới" : "Bài mới"}: ${card.new}`);
  newEl.textContent = card.new;

  swapRow.appendChild(oldEl);
  swapRow.appendChild(arrowEl);
  swapRow.appendChild(newEl);
  container.appendChild(swapRow);

  // 4. Optional Note
  if (card.note) {
    const noteEl = doc.createElement("div");
    noteEl.className = "action-note";
    noteEl.textContent = card.note;
    container.appendChild(noteEl);
  }

  // 5. Instant SPA Navigation Button
  const navBtn = doc.createElement("button");
  navBtn.type = "button";
  navBtn.className = "action-card-btn";
  navBtn.textContent = isProfileTarget ? "Xem Hồ sơ 👤" : "Xem Lịch tuần 📅";
  navBtn.addEventListener("click", (e) => {
    if (e && typeof e.preventDefault === "function") e.preventDefault();
    if (e && typeof e.stopPropagation === "function") e.stopPropagation();
    if (isProfileTarget) {
      navigateToView("profile", options);
    } else {
      navigateToPlanner(options);
    }
  });
  container.appendChild(navBtn);

  return container;
}