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

        self.assertIn("../workers/pose_landmarker.worker.js?v=3.0.3", js)
        self.assertIn('{ type: "module", name: "fitsense-pose-landmarker" }', js)
        self.assertNotRegex(js, r"createMainThreadDetector|\.detectForVideo\s*\(")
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

        self.assertIn("/css/workout.css?v=3.0.2", html)
        self.assertIn("/js/app.js?v=3.0.17", html)
        self.assertIn("./views/workout.js?v=3.0.11", app_js)


if __name__ == "__main__":
    unittest.main()
