# Action Engine của Capybara

Đậu Cao Dũng triển khai. Nguyễn Diệp Vĩnh Khang review theo SCRUM-30.

- Hộp chat tiếp tục gọi một endpoint `POST /api/capybara/chat`. Bộ phân loại SCRUM-29 xác định thao tác. Token của request xác định tài khoản được cập nhật.
- Với báo đau gối hoặc cổ tay, bộ lọc đối chiếu `avoid_if`, dụng cụ, độ khó và nhóm cơ trong thư viện. Squat chuyển sang Glute Bridge khi lịch và dụng cụ phù hợp. Nếu thiếu dữ liệu hoặc ứng viên, bài cần thận trọng được đánh dấu tạm ngừng. Planner chặn bắt đầu buổi đã có bài tạm ngừng.
- Lệnh dời lịch hoán đổi nội dung hai ngày trong tuần. Giảm tải áp dụng cho số rep của buổi hôm nay. Buổi đã hoàn thành hoặc đang tập được giữ nguyên.
- Lịch đã cập nhật lưu dưới `data/private/api_weekly_plans/` theo tài khoản và tuần. Thao tác chỉ được xác nhận sau khi ghi file thành công.
- Phản hồi trả `applied`, `diff` và `action_result` để hộp chat hiển thị thay đổi và làm mới Planner.

Chạy `python -m pytest tests/test_capybara_api.py tests/test_capybara_weekly_actions.py -q` ở thư mục gốc. Ca HTTP dùng endpoint gắn trên ứng dụng FitSense thật và lưu vào thư mục tạm. Logic thay bài dựa trên dữ liệu thư viện và không chẩn đoán chấn thương.
