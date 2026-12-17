# LOGBOOK NHÓM 3 — DỰ ÁN FITSENSE (SCRUM-28)

* **Học phần:** CSC10014 — Tư duy Tính toán (Computational Thinking), Khoa CNTT, ĐH KHTN — ĐHQG-HCM
* **Repository:** https://github.com/nguyenphibaobinh11242927-art/CT---FitSense
* **Jira Board:** https://fitsense2026.atlassian.net/jira/software/projects/SCRUM/boards/1 (Project Key: `SCRUM`)
* **Phụ trách tổng hợp (`SCRUM-28`):** Nguyễn Phi Bảo Bình (`25127020`) | **Support Review:** Nguyễn Diệp Vĩnh Khang (`25127366`)
* **Minh chứng Commit chi tiết (PDF nộp kèm báo cáo):** [`docs/log.pdf`](log.pdf) (`177` commits kỹ thuật / `249` tổng commits trên `main` đến `3bde343`)
* **Trạng thái tài liệu:** **BẢN CHỐT CUỐI KỲ (Cập nhật hậu kiểm `16/12/2026`)** — Hoàn tất **24/24 Tasks** across **5 Sprints (`96.0 Story Points`)**, đối chiếu đầy đủ trên `main` (`034dcfa`, đợt sửa lỗi `14/12/2026`, mở rộng 6 vùng chấn thương `5107a96` và đợt vá 8 lỗi `3bde343`).

---

## 1. Tổng quan Kiểm tra Vệ sinh & Bảo mật Repository (`16/12/2026`)

| Hạng mục kiểm tra | Kết quả | Ghi chú |
|---|---|---|
| Lộ `.env` / API Key / `secrets.toml` / `data/private/` trong `git ls-files` | ✅ **Sạch (`0` file)** | Toàn bộ secret & dữ liệu hồ sơ người dùng nằm ngoài Git; chỉ giữ `.env.example` mẫu. |
| Remote URL chuẩn & `.gitignore` | ✅ **Đã chuẩn hóa** | Remote `CT---FitSense.git`; allowlist rõ các tài liệu chính thức trong `docs/`. |
| Tình trạng merge conflict & lỗi khoảng trắng (`git diff --check`) | ✅ **`0` conflict / `0` lỗi** | Đã tích hợp đầy đủ **Sprint 1–5 (`SCRUM-11 → 34`)**, kể cả `SCRUM-25`, `SCRUM-26`, `SCRUM-27`, `25127301` (`active_seconds` chọn lọc) và `SCRUM-28`. |
| Biên dịch cú pháp toàn bộ Python (`compileall`) | ✅ **Pass (Exit 0)** | Kiểm tra trên `backend/`, `src/`, `tests/`, `run_server.py`. |
| Kiểm thử tự động Python (`unittest` + `pytest`, mock `src/local_ai.py` — Google AI Studio / Ollama) | ✅ **315 `unittest` OK · 566 `pytest` PASS (+239 subtests)** | Tổng **37 tệp test Python** (`0` fail, `0` skipped); mở rộng thêm các ca hồi quy đồng bộ đồng đội (`d1d20a8` → `034dcfa`, `3b188ef`), đợt sửa lỗi `14/12/2026`, bộ mở rộng 6 vùng chấn thương + đồng bộ Hồ sơ qua Capybara, đợt vá 8 lỗi `16/12/2026`, cập nhật toàn bộ trường Hồ sơ qua Preview Card (`54a39ff`), trạng thái Chấn thương/Đang bảo vệ màu xám trên Heatmap và dấu xác nhận hoàn thành buổi tập trong `#planner` so với mốc chụp **246 Python** trong Báo cáo/Slide `SCRUM-27`. |
| Kiểm thử tự động JavaScript (`node --test tests/*.mjs`) | ⚠️ **21 tệp `.mjs` sẵn sàng (chưa chạy trên máy chốt thiếu Node.js)** | Máy Windows chốt bản cuối không cài Node.js; trên môi trường có Node.js trước đó, nhóm ghi nhận **104/104 ca JS PASS** (`docs/FitSense_Bao_Cao_Cuoi_Ky_Nhom3_CSC10014.docx`). |
| Kiểm thử E2E Trình duyệt sống (`http://localhost:8000`, `14/12/2026` & tái kiểm `16/12/2026`) | ✅ **Pass toàn bộ luồng không cần phần cứng người thật** | Đã tái kiểm định sau khi đồng bộ đồng đội (`d5dbb36`, `794dbb7`, `636a2af`, `bb40632`), toàn bộ bản vá `[P1-01..05]`, `[P2-01..08]` và đợt mở rộng + vá lỗi `16/12/2026` (`5107a96`, `3bde343`): Google local chooser fallback + real OAuth Client ID (chỉ xuất hiện cảnh báo `[GSI_LOGGER]` kỳ vọng cho `localhost`), Planner editor & `days_per_week` sync, Swap duplicate guard (`422` + UI disabled), Thư viện 28 bài & GIF `standing_w_raise` kèm 7 badge cảnh báo vùng cổ chân (`⚠️ Hạn chế`), 6 vùng chấn thương chính thức + 9 vùng fallback & đồng bộ Hồ sơ qua Capybara có Preview Card, chặn AI bịa cập nhật dụng cụ, Action Card `paused` không lỗi `[object Object]` & Action Card `rest_days`, scale rep Beginner (`40 → 12`), Workout HUD Voice Bar + Rest timer `+15s` + Up Next partial skip, Capybara offline `503` retry bubble & `QUOTES_PARTIAL` cho buổi tập `<50%`, Dark/Light modal contrast, và layout `850x800` (`0` HTTP `>= 400` ngoài thử nghiệm `503`/`422` có chủ đích, `0` uncaught `pageerror`). |

> **Ghi chú đồng bộ số liệu với `SCRUM-27`:** Bộ slide (`docs/fitsense_presentation.html`) và Báo cáo cuối kỳ (`docs/FitSense_Bao_Cao_Cuoi_Ky_Nhom3_CSC10014.docx`) ghi nhận số liệu tại thời điểm soạn báo cáo (`158+` commits, `246 Python + 104 JS = 350 tests` trên `42` tệp). Sau khi tích hợp hoàn chỉnh `SCRUM-25`, `SCRUM-26`, `187e24c`/`d46e541`, `25127301`, `SCRUM-28`, các cập nhật từ đồng đội (`d5dbb36`, `794dbb7`, `636a2af`, `bb40632`, `d1d20a8` → `034dcfa`, `3b188ef`), đợt vá lỗi `14/12/2026`, mở rộng 6 vùng chấn thương + đồng bộ Hồ sơ qua Capybara, đợt vá 8 lỗi `16/12/2026`, cập nhật toàn bộ Hồ sơ qua Preview Card (`54a39ff`), đồng bộ Heatmap chấn thương màu xám & xác nhận hoàn thành trên `#planner`, mã nguồn chính thức trên `main` đạt **37 tệp Python + 21 tệp JS = 58 tệp kiểm thử**, với **315 `unittest` / 566 `pytest` (+239 subtests) PASS 100%**.

---

## 2. Minh chứng Pull Request & Tích hợp Toàn dự án (24/24 Tasks — 5 Sprints)

| PR / Commit | Thành viên phụ trách | Sprint / Task | Nội dung chính |
|---|---|---|---|
| `PR #10`–`#25` (`891e480` → `5bbca4b`) | Cả nhóm (6/6 thành viên) | Sprint 1–3 (`SCRUM-11 → 21`, `23`) | Nền tảng FastAPI + Vanilla JS SPA, Hồ sơ SHA-256 & 28 bài Calisthenics, FIT-AI Qwen-27B & Re-plan, MediaPipe Pose Worker (`atan2` + One-Euro + Frame Batching), FSM Rep & Gesture X 1.500 ms, Cyber-HUD & Rest Timer, Voice Coach Mai Anh & Khẩu lệnh HUD, Progress Pandas/Plotly. |
| `PR #33` (`e278453`) | Nguyễn Nhật Thùy Khanh | Sprint 4 (`SCRUM-31`) | Khung cửa sổ Chat Capybara AI modal, luồng tin nhắn & Quick Prompt Chips. |
| `PR #27` (`d0ec642`) | Trương Cẩm Tú Nga | Sprint 4 (`SCRUM-32`) | Action Card hiển thị diff đổi bài/lịch & bộ 4 SVG biểu cảm Capybara. |
| `PR #34` (`e8f1668`) | Nguyễn Nhật Thùy Khanh | Sprint 3 (`SCRUM-22`) | Đánh giá sau buổi tập RPE Borg (1–10), DOMS, khuyến nghị giãn cơ & bù nước. |
| `4ba4b00` (`PR #29`) | Nguyễn Phi Bảo Bình | Sprint 4 (`SCRUM-34`) | Lưu lịch sử chat Capybara theo từng tài khoản SHA-256, phân lập token phiên per-client, bảo vệ FPS & chống race condition. |
| `4ae7e2d` (`PR #32`) | Nguyễn Diệp Vĩnh Khang & Đậu Cao Dũng | Sprint 4 (`SCRUM-29`, `SCRUM-30`) | Intent Classifier kết hợp Action Engine điều chỉnh lịch an toàn (đổi bài chấn thương, dời ngày, giảm tải). |
| `f2236e1` (`PR #31`) | Đậu Cao Dũng (Review: Nguyễn Minh Huy) | Sprint 4 (`SCRUM-24`) | Bộ Test Cases biên SCRUM-24, kiểm thử tự động QA & nghiệm thu webcam thủ công 6/6 ca. |
| `21733ae` | Nguyễn Minh Huy | Sprint 4 (`SCRUM-33`) | Trợ lý giọng nói STT/TTS tiếng Việt tích hợp Chat Capybara, khóa chéo micro Barge-in & tối ưu audio Safari/iOS. |
| `23aca71` (`PR #36`) + `187e24c` + `d46e541` | Nguyễn Minh Huy & Nguyễn Nhật Thùy Khanh | Sprint 5 (`SCRUM-25`) | Động cơ Adaptive Deload 4 bậc (`-15%`, `-5%`, `0%`, `+10%`), Streak công bằng `>= 50%` hoặc `>= 10` phút (`>= 600s` + `completed_reps > 0` + `status == "completed"`), bảo lưu Rest Day, giữ độ chính xác `float completion_rate` & active timer loại trừ nghỉ/pause/mất tracking. |
| `febc64d` (`PR #37`) | Trương Cẩm Tú Nga (Review: Nguyễn Diệp Vĩnh Khang) | Sprint 5 (`SCRUM-26`) | Bảng nhiệt phục hồi 10 nhóm cơ (chu kỳ 48h nhóm lớn / 24h nhóm nhỏ) tích hợp dữ liệu buổi tập & DOMS thực tế, SVG XSS-safe & countdown trực tiếp. |
| `74440de` | Trương Cẩm Tú Nga | Sprint 5 (`SCRUM-27`) | Báo cáo cuối kỳ toàn diện (`FitSense_Bao_Cao_Cuoi_Ky_Nhom3_CSC10014.docx`) & bộ Slide trình chiếu HTML tương tác (`fitsense_presentation.html`). |
| `c2f608e` | Đậu Cao Dũng & Nguyễn Phi Bảo Bình | Sprint 4–5 (`SCRUM-24`/`25`) | Bảo toàn toàn bộ quy tắc chuẩn `SCRUM-25` & `187e24c`; tích hợp bổ sung pause active timer khi ẩn tab (`visibilitychange`), truyền tham số tùy chọn `active_seconds` qua `/api/session/finish` & `/api/progress/evaluate`. |
| `PR #28` (`a20d562` + hậu kiểm E2E) | Nguyễn Phi Bảo Bình (Review: Nguyễn Diệp Vĩnh Khang) | Sprint 5 (`SCRUM-28`) | Rà soát bảo mật & vệ sinh Repo, đồng bộ chéo `README.md`, chốt Logbook cuối kỳ, chạy kiểm thử E2E trình duyệt sống (`06/12/2026`) & khắc phục: `api.js?v=3.0.1` thống nhất, ghi nhận chi tiết nhiều bài tập trong 1 buổi trên `/api/session/finish` (cả Manual & AI) cho đánh giá từng bài & Heatmap đa cơ, bỏ qua `[GSI_LOGGER]` mặc định trên `localhost`, bổ sung biến CSS `--bg-body`/`--bg-card`/`--bg-card-hover`/`--radius-xl`, chống cắt `#auth-gate-card` ở màn hình thấp, thu gọn góc di chuyển Capybara, cô lập test khỏi `data/private/`, nhãn tiếng Việt khi đổi bài, `capy:plan-updated`, tương phản Light/Dark + đồng bộ trục Plotly và sửa mô tả `standing_w_raise` / `self_resisted_curl`. |
| `d5dbb36`, `794dbb7`, `636a2af`, `bb40632`, `de480d0` → `5e186af` | Nguyễn Diệp Vĩnh Khang, Nguyễn Nhật Thùy Khanh, Trương Cẩm Tú Nga, Nguyễn Phi Bảo Bình | Hậu kiểm & Vá lỗi (`[P1-01..05]`, `[P2-01..08]`, `[DOC-01]`) | Đồng bộ & tái kiểm định các bản sửa từ đồng đội (ngày/intent Capybara `d5dbb36`, HUD Voice Card + real Google Sign-In + GIF `standing_w_raise` `794dbb7`, FSM rep/depth `636a2af`, đồng bộ `days_per_week` `bb40632`) cùng 14 hạng mục vá lỗi: mock `planner._today`, chống trùng bài khi realign/swap (`422` + UI), trạng thái `⏸️ CHƯA XONG` ở Up Next, bubble lỗi Capybara `503` kèm thử lại không lưu `F5`, modal opacity & toast top-right, rest timer `+15s` & clip, bỏ `reps` sau bài timed ở Dashboard, Việt hóa nhãn Library/Swap, bảng editor khớp `850x800`, fallback Google local chooser + scroll, layout navbar/KPI/PR `850x800`, khoảng trống Capybara, `#modal-swap` header, double-click guard `#btn-start-day-workout`, `QUOTES_PARTIAL` cho buổi tập `<50%` và đồng bộ số liệu tài liệu. |
| `d1d20a8` → `034dcfa` | Nguyễn Nhật Thùy Khanh, Đậu Cao Dũng, Nguyễn Minh Huy | Hậu kiểm mở rộng (`14/12/2026`) | Tích hợp các bản vá tiếp nối từ đồng đội (Yu, Đậu Cao Dũng, Nguyễn Minh Huy): sửa lỗi audit logic/UI/UX (`d1d20a8`), hỗ trợ kép **Google AI Studio (`AI_PROVIDER=gemini`)** cùng Ollama & guard profile (`89d0abb`), hoàn thiện active time streak + `frontend/js/streak_storage.js` + đồng bộ báo cáo/slide (`c553039`, `8b5f968`, `4fc4682`), trí nhớ hội thoại Capybara nhiều lượt & chọn ngày tập/nghỉ (`5213e90`, `6c2a396`), sửa trùng import frontend (`118ce1b`), siết schema giáo án + sửa di chuyển/intent Capybara & đánh bóng navbar/nhãn Planner (`034dcfa`). |
| `26b4256`, `d39745e` | Nguyễn Phi Bảo Bình | Hoàn thiện Tài liệu & Landing Page (`14–15/12/2026`) | Đồng bộ `README.md` và Logbook với bản `034dcfa` (số ca kiểm thử & 2 nhà cung cấp AI), bổ sung Landing Page GitHub Pages ([`docs/index.html`](index.html), `docs/.nojekyll`) và giới thiệu thành viên dự án. |
| `0c79e2f` → `82f3321` | Nguyễn Phi Bảo Bình & Nguyễn Nhật Thùy Khanh | Đồng bộ Tài liệu & Slide (`15–16/12/2026`) | Gỡ bỏ mã thành viên nội bộ, xuất [`docs/log.pdf`](log.pdf), bổ sung `docs/Report.pdf` / `docs/Report.tex`, thiết kế lại & trau chuốt câu chữ 15 slide Light-Mode, sửa bảng A4 `log.pdf` & đồng bộ thang đóng góp `100%` từng thành viên. |
| `5107a96` | Nguyễn Phi Bảo Bình | Mở rộng An toàn Chấn thương (`16/12/2026`) | Mở rộng 6 vùng chấn thương chính thức (`knee`, `wrist`, `shoulder`, `lower_back`, `neck`, `ankle`) + 9 vùng nhóm cơ fallback, bộ chọn thay thế 3 tầng ưu tiên độ khó và đồng bộ Hồ sơ qua Capybara có Preview Card xác nhận. |
| `3bde343` | Nguyễn Phi Bảo Bình | Vá 8 lỗi Hậu kiểm (`16/12/2026`) | Chặn AI bịa cập nhật dụng cụ, sửa `[object Object]` trên Action Card `paused`, xóa cờ tạm ngừng & đồng bộ `form_tip`/Toast khi lưu `#profile`, đồng bộ `days_per_week` + Action Card `rest_days`, giữ câu hỏi kỹ thuật kèm phủ định deload, scale rep cho Beginner (`40 → 12`), xóa cache `#library` & cập nhật `test_scrum32_capy_ui.mjs`. |
| `54a39ff` | Nguyễn Phi Bảo Bình | Cập nhật toàn bộ Hồ sơ qua Capybara (`16/12/2026`) | Mở rộng `skill="update_profile"` cho phép Capybara cập nhật mọi trường hợp lệ trên `#profile` (tên, cân nặng, chiều cao, tuổi, giới tính, trình độ, mục tiêu, số ngày/tuần, thời lượng buổi, môi trường, dụng cụ `mat`/`chair`/`band`/Bodyweight, hạn chế) bắt buộc qua Preview Card xác nhận (`Áp dụng`), đồng bộ tự động lịch tuần & Action Card `"Xem Hồ sơ 👤"`, giữ nguyên guard từ chối `xà đơn`/`tạ đơn`/đổi email. |
| `3b188ef` | Nguyễn Nhật Thùy Khanh | Củng cố AI Capybara & Độ khó (`16/12/2026`) | Siết định tuyến intent Capybara, bổ sung chỉnh sửa bài tập trong tuần (`adjust_exercise`), làm giàu ngữ cảnh BMI/sets/reps/phục hồi, lọc độ khó Beginner cho AI Planner, retry 503 Gemini và mở khóa buổi hôm nay khi bỏ dở. |
| *(tiếp nối)* | Nguyễn Phi Bảo Bình | Heatmap Chấn thương & Xác nhận Hoàn thành Planner (`17/12/2026`) | Đồng bộ 6 hạn chế chấn thương từ `#profile`/Capybara vào Ma trận phục hồi 10 nhóm cơ (khóa trạng thái `Chấn thương` / `Đang bảo vệ` màu xám `#64748B`, loại khỏi nhóm sẵn sàng tập trên `#progress`/`#dashboard`/`workout_brief`, tự hồi xanh khi hết đau) và hiển thị huy hiệu xác nhận hoàn thành (`✅ Đã hoàn thành`, số rep/giây, `✅ Đã xong` / `X/Y bài xong`, nút `🔁 Tập lại`) trên `#planner` & `#dashboard`. |

### Mô tả hành vi đã đối chiếu mã nguồn — SCRUM-16/18/25

- **SCRUM-16 — Cử chỉ X:** Giữ cử chỉ chữ X trong 1,5 giây để hoàn thành hiệp hiện tại và chuyển sang Rest Timer. Cách này giữ nguyên dữ liệu các hiệp đã tập; cử chỉ không dừng đột ngột toàn bộ buổi tập.
- **SCRUM-18 — Lưu trữ Streak:** Frontend lưu bản tóm tắt Streak theo tài khoản trong `localStorage` và dùng làm fallback giao diện khi API trả lịch sử rỗng trong cùng ngày. Backend vẫn là nguồn dữ liệu chính và hiện lưu lịch sử theo tài khoản vào tệp JSON trên server; chuyển lịch sử sang cơ sở dữ liệu là hướng phát triển tiếp theo.
- **SCRUM-25 — Ngưỡng Deload:** Kích hoạt khi tỷ lệ hoàn thành `ρ < 70%` **hoặc** `RPE ≥ 9`. Tỷ lệ buổi tập vẫn lấy tổng rep thực tế chia cho tổng mục tiêu rep của kế hoạch; bài bị skip không bị loại khỏi mẫu số.

---

## 3. Minh chứng Đóng góp theo Thành viên (Chốt Đợt cuối — 6/6 Thành viên)

*Thống kê commit trích xuất trực tiếp từ lịch sử Git trên `main` tại `3bde343` (`02/11/2026 – 16/12/2026`: **`177` commit kỹ thuật no-merge / `249` tổng commits** tính cả merge PR; cộng dồn các tài khoản Git của cùng thành viên), kết hợp công tác thiết kế báo cáo, slide, kiểm thử thủ công và điều phối Scrum (`16.0 SP Lead/người`, tổng `24 Tasks · 96.0 SP`).*

| STT | MSSV | Họ và tên | Tài khoản Git | Commit no-merge (Tổng gồm merge) | Nhiệm vụ chính (`16.0 SP/người`) | Tỷ lệ đóng góp (Thang 100%) |
|---:|---|---|---|---:|---|---:|
| 1 | `25127020` | Nguyễn Phi Bảo Bình *(Trưởng nhóm)* | `NGUYEN PHI BAO BINH` / `nguyenphibaobinh11242927-art` | `35` (`48`) | `SCRUM-14`, `SCRUM-20`, `SCRUM-34`, `SCRUM-28`; 6 vùng chấn thương & vá lỗi QA, review, Landing Page & tích hợp nhánh `main` | **100%** |
| 2 | `25127373` | Nguyễn Nhật Thùy Khanh | `Yu` | `55` (`78`) | `SCRUM-11`, `SCRUM-19`, FastAPI SPA, `SCRUM-22`, `SCRUM-31`, `187e24c`, `d46e541`, `034dcfa`, `82f3321` | **100%** |
| 3 | `25127301` | Đậu Cao Dũng | `DauCaoDung132` / `Dau Cao Dung` | `19` (`22`) | `SCRUM-13`, `SCRUM-17`, `SCRUM-24`, `SCRUM-30`, Google AI Studio & Capybara multi-turn | **100%** |
| 4 | `25127366` | Nguyễn Diệp Vĩnh Khang | `KhangNguyendotcpp` / `Khangnguyendotcpp` | `26` (`42`) | `SCRUM-12`, `SCRUM-15`, `SCRUM-23`, `SCRUM-29`; support review `SCRUM-26`, `SCRUM-28` | **100%** |
| 5 | `25127427` | Trương Cẩm Tú Nga | `tunnnga2605-png` / `Tunaaa` | `14` (`20`) | `SCRUM-21`, `SCRUM-32`, `SCRUM-26`, `SCRUM-27`, đồng bộ `days_per_week` | **100%** |
| 6 | `25127062` | Nguyễn Minh Huy | `Huy Minh` | `28` (`39`) | `SCRUM-16`, `SCRUM-18`, `SCRUM-33`, `SCRUM-25`; review `SCRUM-24` | **100%** |
| **TỔNG** | — | **6 Thành viên — Nhóm 3** | — | **`177`** (`249`) | **24 Tasks · 96.0 Story Points — Hoàn thành 100%** | **100% / thành viên (Đóng góp đều)** |

> **Phụ lục minh chứng chi tiết:** Danh sách đầy đủ từng commit (`hash`, ngày, nội dung, số dòng thêm/xóa và liên kết trực tiếp tới GitHub) của cả `177` commit kỹ thuật được biên soạn thành tài liệu PDF nộp kèm báo cáo tại [`docs/log.pdf`](log.pdf).

---

## 4. Checklist Đóng gói & Chốt Nhánh `main` Trước Khi Nộp / Bảo vệ

- [x] Rà soát không có `.env`, API key hay `data/private/` trong lịch sử tracked files (`0` file).
- [x] Cập nhật URL remote chuẩn `CT---FitSense.git` và đồng bộ `.gitignore` cho `docs/`.
- [x] Hoàn tất & merge toàn bộ **Sprint 1–4** (`SCRUM-11 → 24`, `SCRUM-29 → 34`) vào `main`.
- [x] Review, tích hợp & merge **`SCRUM-25`** (`PR #36`), sửa độ chính xác `completion_rate` & active timer (`187e24c`, `d46e541`) và merge chọn lọc `origin/25127301` (`c2f608e`).
- [x] Hoàn thiện & merge **`SCRUM-26`** (`PR #37` — Bảng nhiệt phục hồi 10 nhóm cơ thực tế).
- [x] Hoàn thiện & merge **`SCRUM-27`** (`74440de` — Slide HTML & Báo cáo cuối kỳ `.docx`).
- [x] Xác minh toàn bộ mã nguồn Python biên dịch sạch (`compileall`), FastAPI App & các API cốt lõi phản hồi `200 OK`, bộ kiểm thử **`unittest` đạt 315/315 OK** và **`pytest` đạt 566/566 PASS (+239 subtests)** trên `main`.
- [x] Kiểm thử E2E trực tiếp trên trình duyệt Chrome (`http://localhost:8000`, `14/12/2026` & tái kiểm `16/12/2026`) toàn bộ tính năng không cần thao tác người thật và tái kiểm định sau toàn bộ 14 hạng mục vá lỗi `[P1-01..05]`, `[P2-01..08]`, mở rộng 6 vùng chấn thương (`5107a96`) và vá 8 lỗi Capybara/Profile/Planner/Library (`3bde343`, gồm expected `[GSI_LOGGER]` notice với Google Client ID trên `localhost` + fallback local chooser, UI thử lại khi Ollama offline `503`, Action Card `rest_days` và `#library` badge cảnh báo cổ chân).
- [x] Đồng bộ chéo `README.md` (bổ sung bảng thành viên nhóm, Landing Page [`docs/index.html`](index.html) cho GitHub Pages & hướng dẫn cài đặt đầy đủ), cập nhật `docs/Logbook_Nhom3_FitSense.md` theo `3bde343`, gỡ bỏ toàn bộ mã thành viên nội bộ khỏi tất cả tài liệu và xuất [`docs/log.pdf`](log.pdf) minh chứng đầy đủ `177` commit kỹ thuật từ GitHub.
- [ ] **Bước kiểm tra thủ công cuối cùng có người thật (trước khi nộp/bảo vệ):** Kiểm tra thực địa **Webcam AI Pose + Cử chỉ Giơ tay / Chữ X**, **Microphone Voice Coach + STT/TTS Chat Capybara**, trình duyệt **Safari/iOS thiết bị thật**, kiểm thử chat/sinh giáo án với AI sống (**Google AI Studio Gemini** hoặc **`ollama serve`**), và chạy `node --test tests/*.mjs` (`21` tệp) trên máy có Node.js.
