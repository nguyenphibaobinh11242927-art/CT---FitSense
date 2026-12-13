# FitSense — AI Fitness & Workout Assistant

Hệ thống Trợ lý AI hỗ trợ rèn luyện Thể dục Thể thao & Calisthenics thích ứng thông minh.  
**Môn học:** CSC10014 — Tư duy Tính toán (Computational Thinking) — HCMUS.  
**Kiến trúc hệ thống:** Decoupled Architecture (FastAPI REST Backend + Modern HTML5/CSS3/ES6 JavaScript Web Client).

---

## ✨ Các tính năng chính

1. **Tài khoản, Xác thực & Hồ sơ Thể chất ([`backend/routers/auth.py`](backend/routers/auth.py), [`backend/routers/profile.py`](backend/routers/profile.py), [`src/profile.py`](src/profile.py)):**
   - Quản lý đăng ký, đăng nhập an toàn và đăng nhập một chạm qua **Google OAuth**.
   - Tính toán chỉ số BMI tự động, quản lý mục tiêu rèn luyện, dụng cụ hiện có và hồ sơ thể trạng.
   - **Tự động thích ứng hạn chế vận động:** Khi người dùng cập nhật hạn chế mới (khớp gối yếu, đau lưng, cổ tay đau,...), hệ thống tự động rà soát và thay thế bài tập trong giáo án bằng các bài tập an toàn, tương thích nhóm cơ.

2. **Kế hoạch Tập luyện Tuần & FIT-AI ([`backend/routers/planner.py`](backend/routers/planner.py), [`src/planner_generation.py`](src/planner_generation.py), [`src/school_ai.py`](src/school_ai.py), [`src/adaptive_weekly_plan.py`](src/adaptive_weekly_plan.py)):**
   - Tự động sinh giáo án tuần 7 ngày cá nhân hóa bằng **HCMUS FIT-AI (`Qwen-27B`)** hoặc thuật toán heuristic dự phòng.
   - **Tái cấu trúc lịch thông minh khi tập lệch ngày:** Cho phép chọn tập buổi khác thay cho hôm nay, AI tự động chuyển buổi tập và sắp xếp lại các ngày còn lại trong tuần để cân bằng nhóm cơ & ngày nghỉ sinh học.
   - Hỗ trợ đổi bài tập tương đương theo nhóm cơ chính/phụ, nạp giáo án cá nhân từ file (`.json` / `.csv`), cảnh báo phục hồi cơ bắp và lưu trạng thái hoàn thành.

3. **Thư viện 28 Bài tập Calisthenics Chuẩn hóa ([`backend/routers/exercises.py`](backend/routers/exercises.py), [`data/exercises.json`](data/exercises.json), [`src/exercise_library.py`](src/exercise_library.py)):**
   - Danh mục 28 bài tập Calisthenics chuẩn hóa theo JSON Schema với sơ đồ giải phẫu cơ bắp chi tiết (mặt trước & sau).
   - Bộ lọc đa tiêu chí (độ khó, nhóm cơ, thiết bị) kết hợp tìm kiếm tức thì theo tên tiếng Việt và tiếng Anh.

4. **Phòng tập Rảnh tay (Cyber-HUD) & AI Pose Tracking ([`backend/routers/session.py`](backend/routers/session.py), [`src/fsm_rep_counter.py`](src/fsm_rep_counter.py), [`src/fsm_gestures.py`](src/fsm_gestures.py), [`assets/webcam/`](assets/webcam/)):**
   - AI Pose Tracking bằng **MediaPipe Pose Landmarker** trực tiếp trên trình duyệt client với độ trễ thấp (WASM/WebGL).
   - Nhận diện cử chỉ rảnh tay: **Giơ tay bắt đầu** và **Chữ X dừng khẩn cấp** phiên tập.
   - Máy trạng thái hữu hạn (FSM) đếm rep chuẩn xác theo góc khớp động học, khóa số rep AI đối chiếu, kèm **Chế độ Không dùng Camera** cho người tập tự do.
   - Tích hợp **Voice Coach giọng nói tiếng Việt** hướng dẫn kỹ thuật thời gian thực và thú cưng **Capybara Mascot** đồng hành.

5. **Đánh giá Sau Buổi tập, Adaptive AI Deload & Ma trận Phục hồi 10 Nhóm cơ ([`backend/routers/progress.py`](backend/routers/progress.py), [`src/adaptive_deload.py`](src/adaptive_deload.py), [`src/muscle_recovery.py`](src/muscle_recovery.py), [`src/progress_analytics.py`](src/progress_analytics.py)):**
   - Khảo sát mức độ gắng sức RPE (thang đo Borg 1 – 10), vùng cơ mỏi & mức độ DOMS sau buổi tập.
   - **Tỉ lệ hoàn thành do AI đối chiếu & Adaptive 4 bậc:** Đo đạc khách quan (`AI Verified`), tự động kích hoạt chiến lược thích ứng tải trọng cho buổi kế tiếp (**Deload -15%**, **Minor Deload -5%**, **Optimal Maintenance**, **Progressive Overload +10%**) và đồng bộ lịch tuần.
   - Ma trận bản đồ nhiệt SVG XSS-safe theo dõi chu kỳ phục hồi thực tế của **10 nhóm cơ** (`48h` nhóm cơ lớn / `24h` nhóm cơ nhỏ) cùng đồng hồ đếm ngược trực tiếp.
   - Quy tắc **Streak công bằng** (`SCRUM-25`): buổi hoàn tất có `reps > 0` đạt **≥ 50% khối lượng** hoặc **≥ 10 phút vận động thực tế** (`>= 600` giây, loại trừ nghỉ/tạm dừng/ẩn tab) + bảo lưu ngày nghỉ theo lịch (`Rest Day`).

6. **Trợ lý Đồng hành Capybara AI Toàn diện ([`backend/routers/capybara.py`](backend/routers/capybara.py), [`src/capybara_agent.py`](src/capybara_agent.py), [`src/capybara_actions.py`](src/capybara_actions.py), [`src/capybara_history.py`](src/capybara_history.py)):**
   - Giao diện Chat modal với **4 SVG biểu cảm Capybara động**, Quick Prompt Chips và **Action Card** xem diff trước khi áp dụng đổi bài chấn thương / dời ngày tập / giảm tải vào lịch tuần an toàn.
   - Tích hợp **Nhận diện & Phản hồi Giọng nói tiếng Việt (STT/TTS)** kèm khóa chéo micro Barge-in với HUD luyện tập.
   - Lưu lịch sử hội thoại bền vững theo từng tài khoản (`SHA-256`) và phân lập phiên làm việc bằng token per-client.

---

## 🚀 Cài đặt & Khởi chạy

Khuyến nghị môi trường **Python 3.10 – 3.12+** (mở terminal tại thư mục gốc dự án):

### 1. Tạo môi trường ảo & cài đặt thư viện
```bash
# Tạo môi trường ảo
python -m venv .venv

# Kích hoạt môi trường ảo:
# Trên Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# Trên Linux / macOS / WSL:
source .venv/bin/activate

# Cài đặt các gói phụ thuộc
pip install -r requirements.txt
```

### 2. Cấu hình FIT-AI
Chat Capybara cần `FITAI_API_KEY` trên backend. Mỗi tin nhắn gọi FIT-AI. Khi thiếu khóa hoặc dịch vụ gặp lỗi, chat hiển thị lỗi để người dùng thử lại. Đặt khóa trong `.env` ở thư mục gốc rồi khởi động lại máy chủ. Với bản triển khai, đặt khóa dưới dạng biến môi trường của dịch vụ chạy backend. Nếu triển khai qua GitHub Actions, đưa repository secret `FITAI_API_KEY` vào workflow triển khai. Tham khảo [`.env.example`](.env.example) và [hướng dẫn HCMUS FIT-AI](https://www.fit.hcmus.edu.vn/llm-services/).

Bạn cũng có thể đặt khóa qua biến môi trường:

```powershell
# Windows PowerShell:
$env:FITAI_API_KEY = "<API_KEY_CUA_BAN>"
```
```bash
# Linux / macOS / WSL:
export FITAI_API_KEY="<API_KEY_CUA_BAN>"
```

### 3. Khởi chạy Ứng dụng Web FitSense
Chạy máy chủ ứng dụng FastAPI phục vụ toàn bộ Web Client và REST API:

```bash
python run_server.py
```

*(Bạn cũng có thể khởi chạy bằng lệnh Uvicorn: `uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload`)*

* **Ứng dụng Web chính thức:** [http://localhost:8000](http://localhost:8000)
* **Tài liệu API tương tác (Swagger UI):** [http://localhost:8000/docs](http://localhost:8000/docs)
* **Tài liệu API ReDoc:** [http://localhost:8000/redoc](http://localhost:8000/redoc)

---

## 📂 Cấu trúc Mã nguồn Dự án

```text
run_server.py                  # Script khởi chạy toàn bộ dịch vụ FitSense (FastAPI + Web Client)
backend/                       # Backend REST API (FastAPI)
├── main.py                    # Khởi tạo FastAPI app, định tuyến router, CORS, cache headers & mount static files
├── schemas.py                 # Pydantic schemas kiểm định request/response
├── weekly_action_storage.py   # Khóa đồng bộ cập nhật kế hoạch tuần an toàn
└── routers/
    ├── auth.py                # API Đăng nhập, Đăng ký, Google OAuth & Phiên làm việc (per-client token)
    ├── profile.py             # API Hồ sơ thể chất, tính BMI & tự động thích ứng hạn chế vận động
    ├── exercises.py           # API Thư viện 28 bài Calisthenics & gợi ý bài thay thế
    ├── planner.py             # API Kế hoạch tuần 7 ngày, đổi bài, sinh giáo án & re-plan thông minh
    ├── session.py             # API Quản lý phiên tập, FSM rep counter & active_seconds
    ├── progress.py            # API Lịch sử rèn luyện, khảo sát RPE, Adaptive 4 bậc & Ma trận phục hồi 10 nhóm cơ
    └── capybara.py            # API Chatbot Capybara AI, Action Engine, lưu lịch sử & biểu cảm
frontend/                      # Giao diện Web Client (HTML5, CSS3, ES6 JavaScript)
├── index.html                 # Single Page Application (SPA) container & các modal pop-up web
├── css/
│   ├── style.css              # Obsidian Dark & Light Theme, Glassmorphism, animations & typography
│   └── workout.css            # Styling chuyên biệt cho Cyber-HUD, camera overlay & rep gauge
└── js/
    ├── api.js                 # REST API fetch client kết nối Backend
    ├── state.js               # Reactive state store quản lý trạng thái
    ├── app.js                 # SPA Router, theme switcher & điều phối sự kiện
    ├── workers/
    │   └── pose_landmarker.worker.js # Web Worker xử lý MediaPipe Pose off-main-thread
    ├── components/
    │   ├── toast.js               # Hệ thống thông báo toast notification
    │   ├── modal.js               # Pop-up Web Modal xác nhận hành động thay thế alert trình duyệt
    │   ├── muscle_heatmap.js      # Component bản đồ nhiệt giải phẫu 10 nhóm cơ (XSS-safe + countdown)
    │   ├── capybara.js            # Điều phối mascot & tương tác Capybara
    │   ├── capybara_chat.js       # Cửa sổ Chat Capybara AI & Quick Prompt Chips
    │   ├── capybara_action_card.js # Action Card xem trước diff & xác nhận điều chỉnh lịch
    │   ├── capybara_expressions.js # Bộ 4 SVG biểu cảm Capybara động
    │   ├── capybara_storage.js    # Lưu/đồng bộ lịch sử chat Capybara theo tài khoản
    │   └── voice_assistant.js     # Web Speech STT/TTS tiếng Việt & khóa chéo Barge-in
    └── views/
        ├── dashboard.js       # Bảng điều khiển tổng quan, streak & quick stats
        ├── planner.js         # Kế hoạch 7 ngày, đổi ngày tập thông minh & swap bài tập
        ├── library.js         # Thư viện 28 bài tập, tìm kiếm tức thì & modal kỹ thuật
        ├── workout.js         # AI HUD Live camera, FSM đếm rep, active timer & Chế độ Không dùng Camera
        ├── progress.js        # Bản đồ nhiệt 10 nhóm cơ, khảo sát RPE & đề xuất Adaptive AI
        └── profile.js         # Quản lý hồ sơ thể chất & cập nhật hạn chế vận động
config.py                      # Cấu hình camera & thiết bị phần cứng
requirements.txt               # Danh sách thư viện Python
data/
├── exercises.json             # Danh mục 28 bài tập Calisthenics chuẩn hóa JSON Schema
└── private/                   # Lưu trữ hồ sơ người dùng cục bộ, lịch sử chat SHA-256 & cấu hình OAuth (gitignored)
models/
└── pose_landmarker_lite.task  # Model MediaPipe Pose chạy trên trình duyệt / Python
assets/
├── exercises/                 # Media minh họa bài tập Calisthenics
└── webcam/                    # MediaPipe WASM, Web Workers & Voice Coach tiếng Việt
src/                           # Modules thuật toán & logic tính toán CT cốt lõi (Domain Logic dùng chung)
├── adaptive_deload.py         # Động cơ Adaptive Deload 4 bậc & Minimum Streak (>=50% hoặc >=10 phút + Rest Day)
├── adaptive_weekly_plan.py    # Thuật toán tái cấu trúc tuần thông minh & điều phối ngày nghỉ
├── capybara_agent.py          # Bộ phân loại ý định (Intent Classifier) & hội thoại Capybara AI
├── capybara_actions.py        # Capybara Action Engine điều chỉnh lịch tuần an toàn
├── capybara_history.py        # Lưu trữ lịch sử hội thoại Capybara bền vững theo SHA-256
├── capybara_widget.py         # Đồ họa vector SVG & hệ sinh thái biểu cảm Capybara Mascot
├── exercise_library.py        # Quản lý danh mục bài tập, lọc hạn chế chấn thương & bài tương đương
├── fsm_rep_counter.py         # Máy trạng thái hữu hạn (FSM) đếm rep theo góc khớp động học
├── fsm_gestures.py            # FSM nhận diện cử chỉ Giơ tay (Bắt đầu) & Chữ X (Dừng khẩn cấp)
├── muscle_recovery.py         # Ma trận phục hồi sinh lý 10 nhóm cơ (48h / 24h)
├── planner_generation.py      # Tích hợp prompt & phân tích cú pháp JSON sinh giáo án FIT-AI
├── progress_analytics.py      # Thống kê Pandas/Plotly, kỷ lục PRs & chuẩn Streak
├── school_ai.py               # Kết nối API HCMUS FIT-AI Qwen-27B
└── profile.py                 # Xử lý hồ sơ thể chất, tính BMI & xác thực thông tin cá nhân
tests/                         # Bộ kiểm thử tự động toàn diện (47 tệp: 29 Python / 396 pytest cases + 18 Node.js `.mjs`)
docs/                          # Báo cáo cuối kỳ, Slide HTML, Logbook nhóm 3 (SCRUM-28) & biên bản nghiệm thu
```

---

## 🧪 Chạy Kiểm thử (Tests)

Chạy toàn bộ bộ kiểm thử tự động Python từ thư mục gốc dự án (`FITAI_API_KEY=""` để dùng fallback offline tất định):
```powershell
$env:FITAI_API_KEY = ""
python -m pytest -v
python -m unittest discover -s tests -q
```

Chạy unit test JavaScript cho Web Client, Pose Worker, Heatmap, Active Timer & Voice Assistant (yêu cầu Node.js, xem thêm [`tests/README.md`](tests/README.md)):
```bash
node --test tests/*.mjs
```

---

## 🔗 Liên kết Dự án

- **Jira Board:** https://fitsense2026.atlassian.net/jira/software/projects/SCRUM/boards/1 (Project: `FitSense - AI Fitness & Workout Assistant`, Key: `SCRUM`)
- **Nhánh chính:** `main`
- **Tài liệu:** [`docs/`](docs/)
