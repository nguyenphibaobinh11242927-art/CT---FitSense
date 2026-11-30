# SCRUM-33 Voice Assistant

## Integration boundary

Voice controls live in the existing `#modal-capybara-chat` composer. The floating
Capybara speech bubble remains a lightweight companion and does not contain a
second form or duplicate chat IDs.

- Microphone input uses `SpeechRecognition` / `webkitSpeechRecognition` with
  `vi-VN`. Interim results appear in the modal input; a final transcript submits
  through the existing form.
- Replies and successful action cards continue through the main branch contract:
  `POST /api/capybara/chat` accepts `CapybaraChatRequest(message: str)` and
  returns the agent response, including `intent`, `action`, `params`, `reply`
  and persistence status. The backend agent and its rule-based offline fallback
  remain responsible for chat behavior.
- `CapybaraChat` owns speech synthesis, the mute preference and the schedule
  success cue. It uses the existing session token/auth and chat-history flows;
  SCRUM-33 does not introduce another authentication scheme.
- A chat header mute toggle controls speech and cues; a composer control can
  replay the latest assistant response.
- While Capybara is listening or speaking, it asks the workout voice-command
  controller to block recognition and waits for its active recognizer's `end`
  event before starting another recognizer. Workout commands may remain enabled
  and resume after Capybara releases the microphone.
- Microphone access requires HTTPS or localhost. Browser support and available
  Vietnamese voices vary by platform.

## Main implementation files

- `frontend/js/components/voice_assistant.js`: browser STT/TTS, permission
  feedback, mute persistence, and audio cues.
- `frontend/js/components/capybara_chat.js`: binds voice controls to the
  existing modal and preserves its chat/API/action-card flow.
- `frontend/js/voice_commands.mjs` and `frontend/js/views/workout.js`: coordinate
  exclusive access to SpeechRecognition while workout commands are active.
- `frontend/index.html` and `frontend/css/style.css`: modal mic, listening-wave
  animation, voice status, and header mute toggle.
- `frontend/js/views/planner.js`: emits the existing schedule-changed signal
  consumed by the Capybara chat success cue.
- `tests/test_voice_assistant.mjs`,
  `tests/test_voice_assistant_extra.mjs`, and
  `tests/test_voice_commands.mjs`: voice behavior, cleanup, and microphone
  coordination.
- `tests/test_capybara_chat_voice.mjs`: final transcript submission and stale
  session capture rejection.

## Acceptance evidence and remaining work

Plotly is requested only when analytics has chart data. Workout initializes
MediaPipe on demand in a module Worker when Worker, ImageBitmap, and
OffscreenCanvas are available. Video frames are transferred as ImageBitmap,
large frames are scaled to at most 640x480, and inference is capped at 20 FPS.
The existing canvas renders the video and pose overlay. Unsupported browsers
or worker failures use a throttled main-thread fallback, which is explicitly
reported because it can still block rendering. HUD metrics display video FPS
separately from completed AI-inference FPS.

## Safari and camera UAT

These are manual checks; they have not been run on Safari or a physical camera:

1. In Safari Web Inspector Network, load
   `/js/workers/pose_landmarker.worker.js?v=3.0.1`; expect HTTP 200 and
   `Content-Type: application/javascript`.
2. Record Safari and OS/device versions. Start a camera workout and confirm
   the pose worker initializes. On browsers without Worker/OffscreenCanvas
   support or after a worker failure, confirm the HUD reports the
   lower-performance main-thread fallback rather than silently failing.
3. Keep webcam, workout chat, and voice features active for at least five
   minutes. Record video FPS and AI FPS separately at start and after thermal
   throttling; note CPU/GPU usage, Long Tasks, and CLS.
4. Repeat on older supported Safari devices to verify permission prompts,
   fallback behavior, and whether the UI remains usable.

The agreed target is at least 25 FPS for video display; AI inference remains
capped at 20 FPS until measurements justify increasing it. If acceptance is
later changed to require 25 AI inferences/second, raise the cap only after the
five-minute test verifies stable CPU/GPU and UI responsiveness.

This code change has not yet been benchmarked with a physical camera, so it
does not establish the reported Long Task, FPS, or CLS thresholds as passing.

| Requirement | Current evidence | Status |
|---|---|---|
| Vietnamese STT and transcript submission | Unit tests cover recognition configuration and transcript behavior; browser/device acceptance still required | Pending browser run |
| TTS latency below 100 ms | Previously reported by the tester, but no reproducible measurement log or sample count is attached | Unverified |
| Schedule cue latency below 100 ms | Previously reported cold start was 3554 ms; this exceeds the threshold if it applies to cold start | Not met on reported cold-start result |
| Chrome / Edge / Safari compatibility | Prior Chrome/Edge results were reported without browser, OS, or device versions; Safari has not been verified | Incomplete |
| Webcam + chat + microphone at 25 FPS or higher | Agreed target is video display FPS; HUD separates it from AI inference (currently capped at 20 FPS). Physical stress test is outstanding | Unverified |
| Support Bình review | Must be completed by the designated human reviewer | Pending |

Do not treat the reported manual results as independently verified. Before
release, record browser and OS versions, device details, number of latency
samples, cold/warm cue results, Long Task duration, CLS, and FPS while
MediaPipe, chat, and voice recognition are active. Safari support remains
unverified; follow the Safari UAT checklist and confirm Worker plus
OffscreenCanvas behavior on each supported Safari version. A cue cold-start
result above the agreed limit needs either a performance fix or an explicit
product decision to exclude cold start from the threshold.
