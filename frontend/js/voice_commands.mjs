const ADDRESS = /^(?:fit\s?sense|capy(?:bara)?|ban|em|hlv|huan luyen vien)(?: oi)?(?: |$)/;
const REQUEST = /^(?:(?:ok|oke|o ke|alo|nay) )*(?:vui long|lam on|(?:cho|giup) (?:minh|toi|em)|(?:minh|toi|em)(?: muon)?|co the) /;
const POLITE_END = /(?: (?:giup (?:minh|toi|em|voi)|cho (?:minh|toi|em)|ngay lap tuc|bay gio|duoc khong|ngay|luon|thoi|nhe|nha|di|nao|voi|day|ban|oi|nua|nhanh|a))+$/;

// Match the whole request, so a phrase quoted in conversation is not a command.
const COMMANDS = [
  ["skip_rest", /^(?:bo(?: qua)?(?: thoi gian)? nghi(?: giua hiep)?|tat(?: dong ho)? nghi|dung nghi|vao hiep(?: moi| ngay)?|het(?: gio)? nghi(?: roi)?|khong nghi(?: nua)?|thoi khong nghi|bat dau hiep(?: moi| ke tiep)?|vao luon)$/],
  ["start", /^(?:bat dau(?: lai)?(?: tap(?: luyen)?| bai tap| buoi tap)?|khoi dong buoi tap|vao (?:tap|buoi tap|bai)|tap(?: ngay| thoi| luon| lai)?|tiep tuc(?: tap| buoi tap| bai tap)?|tap tiep|lam tiep|chay tiep|choi tiep)$/],
  ["pause", /^(?:(?:tam )?(?:dung|ngung)(?: lai)?(?: (?:tap|buoi tap|bai tap)(?: nay)?(?: lai)?)?(?: (?:mot )?(?:chut|lat|ti|xiu))?|thoi tap)$/],
  ["rest_more", /^(?:(?:nghi them|them|cong|tang)(?: (?:15|muoi lam) giay| thoi gian nghi)(?: nghi| nua)?|nghi them(?: (?:mot )?(?:chut|ti|xiu|lat))?)$/],
  ["rest_less", /^(?:(?:giam|bot|tru)(?: (?:15|muoi lam) giay| thoi gian nghi)(?: nghi| nua)?|nghi it(?: lai| di| hon))$/],
  ["rest", /^(?:(?:bat dau |cho |bat |tam )?nghi (?:giua )?hiep(?: nay)?|(?:bat|mo) dong ho nghi(?: giua hiep)?|nghi (?:(?:mot )?(?:chut|lat|ti|xiu)|giai lao|met)|cho nghi|bat nghi)$/],
  ["finish_set", /^(?:(?:hoan thanh|xong|ket thuc|chot|het) hiep(?: nay)?(?: roi)?)$/],
  ["next", /^(?:(?:(?:chuyen|qua|sang|doi)(?: sang| qua)? )?(?:bai(?: tap)?|dong tac) (?:tiep theo|ke tiep|ke|tiep|sau)|qua bai|sang bai|chuyen bai|bo qua bai(?: nay)?)$/],
  ["prev", /^(?:(?:(?:quay|tro|ve)(?: lai)? )?bai(?: tap)? truoc|lui bai|(?:quay lai )?dong tac truoc)$/],
  ["swap", /^(?:(?:doi|chuyen)(?: sang)? bai(?: tap)? (?:thay the|de hon|nhe hon)|bai (?:thay the|de hon|nhe hon))$/],
  ["camera_on", /^(?:(?:bat|mo) (?:camera|cam|may quay))$/],
  ["camera_off", /^(?:(?:tat|dong|dung) (?:camera|cam|may quay)|dung video)$/],
  ["voice_on", /^(?:(?:bat|mo) (?:giong noi|hlv(?: giong noi)?|huan luyen vien(?: giong noi)?|loa|tieng|am thanh))$/],
  ["voice_off", /^(?:tat (?:giong noi|hlv(?: giong noi)?|huan luyen vien(?: giong noi)?|loa|tieng|am thanh)|im lang)$/],
  ["finish_workout", /^(?:(?:hoan thanh|ket thuc|xong) buoi tap(?: hom nay)?)$/],
];

const QUERIES = [
  ["next_info", /^(?:bai(?: tap)? (?:tiep theo|ke tiep|sau) la gi|sap toi tap(?: bai)? gi|con (?:may|nhung) bai(?: nao)?(?: nua)?|hom nay tap(?: bai)? gi|lich tap hom nay|danh sach bai tap)$/],
  ["status", /^(?:(?:minh |toi |em )?(?:tap |lam |duoc )*(?:may|bao nhieu) (?:rep|dep|ghep|lan)(?: roi)?|tap duoc bao nhieu(?: roi)?|(?:hien |dang )?(?:o )?(?:hiep|set|xet)(?: thu)? may|(?:hiep|set|xet) may(?: roi)?|con(?: lai)? (?:may|bao nhieu) (?:rep|dep|ghep|lan|giay|phut|thoi gian)(?: nua)?|con may giay|tien do(?: buoi tap)?(?: (?:the nao|ra sao))?|(?:minh |toi |em )?dang tap bai gi|trang thai(?: buoi tap)?)$/],
  ["form_tip", /^(?:(?:tap|lam) sao cho dung|huong dan(?: ky thuat| tu the| bai nay)?|cach tap(?: bai nay)?|luu y(?: ky thuat| tu the| bai nay)?|goc quay(?: (?:the nao|ra sao))?)$/],
  ["help", /^(?:co (?:nhung )?khau lenh nao|nhung khau lenh nao|ra lenh gi duoc|(?:minh |toi |em )?(?:co the )?noi gi duoc|tro giup(?: khau lenh)?)$/],
];

export const VOICE_COMMAND_GUIDE = [
  { group: "Bắt đầu / Nghỉ", phrases: "“Bắt đầu”, “Tập ngay”, “Vào hiệp ngay”, “Bỏ nghỉ”, “Tạm dừng”, “Nghỉ hiệp”, “Thêm 15 giây”, “Giảm 15 giây”" },
  { group: "Chuyển hiệp & Bài", phrases: "“Hoàn thành hiệp”, “Bài tiếp theo”, “Bài trước”, “Đổi bài thay thế”" },
  { group: "Camera & Âm thanh", phrases: "“Bật camera”, “Tắt camera”, “Bật giọng nói”, “Tắt giọng nói”, “Hoàn thành buổi tập”" },
  { group: "Hỏi đáp 1-1", phrases: "“Được mấy rep rồi?”, “Bài tiếp theo là gì?”, “Hướng dẫn kỹ thuật”, hoặc hỏi tự nhiên bất kỳ câu nào về bài tập!" },
];

const MIC_ERRORS = {
  "not-allowed": "Hãy cấp quyền micro rồi bật lại khẩu lệnh.",
  "service-not-allowed": "Trình duyệt đang chặn nhận diện giọng nói.",
  "audio-capture": "Không mở được micro. Hãy kiểm tra thiết bị rồi thử lại.",
  "network": "Dịch vụ nhận diện giọng nói mất kết nối. Hãy bật lại khẩu lệnh.",
  "language-not-supported": "Trình duyệt chưa hỗ trợ nhận diện tiếng Việt.",
};
const RESTART_DELAY_MS = 300;
const ABORT_TIMEOUT_MS = 1200;
const NETWORK_RETRY_DELAY_MS = 1500;
const MAX_NETWORK_RETRIES = 2;

function normalizeVoicePhrase(transcript) {
  if (typeof transcript !== "string") return null;
  const phrase = transcript.toLocaleLowerCase("vi-VN").normalize("NFD")
    .replace(/\p{M}/gu, "")
    .replace(/đ/g, "d")
    .replace(/[^\p{L}\p{N}]+/gu, " ")
    .replace(/\bca me ra\b/g, "camera")
    .trim();
  const addressed = ADDRESS.test(phrase);
  const rawQuestion = phrase.replace(ADDRESS, "").replace(REQUEST, "").replace(/^(?:ok|oke|o ke|alo|nay)\s+/, "").trim();
  const action = rawQuestion.replace(POLITE_END, "").trim();
  return { addressed, action, rawQuestion };
}

export function matchVoiceCommand(transcript) {
  const parsed = normalizeVoicePhrase(transcript);
  if (!parsed) return undefined;
  if (parsed.addressed && parsed.action === "thoi") return "pause";
  if (/^nghi (?:di|thoi|nhe|nha)$/.test(parsed.rawQuestion)) return "rest";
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
  let abortTimer;
  let networkRetries = 0;
  let pendingRestartDelay = RESTART_DELAY_MS;
  const idleWaiters = new Set();

  function resolveIdle() {
    for (const resolve of idleWaiters) resolve();
    idleWaiters.clear();
  }

  function cancelRestart() {
    if (restart !== undefined) cancel(restart);
    restart = undefined;
  }

  function cancelAbortTimer() {
    if (abortTimer !== undefined) cancel(abortTimer);
    abortTimer = undefined;
  }

  function abortAttempt() {
    if (!attempt?.accepting) return;
    const target = attempt;
    target.accepting = false;
    try {
      target.recognizer.abort();
    } catch {
      cancelAbortTimer();
      if (attempt === target) {
        attempt = undefined;
        resolveIdle();
      }
      return;
    }
    // Guard against Chrome's Web Speech bug where abort() never emits onend, deadlocking whenIdle() & restart.
    cancelAbortTimer();
    abortTimer = schedule(() => {
      abortTimer = undefined;
      if (attempt === target) {
        attempt = undefined;
        resolveIdle();
        restartAfterQuiet();
      }
    }, ABORT_TIMEOUT_MS);
    abortTimer?.unref?.();
  }

  function stop(message = "Đã tắt micro khẩu lệnh.") {
    enabled = false;
    networkRetries = 0;
    pendingRestartDelay = RESTART_DELAY_MS;
    cancelRestart();
    abortAttempt();
    onEnabledChange(false);
    onStatus(message);
  }

  function restartAfterQuiet(delayMs = pendingRestartDelay) {
    if (!enabled || blockMessage || attempt || restart !== undefined) return;
    pendingRestartDelay = RESTART_DELAY_MS;
    const timer = schedule(() => {
      restart = undefined;
      start();
    }, delayMs);
    timer?.unref?.();
    restart = timer;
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
      recognizer.maxAlternatives = 3;
      recognizer.onstart = () => {
        networkRetries = 0;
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
          const primaryText = result[0]?.transcript;
          if (typeof primaryText === "string" && primaryText.trim()) {
            lastFinal = primaryText.trim();
          }
          const altCount = Number.isInteger(result.length) && result.length > 0 ? result.length : 1;
          let matchedCmd;
          let matchedQry;
          for (let altIdx = 0; altIdx < altCount; altIdx++) {
            const altText = result[altIdx]?.transcript;
            if (typeof altText !== "string") continue;
            if (!matchedCmd) matchedCmd = matchVoiceCommand(altText);
            if (!matchedQry && typeof onQuery === "function") matchedQry = matchVoiceQuery(altText);
          }
          if (matchedCmd) {
            commands.add(matchedCmd);
          } else if (matchedQry) {
            queries.add(matchedQry);
          }
        }
        const matchedCommand = commands.size === 1 ? commands.values().next().value : undefined;
        const matchedQuery = commands.size === 0 && queries.size === 1 && typeof onQuery === "function"
          ? queries.values().next().value
          : undefined;
        if (lastFinal && typeof onTranscript === "function") {
          onTranscript(lastFinal, {
            matched: Boolean(matchedCommand || matchedQuery),
            command: matchedCommand,
            query: matchedQuery,
          });
        }
        if (matchedCommand) {
          onCommand(matchedCommand);
        } else if (matchedQuery) {
          onQuery(matchedQuery);
        }
      };
      recognizer.onerror = event => {
        if (attempt !== current || !current.accepting) return;
        const err = event?.error;
        if (err === "no-speech" || err === "aborted") return;
        if (err === "network" && networkRetries < MAX_NETWORK_RETRIES) {
          networkRetries += 1;
          pendingRestartDelay = NETWORK_RETRY_DELAY_MS;
          onStatus("Mất kết nối nhận diện giọng nói — đang tự kết nối lại…");
          return;
        }
        stop(MIC_ERRORS[err] ?? "Nhận diện bị gián đoạn. Hãy bật lại khẩu lệnh.");
      };
      recognizer.onend = () => {
        if (attempt !== current) return;
        cancelAbortTimer();
        attempt = undefined;
        resolveIdle();
        restartAfterQuiet();
      };
      onStatus("Đang mở micro…");
      recognizer.start();
    } catch {
      cancelAbortTimer();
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
