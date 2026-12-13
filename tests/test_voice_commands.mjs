import assert from "node:assert/strict";
import test from "node:test";
import {createVoiceCommands, matchVoiceCommand, matchVoiceQuery} from "../frontend/js/voice_commands.mjs";

test("recognizes natural Vietnamese requests with accents, without accents, and with polite phrasing", () => {
  const phrases = {
    start: [
      "Bắt đầu", "Bắt đầu đi", "Tập thôi", "Tiếp tục", "Tập tiếp",
      "FitSense ơi, mình muốn bắt đầu buổi tập nhé!", "CHO MINH TAP TIEP DI", "Vào tập nào",
      "Có thể bắt đầu lại bài tập được không?", "Bắt đầu tập luyện",
    ],
    pause: [
      "Dừng lại", "Dừng", "Ngưng", "Ngừng", "Tạm dừng", "Tạm ngưng", "Thôi tập", "FitSense, thôi",
      "Làm ơn dừng buổi tập này lại", "Tạm dừng tập một chút nhé", "Mình muốn ngưng tập",
    ],
    rest: [
      "Nghỉ hiệp", "Nghỉ giữa hiệp", "Cho nghỉ hiệp", "Cho mình nghỉ một chút nhé",
      "Vui lòng bật đồng hồ nghỉ", "Mở đồng hồ nghỉ giữa hiệp đi", "Bắt đầu nghỉ hiệp này",
      "Nghỉ xíu nha", "Cho em nghỉ một lát được không?",
    ],
    next: [
      "Bài tiếp theo", "Bài kế tiếp", "Qua bài", "Chuyển bài", "Đổi qua bài sau",
      "Giúp mình chuyển sang bài tập tiếp theo nhé", "Capy ơi, sang động tác tiếp theo",
      "Bỏ qua bài này giúp mình", "Sang bài kế nha",
    ],
  };
  for (const [command, variants] of Object.entries(phrases)) {
    for (const phrase of variants) {
      assert.equal(matchVoiceCommand(phrase.normalize("NFD")), command, phrase);
    }
  }
});

test("ignores ambiguous, negated, quoted, and combined commands", () => {
  for (const phrase of [
    "Thôi", "Nghỉ", "Tiếp", "Đừng dừng lại", "Mình chưa muốn bắt đầu",
    "Mình không muốn chuyển bài", "Đừng nghỉ giữa hiệp nhé", "Cô ấy bảo dừng",
    "Dừng hay tập tiếp?", "Nghỉ hiệp rồi qua bài", "Bỏ dở buổi tập", "Bài tiếp theo là gì?",
  ]) {
    assert.equal(matchVoiceCommand(phrase), undefined, phrase);
  }
});

function recognitionHarness() {
  const attempts = [], commands = [], statuses = [], timers = new Set();
  const controller = createVoiceCommands({
    SpeechRecognition: class {
      constructor() { attempts.push(this); }
      start() { this.onstart(); }
      abort() { this.aborted = true; }
      say(...utterances) {
        const results = utterances.map(({transcript, isFinal = true}) => ({isFinal, 0: {transcript}}));
        this.onresult({resultIndex: 0, results});
      }
    },
    onCommand: command => commands.push(command),
    onStatus: message => statuses.push(message),
    onEnabledChange() {},
    schedule(callback) { timers.add(callback); return callback; },
    cancel(callback) { timers.delete(callback); },
  });
  function runTimers() {
    for (const timer of [...timers]) {
      timers.delete(timer);
      timer();
    }
  }
  return {controller, attempts, commands, statuses, timers, runTimers};
}

test("listens after opt-in and rejects interim, late, and contradictory speech", () => {
  const {controller, attempts, commands, runTimers} = recognitionHarness();
  assert.equal(attempts.length, 0);
  controller.toggle();
  const first = attempts[0];
  assert.equal(first.lang, "vi-VN");
  assert.equal(first.interimResults, false);
  first.say({transcript: "Dừng lại", isFinal: false});
  first.say({transcript: "Dừng lại"}, {transcript: "Tập tiếp"});
  first.say({transcript: "Bắt đầu đi"});
  assert.deepEqual(commands, ["start"]);

  controller.setBlocked("FitSense đang phát âm thanh");
  assert.equal(first.aborted, true);
  first.say({transcript: "Bài tiếp theo"});
  first.onend();
  runTimers();
  assert.equal(attempts.length, 1);

  controller.setBlocked();
  assert.equal(attempts.length, 1);
  runTimers();
  assert.equal(attempts.length, 2);
  first.say({transcript: "Dừng lại"});
  attempts[1].say({transcript: "Thôi tập"});
  controller.stop();
  attempts[1].say({transcript: "Bài tiếp theo"});
  attempts[1].onend();
  runTimers();
  assert.deepEqual(commands, ["start", "pause"]);
  assert.equal(attempts.length, 2);
});

test("restarts after silence but requires opt-in after a microphone permission error", () => {
  const {controller, attempts, statuses, timers, runTimers} = recognitionHarness();
  controller.toggle();
  attempts[0].onerror({error: "no-speech"});
  attempts[0].onend();
  runTimers();
  assert.equal(attempts.length, 2);
  attempts[1].onerror({error: "not-allowed"});
  attempts[1].onend();
  assert.equal(controller.enabled, false);
  assert.match(statuses.at(-1), /cấp quyền micro/);
  assert.equal(timers.size, 0);
  controller.toggle();
  assert.equal(attempts.length, 3);
});

test("whenIdle waits for the active workout recognizer to finish after blocking", async () => {
  const {controller, attempts} = recognitionHarness();
  controller.toggle();
  let idle = false;
  const wait = controller.whenIdle().then(() => { idle = true; });

  controller.setBlocked("Micro đang được Capybara sử dụng");
  await Promise.resolve();
  assert.equal(attempts[0].aborted, true);
  assert.equal(idle, false);

  attempts[0].onend();
  await wait;
  assert.equal(idle, true);
});

test("recognizes expanded hands-free HUD commands including immediate rest skip and keeps queries separate", () => {
  const commandPhrases = {
    start: ["Bắt đầu ngay", "Bắt đầu ngay lập tức", "Tập ngay đi", "Tập luôn", "Vào bài"],
    skip_rest: ["Vào hiệp ngay", "Bỏ qua nghỉ", "Bỏ qua thời gian nghỉ giữa hiệp", "Hết nghỉ rồi", "Không nghỉ nữa"],
    rest_more: ["Thêm 15 giây", "Nghỉ thêm 15 giây nữa nha", "Tăng thời gian nghỉ", "Nghỉ thêm chút"],
    rest_less: ["Giảm 15 giây", "Bớt 15 giây nghỉ đi", "Nghỉ ít lại"],
    finish_set: ["Hoàn thành hiệp", "Xong hiệp này rồi", "Chốt hiệp"],
    prev: ["Bài trước", "Quay lại bài tập trước", "Lùi bài"],
    swap: ["Đổi sang bài thay thế", "Bài dễ hơn", "Chuyển sang bài nhẹ hơn"],
    camera_on: ["Bật camera", "Mở máy quay giúp mình"],
    camera_off: ["Tắt camera", "Dừng video"],
    finish_workout: ["Hoàn thành buổi tập", "Kết thúc buổi tập hôm nay"],
  };
  for (const [expected, variants] of Object.entries(commandPhrases)) {
    for (const phrase of variants) {
      assert.equal(matchVoiceCommand(phrase), expected, phrase);
    }
  }

  const queryPhrases = {
    next_info: ["Bài tiếp theo là gì?", "Sắp tới tập gì", "Còn mấy bài nữa?"],
    status: ["Được mấy rep rồi?", "Đang ở hiệp mấy?", "Còn bao nhiêu rep nữa", "Đang tập bài gì?", "Tiến độ thế nào?"],
    form_tip: ["Tập sao cho đúng?", "Hướng dẫn kỹ thuật", "Cách tập bài này", "Góc quay thế nào?"],
    help: ["Có những khẩu lệnh nào?", "Mình nói gì được?"],
  };
  for (const [expected, variants] of Object.entries(queryPhrases)) {
    for (const phrase of variants) {
      assert.equal(matchVoiceCommand(phrase), undefined, `query should not match command: ${phrase}`);
      assert.equal(matchVoiceQuery(phrase), expected, phrase);
    }
  }
});

test("createVoiceCommands routes final speech queries to onQuery when no command matches", () => {
  const attempts = [];
  const commands = [];
  const queries = [];
  const transcripts = [];
  const controller = createVoiceCommands({
    SpeechRecognition: class {
      constructor() { attempts.push(this); }
      start() { this.onstart(); }
      abort() {}
    },
    onCommand: cmd => commands.push(cmd),
    onQuery: q => queries.push(q),
    onTranscript: t => transcripts.push(t),
    onStatus() {},
    onEnabledChange() {},
  });
  controller.toggle();
  attempts[0].onresult({
    resultIndex: 0,
    results: [{ isFinal: true, 0: { transcript: "Được mấy rep rồi?" } }],
  });
  assert.deepEqual(commands, []);
  assert.deepEqual(queries, ["status"]);
  assert.deepEqual(transcripts, ["Được mấy rep rồi?"]);
});

test("abort watchdog recovers from missing onend and transient aborted/network errors keep listening", async () => {
  const {controller, attempts, commands, statuses, runTimers} = recognitionHarness();
  controller.toggle();
  assert.equal(attempts.length, 1);

  // Spurious "aborted" error does NOT disable voice commands; onend restarts cleanly.
  attempts[0].onerror({error: "aborted"});
  assert.equal(controller.enabled, true);
  attempts[0].onend();
  runTimers();
  assert.equal(attempts.length, 2);

  // Transient "network" retries up to twice before giving up.
  attempts[1].onerror({error: "network"});
  assert.equal(controller.enabled, true);
  assert.match(statuses.at(-1), /tự kết nối lại/);
  attempts[1].onend();
  runTimers();
  assert.equal(attempts.length, 3);

  // If Chrome drops onend after abort(), abort watchdog resolves whenIdle() and restarts once unblocked.
  let idle = false;
  const idlePromise = controller.whenIdle().then(() => { idle = true; });
  controller.setBlocked("Đang phát âm thanh");
  assert.equal(attempts[2].aborted, true);
  assert.equal(idle, false);
  runTimers(); // Fires abort watchdog without onend ever arriving.
  await idlePromise;
  assert.equal(idle, true);

  controller.setBlocked("");
  runTimers();
  assert.equal(attempts.length, 4);

  // Multi-alternative match + new natural phrases
  attempts[3].onresult({
    resultIndex: 0,
    results: [Object.assign(
      [{transcript: "bắt đều ngay"}, {transcript: "Bắt đầu ngay"}],
      {isFinal: true},
    )],
  });
  assert.deepEqual(commands, ["start"]);
  assert.equal(matchVoiceCommand("Bỏ nghỉ"), "skip_rest");
  assert.equal(matchVoiceCommand("Nghỉ đi"), "rest");
  assert.equal(matchVoiceCommand("Bật giọng nói"), "voice_on");
  assert.equal(matchVoiceCommand("Tắt loa"), "voice_off");
  assert.equal(matchVoiceQuery("Hôm nay tập gì?"), "next_info");
  assert.equal(matchVoiceQuery("Còn mấy giây?"), "status");
  assert.equal(matchVoiceQuery("Mấy rép rồi?"), "status");
});
