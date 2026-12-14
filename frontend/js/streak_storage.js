const STORAGE_KEY_PREFIX = "fitsense_streak_state_v1";
const FALLBACK_MAX_AGE_MS = 24 * 60 * 60 * 1000;

function normalizeUserEmail(user) {
  const email = typeof user === "string" ? user : user?.email;
  const normalized = String(email || "").trim().toLowerCase();
  return normalized || null;
}

function getStorage(storage) {
  if (storage !== undefined) return storage;
  if (typeof window === "undefined") return null;
  try {
    return window.localStorage ?? null;
  } catch (error) {
    console.warn("Could not access localStorage for Streak fallback:", error);
    return null;
  }
}

function getStorageKey(user) {
  const email = normalizeUserEmail(user);
  return email ? `${STORAGE_KEY_PREFIX}::${encodeURIComponent(email)}` : null;
}

function localDateKey(date) {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function readStreakCache(user, now, storage) {
  const key = getStorageKey(user);
  if (!key || !storage || typeof storage.getItem !== "function") return null;

  try {
    const raw = storage.getItem(key);
    if (!raw) return null;
    const record = JSON.parse(raw);
    const savedAt = Date.parse(record?.saved_at);
    const age = now.getTime() - savedAt;
    if (
      !record
      || !Number.isSafeInteger(record.current_streak_days)
      || record.current_streak_days < 0
      || !Number.isSafeInteger(record.longest_streak_days)
      || record.longest_streak_days < record.current_streak_days
      || typeof record.has_worked_out_today !== "boolean"
      || record.saved_date !== localDateKey(now)
      || !Number.isFinite(savedAt)
      || age < 0
      || age > FALLBACK_MAX_AGE_MS
    ) {
      return null;
    }
    return record;
  } catch (error) {
    console.warn("Could not read the cached Streak state:", error);
    return null;
  }
}

export function saveStreakToLocal(stats, user, now = new Date(), storage) {
  const key = getStorageKey(user);
  const targetStorage = getStorage(storage);
  if (
    !key
    || !targetStorage
    || typeof targetStorage.setItem !== "function"
    || !Number.isSafeInteger(stats?.current_streak_days)
    || stats.current_streak_days < 0
    || !Number.isSafeInteger(stats?.longest_streak_days)
    || stats.longest_streak_days < stats.current_streak_days
    || typeof stats.has_worked_out_today !== "boolean"
  ) {
    return false;
  }

  const record = {
    current_streak_days: stats.current_streak_days,
    longest_streak_days: stats.longest_streak_days,
    has_worked_out_today: stats.has_worked_out_today,
    saved_date: localDateKey(now),
    saved_at: now.toISOString(),
  };
  try {
    targetStorage.setItem(key, JSON.stringify(record));
    return true;
  } catch (error) {
    console.warn("Could not save the cached Streak state:", error);
    return false;
  }
}

export function resolveDisplayStreak(apiStats, user, now = new Date(), storage) {
  if (!apiStats || typeof apiStats !== "object") return apiStats;
  const targetStorage = getStorage(storage);
  const cache = readStreakCache(user, now, targetStorage);

  if (
    apiStats.current_streak_days === 0
    && apiStats.total_workouts === 0
    && (cache?.current_streak_days > 0 || cache?.longest_streak_days > 0)
  ) {
    return {
      ...apiStats,
      current_streak_days: cache.current_streak_days,
      longest_streak_days: Math.max(
        apiStats.longest_streak_days || 0,
        cache.longest_streak_days,
      ),
      has_worked_out_today: cache.has_worked_out_today,
    };
  }

  saveStreakToLocal(apiStats, user, now, targetStorage);
  return apiStats;
}
