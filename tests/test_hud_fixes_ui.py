"""Regression tests for Workout HUD toggles, video upload pose worker, and bulk manual mode."""

import os
import re
import unittest


class TestHudFixesUI(unittest.TestCase):
    """Verify voice command badge highlight, module worker WASM loader, upload flow, and bulk manual UI."""

    @classmethod
    def setUpClass(cls):
        cls.base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        cls.workout_js_path = os.path.join(cls.base_dir, "frontend", "js", "views", "workout.js")
        cls.worker_js_path = os.path.join(cls.base_dir, "frontend", "js", "workers", "pose_landmarker.worker.js")
        cls.workout_css_path = os.path.join(cls.base_dir, "frontend", "css", "workout.css")
        cls.html_path = os.path.join(cls.base_dir, "frontend", "index.html")
        cls.app_js_path = os.path.join(cls.base_dir, "frontend", "js", "app.js")

    def test_voice_commands_tag_toggles_green_badge(self):
        with open(self.workout_js_path, "r", encoding="utf-8") as f:
            js = f.read()

        match = re.search(r"updateVoiceCommandUI\(\)\s*\{(.*?)\n  \},", js, re.DOTALL)
        self.assertIsNotNone(match)
        body = match.group(1)
        self.assertIn('document.getElementById("voice-commands-tag")', body)
        self.assertIn('tag.classList.toggle("badge-beginner", enabled)', body)

    def test_pose_worker_avoids_import_scripts_and_enforces_monotonic_timestamps(self):
        with open(self.worker_js_path, "r", encoding="utf-8") as f:
            worker_js = f.read()

        worker_code = re.sub(r"//.*", "", worker_js)
        self.assertNotRegex(worker_code, r"\bimportScripts\s*\(")
        for token in (
            "loadWasmModuleFactory",
            "new Function(`${scriptText}\\nreturn ModuleFactory;`)",
            'wasmLoaderPath: ""',
            "self.ModuleFactory = moduleFactory",
            "lastTimestamp",
            "Math.max(lastTimestamp + 1, Math.floor(data.timestamp || 0))",
        ):
            self.assertIn(token, worker_js)

    def test_upload_video_flow_and_worker_contract(self):
        with open(self.workout_js_path, "r", encoding="utf-8") as f:
            js = f.read()

        self.assertIn("../workers/pose_landmarker.worker.js?v=3.0.10", js)
        self.assertIn('{ type: "module", name: "fitsense-pose-landmarker" }', js)
        self.assertIn('if (this.videoSourceType !== "none")', js)

        upload_match = re.search(r"async loadVideoFile\(file\)\s*\{(.*?)\n  \},", js, re.DOTALL)
        self.assertIsNotNone(upload_match)
        upload_body = upload_match.group(1)
        self.assertNotIn('btn-mode-camera")?.click()', upload_body)
        self.assertIn("await getPoseDetector()", upload_body)
        self.assertIn("startFrameAnalysisLoop(0)", upload_body)
        self.assertLess(upload_body.index("await getPoseDetector()"), upload_body.index("this.videoEl.play()"))

    def test_manual_mode_supports_whole_workout_bulk_inputs_and_preserves_legacy_helper(self):
        with open(self.workout_js_path, "r", encoding="utf-8") as f:
            js = f.read()

        for token in (
            "manualBulkEntries",
            'id="manual-bulk-list"',
            'id="manual-bulk-summary"',
            "manual-bulk-sets",
            "manual-bulk-reps",
            "renderManualBulkList(",
            "syncManualBulkToSetReps(",
            "validateManualBulkInputs(",
            "changeManualReps(",
            "manualSetKey(",
            "is-manual-mode",
            'id="btn-manual-abandon-workout"',
        ):
            self.assertIn(token, js)

        self.assertNotIn("btn-manual-rep-plus1", js)
        self.assertNotIn("btn-manual-finish-set", js)

    def test_workout_css_styles_bulk_manual_panel_and_hides_spinners(self):
        with open(self.workout_css_path, "r", encoding="utf-8") as f:
            css = f.read()

        for token in (
            ".hud-viewport-grid.is-manual-mode",
            ".hud-viewport-grid.is-manual-mode .hud-sidebar",
            "display: none;",
            ".manual-bulk-list",
            ".manual-bulk-row",
            ".manual-bulk-input",
            ".manual-bulk-input.is-invalid",
            ".manual-bulk-input::-webkit-outer-spin-button",
            ".manual-bulk-input::-webkit-inner-spin-button",
            "-moz-appearance: textfield;",
            "[data-theme=\"light\"] .manual-bulk-row",
            "[data-theme=\"light\"] .manual-bulk-input",
        ):
            self.assertIn(token, css)

    def test_workout_cache_busters_bumped(self):
        with open(self.html_path, "r", encoding="utf-8") as f:
            html = f.read()
        with open(self.app_js_path, "r", encoding="utf-8") as f:
            app_js = f.read()

        self.assertIn("/css/style.css?v=3.1.12", html)
        self.assertIn("/css/workout.css?v=3.0.12", html)
        self.assertIn("/js/app.js?v=3.1.51", html)
        self.assertIn("./views/workout.js?v=3.0.35", app_js)
        self.assertIn("./components/capybara_chat.js?v=3.0.15", app_js)
        self.assertIn("./views/library.js?v=3.0.12", app_js)
        self.assertIn("./views/progress.js?v=3.0.21", app_js)
        self.assertIn("./components/space-bg.js?v=3.1.2", app_js)

        style_css = open(os.path.join(self.base_dir, "frontend", "css", "style.css"), "r", encoding="utf-8").read()
        self.assertIn("body.hud-media-active #space-bg-canvas", style_css)
        self.assertIn("isFloorPushupExercise(", open(self.workout_js_path, "r", encoding="utf-8").read())
        self.assertIn("setCompletionPending", open(self.workout_js_path, "r", encoding="utf-8").read())

    def test_pose_worker_optimizations_and_space_bg_pause(self):
        with open(self.worker_js_path, "r", encoding="utf-8") as f:
            worker_js = f.read()
        with open(self.workout_js_path, "r", encoding="utf-8") as f:
            workout_js = f.read()
        space_bg_path = os.path.join(self.base_dir, "frontend", "js", "components", "space-bg.js")
        with open(space_bg_path, "r", encoding="utf-8") as f:
            space_bg_js = f.read()

        for token in (
            "probeHardwareWebGL",
            "failIfMajorPerformanceCaveat: true",
            'powerPreference: "high-performance"',
            "prepareInferenceInput",
            'if (activeDelegate === "GPU")',
            "willReadFrequently: true",
            "SLOW_GPU_THRESHOLD_MS",
            '"prefer-cpu"',
            "delegate-change",
        ):
            self.assertIn(token, worker_js)

        self.assertIn("setPaused(", space_bg_js)
        self.assertIn("globalThis.__FitSenseSpaceBg = this;", space_bg_js)
        self.assertIn("globalThis.__FitSenseSpaceBg?.setPaused?.(true);", workout_js)
        self.assertIn("globalThis.__FitSenseSpaceBg?.setPaused?.(false);", workout_js)
        self.assertIn("requestVideoFrameCallback", workout_js)
        self.assertIn("transferToImageBitmap", workout_js)
        self.assertIn("getVideoPlaybackQuality", workout_js)
        self.assertIn("prefer-cpu", workout_js)
        self.assertNotIn("ctx.drawImage(v, 0, 0, w, h)", workout_js)
        self.assertIn("video_exercise_sync.mjs?v=3.0.5", workout_js)
        self.assertIn('id="hud-video-review"', workout_js)
        self.assertIn("handleAutoExerciseSync", workout_js)
        self.assertIn("videoReviewInspectionMode", workout_js)
        self.assertIn("../voice_commands.mjs?v=3.0.4", workout_js)
        self.assertNotIn('id="voice-commands-guide"', workout_js)
        self.assertNotIn('id="btn-hud-voice-guide-jump"', workout_js)
        self.assertIn('id="hud-voice-bar"', workout_js)
        self.assertIn('id="btn-rest-voice-toggle"', workout_js)
        self.assertIn("handleVoiceTranscript(", workout_js)
        self.assertIn("askHudVoiceCoach(", workout_js)
        self.assertIn("new VideoFrame(", workout_js)
        self.assertIn("hud-media-active", workout_js)
        self.assertIn('class="rest-voice-hint"', workout_js)
        self.assertIn("handleVoiceQuery(", workout_js)
        self.assertIn('case "skip_rest":', workout_js)
        self.assertIn("if (!data.skipped)", workout_js)
        self.assertIn("CHƯA XONG", workout_js)
        self.assertIn("Quay lại tập", workout_js)
        self.assertNotIn("const isCompleted = idx < this.currentExerciseIdx", workout_js)
        self.assertIn("restCurrentTotalSec", workout_js)
        self.assertNotIn("this.restDurationSec = Math.max(this.restRemainingSec", workout_js)
        for token in (
            "hud-voice-card",
            "hud-voice-bar-top",
            "hud-voice-feedback-box",
            "btn-hud-voice-clear",
            "trimCoachReply(",
        ):
            self.assertIn(token, workout_js)

    def test_hud_canvas_preserves_video_aspect_ratio(self):
        with open(self.workout_css_path, "r", encoding="utf-8") as f:
            css = f.read()

        canvas_match = re.search(r"\.hud-canvas-el\s*\{(.*?)\}", css, re.DOTALL)
        self.assertIsNotNone(canvas_match)
        canvas_body = canvas_match.group(1)
        self.assertIn("object-fit: contain;", canvas_body)
        self.assertIn("object-position: center;", canvas_body)

        for selector in (r"\.hud-gesture-badge\s*\{(.*?)\}", r"\.hud-coach-banner\s*\{(.*?)\}"):
            match = re.search(selector, css, re.DOTALL)
            self.assertIsNotNone(match)
            self.assertNotIn("backdrop-filter", match.group(1))

        light_active_match = re.search(
            r'\[data-theme="light"\]\s*\.hud-stage\.active\s*\{(.*?)\}', css, re.DOTALL
        )
        self.assertIsNotNone(light_active_match)
        self.assertIn("background: #060b17;", light_active_match.group(1))

    def test_library_single_exercise_handoff_timed_manual_and_plotly_fallback(self):
        library_js = os.path.join(self.base_dir, "frontend", "js", "views", "library.js")
        progress_js = os.path.join(self.base_dir, "frontend", "js", "views", "progress.js")
        with open(library_js, "r", encoding="utf-8") as f:
            lib_src = f.read()
        with open(progress_js, "r", encoding="utf-8") as f:
            prog_src = f.read()
        with open(self.workout_js_path, "r", encoding="utf-8") as f:
            workout_src = f.read()

        self.assertIn("buildSingleWorkoutList(", lib_src)
        self.assertIn('window.startWorkoutSession(id, ex?.name || name, numericTarget, "Tập tự chọn", exercises);', lib_src)
        self.assertIn('window.startWorkoutSession(ex.id, ex.name, numericTarget, "Tập tự chọn", exercises);', lib_src)
        self.assertIn("isTimedExercise(", workout_src)
        self.assertIn('id="up-next-sets-hint"', workout_src)
        self.assertIn("formatTargetRepsDisplay(", workout_src)
        self.assertIn("renderFallbackSvgCharts(", prog_src)
        self.assertIn("const timeoutMs = 6000;", prog_src)
        self.assertIn("hasMultipleExercises", prog_src)
        self.assertLess(prog_src.index('id="eval-session-select"'), prog_src.index('id="eval-scope-container"'))

    def test_workout_hud_respects_rest_days_without_default_exercises(self):
        with open(self.workout_js_path, "r", encoding="utf-8") as f:
            workout_src = f.read()

        for token in (
            "isRestDayToday",
            "applyRestDayState(",
            "renderRestDayView(",
            'id="workout-rest-day-card"',
            'id="btn-rest-open-planner"',
            'id="btn-rest-open-library"',
            "todayDay.is_rest",
            "const wasClosed = this.sessionClosed && !this._pendingExplicitStart;",
        ):
            self.assertIn(token, workout_src)

        self.assertIn('this.switchGateAuthTab("login");', open(self.app_js_path, "r", encoding="utf-8").read())

    def test_workout_hud_advances_set_after_rest_and_preserves_progress(self):
        with open(self.workout_js_path, "r", encoding="utf-8") as f:
            workout_src = f.read()
        with open(os.path.join(self.base_dir, "frontend", "js", "video_exercise_sync.mjs"), "r", encoding="utf-8") as f:
            sync_src = f.read()

        for token in (
            "completedExercises",
            "exerciseNextSet",
            "advanceToNextExerciseAfterRest(",
            "recordCurrentExerciseProgressBeforeLeave(",
            "suppressFor?.(",
        ):
            self.assertIn(token, workout_src)
        self.assertIn("suppressFor(", sync_src)

    def test_live_camera_latency_optimizations_and_extremum_flush(self):
        with open(self.workout_js_path, "r", encoding="utf-8") as f:
            workout_src = f.read()
        with open(self.worker_js_path, "r", encoding="utf-8") as f:
            worker_src = f.read()

        for token in (
            "getExerciseFsmThresholds(",
            "_onPoseRequestSettled",
            "preferGPU",
            "capturedAt",
            "LIVE_CAMERA_SLOW_GPU_MS",
            '"prefer-gpu"',
            "createLocalRepFsm(",
            "getFsmContextKey(",
        ):
            self.assertTrue(
                token in workout_src or token in worker_src,
                f"Expected live-camera optimization token missing: {token}",
            )


if __name__ == "__main__":
    unittest.main()
