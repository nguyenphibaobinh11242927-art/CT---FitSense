# LOGBOOK NHÓM 3 — DỰ ÁN FITSENSE (SCRUM-28)

* **Học phần:** CSC10014 — Tư duy Tính toán (Computational Thinking), Khoa CNTT, ĐH KHTN — ĐHQG-HCM
* **Repository:** https://github.com/nguyenphibaobinh11242927-art/CT---FitSense
* **Jira Board:** https://ratatouille2026.atlassian.net (Key: `SCRUM`)
* **Phụ trách tổng hợp (`SCRUM-28`):** Nguyễn Phi Bảo Bình (M01 — `25127020`) | **Support Review:** Nguyễn Diệp Vĩnh Khang (M04 — `25127366`)
* **Trạng thái tài liệu:** Bản cập nhật đến **02/12/2026** (đối chiếu `main` tại commit `21733ae` — sẽ chốt bản cuối sau khi hoàn tất & merge nốt `SCRUM-25`, `SCRUM-26`, `SCRUM-27`).

---

## 1. Tổng quan Kiểm tra Vệ sinh & Bảo mật Repository (`main` — `21733ae`)

| Hạng mục kiểm tra | Kết quả | Ghi chú |
|---|---|---|
| Lộ `.env` / API Key / dữ liệu `data/private/` trong `git ls-files` | ✅ **Sạch (0 file)** | Toàn bộ secret & hồ sơ cá nhân nằm ngoài Git. |
| Remote URL chuẩn | ✅ **Đã cập nhật** | `https://github.com/nguyenphibaobinh11242927-art/CT---FitSense.git` |
| Tình trạng merge conflict trên `main` | ✅ **0 conflict** | Đã tích hợp sạch Sprint 1–4 (`SCRUM-11 → 24`, `29 → 34`). |
| Kiểm thử tự động Python (`pytest` + `unittest`) | ✅ **341 passed, 171 subtests passed** | Chạy trực tiếp trên `main` (`21733ae`) trong `13.27s`, 0 lỗi. |
| Kiểm thử tự động JavaScript (`node --test`) | ⏳ **Chờ chạy trên máy có Node.js** | Cần chạy `node --test tests/*.mjs` trước khi đóng băng `main` cuối kỳ. |

---

## 2. Minh chứng Pull Request & Tích hợp đã hoàn thành trên `main`

| PR / Commit | Nhánh nguồn | Nội dung chính |
|---|---|---|
| `PR #10`–`#25` (`891e480` → `5bbca4b`) | Sprint 1–3 (`SCRUM-11 → 21`, `23`) | Nền tảng FastAPI + SPA, MediaPipe Pose, Voice Coach Mai Anh, HUD & Rest Timer, Thư viện 28 bài tập, Progress Pandas/Plotly, Khẩu lệnh tiếng Việt. |
| `PR #33` (`e278453`) | `feature/scrum-31-chat-dialog` | Khung Chat Capybara AI modal + Quick Prompt Chips (`SCRUM-31`). |
| `PR #27` (`d0ec642`) | `feature/m05-scrum-32-action-card-capy-svg` | Action Card hiển thị diff đổi bài & bộ 4 SVG biểu cảm Capybara (`SCRUM-32`). |
| `PR #34` (`e8f1668`) | `feature/scrum-22-post-workout-evaluation` | Đánh giá sau buổi tập RPE Borg, DOMS, khuyến nghị phục hồi (`SCRUM-22`). |
| `4ba4b00` (`PR #29`) | `feature/m01-scrum-34-chat-storage` | Lưu lịch sử chat Capybara theo từng tài khoản, phân lập phiên token per-client & bảo vệ FPS (`SCRUM-34`). |
| `4ae7e2d` (`PR #32`) | `25127301-scrum30` + `codex/scrum-29-capybara-agent` | Agent phân loại ý định + Action Engine đổi bài chấn thương, dời ngày, giảm tải (`SCRUM-29`, `SCRUM-30`). |
| `f2236e1` (`PR #31`) | `25127301` | Bộ test QA toàn diện, nghiệm thu thủ công & sửa ngưỡng streak 50% (`SCRUM-24`). |
| `21733ae` | `scrum-33-STT-TTS` | Trợ lý giọng nói STT/TTS tiếng Việt tích hợp `#modal-capybara-chat`, khóa chéo micro với Workout & Pose Worker (`SCRUM-33`). |

---

## 3. Minh chứng Đóng góp theo Thành viên (Trích xuất từ Git đến 02/12/2026)

| Mã TV | MSSV | Họ và tên | Tài khoản Git | Số commit (no-merge) | Nhiệm vụ chính đã/đang triển khai | Tỷ lệ đóng góp dự kiến *(chờ chốt 6/6)* |
|---|---|---|---|---:|---|---:|
| **M01** | `25127020` | Nguyễn Phi Bảo Bình | `NGUYEN PHI BAO BINH` / `nguyenphibaobinh11242927-art` | 24 | `SCRUM-14`, `SCRUM-20`, `SCRUM-34` (đã merge), `SCRUM-28` (PR #28), review `SCRUM-33` | 16.67% |
| **M02** | `25127373` | Nguyễn Nhật Thùy Khanh | `Yu` | 30 | `SCRUM-11`, `SCRUM-19`, FastAPI SPA, `SCRUM-22` (đã merge), `SCRUM-31` (đã merge) | 16.67% |
| **M03** | `25127301` | Đậu Cao Dũng | `DauCaoDung132` / `Dau Cao Dung` | 17 | `SCRUM-13`, `SCRUM-17`, `SCRUM-24` (đã merge), `SCRUM-30` (đã merge) | 16.67% |
| **M04** | `25127366` | Nguyễn Diệp Vĩnh Khang | `KhangNguyendotcpp` | 19 | `SCRUM-12`, `SCRUM-15`, `SCRUM-23`, `SCRUM-29` (đã merge) | 16.67% |
| **M05** | `25127427` | Trương Cẩm Tú Nga | `tunnnga2605-png` | 10 | `SCRUM-21`, `SCRUM-32` (đã merge), `SCRUM-26` & `SCRUM-27` (đang làm) | 16.67% |
| **M06** | `25127062` | Nguyễn Minh Huy | `Huy Minh` | 18 | `SCRUM-16`, `SCRUM-18`, `SCRUM-33` (đã merge), `SCRUM-25` (đã đẩy nhánh) | 16.65% |

> **Lưu ý:** Số commit trên chỉ phản ánh đóng góp mã nguồn trên Git (chưa bao gồm phần thiết kế Slide, Báo cáo CT, kiểm thử thủ công & điều phối Scrum). Tỷ lệ % cuối cùng sẽ được 6/6 thành viên ký đồng thuận ở bước chốt cuối kỳ.

---

## 4. Checklist Đóng gói & Chốt Nhánh `main` Trước Khi Nộp A23

- [x] Rà soát không có `.env`, API key hay dữ liệu cá nhân trong lịch sử tracked files.
- [x] Cập nhật URL remote chuẩn `CT---FitSense.git`.
- [x] Hoàn tất & merge toàn bộ **Sprint 4 Capybara AI** (`SCRUM-29`, `30`, `31`, `32`, `33`, `34`) + `SCRUM-22`, `SCRUM-24` vào `main`.
- [x] Bộ test tự động Python (`pytest` + `unittest`) đạt **341 passed, 171 subtests passed** trên `main` (`21733ae`).
- [ ] Review, tích hợp & merge **`SCRUM-25`** (`origin/scrum-25-Adaptive-Deload-Streak`, Huy Lead / Khanh Support).
- [ ] Hoàn thiện & merge **`SCRUM-26`** (Muscle Heatmap dữ liệu phục hồi thực tế, Nga Lead / Khang Support).
- [ ] Hoàn thiện **`SCRUM-27`** (Slide thuyết trình & Báo cáo tổng kết cuối kỳ, Nga Lead / Dũng Support).
- [ ] Chạy kiểm thử JavaScript (`node --test tests/*.mjs`), test thực tế Safari (nếu có thiết bị) & stress test 5 phút Camera + Chat + Micro ($\ge 25$ FPS).
- [ ] Chốt bản cuối Logbook, ký xác nhận tỷ lệ % đóng góp 6/6 thành viên và nhờ **Khang (M04)** review approve **PR #28** (`SCRUM-28`).
