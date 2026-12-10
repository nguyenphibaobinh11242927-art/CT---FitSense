import assert from "node:assert/strict";
import test from "node:test";

globalThis.localStorage = { getItem: () => null, setItem() {} };
globalThis.window = { location: { origin: "https://fitsense.test" }, addEventListener() {} };
globalThis.document = { dispatchEvent() {} };
globalThis.CustomEvent = class {
  constructor(type, options) { this.type = type; this.detail = options?.detail; }
};

const { CapybaraChat } = await import("../frontend/js/components/capybara_chat.js");
const { API } = await import("../frontend/js/api.js?v=3.0.2");

class Recognition {
  start() { this.onstart(); }
  stop() { this.onend(); }
  abort() { this.onend(); }
  emit(transcript) {
    this.onresult({ results: [Object.assign([{ transcript }], { isFinal: true })] });
  }
}
globalThis.SpeechRecognition = Recognition;

function createDialog() {
  const sent = [];
  const dialog = {
    ...CapybaraChat,
    isOpen: true,
    input: {
      value: "",
      classList: { add() {}, remove() {} },
      dispatchEvent() {},
    },
    micBtn: { classList: { toggle() {} }, setAttribute() {} },
    muteBtn: { setAttribute() {} },
    voiceStatus: { textContent: "" },
    sendMessage(text, options) { sent.push({ text, options }); },
  };
  dialog.setupVoiceAssistant();
  return { dialog, sent };
}

test("final Vietnamese transcript submits once through the active chat flow", async () => {
  const { dialog, sent } = createDialog();
  await dialog.toggleMicrophone();
  assert.equal(dialog.voiceAssistant.recognition.lang, "vi-VN");
  dialog.voiceAssistant.recognition.emit("Đổi lịch thứ 4 sang thứ 5");
  dialog.voiceAssistant.recognition.emit("Đổi lịch thứ 4 sang thứ 5");
  assert.deepEqual(sent, [{
    text: "Đổi lịch thứ 4 sang thứ 5",
    options: { fromVoice: true },
  }]);
  dialog.stopVoice();
});

test("microphone unlocks audio synchronously before awaiting the voice lock", async () => {
  const { dialog } = createDialog();
  const calls = [];
  let releaseLock;
  dialog.voiceAssistant.unlockAudio = () => calls.push("unlock");
  dialog.voiceAssistant.toggleListening = () => true;
  dialog._setVoiceLock = (_reason, active) => {
    calls.push(`lock:${active}`);
    return active ? new Promise((resolve) => { releaseLock = resolve; }) : Promise.resolve();
  };

  const starting = dialog.toggleMicrophone();
  assert.deepEqual(calls, ["unlock", "lock:true"]);
  releaseLock();
  await starting;
});

test("cancelled and previous-session captures do not submit", async () => {
  API.auth.setSessionToken("first-token");
  const { dialog, sent } = createDialog();
  await dialog.toggleMicrophone();
  API.auth.setSessionToken("changed-token");
  dialog.voiceAssistant.recognition.emit("Đổi lịch thứ 4 sang thứ 5");
  assert.deepEqual(sent, []);

  dialog.stopVoice();
  await dialog.toggleMicrophone();
  dialog.stopVoice();
  dialog.voiceAssistant.recognition.emit("Mở thư viện");
  assert.deepEqual(sent, []);
  API.auth.setSessionToken(null);
});
