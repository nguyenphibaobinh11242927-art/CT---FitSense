# SCRUM-24 — QA & Automated Testing

- Lead: Đậu Cao Dũng (M03); Review & Merge: Nguyễn Minh Huy (M06)
- Sprint 4; 4.5 SP; branch `25127301`
- Baseline: ZIP `CT---FitSense-main(1).zip`, commit `5bbca4b018927985f893e8a780b3977b227899d5` (archive metadata).
- Scope: camera occlusion (simulated missing tracking), squat depth, X stop gesture, and Streak qualification at completion >= 50% OR more than 10 minutes of active exercise; Python regression; webcam manual validation.

## 1. Acceptance rules and assumptions

- Squat FSM: standing >= 160°, descending < 150°, bottom <= 90°, rising > 105°. Missing angle (`None`) invalidates the unfinished repetition, preserves the count and requires a standing frame before a new attempt.
- Python X FSM: both wrists strictly inside torso height, distance strictly below 15% of body width, visible head; default confirmation 45 frames or 1500 ms. After confirmation, the FSM locks repetitions and triggers only once until reset. These are Python rules, not an assertion of identical browser behavior.
- Streak: a calendar day qualifies when at least one recorded session has completion in [50, 100] OR more than 600 seconds of active exercise. Exactly 600 active seconds does not qualify by duration; 601 does. Resting and paused time must not contribute to active exercise duration. Same-day records count once; dates must be ISO calendar dates; future/invalid dates do not qualify. Missing completion may still qualify through active duration. Consecutive calendar days count; yesterday's streak remains current until today ends. Rest days are not automatically exempted. No persistence or per-account redesign is included: backend still uses existing in-memory global history.
- Active time is tracked separately from elapsed session time. The SPA pauses its tracker during rests, user pauses, tracking loss and hidden tabs, then sends `active_seconds` with the finish request. The legacy Streamlit flow uses active/paused session state for AI sessions and an explicit active-seconds entry for camera-free sessions. Streak aggregation reads only `active_seconds`; elapsed `duration_sec` does not qualify by itself.
- Preserve existing 70% deload recommendation rule; it is not the Streak threshold. Avoid rounding the session percentage before qualification. Evaluation records keep their supplied percentage rather than defaulting to 100%. Existing self-report evaluation behavior is preserved; no deduplication of evaluation versus workout records beyond calendar-day Streak counting.
- Browser X currently uses 35% shoulder width and completes the current set (rest timer), not necessarily the entire session; this differs from Python FSM. Do not claim browser end-to-end verification. M06 should clarify whether Jira requires ending the set or whole session and align the frontend with the agreed specification if necessary.

## 2. Automated test cases

Each parameter row below is a distinct case. Preconditions: fresh FSM or isolated history unless specified; no physical camera is needed for these automated tests. PASS means executed successfully. N = normal, E = edge, X = exception. Test names below match the current test source.

| ID | Type | Input / steps | Expected | Actual / status | Test |
|---|---|---|---|---|---|
| D01-D03 | E | 170,145,89/90/91,120,160 | 1/1/0 reps | PASS | `test_rep_counter.py::TestScrum24Boundaries::test_depth_boundary` |
| D04-D06 | X | Knee angles -1, 181, NaN | ValueError; count remains 0 | PASS | `test_rep_counter.py::TestScrum24Boundaries::test_invalid_angle` |
| C01 | X | None,None,90,120,160; then 145,90,120,160 | No phantom rep; next complete attempt counts once | PASS | `test_rep_counter.py::TestScrum24Boundaries::test_camera_absent_at_start` |
| C02 | X | Lose tracking during each partial-rep position | Partial rep discarded; prior total preserved; fresh complete rep counts | PASS | `test_rep_counter.py::RepCounterFSMTests::test_tracking_loss_discards_partial_rep_and_preserves_total` |
| X01-X03 | E | Wrist distance 14.9/15/15.1; body width 100 | true/false/false | PASS | `test_gestures.py::TestScrum24Boundaries::test_x_distance_boundary` |
| X04-X06 | E/X | Wrist at shoulder/hip boundary; body width 0 | All false | PASS | `test_gestures.py::TestScrum24Boundaries::test_x_invalid_geometry` |
| X07 | X | 2 detected frames; lose head; detect X for 3 frames; repeat | Head loss resets; one trigger; remains locked | PASS | `test_gestures.py::TestScrum24Boundaries::test_x_head_loss_and_single_trigger` |
| X08 | E | Hold X until 1500 ms | Triggers at threshold, not before | PASS | `test_gestures.py::StopGestureFSMTests::test_timed_x_hold_triggers_at_1500_ms` |
| S01-S06 | N/E/X | Completion rates 0, 49.99, 50, 100, 101, None; short/no duration | Only [50,100] qualifies by completion | PASS | `test_progress_analytics.py::TestWorkoutStreak::test_completion_threshold` |
| S07 | E | Rate <50 with `active_seconds` 599/600/601/1200; rate >=50 with short active time | <=600 does not qualify; >600 qualifies; >=50 qualifies regardless of active time | PASS | `test_progress_analytics.py::TestWorkoutStreak::test_completion_or_active_seconds_threshold_qualifies_streak`; `test_scrum24_streak_regression.py::test_streak_qualifies_at_completion_or_active_time_threshold` |
| S08 | X | Missing/invalid completion with `active_seconds` 600/601/1200 | <=600 does not qualify; >600 qualifies | PASS | `test_scrum24_streak_regression.py::test_streak_qualifies_at_completion_or_active_time_threshold`; `test_scrum24_streak_regression.py::test_duration_over_ten_minutes_qualifies_without_completion_rate` |
| S09 | E | Two 350-sec active sessions on one day; a >600-sec active day between qualifying days | Short sessions do not accumulate; an active-time-qualified day can extend a streak | PASS | `test_scrum24_streak_regression.py::test_separate_short_active_durations_do_not_accumulate_into_streak`; `test_scrum24_streak_regression.py::test_active_time_threshold_qualifies_a_day_in_a_streak` |
| S10 | E | Duplicate qualifying dates, consecutive days, gaps, future/invalid dates; advance reference date | Same day counted once; current/longest streak correct | PASS | `test_progress_analytics.py::TestWorkoutStreak::test_consecutive_days_and_duplicates` |
| S11 | X | Empty history or missing date/rate | Zero streak; has_worked_out_today false | PASS | `test_progress_analytics.py::TestWorkoutStreak::test_missing_values_do_not_create_a_streak` |
| S12 | E | Abandoned session at 50%; multiple qualifying records on one day | Day qualifies once | PASS | `test_progress_analytics.py::TestWorkoutStreak::test_partial_session_qualifies`; `test_scrum24_streak_regression.py::test_multiple_qualifying_records_on_one_day_count_once` |
| S13 | E | Submit evaluation at 100% for workout recorded at 49%, then record 50% workout | Evaluation does not overwrite 49%; stats remain 0 then become 1 | PASS | `test_backend_api.py::test_scrum24_streak_preserves_actual_completion_rate` |
| S14 | E | Call `/api/progress/stats` with 49% + `active_seconds` 600/601 and 50% + 30 | 0, 1, and 1 qualifying day respectively | PASS | `test_scrum24_streak_regression.py::test_stats_endpoint_uses_completion_or_active_time_gate` |
| A01 | E | 300s active + 120s rest + 60s pause + 300s active, then 1s more | 600s fails; 601s qualifies; inactive intervals excluded | PASS (Python + Node deterministic clocks) | `tests/test_active_time.py`; `tests/test_active_time_tracker.mjs`; `tests/test_spa_voice_coach.mjs` |
| G01-G03 | N/E | Joint points yield 0°, 45°, 135° | Expected angle | PASS | `test_pose_angles.py::TestScrum24Boundaries::test_joint_geometry` |

Existing related regression tests also pass in the targeted run: `test_incomplete_reps`, `test_stop_gesture`, `test_reset_after_stop`, `test_coincident_points`, `test_tracking_loss_and_explicit_pause_require_a_fresh_attempt`, and `test_fastapi_voice_events_use_completed_attempts_and_tracking_grace`.

## 3. Manual webcam and end-to-end test cases

Preconditions: launch `python run_server.py`; visit localhost:8000; sign in if needed, allow webcam, select squat in AI mode, start a set. M01-M06 were reviewer-confirmed on 2026-12-01; individual measurements or screenshots were not included. M07 browser UAT has not been run; automated deterministic-clock coverage is recorded as A01.

| ID | Steps | Expected | Actual / reviewer status |
|---|---|---|---|
| M01 | Perform one valid squat; cover camera during next descent; uncover while low and return upright; perform fresh complete squat | first count preserved; interrupted attempt not counted; fresh rep increments once | PASS (reviewer-confirmed) |
| M02 | Cover camera completely, then leave and re-enter frame | tracking warning/pause; no phantom rep; recover when upright | PASS (reviewer-confirmed) |
| M03 | Perform shallow squat, then a full squat within comfortable range | shallow does not count; appropriate feedback; full squat counts | PASS (reviewer-confirmed) |
| M04 | Hold X less than 1.5 s, release; hold X >= 1.5 s while active | no early trigger; one transition to rest for the current set; no duplicate rep after stop | PASS (reviewer-confirmed) |
| M05 | Attempt X with wrist/head occlusion or outside active set | no unintended stop | PASS (reviewer-confirmed) |
| M06 | Finish manual sessions below 50% and at 50%, each under 10 minutes; inspect Progress | first does not qualify; second qualifies once for that day | PASS (reviewer-confirmed for this completion-only scenario on 2026-12-01; does not verify active-duration policy) |
| M07 | With completion below 50%, exercise actively for exactly 600 seconds and then for 601 seconds in separate sessions; include a rest/pause interval in one session; inspect Progress | 600 active seconds does not qualify; 601 active seconds qualifies; rest/paused seconds do not count | NOT RUN — automated timer coverage passes; manual browser UAT remains |

## 4. Execution evidence

Environment: Python 3.14, pytest available. Results below were run after merging `main`; no mocks were used to bypass collection errors.

| Run | Result |
|---|---|
| `python -m pytest -q -k scrum24` | 32 passed, 304 deselected, 15 unittest subtests passed |
| Targeted FSM, geometry, analytics, streak-regression and API modules (command below) | 78 passed, 7 deselected, 69 unittest subtests passed |
| Full `python -m pytest -q` (historical run before the OR rule) | 336 passed, 171 unittest subtests passed |
| Current full `python -m pytest -q` (2026-12-03) | 343 passed, 147 unittest subtests passed; 1 Starlette deprecation warning |
| `python -m unittest discover -s tests -q` | 236 passed |
| `node --test tests/*.mjs` | 58 passed |
| `git diff --check` | PASS |
| Manual webcam/end-to-end cases | M01-M05 reviewer-confirmed 2026-12-01; M06 completion-only scenario reviewer-confirmed; M07 browser UAT NOT RUN |

To reproduce on Windows PowerShell in repository root (activate project environment first):

```powershell
python -m pip install -r requirements.txt
python -m pip install pytest
python -m pytest -q
python -m unittest discover -s tests -q
node --test tests/*.mjs
git diff --check
```

## 5. DoD and open issues

- Active-time tracking, API transport and strict `active_seconds > 600` qualification are implemented and covered by deterministic Python/Node tests. Full Python and Node suites pass.
- M07's manual/browser UAT remains outstanding, so do not mark the manual acceptance case complete until it is run and reviewer-confirmed.
- Browser X uses 35% shoulder width and completes the current set (rest timer), unlike the Python FSM's 15% body-width geometry and stop lock. The manual PASS records the observed browser behavior; if the product requirement is to stop the entire session or match Python geometry, clarify and track that as a follow-up.
- Existing global in-memory history and legacy Streamlit state are outside this task's scope.
