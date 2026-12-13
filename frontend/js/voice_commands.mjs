const ADDRESS = /^(?:fit\s?sense|capy(?:bara)?)(?: oi)?(?: |$)/;
const REQUEST = /^(?:vui long|lam on|(?:cho|giup) (?:minh|toi|em)|(?:minh|toi|em)(?: muon)?|co the) /;
const POLITE_END = /(?: (?:giup (?:minh|toi|em|voi)|cho (?:minh|toi|em)|ngay lap tuc|bay gio|duoc khong|ngay|luon|nhe|nha|di|nao|a))+$/;

// Match the whole request, so a phrase quoted in conversation is not a command.
const COMMANDS = [
  ["skip_rest", /^(?:bo qua(?: thoi gian)? nghi(?: giua hiep)?|vao hiep(?: moi| ngay)?|het nghi(?: roi)?|khong nghi nua|thoi khong nghi|bat dau hiep(?: moi| ke tiep)?)$/],
  ["start", /^(?:bat dau(?: lai)?(?: tap(?: luyen)?| bai tap| buoi tap)?|khoi dong buoi tap|vao (?:tap|buoi tap|bai)|tap thoi|tap luon|tap|tiep tuc(?: tap| buoi tap| bai tap)?|tap tiep|lam tiep)$/],
  ["pause", /^(?:(?:tam )?(?:dung|ngung)(?: lai)?(?: (?:tap|buoi tap|bai tap)(?: nay)?(?: lai)?)?(?: (?:mot )?(?:chut|lat|ti|xiu))?|thoi tap)$/],
  ["rest_more", /^(?:(?:nghi them|them|cong|tang)(?: (?:15|muoi lam) giay| thoi gian nghi)(?: nghi| nua)?|nghi them(?: (?:mot )?(?:chut|ti|xiu|lat))?)$/],
  ["rest_less", /^(?:(?:giam|bot|tru)(?: (?:15|muoi lam) giay| thoi gian nghi)(?: nghi| nua)?|nghi it(?: lai| di| hon))$/],
  ["rest", /^(?:(?:bat dau |cho )?nghi (?:giua )?hiep(?: nay)?|(?:bat|mo) dong ho nghi(?: giua hiep)?|nghi (?:(?:mot )?(?:chut|lat|ti|xiu)|giai lao)|cho nghi)$/],
  ["finish_set", /^(?:(?:hoan thanh|xong|ket thuc|chot|het) hiep(?: nay)?(?: roi)?)$/],
  ["next", /^(?:(?:(?:chuyen|qua|sang|doi)(?: sang| qua)? )?(?:bai(?: tap)?|dong tac) (?:tiep theo|ke tiep|ke|tiep|sau)|qua bai|sang bai|chuyen bai|bo qua bai(?: nay)?)$/],
  ["prev", /^(?:(?:(?:quay|tro|ve)(?: lai)? )?bai(?: tap)? truoc|lui bai|(?:quay lai )?dong tac truoc)$/],
  ["swap", /^(?:(?:doi|chuyen)(?: sang)? bai(?: tap)? (?:thay the|de hon|nhe hon)|bai (?:thay the|de hon|nhe hon))$/],
  ["camera_on", /^(?:(?:bat|mo) (?:camera|cam|may quay))$/],
  ["camera_off", /^(?:(?:tat|dong|dung) (?:camera|cam|may quay)|dung video)$/],
  ["finish_workout", /^(?:(?:hoan thanh|ket thuc|xong) buoi tap(?: hom nay)?)$/],
];

const QUERIES = [
  ["next_info", /^(?:bai(?: tap)? (?:tiep theo|ke tiep|sau) la gi|sap toi tap(?: bai)? gi|con (?:may|nhung) bai(?: nao)?(?: nua)?)$/],
  ["status", /^(?:(?:minh |toi |em )?(?:tap |lam )?(?:duoc )?(?:may|bao nhieu) (?:rep|lan)(?: roi)?|(?:hien |dang )?(?:o )?(?:hiep|set)(?: thu)? may|con(?: lai)? bao nhieu (?:rep|lan|giay|thoi gian)(?: nua)?|tien do(?: buoi tap)?(?: (?:the nao|ra sao))?|(?:minh |toi |em )?dang tap bai gi|trang thai(?: buoi tap)?)$/],
  ["form_tip", /^(?:(?:tap|lam) sao cho dung|huong dan(?: ky thuat| tu the| bai nay)?|cach tap(?: bai nay)?|luu y(?: ky thuat| tu the| bai nay)?|goc quay(?: (?:the nao|ra sao))?)$/],
  ["help", /^(?:co (?:nhung )?khau lenh nao|nhung khau lenh nao|ra lenh gi duoc|(?:minh |toi |em )?(?:co the )?noi gi duoc|tro giup(?: khau lenh)?)$/],
];

export const VOICE_COMMAND_GUIDE = [
  { group: "Bắt đầu / Nghỉ", phrases: "“Bắt đầu”, “Tập ngay”, “Vào hiệp ngay”, “Tạm dừng”, “Nghỉ hiệp”, “Thêm 15 giây”, “Giảm 15 giây”" },
  { group: "Chuyển hiệp & Bài", phrases: "“Hoàn thành hiệp”, “Bài tiếp theo”, “Bài trước”, “Đổi bài thay thế”" },
  { group: "Camera & Tổng kết", phrases: "“Bật camera”, “Tắt camera”, “Hoàn thành buổi tập”" },
  { group: "Hỏi đáp 1-1", phrases: "“Được mấy rep rồi?”, “Bài tiếp theo là gì?”, “Hướng dẫn kỹ thuật”, “Có những khẩu lệnh nào?”" },
];

const MIC_ERRORS = {
  "not-allowed": "Hãy cấp quyền micro rồi bật lại khẩu lệnh.",
  "service-not-allowed": "Trình duyệt đang chặn nhận diện giọng nói.",
  "audio-capture": "Không mở được micro. Hãy kiểm tra thiết bị rồi thử lại.",
  "network": "Dịch vụ nhận diện giọng nói mất kết nối. Hãy bật lại khẩu lệnh.",
  "language-not-supported": "Trình duyệt chưa hỗ trợ nhận diện tiếng Việt.",
};
const RESTART_DELAY_MS = 300;

function normalizeVoicePhrase(transcript) {
  if (typeof transcript !== "string") return null;
  const phrase = transcript.toLocaleLowerCase("vi-VN").normalize("NFD")
    .replace(/\p{M}/gu, "")
    .replace(/đ/g, "d")
    .replace(/[^\p{L}\p{N}]+/gu, " ")
    .trim();
  const addressed = ADDRESS.test(phrase);
  const rawQuestion = phrase.replace(ADDRESS, "").replace(REQUEST, "").trim();
  const action = rawQuestion.replace(POLITE_END, "").trim();
  return { addressed, action, rawQuestion };
}

export function matchVoiceCommand(transcript) {
  const parsed = normalizeVoicePhrase(transcript);
  if (!parsed) return undefined;
  if (parsed.addressed && parsed.action === "thoi") return "pause";
  return COMMANDS.find(([, pattern]) => pattern.test(parsed.action))?.[0];
}

export function matchVoiceQuery(transcript) {
  const parsed = normalizeVoicePhrase(transcript);
  if (!parsed) return undefined;
  return QUERIES.find(([, pattern]) => pattern.test(parsed.action) || pattern.test(parsed.rawQuestion))?.[0];
}

export function createVoiceCommands({
  SpeechRecognition, onCommand, onQuery, onTranscript, onStatus, onEnabledChange,
  schedule = setTimeout, cancel = clearTimeout,
}) {
  const supported = typeof SpeechRecognition === "function";
  let enabled = false;
  let blockMessage = "";
  let attempt;
  let restart;
  const idleWaiters = new Set();

  function resolveIdle() {
    for (const resolve of idleWaiters) resolve();
    idleWaiters.clear();
  }

  function cancelRestart() {
    if (restart !== undefined) cancel(restart);
    restart = undefined;
  }

  function abortAttempt() {
    if (!attempt?.accepting) return;
    attempt.accepting = false;
    try {
      attempt.recognizer.abort();
    } catch {
      attempt = undefined;
      resolveIdle();
    }
  }

  function stop(message = "Đã tắt micro khẩu lệnh.") {
    enabled = false;
    cancelRestart();
    abortAttempt();
    onEnabledChange(false);
    onStatus(message);
  }

  function restartAfterQuiet() {
    if (!enabled || blockMessage || attempt || restart !== undefined) return;
    restart = schedule(() => {
      restart = undefined;
      start();
    }, RESTART_DELAY_MS);
  }

  function start() {
    if (!enabled || blockMessage || attempt || restart !== undefined) return;
    try {
      const recognizer = new SpeechRecognition();
      const current = {recognizer, accepting: true};
      attempt = current;
      recognizer.lang = "vi-VN";
      recognizer.continuous = true;
      recognizer.interimResults = false;
      recognizer.onstart = () => {
        if (current.accepting && attempt === current) onStatus("Đang nghe khẩu lệnh tiếng Việt.");
      };
      recognizer.onresult = event => {
        if (!enabled || blockMessage || !current.accepting || attempt !== current) return;
        const commands = new Set();
        const queries = new Set();
        let lastFinal = "";
        for (let i = event.resultIndex; i < event.results.length; i++) {
          const result = event.results[i];
          if (!result?.isFinal) continue;
          const rawTranscript = result[0]?.transcript;
          if (typeof rawTranscript === "string" && rawTranscript.trim()) {
            lastFinal = rawTranscript.trim();
          }
          const command = matchVoiceCommand(rawTranscript);
          if (command) {
            commands.add(command);
          } else if (typeof onQuery === "function") {
            const query = matchVoiceQuery(rawTranscript);
            if (query) queries.add(query);
          }
        }
        if (lastFinal && typeof onTranscript === "function") {
          onTranscript(lastFinal);
        }
        if (commands.size === 1) {
          onCommand(commands.values().next().value);
        } else if (commands.size === 0 && queries.size === 1 && typeof onQuery === "function") {
          onQuery(queries.values().next().value);
        }
      };
      recognizer.onerror = event => {
        if (attempt !== current || !current.accepting || event.error === "no-speech") return;
        stop(MIC_ERRORS[event.error] ?? "Nhận diện bị gián đoạn. Hãy bật lại khẩu lệnh.");
      };
      recognizer.onend = () => {
        if (attempt !== current) return;
        attempt = undefined;
        resolveIdle();
        restartAfterQuiet();
      };
      onStatus("Đang mở micro…");
      recognizer.start();
    } catch {
      attempt = undefined;
      resolveIdle();
      stop("Không mở được micro. Hãy kiểm tra quyền rồi thử lại.");
    }
  }

  return {
    supported,
    get enabled() { return enabled; },
    toggle() {
      if (!supported) return;
      if (enabled) {
        stop();
      } else {
        enabled = true;
        onEnabledChange(true);
        if (blockMessage) onStatus(blockMessage);
        else start();
      }
    },
    setBlocked(message = "") {
      if (blockMessage === message) return;
      blockMessage = message;
      if (message) {
        cancelRestart();
        abortAttempt();
        if (enabled) onStatus(message);
      } else {
        restartAfterQuiet();
      }
    },
    whenIdle() {
      if (!attempt) return Promise.resolve();
      return new Promise(resolve => idleWaiters.add(resolve));
    },
    stop,
  };
}
