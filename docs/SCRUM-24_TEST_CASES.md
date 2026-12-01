# SCRUM-24 — QA & Automated Testing

- Lead: Đậu Cao Dũng (M03); Review & Merge: Nguyễn Minh Huy (M06)
- Sprint 4; 4.5 SP; branch `25127301`
- Baseline: ZIP `CT---FitSense-main(1).zip`, commit `5bbca4b018927985f893e8a780b3977b227899d5` (archive metadata).
- Scope: camera occlusion (simulated missing tracking), squat depth, X stop gesture, Streak >= 50%; Python regression; webcam manual validation.

## 1. Acceptance rules and assumptions

- Squat FSM: standing >= 160°, descending < 150°, bottom <= 90°, rising > 105°. Missing angle (`None`) invalidates the unfinished repetition, preserves the count and requires a standing frame before a new attempt.
- Python X FSM: both wrists strictly inside torso height, distance strictly below 15% of body width, visible head; default confirmation 45 frames or 1500 ms. After confirmation, the FSM locks repetitions and triggers only once until reset. These are Python rules, not an assertion of identical browser behavior.
- Streak: a calendar day qualifies when at least one recorded session has a known completion percentage in [50, 100], including partially completed/abandoned sessions reaching 50%. Same-day records count once; dates must be ISO calendar dates; invalid/future dates and missing rates do not qualify. Consecutive calendar days count; yesterday's streak remains current until today ends. Rest days are not automatically exempted. These aggregation, abandonment and grace-day policies are implementation assumptions requiring M06 confirmation. No persistence or per-account redesign is included: backend still uses existing in-memory global history.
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
| S01-S06 | N/E/X | Completion rates 0, 49.99, 50, 100, 101, None | Only [50,100] qualifies | PASS | `test_progress_analytics.py::TestWorkoutStreak::test_completion_threshold` |
| S07 | E | Rate <50 with duration 599/600/601/1200/3600 sec; rate >=50 with short or long duration | Duration never overrides rate; qualifying rate counts | PASS | `test_progress_analytics.py::TestWorkoutStreak::test_duration_cannot_override_completion_threshold`; `test_scrum24_streak_regression.py::test_scrum24_duration_never_overrides_completion` |
| S08 | X | Missing/invalid rate with long duration | Does not qualify | PASS | `test_scrum24_streak_regression.py::test_scrum24_duration_only_missing_rate` |
| S09 | E | Multiple sub-threshold sessions; sub-threshold day between qualifying days | No accumulation and no streak bridging | PASS | `test_scrum24_streak_regression.py::test_scrum24_duration_does_not_accumulate_into_streak`; `test_scrum24_duration_cannot_bridge_gap` |
| S10 | E | Duplicate qualifying dates, consecutive days, gaps, future/invalid dates; advance reference date | Same day counted once; current/longest streak correct | PASS | `test_progress_analytics.py::TestWorkoutStreak::test_consecutive_days_and_duplicates` |
| S11 | X | Empty history or missing date/rate | Zero streak; has_worked_out_today false | PASS | `test_progress_analytics.py::TestWorkoutStreak::test_missing_values_do_not_create_a_streak` |
| S12 | E | Abandoned session at 50%; duplicate 50% records same day | Day qualifies once | PASS | `test_progress_analytics.py::TestWorkoutStreak::test_partial_session_qualifies`; `test_scrum24_streak_regression.py::test_scrum24_partial_50_counts_once_even_with_short_duration` |
| S13 | E | Submit evaluation at 100% for workout recorded at 49%, then record 50% workout | Evaluation does not overwrite 49%; stats remain 0 then become 1 | PASS | `test_backend_api.py::test_scrum24_streak_preserves_actual_completion_rate` |
| S14 | E | Call `/api/progress/stats` with 49% + 600/1200 sec and 50% + 30 sec | 0/0/1 current streak and worked-today results | PASS | `test_scrum24_streak_regression.py::test_scrum24_stats_endpoint_duration_gate` |
| G01-G03 | N/E | Joint points yield 0°, 45°, 135° | Expected angle | PASS | `test_pose_angles.py::TestScrum24Boundaries::test_joint_geometry` |

Existing related regression tests also pass in the targeted run: `test_incomplete_reps`, `test_stop_gesture`, `test_reset_after_stop`, `test_coincident_points`, `test_tracking_loss_and_explicit_pause_require_a_fresh_attempt`, and `test_fastapi_voice_events_use_completed_attempts_and_tracking_grace`.

## 3. Manual webcam and end-to-end test cases

Preconditions: launch `python run_server.py`; visit localhost:8000; sign in if needed, allow webcam, select squat in AI mode, start a set. The reviewer confirmed all six cases passed on 2026-12-01; individual measurements or screenshots were not included in this report.

| ID | Steps | Expected | Actual / reviewer status |
|---|---|---|---|
| M01 | Perform one valid squat; cover camera during next descent; uncover while low and return upright; perform fresh complete squat | first count preserved; interrupted attempt not counted; fresh rep increments once | PASS (reviewer-confirmed) |
| M02 | Cover camera completely, then leave and re-enter frame | tracking warning/pause; no phantom rep; recover when upright | PASS (reviewer-confirmed) |
| M03 | Perform shallow squat, then a full squat within comfortable range | shallow does not count; appropriate feedback; full squat counts | PASS (reviewer-confirmed) |
| M04 | Hold X less than 1.5 s, release; hold X >= 1.5 s while active | no early trigger; one transition to rest for the current set; no duplicate rep after stop | PASS (reviewer-confirmed) |
| M05 | Attempt X with wrist/head occlusion or outside active set | no unintended stop | PASS (reviewer-confirmed) |
| M06 | Finish manual sessions below 50% and at 50%; inspect Progress | first does not qualify; second qualifies once for that day | PASS (reviewer-confirmed) |

## 4. Execution evidence

Environment: Python 3.14, pytest available. Results below were run after merging `main`; no mocks were used to bypass collection errors.

| Run | Result |
|---|---|
| `python -m pytest -q -k scrum24` | 32 passed, 304 deselected, 15 unittest subtests passed |
| Targeted FSM, geometry, analytics, streak-regression and API modules (command below) | 78 passed, 7 deselected, 69 unittest subtests passed |
| Full `python -m pytest -q` | 336 passed, 171 unittest subtests passed |
| Manual webcam/end-to-end cases | 6/6 PASS (reviewer-confirmed 2026-12-01) |

To reproduce on Windows PowerShell in repository root (activate project environment first):

```powershell
python -m pip install -r requirements.txt
python -m pip install pytest
python -m pytest -v -k scrum24
python -m pytest -q
python -m pytest -q tests/test_rep_counter.py tests/test_gestures.py tests/test_progress_analytics.py tests/test_pose_angles.py tests/test_scrum24_streak_regression.py tests/test_backend_api.py -k "not planner and not auth and not profile and not exercises"
```

## 5. DoD and open issues

- Automated SCRUM-24 geometry, FSM and streak tests: PASS in the recorded targeted runs above.
- Documentation reflects current test names and results. Full Python regression passes, and the reviewer confirmed all six manual cases passed; SCRUM-24 DoD is met for the behavior tested.
- Browser X uses 35% shoulder width and completes the current set (rest timer), unlike the Python FSM's 15% body-width geometry and stop lock. The manual PASS records the observed browser behavior; if the product requirement is to stop the entire session or match Python geometry, clarify and track that as a follow-up.
- Existing global in-memory history and legacy Streamlit state are outside this task's scope.
