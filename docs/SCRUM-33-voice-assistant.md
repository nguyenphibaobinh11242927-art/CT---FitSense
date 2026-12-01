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
large frames are scaled to at most 640x480, and inference is capped at 20 FPS
on desktop and 15 FPS on mobile. Mobile camera capture is constrained to at
most 640x480 with a preferred 25 FPS stream; mobile pose inference uses the
CPU delegate and starts 500 ms after camera startup.
The existing canvas renders the video and pose overlay from the animation-frame
loop. HUD elements used by that loop are cached, and text/style/class updates
are skipped when their values have not changed. Unsupported browsers or worker
failures no longer fall back to main-thread MediaPipe; AI pose is disabled with
an explicit status and the camera/manual workout remains available. HUD metrics
display video FPS separately from completed AI-inference FPS.

The app no longer renders every hidden view in staggered startup timers. Views
are rendered when first opened, avoiding unnecessary hidden DOM, style
recalculation, and layout work during startup. This is a workload reduction,
not proof that remaining render or interaction tasks meet the 50 ms target;
measure a fresh browser trace to confirm. Capybara caches its companion width
through `ResizeObserver` and computes bubble direction from the viewport and
current translation, avoiding repeated synchronous geometry reads in its
periodic show/wander paths. The Workout HUD is now inserted in small UI
sections across animation frames rather than parsed into the DOM as one large
`innerHTML` block; session launch waits until those sections and event handlers
are ready. View scroll reset is scheduled with `requestAnimationFrame` after
switching active classes. Pose initialization is delayed 500 ms after either
camera or video playback starts; model preloading from Dashboard is intentionally
avoided because the reported 83 ms initialization is attributed to the Worker
and preloading could add CPU/network work to startup without reducing Main
Thread Long Tasks.

## Safari and camera UAT

These are manual checks; they have not been run on Safari or a physical camera:

1. In Safari Web Inspector Network, load
   `/js/workers/pose_landmarker.worker.js?v=3.0.2`; expect HTTP 200 and
   `Content-Type: application/javascript`.
2. Record Safari and OS/device versions. Start a camera workout and confirm
   the pose worker initializes with the mobile CPU delegate. Confirm the
   requested camera stream is no larger than 640x480 and the first AI
   initialization starts after the 500 ms settling delay. On browsers without
   the required Worker APIs or after a worker failure, confirm the
   camera/manual workout remains responsive and the HUD reports AI as
   unavailable; main-thread MediaPipe fallback is intentionally disabled.
3. Keep webcam, workout chat, and voice features active for at least five
   minutes. Record video FPS and AI FPS separately at start and after thermal
   throttling; note CPU/GPU usage, Long Tasks, INP, and CLS. Use the trace
   call stack and thread lane to attribute `useProgram` and `readPixels`;
   aggregate durations alone do not identify the blocking operation.
4. Repeat on older supported Safari devices to verify permission prompts,
   Worker availability, manual-mode behavior, and whether the UI remains usable.

The agreed target is at least 25 FPS for video display; AI inference remains
capped at 20 FPS until measurements justify increasing it. If acceptance is
later changed to require 25 AI inferences/second, raise the cap only after the
five-minute test verifies stable CPU/GPU and UI responsiveness.

The tester reports that trace v3.0.4 reduced the longest Long Task from 583 ms
to 119 ms, Recalculate Style from 535 ms to 75 ms total, and Layout from 407 ms
to 169 ms total. A newer trace reportedly measures `WorkoutView.render` at
1.4 ms, a maximum 83 ms task attributed to PoseLandmarker/Worker
initialization, and 43 ms combined in `switchView`/`showApp`; the trace
description attributes about 34 ms to Layout and about 39 ms to `scrollTo`.
These timing categories may overlap and must not be added without checking the
trace's event nesting and thread lanes. The scroll reset is now scheduled in
`requestAnimationFrame`, and AI initialization after video upload is delayed
500 ms, matching the existing camera path. The newer changes have not yet been
measured in a subsequent trace.

Earlier reports compared INP 4,677 ms with 202 ms (about a 95.7% reduction)
under reported 4x CPU throttling, and reported `readPixels` at 3.2 seconds
total and `useProgram` at 3.6 seconds. A separate trace attributed a 119 ms
task to Capybara's `getBoundingClientRect()` and layout. All figures above are
tester-reported; traces, samples/actions, and thread attribution have not been
independently verified. INP cannot be inferred from the longest task. A task
over 50 ms on the Main Thread exceeds the Long Task threshold; a worker task
must be distinguished from a Main Thread Long Task. Aggregate `readPixels`
time alone does not establish Main Thread blocking time.

No reported metric establishes the INP, Long Task, FPS, or CLS acceptance
thresholds as passing.

The code changes have not been independently benchmarked with a physical
camera.

| Requirement | Current evidence | Status |
|---|---|---|
| Vietnamese STT and transcript submission | Unit tests cover recognition configuration and transcript behavior; browser/device acceptance still required | Pending browser run |
| TTS latency below 100 ms | Previously reported by the tester, but no reproducible measurement log or sample count is attached | Unverified |
| Schedule cue latency below 100 ms | Previously reported cold start was 3554 ms; this exceeds the threshold if it applies to cold start | Not met on reported cold-start result |
| Chrome / Edge / Safari compatibility | Prior Chrome/Edge results were reported without browser, OS, or device versions; Safari has not been verified | Incomplete |
| Webcam + chat + microphone at 25 FPS or higher | Agreed target is video display FPS; HUD separates it from AI inference (currently capped at 20 FPS). Physical stress test is outstanding | Unverified |
| INP below 100 ms (stretch target) | Latest trace description gives no direct INP value; previous tester report was 202 ms with reported 4x CPU throttling | Unverified; latest value needed |
| Long Tasks below 50 ms | Latest tester trace reports an 83 ms task attributed to PoseLandmarker/Worker; confirm thread lane and remeasure after the v3.0.7 changes | Unverified; if on Main Thread, target not met |
| iOS camera startup stability | Added mobile CPU inference, 640x480 capture cap, 15 FPS AI throttle, and 500 ms delayed initialization; Safari iOS device test still outstanding | Mitigation implemented; not verified on device |
| Support Bình review | Must be completed by the designated human reviewer | Pending |

Do not treat the reported manual results as independently verified. Before
release, record browser and OS versions, device details, number of latency
samples, cold/warm cue results, Long Task duration, CLS, and FPS while
MediaPipe, chat, and voice recognition are active. Safari support remains
unverified; follow the Safari UAT checklist and confirm Worker plus
OffscreenCanvas behavior on each supported Safari version. A cue cold-start
result above the agreed limit needs either a performance fix or an explicit
product decision to exclude cold start from the threshold.
