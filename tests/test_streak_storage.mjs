import assert from "node:assert/strict";
import test from "node:test";

import {
  resolveDisplayStreak,
  saveStreakToLocal,
} from "../frontend/js/streak_storage.js";

class MemoryStorage {
  values = new Map();

  getItem(key) {
    return this.values.get(key) ?? null;
  }

  setItem(key, value) {
    this.values.set(key, String(value));
  }
}

const emptyStats = {
  current_streak_days: 0,
  longest_streak_days: 0,
  has_worked_out_today: false,
  total_workouts: 0,
};

test("saves Streak by account and restores it when the same-day API history is empty", () => {
  const storage = new MemoryStorage();
  const user = "athlete@example.com";
  const now = new Date(2026, 11, 14, 11, 0, 0);
  const stats = {
    current_streak_days: 4,
    longest_streak_days: 7,
    has_worked_out_today: true,
    total_workouts: 12,
  };

  assert.equal(saveStreakToLocal(stats, user, now, storage), true);

  const displayed = resolveDisplayStreak(emptyStats, user, now, storage);
  assert.equal(displayed.current_streak_days, 4);
  assert.equal(displayed.longest_streak_days, 7);
  assert.equal(displayed.has_worked_out_today, true);
  assert.equal(displayed.total_workouts, 0);
});

test("does not restore Streak for a different account", () => {
  const storage = new MemoryStorage();
  const now = new Date(2026, 11, 14, 11, 0, 0);
  saveStreakToLocal({
    current_streak_days: 4,
    longest_streak_days: 7,
    has_worked_out_today: false,
  }, "athlete@example.com", now, storage);

  assert.equal(
    resolveDisplayStreak(emptyStats, "other@example.com", now, storage),
    emptyStats,
  );
});

test("does not use cache when the API has history or the cache is stale", () => {
  const storage = new MemoryStorage();
  const now = new Date(2026, 11, 14, 11, 0, 0);
  saveStreakToLocal({
    current_streak_days: 4,
    longest_streak_days: 7,
    has_worked_out_today: true,
  }, "athlete@example.com", now, storage);

  const apiWithHistory = { ...emptyStats, total_workouts: 2 };
  assert.equal(
    resolveDisplayStreak(apiWithHistory, "athlete@example.com", now, storage),
    apiWithHistory,
  );

  const staleStorage = new MemoryStorage();
  saveStreakToLocal({
    current_streak_days: 4,
    longest_streak_days: 7,
    has_worked_out_today: true,
  }, "athlete@example.com", now, staleStorage);
  const nextDay = new Date(2026, 11, 15, 11, 0, 0);
  assert.equal(
    resolveDisplayStreak(emptyStats, "athlete@example.com", nextDay, staleStorage),
    emptyStats,
  );
});

test("restores the cached longest streak even when the current streak is zero", () => {
  const storage = new MemoryStorage();
  const now = new Date(2026, 11, 14, 11, 0, 0);
  saveStreakToLocal({
    current_streak_days: 0,
    longest_streak_days: 7,
    has_worked_out_today: false,
  }, "athlete@example.com", now, storage);

  const displayed = resolveDisplayStreak(emptyStats, "athlete@example.com", now, storage);
  assert.equal(displayed.current_streak_days, 0);
  assert.equal(displayed.longest_streak_days, 7);
});

test("does not allow a malformed cache to override API stats", () => {
  const storage = new MemoryStorage();
  storage.setItem(
    "fitsense_streak_state_v1::athlete%40example.com",
    JSON.stringify({
      current_streak_days: 99,
      longest_streak_days: 1,
      has_worked_out_today: true,
      saved_date: "2026-12-14",
      saved_at: "2026-12-14T10:00:00.000Z",
    }),
  );

  assert.equal(
    resolveDisplayStreak(emptyStats, "athlete@example.com", new Date(2026, 11, 14, 11), storage),
    emptyStats,
  );
});
