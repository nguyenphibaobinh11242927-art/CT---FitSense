/**
 * FitSense REST API Client (ES6 Module)
 * Connects Frontend SPA to FastAPI Backend Endpoints
 */

const BASE_URL = window.location.origin;
const SESSION_TOKEN_STORAGE_KEY = "fitsense_session_token";
const TAB_LOGGED_OUT_STORAGE_KEY = "fitsense_tab_logged_out";
let storageAvailable = true;
let tabLoggedOut = (() => {
  try {
    if (typeof sessionStorage !== "undefined" && typeof sessionStorage.getItem === "function") {
      return sessionStorage.getItem(TAB_LOGGED_OUT_STORAGE_KEY) === "1";
    }
  } catch {
    storageAvailable = false;
  }
  return false;
})();

function isTabLoggedOut() {
  if (!storageAvailable) return tabLoggedOut;
  try {
    if (typeof sessionStorage !== "undefined" && typeof sessionStorage.getItem === "function") {
      tabLoggedOut = sessionStorage.getItem(TAB_LOGGED_OUT_STORAGE_KEY) === "1";
      return tabLoggedOut;
    }
  } catch {
    storageAvailable = false;
  }
  return tabLoggedOut;
}

function setTabLoggedOut(loggedOut) {
  tabLoggedOut = Boolean(loggedOut);
  if (!storageAvailable) return;
  try {
    if (typeof sessionStorage !== "undefined") {
      if (tabLoggedOut && typeof sessionStorage.setItem === "function") {
        sessionStorage.setItem(TAB_LOGGED_OUT_STORAGE_KEY, "1");
      } else if (!tabLoggedOut && typeof sessionStorage.removeItem === "function") {
        sessionStorage.removeItem(TAB_LOGGED_OUT_STORAGE_KEY);
      }
    }
  } catch {
    storageAvailable = false;
  }
}

function normalizeSessionToken(token) {
  const trimmed = token ? String(token).trim() : "";
  return trimmed || null;
}

function readStoredSessionToken() {
  if (!storageAvailable) return activeSessionToken;
  try {
    if (typeof sessionStorage !== "undefined" && typeof sessionStorage.getItem === "function") {
      return normalizeSessionToken(sessionStorage.getItem(SESSION_TOKEN_STORAGE_KEY));
    }
  } catch {
    storageAvailable = false;
  }
  return activeSessionToken;
}

let activeSessionToken = (() => {
  try {
    if (typeof sessionStorage !== "undefined" && typeof sessionStorage.getItem === "function") {
      return normalizeSessionToken(sessionStorage.getItem(SESSION_TOKEN_STORAGE_KEY));
    }
  } catch {
    storageAvailable = false;
  }
  return null;
})();

function getSessionToken() {
  activeSessionToken = readStoredSessionToken();
  return activeSessionToken;
}

function setSessionToken(token) {
  activeSessionToken = normalizeSessionToken(token);
  if (activeSessionToken) {
    setTabLoggedOut(false);
  }
  if (!storageAvailable) return;
  try {
    if (typeof sessionStorage !== "undefined") {
      if (activeSessionToken && typeof sessionStorage.setItem === "function") {
        sessionStorage.setItem(SESSION_TOKEN_STORAGE_KEY, activeSessionToken);
      } else if (!activeSessionToken && typeof sessionStorage.removeItem === "function") {
        sessionStorage.removeItem(SESSION_TOKEN_STORAGE_KEY);
      }
    }
  } catch {
    storageAvailable = false;
  }
}

async function request(endpoint, options = {}) {
  const url = `${BASE_URL}${endpoint}`;
  const {
    sessionToken,
    expectedUser,
    headers: customHeaders = {},
    ...fetchOptions
  } = options;

  const tokenToSend = sessionToken !== undefined ? sessionToken : getSessionToken();
  const headers = {
    "Content-Type": "application/json",
    ...(tokenToSend ? { "X-FitSense-Session": tokenToSend } : {}),
    ...(!tokenToSend && isTabLoggedOut() ? { "X-FitSense-No-Cookie": "1" } : {}),
    ...(expectedUser ? { "X-FitSense-User": expectedUser } : {}),
    ...customHeaders,
  };

  try {
    const response = await fetch(url, { cache: "no-store", ...fetchOptions, headers });
    const data = await response.json().catch(() => ({}));

    if (!response.ok) {
      const errorMsg =
        typeof data.detail === "string"
          ? data.detail
          : `Lỗi yêu cầu: ${response.status}`;
      const err = new Error(errorMsg);
      err.status = response.status;
      throw err;
    }
    return data;
  } catch (err) {
    if (err?.name !== "AbortError") {
      console.error(`[API Error] ${endpoint}:`, err);
    }
    throw err;
  }
}

export const API = {
  health: () => request("/api/health"),

  auth: {
    getSessionToken,
    setSessionToken,
    config: () => request("/api/auth/config"),
    saveConfig: (google_client_id) => request("/api/auth/config", {
      method: "POST",
      body: JSON.stringify({ google_client_id }),
    }),
    me: async () => {
      const hadToken = Boolean(getSessionToken());
      const data = await request("/api/auth/me");
      if (data && data.is_logged_in && data.session_token) {
        setSessionToken(data.session_token);
      } else if (data && !data.is_logged_in) {
        setSessionToken(null);
        if (hadToken) setTabLoggedOut(true);
      }
      return data;
    },
    login: async (email, password) => {
      const data = await request("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      if (data?.session_token) setSessionToken(data.session_token);
      return data;
    },
    register: async (userData) => {
      const data = await request("/api/auth/register", {
        method: "POST",
        body: JSON.stringify(userData),
      });
      if (data?.session_token) setSessionToken(data.session_token);
      return data;
    },
    google: async (googleData) => {
      const data = await request("/api/auth/google", {
        method: "POST",
        body: JSON.stringify(googleData),
      });
      if (data?.session_token) setSessionToken(data.session_token);
      return data;
    },
    googleComplete: async (registrationData) => {
      const data = await request("/api/auth/google/complete-registration", {
        method: "POST",
        body: JSON.stringify(registrationData),
      });
      if (data?.session_token) setSessionToken(data.session_token);
      return data;
    },
    logout: async () => {
      const token = activeSessionToken;
      try {
        return await request("/api/auth/logout", {
          method: "POST",
          sessionToken: token,
        });
      } finally {
        setSessionToken(null);
        setTabLoggedOut(true);
      }
    },
  },

  profile: {
    get: () => request("/api/profile"),
    update: (profile) => request("/api/profile", {
      method: "PUT",
      body: JSON.stringify(profile),
    }),
    calculateBMI: (weight_kg, height_cm) => request("/api/profile/bmi", {
      method: "POST",
      body: JSON.stringify({ weight_kg, height_cm }),
    }),
  },

  exercises: {
    meta: () => request("/api/exercises/meta"),
    list: (params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/api/exercises?${query}`);
    },
    detail: (id) => request(`/api/exercises/${encodeURIComponent(id)}`),
    alternatives: (id, preferredId) => request(
      `/api/exercises/${encodeURIComponent(id)}/alternatives${preferredId ? `?preferred_id=${encodeURIComponent(preferredId)}` : ""}`,
    ),
  },

  planner: {
    getWeek: () => request("/api/planner/week"),
    generate: (goal, useAI = true) => request("/api/planner/generate", {
      method: "POST",
      body: JSON.stringify({ goal, use_ai: useAI }),
    }),
    swap: (day, currentExerciseId, newExerciseId, exerciseIndex) => request("/api/planner/swap", {
      method: "POST",
      body: JSON.stringify({
        day,
        current_exercise_id: currentExerciseId,
        new_exercise_id: newExerciseId,
        exercise_index: exerciseIndex,
      }),
    }),
    reset: () => request("/api/planner/reset", { method: "POST" }),
    nextWeek: () => request("/api/planner/next-week", { method: "POST" }),
    template: () => request("/api/planner/template"),
    upload: (content, filename) => request("/api/planner/upload", {
      method: "POST",
      body: JSON.stringify({ content, filename }),
    }),
    updateDay: (day, focus, isRest, exercises) => request("/api/planner/update-day", {
      method: "POST",
      body: JSON.stringify({ day, focus, is_rest: isRest, exercises }),
    }),
    checkRecovery: (day) => request(`/api/planner/check-recovery/${encodeURIComponent(day)}`),
    startDayWorkout: (source_day, use_ai = true) => request("/api/planner/start-day-workout", {
      method: "POST",
      body: JSON.stringify({ source_day, use_ai }),
    }),
  },

  session: {
    model: () => request("/api/session/model"),
    defaultExercises: () => request("/api/session/default-exercises"),
    start: (exerciseId, targetReps = 10, day = null, exerciseList = [], totalSets = 3, currentSet = 1, {mode = "ai", exerciseIndex = 0, exerciseName = null} = {}) => request("/api/session/start", {
      method: "POST",
      body: JSON.stringify({
        exercise_id: exerciseId,
        ...(exerciseName ? { exercise_name: exerciseName } : {}),
        target_reps: targetReps,
        day,
        exercise_list: exerciseList,
        total_sets: totalSets,
        current_set: currentSet,
        mode,
        exercise_index: exerciseIndex,
      }),
    }),
    switchExercise: (sessionId, exerciseId, exerciseName, targetReps = 10, currentSet = 1, totalSets = 3, exerciseIndex = null) => request("/api/session/switch-exercise", {
      method: "POST",
      body: JSON.stringify({
        session_id: sessionId,
        exercise_id: exerciseId,
        exercise_name: exerciseName,
        target_reps: targetReps,
        current_set: currentSet,
        total_sets: totalSets,
        exercise_index: exerciseIndex,
      }),
    }),
    sendAngle: (sessionId, angle, landmarkType = "knee", trackingInterrupted = false, currentSet = null, exerciseIndex = null, frameId = null) => request("/api/session/fsm-rep", {
      method: "POST",
      body: JSON.stringify({
        session_id: sessionId, angle, landmark_type: landmarkType,
        tracking_interrupted: trackingInterrupted, current_set: currentSet,
        exercise_index: exerciseIndex, frame_id: frameId,
      }),
    }),
    summary: sessionId => request(`/api/session/summary/${encodeURIComponent(sessionId)}`),
    setPaused: (sessionId, paused) => request("/api/session/pause", {
      method: "POST",
      body: JSON.stringify({ session_id: sessionId, paused }),
    }),
    recordActivity: (sessionId, resting = undefined) => request("/api/session/activity", {
      method: "POST",
      body: JSON.stringify(
        resting === undefined ? { session_id: sessionId } : { session_id: sessionId, resting }
      ),
    }),
    finish: ({ sessionId, exerciseId, completedReps, durationSeconds, activeSeconds = undefined, rpe = 7, notes = "", day = null, outcome = "completed", exercises = undefined }) => request("/api/session/finish", {
      method: "POST",
      body: JSON.stringify({
        session_id: sessionId,
        exercise_id: exerciseId,
        completed_reps: completedReps,
        duration_seconds: durationSeconds,
        ...(activeSeconds !== undefined && activeSeconds !== null ? { active_seconds: activeSeconds } : {}),
        ...(Array.isArray(exercises) && exercises.length > 0 ? { exercises } : {}),
        rpe,
        feedback_notes: notes,
        day,
        outcome,
      }),
    }),
  },

  progress: {
    history: () => request("/api/progress/history"),
    stats: () => request("/api/progress/stats"),
    heatmap: () => request("/api/progress/heatmap"),
    analytics: (timeframe = "week") => request(`/api/progress/analytics?timeframe=${encodeURIComponent(timeframe)}`),
    evaluationMeta: () => request("/api/progress/evaluation-meta"),
    evaluations: () => request("/api/progress/evaluations"),
    submitEvaluation: (data) => request("/api/progress/evaluate", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  },

  capybara: {
    status: () => request("/api/capybara/status"),
    chat: (message, { sessionToken, expectedUser, signal } = {}) => request("/api/capybara/chat", {
      method: "POST",
      body: JSON.stringify({ message }),
      sessionToken,
      expectedUser,
      signal,
    }),
    confirmPlan: (draftId, apply, { sessionToken, expectedUser, signal } = {}) => request("/api/capybara/chat/confirm", {
      method: "POST",
      body: JSON.stringify({ draft_id: draftId, apply }),
      sessionToken,
      expectedUser,
      signal,
    }),
    getHistory: ({ sessionToken, expectedUser, signal } = {}) => request("/api/capybara/history", {
      sessionToken,
      expectedUser,
      signal,
    }),
    saveHistory: (messages, { sessionToken, expectedUser, signal } = {}) => request("/api/capybara/history", {
      method: "POST",
      body: JSON.stringify({ messages }),
      sessionToken,
      expectedUser,
      signal,
    }),
    clearHistory: ({ sessionToken, expectedUser, signal } = {}) => request("/api/capybara/history", {
      method: "DELETE",
      sessionToken,
      expectedUser,
      signal,
    }),
  },
};
