/**
 * Capybara AI Assistant Chat Dialog Component (SCRUM-31 & SCRUM-32)
 * Features:
 * - Interactive Dialog Modal with smooth pop-from-capy animation
 * - Quick Prompt Chips with 1-click send & inline direct editing (✏️)
 * - Persistent chat history via localStorage
 * - Seamless integration with Action Card & 4 Dynamic SVG Expressions (SCRUM-32)
 * - 404/405 local fallback, singleton AudioContext, and companion state lock
 */

import { API } from "../api.js?v=3.0.2";
import { Store } from "../state.js?v=3.0.0";
import { Toast } from "./toast.js?v=3.0.1";
import { createCapyAvatarElement, resolveCapyMood } from "./capybara_expressions.js?v=3.0.0";
import { createActionCardElement, normalizeActionCard } from "./capybara_action_card.js?v=3.0.0";
import { CapybaraStorage } from "./capybara_storage.js?v=3.0.1";
import { VoiceAssistant } from "./voice_assistant.js?v=3.0.2";

const DEFAULT_CHIPS = [
  {
    id: "injury_knee",
    label: "🩹 Đau gối khi squat",
    prompt: "Tôi bị đau đầu gối khi tập squat, có bài nào thay thế không?",
  },
  {
    id: "move_day",
    label: "📅 Dời lịch sang mai",
    prompt: "Dời lịch tập hôm nay sang ngày mai giúp mình nhé",
  },
  {
    id: "deload",
    label: "📉 Giảm tải 30%",
    prompt: "Hôm nay mình hơi mệt, cho mình giảm tải 30%",
  },
  {
    id: "pushup_tips",
    label: "💪 Mẹo chống đẩy",
    prompt: "Cho mình xin mẹo kỹ thuật chống đẩy đúng cách",
  },
  {
    id: "library_info",
    label: "📚 Xem thư viện",
    prompt: "Mục Thư viện bài tập ở đâu vậy bạn?",
  },
];

export const CapybaraChat = {
  modal: null,
  dialogBox: null,
  headerAvatar: null,
  closeBtn: null,
  clearBtn: null,
  chipsContainer: null,
  syncBanner: null,
  messagesContainer: null,
  form: null,
  input: null,
  sendBtn: null,
  micBtn: null,
  muteBtn: null,
  readBtn: null,
  voiceStatus: null,
  voiceAssistant: null,
  voiceCapture: null,
  _voiceLocks: new Set(),
  _micStartPending: false,
  _speechLockPending: false,
  _speechLockTimer: null,
  _speechRequest: 0,
  audioCtx: null,
  isOpen: false,
  isLoading: false,
  pendingPlan: null,
  isConfirmingPlan: false,
  messages: [],
  chips: [...DEFAULT_CHIPS],
  activeUserKey: null,
  activeSessionToken: null,
  _syncVersion: 0,
  _storeUnsubscribe: null,
  _listenersBound: false,

  init() {
    this.modal = document.getElementById("modal-capybara-chat");
    this.dialogBox = document.getElementById("capy-chat-dialog-box");
    this.headerAvatar = document.getElementById("capy-header-avatar");
    this.closeBtn = document.getElementById("btn-capy-chat-close");
    this.clearBtn = document.getElementById("btn-capy-clear-chat");
    this.chipsContainer = document.getElementById("capy-chips-list");
    this.syncBanner = document.getElementById("capy-sync-status");
    this.messagesContainer = document.getElementById("capy-messages-container");
    this.form = document.getElementById("capy-chat-form");
    this.input = document.getElementById("capy-chat-input");
    this.sendBtn = document.getElementById("capy-chat-send-btn");
    this.micBtn = document.getElementById("capy-chat-mic-btn");
    this.muteBtn = document.getElementById("capy-chat-mute-btn");
    this.readBtn = document.getElementById("capy-chat-read-btn");
    this.voiceStatus = document.getElementById("capy-chat-voice-status");

    if (!this.modal || !this.messagesContainer || !this.form) return;
    if (!this.voiceAssistant) this.setupVoiceAssistant();

    CapybaraStorage.cleanupLegacyGlobalKey();

    if (!this._listenersBound) {
      this.setupEventListeners();
      this._listenersBound = true;
    }

    if (!this._storeUnsubscribe) {
      this._storeUnsubscribe = Store.subscribe("user", (user) => {
        this.setActiveUser(user);
      });
    }

    this.activeUserKey = CapybaraStorage.normalizeUserKey(Store.get("user"));
    this.activeSessionToken = API.auth.getSessionToken?.() || null;
    this.setSyncWarning(null);
    this.loadMessages();
    this.renderChips();
    this.renderMessages();
    this.syncHeaderAvatar();
  },

  updateHeaderAvatar(mood = "happy") {
    if (!this.headerAvatar) return;
    const svgAvatar = createCapyAvatarElement(mood);
    if (!svgAvatar) return;
    this.headerAvatar.classList.add("has-svg-avatar");
    this.headerAvatar.setAttribute("data-mood", svgAvatar.getAttribute("data-mood") || "happy");
    this.headerAvatar.innerHTML = "";
    this.headerAvatar.appendChild(svgAvatar);
  },

  syncHeaderAvatar() {
    for (let i = this.messages.length - 1; i >= 0; i -= 1) {
      if (this.messages[i]?.role === "assistant") {
        this.updateHeaderAvatar(resolveCapyMood(this.messages[i]));
        return;
      }
    }
    this.updateHeaderAvatar("happy");
  },

  setSyncWarning(message) {
    if (!this.syncBanner) {
      this.syncBanner = document.getElementById("capy-sync-status");
    }
    if (!this.syncBanner) return;
    if (!message) {
      this.syncBanner.textContent = "";
      this.syncBanner.classList.add("hidden");
      return;
    }
    this.syncBanner.textContent = `⚠️ ${message}`;
    this.syncBanner.classList.remove("hidden");
  },

  _isSessionStillBound(userKeySnapshot, tokenSnapshot, versionSnapshot) {
    const currentToken = API.auth.getSessionToken?.() || null;
    return (
      Boolean(userKeySnapshot)
      && Boolean(tokenSnapshot)
      && this._syncVersion === versionSnapshot
      && this.activeUserKey === userKeySnapshot
      && this.activeSessionToken === tokenSnapshot
      && currentToken === tokenSnapshot
    );
  },

  setActiveUser(user) {
    const nextKey = CapybaraStorage.normalizeUserKey(user);
    const nextToken = nextKey ? (API.auth.getSessionToken?.() || null) : null;
    const userChanged = nextKey !== this.activeUserKey || nextToken !== this.activeSessionToken;
    CapybaraStorage.cancelPendingSync();
    if (userChanged) {
      this._syncVersion += 1;
      this.pendingPlan = null;
      this.isConfirmingPlan = false;
    }
    const version = this._syncVersion;
    this.setSyncWarning(null);

    if (!nextKey) {
      this.stopVoice();
      this.activeUserKey = null;
      this.activeSessionToken = null;
      this.isLoading = false;
      if (this.sendBtn) this.sendBtn.disabled = false;
      if (this.micBtn) this.micBtn.disabled = false;
      this.messages = [];
      if (this.isOpen) this.close();
      if (this.messagesContainer) {
        this.messagesContainer.innerHTML = "";
      }
      return;
    }

    if (userChanged) {
      this.stopVoice();
      this.isLoading = false;
      if (this.sendBtn) this.sendBtn.disabled = false;
      if (this.micBtn) this.micBtn.disabled = false;
    }
    this.activeUserKey = nextKey;
    this.activeSessionToken = nextToken;

    if (userChanged || this.messages.length === 0) {
      this.loadMessages();
      this.renderMessages();
    }

    if (!nextToken) return;

    // Hydrate from backend asynchronously without blocking Workout camera frames
    CapybaraStorage.scheduleAsyncSync(async (signal) => {
      if (!this._isSessionStillBound(nextKey, nextToken, version)) return;
      const res = await API.capybara.getHistory({
        sessionToken: nextToken,
        expectedUser: nextKey,
        signal,
      });
      if (!this._isSessionStillBound(nextKey, nextToken, version)) return;
      if (res && res.authenticated && Array.isArray(res.messages)) {
        const localDirty = CapybaraStorage.isLocalDirty(nextKey);
        if (localDirty && this.messages.length > 0 && this.messages.length >= res.messages.length) {
          await API.capybara.saveHistory(this.messages, {
            sessionToken: nextToken,
            expectedUser: nextKey,
            signal,
          });
          if (!this._isSessionStillBound(nextKey, nextToken, version)) return;
          CapybaraStorage.setLocalDirty(nextKey, false);
          this.setSyncWarning(null);
        } else if (res.messages.length > 0) {
          this.messages = res.messages;
          CapybaraStorage.writeLocalHistory(nextKey, this.messages);
          CapybaraStorage.setLocalDirty(nextKey, false);
          this.setSyncWarning(null);
          if (this.messagesContainer) {
            this.renderMessages();
            if (this.isOpen) this.scrollToBottom(false);
          }
        } else {
          // Server history was cleared remotely while localStorage held stale messages
          CapybaraStorage.removeLocalHistory(nextKey);
          this.loadMessages();
          this.setSyncWarning(null);
          if (this.messagesContainer) {
            this.renderMessages();
            if (this.isOpen) this.scrollToBottom(false);
          }
        }
      }
    }, 120, {
      onError: (err) => {
        if (!this._isSessionStillBound(nextKey, nextToken, version)) return;
        const msg = err?.message || "Không tải được lịch sử từ máy chủ. Đang hiển thị bản lưu cục bộ (localStorage).";
        this.setSyncWarning(msg);
      },
    });
  },

  setupEventListeners() {
    this.closeBtn?.addEventListener("click", () => this.close());
    this.clearBtn?.addEventListener("click", () => this.clearHistory());

    this.modal?.addEventListener("click", (e) => {
      if (e.target === this.modal) this.close();
    });

    window.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && this.isOpen) {
        this.close();
      }
    });

    this.form?.addEventListener("submit", (e) => {
      e.preventDefault();
      this.handleFormSubmit();
    });
    this.micBtn?.addEventListener("click", () => { void this.toggleMicrophone(); });
    this.muteBtn?.addEventListener("click", () => {
      const muted = this.voiceAssistant?.toggleMute();
      if (muted) {
        if (this._speechLockTimer) {
          clearTimeout(this._speechLockTimer);
          this._speechLockTimer = null;
        }
        this._speechRequest += 1;
        this._speechLockPending = false;
        void this._setVoiceLock("speech", false);
      }
    });
    this.readBtn?.addEventListener("click", () => {
      if (this.voiceAssistant?.muted) {
        this.setVoiceStatus("Bật âm thanh để nghe Capybara đọc.");
        return;
      }
      const lastReply = this.messages.findLast((message) => message.role === "assistant");
      if (lastReply) void this.speakReply(lastReply.content);
    });
  },

  setupVoiceAssistant() {
    this.voiceAssistant = new VoiceAssistant({
      interimResults: true,
      onInterim: (text) => {
        if (!this.input) return;
        this.input.value = text;
        this.input.classList.add("is-interim");
      },
      onTranscript: (text) => {
        const capture = this.voiceCapture;
        this.voiceCapture = null;
        if (!capture || !this.isOpen || this.isLoading ||
            capture.version !== this._syncVersion ||
            capture.token !== (API.auth.getSessionToken?.() || null)) return;
        if (!this.input) return;
        this.input.value = text;
        this.input.classList.remove("is-interim");
        this.input.dispatchEvent(new Event("input", { bubbles: true }));
        void this.sendMessage(text, { fromVoice: true });
      },
      onStatus: (message) => this.setVoiceStatus(message),
      onPermissionChange: (permission) => {
        if (permission === "denied") {
          this.setVoiceStatus("Quyền micro đang bị chặn. Hãy cho phép micro trong cài đặt trình duyệt.");
        }
      },
      onListeningChange: (listening) => {
        this._micStartPending = false;
        this.micBtn?.classList.toggle("is-listening", listening);
        this.micBtn?.setAttribute("aria-pressed", String(listening));
        this.micBtn?.setAttribute("aria-label", listening ? "Dừng nhận diện giọng nói" : "Bắt đầu nhận diện giọng nói");
        this.micBtn?.setAttribute("title", listening ? "Dừng nhận diện giọng nói" : "Bắt đầu nhận diện giọng nói tiếng Việt");
        if (!listening) this.voiceCapture = null;
      },
      onRecognitionEnd: () => {
        this.voiceCapture = null;
        void this._setVoiceLock("recognition", false);
      },
      onMuteChange: (muted) => {
        this.muteBtn?.setAttribute("aria-pressed", String(muted));
        this.muteBtn?.setAttribute("aria-label", muted ? "Bật âm thanh Capy" : "Tắt âm thanh Capy");
        this.muteBtn?.setAttribute("title", muted ? "Bật âm thanh Capy" : "Tắt âm thanh Capy");
        if (this.muteBtn) this.muteBtn.textContent = muted ? "🔇" : "🔊";
      },
      onSpeakingChange: (speaking) => {
        if (speaking || !this._speechLockPending) return;
        if (this._speechLockTimer) {
          clearTimeout(this._speechLockTimer);
          this._speechLockTimer = null;
        }
        this._speechLockPending = false;
        void this._setVoiceLock("speech", false);
      },
    });
    window.addEventListener("pagehide", () => this.voiceAssistant?.dispose(), { once: true });
  },

  setVoiceStatus(message) {
    if (this.voiceStatus) this.voiceStatus.textContent = message;
  },

  async _setVoiceLock(reason, active) {
    const wasLocked = this._voiceLocks.size > 0;
    if (active) this._voiceLocks.add(reason);
    else this._voiceLocks.delete(reason);
    const locked = this._voiceLocks.size > 0;
    if (locked === wasLocked) return;

    const pending = [];
    document.dispatchEvent(new CustomEvent("capy:voice-assistant-lock", {
      detail: {
        locked,
        waitUntil(promise) {
          pending.push(Promise.resolve(promise));
        },
      },
    }));
    if (locked) await Promise.all(pending);
  },

  stopVoice() {
    this.voiceCapture = null;
    if (this._speechLockTimer) {
      clearTimeout(this._speechLockTimer);
      this._speechLockTimer = null;
    }
    this._speechRequest += 1;
    this._speechLockPending = false;
    if (this.voiceAssistant?.listening) this.voiceAssistant.cancelListening();
    else void this._setVoiceLock("recognition", false);
    if (this.voiceAssistant?.speaking) this.voiceAssistant.cancelSpeech();
    void this._setVoiceLock("speech", false);
    if (this.voiceStatus) this.voiceStatus.textContent = "";
  },

  async toggleMicrophone() {
    if (!this.voiceAssistant) return;
    if (this.voiceAssistant.listening) {
      this.voiceAssistant.toggleListening();
      return;
    }
    if (this._micStartPending) return;
    this._micStartPending = true;
    if (this.micBtn) this.micBtn.disabled = true;
    let started = false;
    try {
      this.voiceAssistant.unlockAudio();
      await this._setVoiceLock("recognition", true);
      if (!this.isOpen) {
        await this._setVoiceLock("recognition", false);
        return;
      }
      this.voiceCapture = {
        version: this._syncVersion,
        token: API.auth.getSessionToken?.() || null,
      };
      started = this.voiceAssistant.toggleListening();
      if (!started) {
        this.voiceCapture = null;
        await this._setVoiceLock("recognition", false);
      }
    } catch (error) {
      this.voiceCapture = null;
      await this._setVoiceLock("recognition", false);
      this.setVoiceStatus(error?.message || "Không thể mở micro khẩu lệnh của Capy.");
    } finally {
      if (!started) this._micStartPending = false;
      if (this.micBtn) this.micBtn.disabled = false;
    }
  },

  async speakReply(text) {
    if (!this.voiceAssistant || this.voiceAssistant.muted) return;
    const request = ++this._speechRequest;
    if (this._speechLockTimer) {
      clearTimeout(this._speechLockTimer);
      this._speechLockTimer = null;
    }
    this._speechLockPending = true;
    try {
      await this._setVoiceLock("speech", true);
    } catch (error) {
      this._speechLockPending = false;
      await this._setVoiceLock("speech", false);
      this.setVoiceStatus(error?.message || "Không thể phát giọng đọc lúc này.");
      return;
    }
    if (request !== this._speechRequest || this.voiceAssistant.muted) {
      this._speechLockPending = false;
      await this._setVoiceLock("speech", false);
      return;
    }
    if (!this.voiceAssistant.speak(text)) {
      this._speechLockPending = false;
      await this._setVoiceLock("speech", false);
      return;
    }
    const maxSpeechMs = Math.min(14000, Math.max(4000, String(text || "").length * 120));
    this._speechLockTimer = setTimeout(() => {
      this._speechLockTimer = null;
      if (request === this._speechRequest && this._speechLockPending) {
        this._speechLockPending = false;
        void this._setVoiceLock("speech", false);
      }
    }, maxSpeechMs);
    this._speechLockTimer?.unref?.();
  },

  open() {
    if (!this.modal) this.init();
    if (!this.modal) return;
    this.isOpen = true;
    this.modal.classList.add("active");

    // Lock companion wandering & speech bubble while chat is open
    import("./capybara.js?v=3.0.7").then((m) => {
      m.Capybara?.setChatOpen?.(true);
    });

    this.renderMessages();
    this.syncHeaderAvatar();
    setTimeout(() => {
      this.scrollToBottom(false);
      this.input?.focus();
    }, 100);
  },

  close() {
    if (!this.modal) return;
    this.isOpen = false;
    this.modal.classList.remove("active");
    this.stopVoice();

    // Unlock companion & restore speech bubble cycle cleanly
    import("./capybara.js?v=3.0.7").then((m) => {
      m.Capybara?.setChatOpen?.(false);
    });
  },

  getCurrentTime() {
    const now = new Date();
    return now.toLocaleTimeString("vi-VN", { hour: "2-digit", minute: "2-digit" });
  },

  loadMessages() {
    const cached = CapybaraStorage.readLocalHistory(this.activeUserKey);
    if (cached.length > 0) {
      let migrated = false;
      this.messages = cached.map((message) => {
        if (message && message.role === "assistant" && typeof message.content === "string") {
          const unified = message.content
            .replace(/\bCapy(?:Heo)?\b(?!bara)/g, "Capybara")
            .replace(/\bTớ là Capybara\b/g, "Mình là Capybara");
          if (unified !== message.content) {
            migrated = true;
            return { ...message, content: unified };
          }
        }
        return message;
      });
      if (migrated) {
        CapybaraStorage.writeLocalHistory(this.activeUserKey, this.messages);
      }
      return;
    }

    // Default warm welcome greeting from Capybara
    this.messages = [
      {
        role: "assistant",
        content: "Xin chào! Mình là Capybara 🦫✨, huấn luyện viên đồng hành Calisthenics của bạn. Mình có thể giúp bạn giải đáp thắc mắc về bài tập, đổi bài an toàn khi đau chấn thương, hoặc điều chỉnh lịch tập. Bạn cần Capybara hỗ trợ gì hôm nay?",
        time: this.getCurrentTime(),
        mood: "happy",
        emotion: "happy",
        actionCard: null,
      },
    ];
  },

  saveMessages(syncRemote = true) {
    if (!this.activeUserKey) return;
    const localOk = CapybaraStorage.writeLocalHistory(this.activeUserKey, this.messages);
    if (!localOk) {
      this.setSyncWarning("Không thể ghi cache trình duyệt (localStorage). Lịch sử có thể không giữ được sau khi tải lại trang.");
    }

    if (syncRemote) {
      const userKeySnapshot = this.activeUserKey;
      const tokenSnapshot = this.activeSessionToken || API.auth.getSessionToken?.() || null;
      const versionSnapshot = this._syncVersion;
      const messagesSnapshot = this.messages.slice();

      if (!tokenSnapshot) {
        this.setSyncWarning("Chưa có phiên xác thực máy chủ — dữ liệu hiện chỉ được lưu cục bộ trên trình duyệt.");
        return;
      }

      CapybaraStorage.scheduleAsyncSync(async (signal) => {
        if (!this._isSessionStillBound(userKeySnapshot, tokenSnapshot, versionSnapshot)) return;
        const res = await API.capybara.saveHistory(messagesSnapshot, {
          sessionToken: tokenSnapshot,
          expectedUser: userKeySnapshot,
          signal,
        });
        if (!this._isSessionStillBound(userKeySnapshot, tokenSnapshot, versionSnapshot)) return;
        if (res && res.success) {
          CapybaraStorage.setLocalDirty(userKeySnapshot, false);
          this.setSyncWarning(null);
        }
      }, 250, {
        onError: (err) => {
          if (!this._isSessionStillBound(userKeySnapshot, tokenSnapshot, versionSnapshot)) return;
          CapybaraStorage.setLocalDirty(userKeySnapshot, true);
          const warnMsg = err?.message || "Chưa đồng bộ được lịch sử lên máy chủ. Dữ liệu hiện chỉ còn ở local.";
          this.setSyncWarning(warnMsg);
          Toast.warning(warnMsg);
        },
      });
    }
  },

  async clearHistory() {
    if (this.isConfirmingPlan) return;
    this.pendingPlan = null;
    CapybaraStorage.cancelPendingSync();
    const userKeySnapshot = this.activeUserKey;
    const tokenSnapshot = this.activeSessionToken || API.auth.getSessionToken?.() || null;
    const versionSnapshot = this._syncVersion;

    CapybaraStorage.removeLocalHistory(userKeySnapshot);
    this.messages = [
      {
        role: "assistant",
        content: "Cuộc trò chuyện đã được làm mới! Capybara đã sẵn sàng hỗ trợ bạn. Bạn cần tư vấn bài tập hay điều chỉnh lịch tập nào? 🦫✨",
        time: this.getCurrentTime(),
        mood: "happy",
        emotion: "happy",
        actionCard: null,
      },
    ];
    this.saveMessages(false);
    this.renderChips();
    this.renderMessages();
    this.updateHeaderAvatar("happy");
    this.setSyncWarning(null);

    if (!this._isSessionStillBound(userKeySnapshot, tokenSnapshot, versionSnapshot)) {
      if (userKeySnapshot) {
        const msg = "Không thể xác nhận phiên đăng nhập hiện tại để xóa trên máy chủ; mới xóa ở bộ nhớ cục bộ.";
        this.setSyncWarning(msg);
        Toast.warning(msg);
      }
      return;
    }

    try {
      const signal = CapybaraStorage.createRequestSignal();
      const res = await API.capybara.clearHistory({
        sessionToken: tokenSnapshot,
        expectedUser: userKeySnapshot,
        signal,
      });
      if (!this._isSessionStillBound(userKeySnapshot, tokenSnapshot, versionSnapshot)) return;
      if (res && res.success) {
        this.setSyncWarning(null);
        Toast.info("Đã làm mới đoạn chat cùng Capybara!");
      } else {
        const msg = "Máy chủ chưa xác nhận xóa lịch sử trò chuyện.";
        this.setSyncWarning(msg);
        Toast.warning(msg);
      }
    } catch (err) {
      if (err?.name === "AbortError") return;
      if (!this._isSessionStillBound(userKeySnapshot, tokenSnapshot, versionSnapshot)) return;
      const msg = err?.message || "Đã xóa trên máy này nhưng chưa xóa được lịch sử trên máy chủ.";
      this.setSyncWarning(msg);
      Toast.warning(msg);
    }
  },

  renderChips() {
    if (!this.chipsContainer) return;
    this.chipsContainer.innerHTML = "";

    this.chips.forEach((chip) => {
      const chipEl = document.createElement("div");
      chipEl.className = "capy-chip";
      chipEl.dataset.chipId = chip.id;

      chipEl.innerHTML = `
        <span class="capy-chip-text" title="Nhấp để gửi câu hỏi này ngay">${this.escapeHtml(chip.label)}</span>
        <button type="button" class="capy-chip-edit-btn" title="Chỉnh sửa trực tiếp câu này trước khi gửi">✏️</button>
      `;

      const textSpan = chipEl.querySelector(".capy-chip-text");
      textSpan.addEventListener("click", () => {
        if (this.isLoading) return;
        this.sendMessage(chip.prompt);
      });

      const editBtn = chipEl.querySelector(".capy-chip-edit-btn");
      editBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        this.enableInlineChipEdit(chipEl, chip);
      });

      this.chipsContainer.appendChild(chipEl);
    });
  },

  enableInlineChipEdit(chipEl, chip) {
    chipEl.classList.add("is-editing");
    chipEl.innerHTML = `
      <div class="capy-chip-inline-editor">
        <input type="text" class="capy-chip-edit-input" maxlength="1000" value="${this.escapeHtml(chip.prompt)}" />
        <button type="button" class="capy-chip-confirm-btn" title="Gửi câu đã sửa">✓</button>
        <button type="button" class="capy-chip-cancel-btn" title="Hủy">&times;</button>
      </div>
    `;

    const input = chipEl.querySelector(".capy-chip-edit-input");
    const confirmBtn = chipEl.querySelector(".capy-chip-confirm-btn");
    const cancelBtn = chipEl.querySelector(".capy-chip-cancel-btn");

    input.focus();
    input.select();

    const doConfirm = () => {
      if (this.isLoading) return;
      const editedText = input.value.trim();
      this.renderChips();
      if (editedText) {
        this.sendMessage(editedText);
      }
    };

    const doCancel = () => {
      this.renderChips();
    };

    chipEl.addEventListener("keydown", (e) => {
      e.stopPropagation();
      if (e.key === "Escape") {
        e.preventDefault();
        doCancel();
      }
    });

    confirmBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      doConfirm();
    });

    cancelBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      doCancel();
    });

    input.addEventListener("click", (e) => {
      e.stopPropagation();
    });

    input.addEventListener("keydown", (e) => {
      e.stopPropagation();
      if (e.key === "Enter") {
        e.preventDefault();
        doConfirm();
      } else if (e.key === "Escape") {
        e.preventDefault();
        doCancel();
      }
    });
  },

  renderMessages() {
    if (!this.messagesContainer) return;
    this.messagesContainer.innerHTML = "";

    const fragment = document.createDocumentFragment();

    this.messages.forEach((msg) => {
      const isAssistant = msg.role === "assistant";
      const row = document.createElement("div");
      row.className = `capy-msg-row ${isAssistant ? "assistant" : "user"}`;

      const avatarBox = document.createElement("div");
      avatarBox.className = "capy-msg-avatar";

      if (isAssistant) {
        const mood = resolveCapyMood(msg);
        avatarBox.classList.add("has-svg-avatar");
        avatarBox.setAttribute("data-mood", mood);
        const svgAvatar = createCapyAvatarElement(mood);
        if (svgAvatar) {
          avatarBox.appendChild(svgAvatar);
        }
      } else {
        avatarBox.title = "Bạn";
        avatarBox.textContent = "👤";
      }

      const bubble = document.createElement("div");
      bubble.className = "capy-msg-bubble";

      const contentEl = document.createElement("div");
      contentEl.className = "capy-msg-content";
      contentEl.innerHTML = this.formatMessageContent(msg.content);
      bubble.appendChild(contentEl);

      if (msg.actionCard) {
        const cardEl = createActionCardElement(msg.actionCard, {
          onBeforeNavigate: () => this.close(),
        });
        if (cardEl) {
          bubble.appendChild(cardEl);
        }
      }

      const timeEl = document.createElement("div");
      timeEl.className = "capy-msg-time";
      const modeLabel = {
        fit_ai: "FIT-AI",
        fit_ai_fallback: "Chế độ cơ bản · phản hồi FIT-AI không dùng được",
        offline: "Chế độ cơ bản",
      }[msg.response_mode];
      timeEl.textContent = [msg.time, modeLabel]
        .filter(Boolean).join(" · ");
      bubble.appendChild(timeEl);

      row.appendChild(avatarBox);
      row.appendChild(bubble);
      fragment.appendChild(row);
    });

    if (this.pendingPlan) fragment.appendChild(this.renderPlanPreview());
    this.messagesContainer.appendChild(fragment);
  },

  renderPlanPreview() {
    const section = document.createElement("section");
    section.className = "capy-msg-bubble";
    section.setAttribute("aria-label", "Xem trước thay đổi lịch");
    const heading = document.createElement("strong");
    heading.textContent = "Xem trước thay đổi lịch";
    section.appendChild(heading);
    const list = document.createElement("ul");
    for (const change of this.pendingPlan.changes) {
      const item = document.createElement("li");
      item.textContent = change;
      list.appendChild(item);
    }
    section.appendChild(list);

    const actions = document.createElement("div");
    actions.className = "capy-plan-actions";
    for (const [label, apply] of [["Áp dụng", true], ["Bỏ qua", false]]) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = apply ? "btn btn-primary btn-sm" : "btn btn-outline btn-sm";
      button.textContent = label;
      button.disabled = this.isConfirmingPlan;
      button.addEventListener("click", () => void this.decidePlan(apply));
      actions.appendChild(button);
    }
    section.appendChild(actions);
    return section;
  },

  async decidePlan(apply) {
    if (!this.pendingPlan || this.isConfirmingPlan || this.isLoading) return;
    const {id} = this.pendingPlan;
    const sessionToken = this.activeSessionToken;
    const expectedUser = this.activeUserKey;
    const version = this._syncVersion;
    if (!this._isSessionStillBound(expectedUser, sessionToken, version)) return;

    this.isConfirmingPlan = true;
    this.renderMessages();
    try {
      const result = await API.capybara.confirmPlan(id, apply, {sessionToken, expectedUser});
      if (!this._isSessionStillBound(expectedUser, sessionToken, version)) return;
      this.pendingPlan = null;
      const actionCard = normalizeActionCard(result);
      this.messages.push(
        {role: "user", content: apply ? "Áp dụng đề xuất" : "Bỏ qua đề xuất", time: this.getCurrentTime()},
        {role: "assistant", content: result.reply, time: this.getCurrentTime(), actionCard},
      );
      if (result.applied) {
        document.dispatchEvent(new Event("capy:plan-updated"));
        this.playSuccessChime();
      }
      this.saveMessages(Boolean(actionCard && result.persisted));
      if (!result.persisted) this.setSyncWarning(result.persistence_error || "Lịch sử chỉ được lưu trên trình duyệt.");
    } catch (error) {
      if (!this._isSessionStillBound(expectedUser, sessionToken, version)) return;
      if (error.status === 409) this.pendingPlan = null;
      const message = error.message || "Capy chưa xử lý được bản xem trước.";
      this.setSyncWarning(message);
      Toast.warning(message);
    } finally {
      if (this._isSessionStillBound(expectedUser, sessionToken, version)) {
        this.isConfirmingPlan = false;
        this.renderMessages();
        this.scrollToBottom();
      }
    }
  },

  showTypingIndicator() {
    const existing = document.getElementById("capy-typing-row");
    if (existing) return;

    this.updateHeaderAvatar("thinking");

    const row = document.createElement("div");
    row.id = "capy-typing-row";
    row.className = "capy-msg-row assistant";

    const avatarBox = document.createElement("div");
    avatarBox.className = "capy-msg-avatar has-svg-avatar";
    avatarBox.setAttribute("data-mood", "thinking");
    const thinkingAvatar = createCapyAvatarElement("thinking");
    if (thinkingAvatar) {
      avatarBox.appendChild(thinkingAvatar);
    }

    const bubble = document.createElement("div");
    bubble.className = "capy-msg-bubble";
    bubble.innerHTML = `
      <div class="capy-typing-indicator">
        <span class="capy-typing-dot"></span>
        <span class="capy-typing-dot"></span>
        <span class="capy-typing-dot"></span>
      </div>
    `;

    row.appendChild(avatarBox);
    row.appendChild(bubble);
    this.messagesContainer.appendChild(row);
    this.scrollToBottom();
  },

  removeTypingIndicator() {
    const existing = document.getElementById("capy-typing-row");
    if (existing) existing.remove();
  },

  scrollToBottom(smooth = true) {
    if (!this.messagesContainer) return;
    this.messagesContainer.scrollTo({
      top: this.messagesContainer.scrollHeight,
      behavior: smooth ? "smooth" : "auto",
    });
  },

  handleFormSubmit() {
    const text = this.input?.value.trim();
    if (!text || this.isLoading || this.isConfirmingPlan) return;
    this.input.value = "";
    this.sendMessage(text);
  },

  async requestChatReply(text, options) {
    try {
      return await API.capybara.chat(text, options);
    } catch (err) {
      if (err && (err.status === 404 || err.status === 405)) {
        return {...this.buildLocalFallbackReply(text), response_mode: "fit_ai_fallback"};
      }
      throw err;
    }
  },

  buildLocalFallbackReply(rawMessage) {
    const norm = String(rawMessage || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/đ/gi, "d")
      .toLowerCase()
      .replace(/\s+/g, " ")
      .trim();

    const isNegatedOrEducational =
      /\b(?:khong (?:con |bi |thay |can )?(?:dau|nhuc|sung|doi|giam)|het (?:dau|nhuc)|dung doi|chua can|la gi|nghia la gi|co (?:lam|gay) dau)\b/.test(norm);

    if (!isNegatedOrEducational) {
      if (/\b(?:dau|nhuc|sung|chan thuong)\b/.test(norm)) {
        if (/\bgoi\b/.test(norm)) {
          return {
            intent: "INJURY_REPORT",
            action: "swap_exercise_for_injury",
            params: { joint: "knee" },
            reply: "Capybara nghe rồi. Mình có thể tìm bài thay thế phù hợp với lịch tập của bạn. 🦫✨",
          };
        }
        if (/\bco tay\b/.test(norm)) {
          return {
            intent: "INJURY_REPORT",
            action: "swap_exercise_for_injury",
            params: { joint: "wrist" },
            reply: "Capybara nghe rồi. Mình có thể tìm bài thay thế phù hợp với lịch tập của bạn. 🦫✨",
          };
        }
        if (/\bvai\b/.test(norm)) {
          return {
            intent: "INJURY_REPORT",
            action: null,
            params: { joint: "shoulder" },
            reply: "Capybara ghi nhận vùng vai đang khó chịu. Bạn nên nghỉ ngơi hoặc chọn biến thể nhẹ hơn nhé! 🦫✨",
          };
        }
        if (/\b(?:lung duoi|that lung)\b/.test(norm)) {
          return {
            intent: "INJURY_REPORT",
            action: null,
            params: { joint: "lower_back" },
            reply: "Capybara ghi nhận vùng thắt lưng đang khó chịu. Hãy ưu tiên giữ lưng trung lập và nghỉ ngơi khi cần nhé! 🦫✨",
          };
        }
        return {
          intent: "INJURY_REPORT",
          action: null,
          params: {},
          reply: "Capybara nghe rồi. Vùng nào đang đau hoặc khó chịu nhất vậy? 🦫✨",
        };
      }

      if (/\b(?:deload|giam (?:tai|khoi luong|cuong do|volume|so rep|so hiep)|tap nhe)\b/.test(norm)) {
        const pctMatch = norm.match(/(\d+(?:[.,]\d+)?)\s*(?:%|phan tram)/);
        const pct = pctMatch ? parseFloat(pctMatch[1].replace(",", ".")) : 30;
        if (pct > 0 && pct < 100) {
          return {
            intent: "RESCHEDULE_DELOAD",
            action: "apply_instant_deload",
            params: { percentage: pct / 100 },
            reply: `Capybara hiểu rồi, bạn muốn giảm tải ${pct}%. 🦫✨`,
          };
        }
        return {
          intent: "RESCHEDULE_DELOAD",
          action: null,
          params: {},
          reply: "Bạn muốn giảm tải bao nhiêu phần trăm, ví dụ 30%? 🦫✨",
        };
      }

      if (/\b(?:doi|chuyen|hoan doi|lui|hoan)\s+(?:lich|buoi|ngay|tap|thu|t[2-7]|hom nay|sang)\b/.test(norm)) {
        const dayLabels = ["Chủ Nhật", "Thứ 2", "Thứ 3", "Thứ 4", "Thứ 5", "Thứ 6", "Thứ 7"];
        const todayIdx = new Date().getDay();
        const foundDays = [];
        const dayRegex = /\b(?:thu\s*([2-7]|hai|ba|tu|nam|sau|bay)|t([2-7])|(chu nhat|cn)|(hom nay)|(ngay mai|mai))\b/g;
        const wordMap = { hai: "2", ba: "3", tu: "4", nam: "5", sau: "6", bay: "7" };
        let m;
        while ((m = dayRegex.exec(norm)) !== null) {
          let label = null;
          if (m[1]) label = `Thứ ${wordMap[m[1]] || m[1]}`;
          else if (m[2]) label = `Thứ ${m[2]}`;
          else if (m[3]) label = "Chủ Nhật";
          else if (m[4]) label = dayLabels[todayIdx];
          else if (m[5] && todayIdx !== 0) label = dayLabels[(todayIdx + 1) % 7];
          if (label && !foundDays.includes(label)) foundDays.push(label);
        }
        if (foundDays.length >= 2) {
          return {
            intent: "RESCHEDULE_DELOAD",
            action: "move_workout_day",
            params: { from_day: foundDays[0], to_day: foundDays[1] },
            reply: `Capybara đã ghi nhận yêu cầu dời buổi tập từ ${foundDays[0]} sang ${foundDays[1]}. 🦫✨`,
          };
        }
        return {
          intent: "RESCHEDULE_DELOAD",
          action: null,
          params: foundDays[0] ? { from_day: foundDays[0] } : {},
          reply: "Bạn muốn dời buổi tập từ ngày nào sang ngày nào trong tuần này? 🦫✨",
        };
      }
    }

    let answer =
      "Capybara có thể giúp bạn tìm hiểu bài tập Calisthenics hoặc cách dùng Kế hoạch, Thư viện và Live HUD. Bạn muốn hỏi phần nào? 🦫✨";
    if (/\b(?:chong day|hit dat|push[ -]?up)\b/.test(norm)) {
      answer = "Khi chống đẩy, hãy giữ thân người thẳng từ đầu đến gót chân, siết bụng và hạ ngực có kiểm soát nhé! 🦫✨";
    } else if (/\b(?:thu vien|tim bai)\b/.test(norm)) {
      answer = "Mở mục Thư viện để tìm bài tập theo tên, nhóm cơ hoặc dụng cụ bạn có nhé! 🦫✨";
    } else if (/\b(?:ke hoach|lich tap)\b/.test(norm)) {
      answer = "Bạn có thể mở mục Kế hoạch để xem lịch tuần và chọn buổi muốn tập nha! 🦫✨";
    } else if (/\b(?:live hud|camera|dem rep)\b/.test(norm)) {
      answer = "Mở Phòng tập (Live HUD) rồi bật camera để AI đếm rep tự động hoặc nhập thủ công nhé! 🦫✨";
    }
    return {
      intent: "QA_FITNESS_APP",
      action: null,
      params: {},
      reply: answer,
    };
  },

  async sendMessage(rawText, { fromVoice = false } = {}) {
    const text = String(rawText || "").trim().slice(0, 1000);
    if (!text || this.isLoading || this.isConfirmingPlan) return;
    this.pendingPlan = null;
    this.voiceAssistant?.unlockAudio();
    if (!fromVoice) this.stopVoice();

    const userKeySnapshot = this.activeUserKey;
    const tokenSnapshot = this.activeSessionToken || API.auth.getSessionToken?.() || null;
    const versionSnapshot = this._syncVersion;

    // 1. Add user message (persist locally immediately; remote sync happens after chat reply)
    this.messages.push({
      role: "user",
      content: text,
      time: this.getCurrentTime(),
    });
    this.saveMessages(false);
    this.renderMessages();
    this.scrollToBottom();

    this.isLoading = true;
    if (this.sendBtn) this.sendBtn.disabled = true;
    if (this.micBtn) this.micBtn.disabled = true;
    this.showTypingIndicator();

    try {
      const res = await this.requestChatReply(text, {
        sessionToken: tokenSnapshot,
        expectedUser: userKeySnapshot,
      });
      this.removeTypingIndicator();

      if (this._syncVersion !== versionSnapshot
        || (userKeySnapshot && !this._isSessionStillBound(userKeySnapshot, tokenSnapshot, versionSnapshot))) {
        return;
      }

      const actionCard = normalizeActionCard(res);
      this.pendingPlan = userKeySnapshot && res?.preview?.id && Array.isArray(res.preview.changes)
        ? res.preview
        : null;
      if (res?.applied === true) document.dispatchEvent(new Event("capy:plan-updated"));
      const mood = resolveCapyMood({
        mood: res?.mood ?? res?.emotion,
        intent: res?.intent,
        action: res?.action ?? res?.action_required,
        reply: res?.reply,
      });

      if (actionCard) this.playSuccessChime();
      this.messages.push({
        role: "assistant",
        content: res?.reply || "Capybara nghe bạn rồi! 🦫✨",
        time: this.getCurrentTime(),
        mood,
        emotion: mood,
        response_mode: res?.response_mode,
        actionCard,
      });
      void this.speakReply(res?.reply || "Capybara nghe bạn rồi!");

      if (userKeySnapshot && res.persisted === false) {
        CapybaraStorage.setLocalDirty(userKeySnapshot, true);
        const warnMsg = res.persistence_error || "Không thể lưu lịch sử lên máy chủ. Dữ liệu hiện chỉ còn ở local.";
        this.setSyncWarning(warnMsg);
        Toast.warning(warnMsg);
        this.saveMessages(false);
      } else if (userKeySnapshot && actionCard) {
        // Persist client-enriched ActionCard metadata to backend history
        this.saveMessages(true);
      } else {
        if (userKeySnapshot && res.persisted) {
          CapybaraStorage.setLocalDirty(userKeySnapshot, false);
          this.setSyncWarning(null);
        }
        this.saveMessages(false);
      }
      this.renderMessages();
      this.updateHeaderAvatar(mood);
      this.scrollToBottom();
    } catch (err) {
      if (err?.name === "AbortError") return;
      console.error("Capybara chat error:", err);
      this.removeTypingIndicator();
      if (this._syncVersion !== versionSnapshot
        || (userKeySnapshot && !this._isSessionStillBound(userKeySnapshot, tokenSnapshot, versionSnapshot))) {
        return;
      }
      this.messages.push({
        role: "assistant",
        content: "Capybara đang gặp chút trục trặc mạng nhỏ, nhưng đừng lo bạn cứ nghỉ ngơi một chút rồi thử lại nhé! 🦫✨",
        time: this.getCurrentTime(),
        mood: "worried",
        emotion: "worried",
        actionCard: null,
      });
      if (userKeySnapshot) {
        CapybaraStorage.setLocalDirty(userKeySnapshot, true);
        const msg = err?.message || "Mất kết nối máy chủ — tin nhắn mới chỉ được lưu cục bộ (localStorage).";
        this.setSyncWarning(msg);
        Toast.warning(msg);
      }
      this.saveMessages(false);
      this.renderMessages();
      this.updateHeaderAvatar("worried");
      this.scrollToBottom();
    } finally {
      if (this._syncVersion === versionSnapshot) {
        this.isLoading = false;
        if (this.sendBtn) this.sendBtn.disabled = false;
        if (this.micBtn) this.micBtn.disabled = false;
        if (this.isOpen) this.input?.focus();
      }
    }
  },

  playSuccessChime() {
    this.voiceAssistant?.playCue("schedule_done");
  },

  formatMessageContent(content) {
    if (!content) return "";
    let safe = this.escapeHtml(content);
    safe = safe.replace(/\*\*(.*?)\*\*/g, "<strong>$1</strong>");
    safe = safe.replace(/\n/g, "<br/>");
    return safe;
  },

  escapeHtml(str) {
    if (!str) return "";
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  },
};
