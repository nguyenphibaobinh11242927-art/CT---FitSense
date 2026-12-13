"""Unit and integration tests for Capybara AI Assistant Chat Dialog (SCRUM-31)."""

import os
import unittest


class TestCapybaraChatUI(unittest.TestCase):
    """Kiểm tra tính toàn vẹn cấu trúc giao diện và logic của Capybara Chat."""

    @classmethod
    def setUpClass(cls):
        cls.base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        cls.html_path = os.path.join(cls.base_dir, "frontend", "index.html")
        cls.css_path = os.path.join(cls.base_dir, "frontend", "css", "style.css")
        cls.chat_js_path = os.path.join(cls.base_dir, "frontend", "js", "components", "capybara_chat.js")
        cls.companion_js_path = os.path.join(cls.base_dir, "frontend", "js", "components", "capybara.js")
        cls.api_js_path = os.path.join(cls.base_dir, "frontend", "js", "api.js")
        cls.app_js_path = os.path.join(cls.base_dir, "frontend", "js", "app.js")
        cls.expressions_js_path = os.path.join(cls.base_dir, "frontend", "js", "components", "capybara_expressions.js")
        cls.action_card_js_path = os.path.join(cls.base_dir, "frontend", "js", "components", "capybara_action_card.js")

    def test_html_modal_structure(self):
        """Đảm bảo frontend/index.html chứa đầy đủ cấu trúc modal Capybara Chat."""
        with open(self.html_path, "r", encoding="utf-8") as f:
            html = f.read()

        self.assertIn('id="modal-capybara-chat"', html)
        self.assertIn('class="modal-backdrop capy-chat-backdrop"', html)
        self.assertIn('id="capy-chat-dialog-box"', html)
        self.assertIn('class="capy-chat-header"', html)
        self.assertIn('id="btn-capy-clear-chat"', html)
        self.assertIn('id="btn-capy-chat-close"', html)
        self.assertIn('id="capy-chips-wrapper"', html)
        self.assertIn('id="capy-chips-list"', html)
        self.assertIn('id="capy-messages-container"', html)
        self.assertIn('id="capy-chat-form"', html)
        self.assertIn('id="capy-chat-input"', html)
        self.assertIn('id="capy-chat-send-btn"', html)

    def test_voice_controls_are_inside_modal_without_duplicate_chat_ids(self):
        with open(self.html_path, "r", encoding="utf-8") as f:
            html = f.read()

        self.assertEqual(html.count('id="capy-chat-form"'), 1)
        self.assertEqual(html.count('id="capy-chat-input"'), 1)
        self.assertEqual(html.count('id="capy-chat-mic-btn"'), 1)
        self.assertEqual(html.count('id="capy-chat-mute-btn"'), 1)
        self.assertEqual(html.count('id="capy-chat-read-btn"'), 1)
        bubble_start = html.index('id="capy-speech-bubble"')
        bubble_end = html.index("</aside>", bubble_start)
        self.assertNotIn('id="capy-chat-form"', html[bubble_start:bubble_end])
        self.assertNotIn('id="capy-chat-input"', html[bubble_start:bubble_end])
        modal_start = html.index('id="modal-capybara-chat"')
        self.assertLess(modal_start, html.index('id="capy-chat-mic-btn"'))

    def test_css_styles_and_animation(self):
        """Đảm bảo frontend/css/style.css chứa đầy đủ định kiểu và animation mở popup."""
        with open(self.css_path, "r", encoding="utf-8") as f:
            css = f.read()

        self.assertIn(".capy-chat-backdrop", css)
        self.assertIn(".capy-chat-dialog", css)
        self.assertIn("@keyframes popFromCapy", css)
        self.assertIn(".capy-chip", css)
        self.assertIn(".capy-chip.is-editing", css)
        self.assertIn(".capy-chip-inline-editor", css)
        self.assertIn(".capy-chip-confirm-btn", css)
        self.assertIn(".capy-chip-cancel-btn", css)
        self.assertIn(".capy-action-card", css)
        self.assertIn(".action-card-btn", css)
        self.assertIn(".capy-typing-indicator", css)
        self.assertIn("@media (max-width: 768px)", css)

    def test_capybara_chat_component_js(self):
        """Đảm bảo module capybara_chat.js tồn tại và cung cấp đầy đủ các hàm xử lý."""
        self.assertTrue(os.path.exists(self.chat_js_path))
        with open(self.chat_js_path, "r", encoding="utf-8") as f:
            js = f.read()

        self.assertIn("export const CapybaraChat", js)
        self.assertIn("init()", js)
        self.assertIn("open()", js)
        self.assertIn("close()", js)
        self.assertIn("renderChips()", js)
        self.assertIn("enableInlineChipEdit", js)
        self.assertIn("sendMessage", js)
        self.assertIn("loadMessages", js)
        self.assertIn("saveMessages", js)
        self.assertIn("clearHistory", js)
        self.assertIn("createActionCardElement", js)
        self.assertIn("createCapyAvatarElement", js)
        self.assertIn("resolveCapyMood", js)
        self.assertIn('playCue("schedule_done")', js)
        self.assertIn("CapybaraStorage.readLocalHistory(this.activeUserKey)", js)
        self.assertIn("CapybaraStorage.writeLocalHistory(this.activeUserKey, this.messages)", js)

    def test_voice_assistant_uses_the_existing_chat_flow(self):
        with open(self.chat_js_path, "r", encoding="utf-8") as f:
            js = f.read()

        self.assertIn('import { VoiceAssistant } from "./voice_assistant.js', js)
        self.assertIn("setupVoiceAssistant()", js)
        self.assertIn("this.handleFormSubmit();", js)
        self.assertIn("API.capybara.chat(text, options)", js)
        self.assertIn("void this.speakReply(res?.reply", js)
        self.assertIn('this.voiceAssistant?.playCue("schedule_done")', js)
        self.assertIn("this.voiceAssistant?.unlockAudio();", js)
        self.assertIn('onRecognitionEnd: () => {', js)

    def test_capybara_companion_triggers_chat(self):
        """Đảm bảo khi click vào Capybara avatar, module khóa trạng thái và kích hoạt mở chat popup."""
        with open(self.companion_js_path, "r", encoding="utf-8") as f:
            js = f.read()

        self.assertIn("CapybaraChat?.open()", js)
        self.assertIn("this.setChatOpen(true)", js)
        self.assertIn("isChatOpen", js)

    def test_api_js_has_chat_endpoint(self):
        """Đảm bảo frontend/js/api.js hỗ trợ gọi endpoint /api/capybara/chat."""
        with open(self.api_js_path, "r", encoding="utf-8") as f:
            js = f.read()

        self.assertIn("/api/capybara/chat", js)

    def test_app_js_initializes_chat(self):
        """Đảm bảo frontend/js/app.js import và khởi tạo CapybaraChat."""
        with open(self.app_js_path, "r", encoding="utf-8") as f:
            js = f.read()

        self.assertIn("CapybaraChat", js)
        self.assertIn("CapybaraChat.init()", js)

    def test_self_initialization_and_import_query(self):
        """Kiểm tra self-initialization và đồng bộ phiên bản module chat."""
        with open(self.chat_js_path, "r", encoding="utf-8") as f:
            chat_js = f.read()
        with open(self.companion_js_path, "r", encoding="utf-8") as f:
            comp_js = f.read()

        # Self-initialization
        self.assertIn("if (!this.modal) this.init();", chat_js)
        with open(self.app_js_path, "r", encoding="utf-8") as f:
            app_js = f.read()
        module = app_js.split('from "./components/capybara_chat.js?v=', 1)[1].split('"', 1)[0]
        self.assertIn(f'import("./capybara_chat.js?v={module}")', comp_js)

    def test_plotly_is_not_loaded_at_page_startup(self):
        with open(self.html_path, "r", encoding="utf-8") as f:
            html = f.read()
        with open(os.path.join(self.base_dir, "frontend", "js", "views", "progress.js"), encoding="utf-8") as f:
            progress_js = f.read()

        self.assertNotIn("plotly-2.35.2.min.js", html)
        self.assertIn("function loadPlotly()", progress_js)

    def test_inline_edit_escape_stop_propagation(self):
        """Kiểm tra sự kiện keydown của input inline chip editor có e.stopPropagation()."""
        with open(self.chat_js_path, "r", encoding="utf-8") as f:
            chat_js = f.read()

        self.assertIn('input.addEventListener("keydown", (e) => {', chat_js)
        self.assertIn("e.stopPropagation();", chat_js)

    def test_review_feedback_fixes(self):
        """Kiểm tra Light Mode CSS, tái sử dụng AudioContext, khóa timer, isLoading guard, maxlength=1000 & fallback 404/405."""
        with open(self.css_path, "r", encoding="utf-8") as f:
            css = f.read()
        with open(self.html_path, "r", encoding="utf-8") as f:
            html = f.read()
        with open(self.chat_js_path, "r", encoding="utf-8") as f:
            chat_js = f.read()
        with open(self.companion_js_path, "r", encoding="utf-8") as f:
            comp_js = f.read()
        with open(self.api_js_path, "r", encoding="utf-8") as f:
            api_js = f.read()

        # 1. Light mode CSS & loại bỏ biến không tồn tại --bg-card trong vùng Capybara Chat
        capy_css = css.split("CAPYBARA AI CHAT DIALOG COMPONENT", 1)[1]
        self.assertNotIn("var(--bg-card", capy_css)
        self.assertIn('[data-theme="light"] .capy-chip.is-editing', capy_css)
        self.assertIn('[data-theme="light"] .capy-chips-wrapper', capy_css)
        self.assertIn('[data-theme="light"] .capy-chip-cancel-btn', capy_css)
        self.assertIn('[data-theme="light"] .capy-messages-container::-webkit-scrollbar-thumb', capy_css)

        # 2. Singleton AudioContext & cleanup node onended
        with open(os.path.join(os.path.dirname(self.chat_js_path), "voice_assistant.js"), encoding="utf-8") as f:
            voice_js = f.read()
        self.assertIn("if (this._audio) return this._audio;", voice_js)
        self.assertIn("osc.onended", voice_js)
        self.assertIn("osc.disconnect()", voice_js)
        self.assertIn("gain.disconnect()", voice_js)

        # 3. Khóa timer bong bóng thoại & di chuyển khi mở chat
        self.assertIn("setChatOpen(isOpen)", comp_js)
        self.assertIn("setChatOpen?.(true)", chat_js)
        self.assertIn("setChatOpen?.(false)", chat_js)

        # 4. Chặn mất nội dung sửa chip khi isLoading & giới hạn maxlength="1000"
        self.assertIn('id="capy-chat-input" class="capy-chat-input" maxlength="1000"', html)
        self.assertIn('class="capy-chip-edit-input" maxlength="1000"', chat_js)
        self.assertIn("const doConfirm = () => {\n      if (this.isLoading) return;\n      const editedText = input.value.trim();\n      this.renderChips();", chat_js)

        # 5. HTTP status tracking & 404/405 fallback khi SCRUM-29 chưa merge
        self.assertIn("err.status = response.status", api_js)
        self.assertIn("requestChatReply", chat_js)
        self.assertIn("buildLocalFallbackReply", chat_js)

        # 6. Đồng nhất tên gọi chính thức "Capybara" (không còn tên cũ CapyHeo / viết tắt Capy)
        self.assertNotIn("CapyHeo", html)
        self.assertNotIn("CapyHeo", chat_js)
        self.assertIn('placeholder="Nhắn tin hoặc bấm micro', html)
        self.assertIn("Mình là Capybara 🦫✨", chat_js)
        self.assertIn("Capybara đã sẵn sàng hỗ trợ bạn", chat_js)

    def test_action_card_conditional_and_joint_mapping(self):
        """Kiểm tra Action Card chỉ tạo khi có res.action và mapping đúng bài theo khớp (SCRUM-31 + SCRUM-32)."""
        self.assertTrue(os.path.exists(self.expressions_js_path))
        self.assertTrue(os.path.exists(self.action_card_js_path))

        with open(self.chat_js_path, "r", encoding="utf-8") as f:
            chat_js = f.read()
        with open(self.expressions_js_path, "r", encoding="utf-8") as f:
            expr_js = f.read()
        with open(self.action_card_js_path, "r", encoding="utf-8") as f:
            card_js = f.read()

        # Chat delegate sang module SCRUM-32 (resolveCapyMood & normalizeActionCard)
        self.assertIn("normalizeActionCard(res)", chat_js)
        self.assertIn("resolveCapyMood(", chat_js)

        # res.intent chỉ set mood worried, không tạo Action Card ảo khi thiếu action
        self.assertIn('intent === "INJURY_REPORT"', expr_js)
        self.assertIn('return "worried";', expr_js)
        self.assertIn("if (!action) return null;", card_js)
        self.assertIn('if (action === "swap_exercise_for_injury")', card_js)

        # Mapping chi tiết theo từng khớp
        self.assertIn("wrist:", card_js)
        self.assertIn("Standard Push-up (Chống đẩy)", card_js)
        self.assertIn("Forearm Plank (Plank cẳng tay)", card_js)
        self.assertIn("shoulder:", card_js)
        self.assertIn("Pike Push-up (Đẩy vai dốc)", card_js)
        self.assertIn("Incline Push-up (Chống đẩy dốc)", card_js)
        self.assertIn("lower_back:", card_js)
        self.assertIn("Leg Raise (Nâng chân)", card_js)
        self.assertIn("Dead Bug (Bọ chết siết bụng)", card_js)
        self.assertIn("knee:", card_js)
        self.assertIn("Squat (Gánh đùi)", card_js)
        self.assertIn("Glute Bridge (Cầu mông)", card_js)


if __name__ == "__main__":
    unittest.main()
