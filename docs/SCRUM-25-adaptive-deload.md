# SCRUM-25 — Adaptive Deload và Minimum Streak

## Mục tiêu

Module `src/adaptive_deload.py` cung cấp các hàm thuần, không phụ thuộc Streamlit,
để tính tỷ lệ hoàn thành, đề xuất giảm tải cho buổi kế tiếp và đánh giá streak tối
thiểu. Module không ghi dữ liệu phiên, không thay đổi kế hoạch hiện tại và không
thay đổi đầu vào.

## Mô hình toán học

Với khối lượng thực tế \(V_{\text{actual}}\) và kế hoạch
\(V_{\text{planned}} > 0\):

\[
\rho = \min\left(1,\max\left(0,\frac{V_{\text{actual}}}{V_{\text{planned}}}\right)\right)
\]

Đề xuất deload khi:

\[
\text{ShouldDeload} \iff (\rho < 0.70) \lor (RPE \ge 9)
\]

Trong luồng hoàn tất buổi tập, `ρ` được tính trên tổng mục tiêu của toàn bộ kế hoạch
đã bắt đầu. Bài tập bị bỏ qua vẫn nằm trong mẫu số; vì vậy skip một bài không làm
tăng giả tạo tỷ lệ hoàn thành.

Hệ số tải mới là \(\alpha = 0.85\). Khi deload, `weight_kg` được làm tròn đến
bước 0.5 kg gần nhất (nửa bước làm tròn lên); `reps`/`target_reps` có sàn 1;
`duration_sec`, `hold_sec` và `hold_seconds` có sàn 5 giây. Các trường không
liên quan được giữ nguyên. Với `reps`/`target_reps`, định dạng số, chuỗi số,
khoảng số và thời lượng giây được hỗ trợ; chuỗi tự do không phân tích được được
giữ nguyên thay vì làm hỏng toàn bộ đánh giá. Nếu có `rest_sec` hoặc
`rest_seconds`, tăng thời gian nghỉ thêm 15 giây; nếu thiếu giá trị nghỉ hợp lệ,
dùng mặc định `rest_sec = 75`.

Một buổi chỉ đủ điều kiện Streak khi buổi tập đã hoàn tất, có ít nhất một rep
thực tế và đạt một trong hai ngưỡng:

\[
\text{Qualified} \iff
(\text{status} = \text{completed})
\land (\text{completed\_reps} > 0)
\land (((\rho_{\text{streak}} \neq \text{NULL}) \land (\rho_{\text{streak}} \ge 0.50))
      \lor (T_{\text{active}} \ge 10))
\]

Completion rate của Streak (`rho_streak`) phải hợp lệ trong `[0, 1]`; nếu không
có giá trị này, chỉ thời lượng đạt 10 phút mới thỏa ngưỡng. Giá trị sai miền
không được xem là completion hợp lệ. `rho_streak` mặc định bằng `rho` trong
hàm tổng hợp; các luồng tích hợp truyền `0` khi không có completion rate hợp lệ.
Buổi bỏ dở hoặc buổi không có rep thực tế không được tính, kể cả khi thời lượng
vượt 10 phút. Cùng ngày không cộng trùng.
Các ngày nghỉ được đánh dấu trong lịch là trung tính: streak được giữ qua Rest
Day; ngày không phải Rest Day bị bỏ lỡ giữa hai buổi sẽ làm chuỗi đứt. Buổi đủ
điều kiện kế tiếp sau một hay nhiều Rest Day liên tiếp tiếp tục chuỗi cũ.

## Hợp đồng đầu vào

- Khối lượng và thời gian phải là số hữu hạn, không nhận `bool`; khối lượng thực tế
  không âm và khối lượng kế hoạch phải dương.
- `completion_ratio` phải thuộc `[0, 1]`; RPE thuộc `[1, 10]`; thời gian hoạt động
  không âm.
- `current_streak` là số nguyên không âm; ngày đầu vào là `datetime.date` (không
  nhận `datetime.datetime`), ngày đạt gần nhất không được nằm sau ngày hiện tại.
- Danh sách bài tập phải là danh sách dictionary. Giá trị `None` ở trường tải
  tùy chọn được giữ nguyên, không scale. `weight_kg` phải không âm; reps nhận số
  nguyên hoặc chuỗi (số, khoảng số, thời lượng giây), chuỗi không hỗ trợ được
  giữ nguyên; `duration_sec`, `hold_sec`, `hold_seconds`, `rest_sec` và
  `rest_seconds` nếu có giá trị thì phải là số nguyên không âm.
- Đầu vào sai kiểu gây `TypeError`; giá trị ngoài miền gây `ValueError`.

## Mã giả

```text
ALGORITHM EvaluatePostWorkout(V_actual, V_planned, RPE, T_active,
                              S_curr, D_last, D_curr, Exercises)
INPUT:
    V_actual, V_planned : khối lượng thực tế và kế hoạch
    RPE                  : gắng sức cảm nhận trong [1, 10]
    T_active             : số phút vận động thực tế
    rho_streak           : completion ratio hiệu lực cho streak, có thể NULL
    completed_reps       : số rep thực tế của phiên
    status               : "completed" hoặc "abandoned"
    S_curr               : streak hiện tại
    D_last, D_curr       : ngày đạt streak gần nhất và ngày đánh giá
    RestDays             : tập các ngày nghỉ theo lịch trong khoảng xét
    Exercises            : danh sách bài tập buổi kế tiếp
OUTPUT:
    rho, DeloadProposal, StreakResult

BEGIN
    IF inputs violate the documented type or range constraints THEN
        RAISE TypeError or ValueError
    END IF
    REQUIRE V_actual >= 0 AND V_planned > 0
    rho <- MIN(1, MAX(0, V_actual / V_planned))

    reasons <- EMPTY_LIST
    IF rho < 0.70 THEN APPEND "completion_below_70_percent" TO reasons
    IF RPE >= 9 THEN APPEND "rpe_at_least_9" TO reasons

    IF reasons is not empty THEN
        should_deload <- TRUE
        factor <- 0.85
        adjusted_exercises <- DEEP_COPY(Exercises)
        FOR EACH exercise IN adjusted_exercises
            Scale weight_kg by factor and round to nearest 0.5 kg
            IF reps/target_reps is not NULL and has a supported format THEN
                Scale value while preserving its type/format; enforce minimum 1
            ELSE
                Preserve reps/target_reps unchanged
            END IF
            Scale non-NULL duration_sec, hold_sec, hold_seconds; enforce minimum 5
            IF rest_sec or rest_seconds has a numeric value THEN
                Add 15 seconds to each supplied rest field
            ELSE
                Set the existing rest field, or rest_sec, to 75 seconds
            END IF
        END FOR
    ELSE
        should_deload <- FALSE
        factor <- 1.00
        adjusted_exercises <- DEEP_COPY(Exercises)
    END IF

    qualified <- (status == "completed") AND (completed_reps > 0)
                 AND (((rho_streak IS NOT NULL) AND (rho_streak >= 0.50))
                      OR (T_active >= 10))
    IF D_last IS NULL THEN
        missed_days <- EMPTY_SET
    ELSE
        missed_days <- dates strictly between D_last and D_curr
    END IF

    IF qualified THEN
        IF D_last IS NULL THEN
            new_streak <- 1
        ELSE IF D_curr == D_last THEN
            new_streak <- MAX(1, S_curr)       // idempotent cùng ngày
        ELSE IF missed_days is a subset of RestDays THEN
            new_streak <- S_curr + 1
        ELSE
            new_streak <- 1                    // có ngày tập bị lỡ
        END IF
        last_qualified_date <- D_curr
    ELSE
        IF some d in missed_days is not in RestDays THEN
            new_streak <- 0
        ELSE
            new_streak <- S_curr
        END IF
        last_qualified_date <- D_last
    END IF

    RETURN (rho, DeloadProposal, StreakResult)
END
```

## Lưu đồ

```mermaid
flowchart TD
    A([Bắt đầu]) --> B[/Nhận V_actual, V_planned, RPE, T_active,<br/>rho_streak, completed_reps, status,<br/>S_curr, D_last, D_curr, RestDays, Exercises/]
    B --> C[Kiểm tra kiểu, miền giá trị và ngày]
    C --> C1{"Đầu vào hợp lệ?"}
    C1 -- Không --> X[/Phát sinh TypeError hoặc ValueError/]
    C1 -- Có --> D["rho = clamp(V_actual / V_planned, 0, 1)"]
    D --> E{"rho < 0.70<br/>hoặc RPE >= 9?"}
    E -- Có --> F["factor = 0.85<br/>Scale tải; tăng nghỉ +15s"]
    E -- Không --> G["factor = 1.00<br/>Deep-copy bài tập"]
    F --> H{"status = completed<br/>và completed_reps > 0?"}
    G --> H
    H -- Không --> I{"Có ngày trống giữa D_last và D_curr<br/>không phải Rest Day?"}
    I -- Có --> J["new_streak = 0<br/>Giữ D_last"]
    I -- Không --> K["new_streak = S_curr<br/>Giữ D_last"]
    H -- Có --> L{"rho_streak >= 0.50<br/>hoặc T_active >= 10?"}
    L -- Không --> I
    L -- Có --> M{"D_last là NULL?"}
    M -- Có --> N["new_streak = 1<br/>last_qualified_date = D_curr"]
    M -- Không --> O{"D_curr == D_last?"}
    O -- Có --> P["new_streak = max(1, S_curr)<br/>Không cộng trùng"]
    O -- Không --> Q{"Mọi ngày trống giữa hai buổi<br/>đều là Rest Day?"}
    Q -- Có --> R["new_streak = S_curr + 1<br/>Bỏ qua Rest Day"]
    Q -- Không --> S["new_streak = 1<br/>Bắt đầu streak mới"]
    P --> T[/Xuất rho, DeloadProposal, StreakResult/]
    R --> T
    S --> T
    N --> T
    J --> T
    K --> T
    T --> U([Kết thúc])
    X --> U
```

## Kiểm thử

Chạy unittest tập trung:

```powershell
python -m unittest discover -s tests -p test_adaptive_deload.py -v
```

Bộ test bao gồm biên `rho = 0.69/0.70`, `RPE = 8.9/9`, `rho = 0.50`,
`T_active = 600/601` giây, làm tròn và sàn tải trọng, đầu vào sai kiểu/ngoài miền,
không đột biến dữ liệu, status/reps không đủ điều kiện, streak cùng ngày/ngày
liên tiếp/đứt chuỗi, bảo toàn qua Rest Day và hàm tổng hợp.

## Phạm vi tích hợp

`src/adaptive_deload.py` là nguồn chuẩn cho chọn chiến lược, tính deload, tỉ lệ
hoàn thành và Streak. Endpoint FastAPI `/api/progress/evaluate` và luồng
Streamlit đều gọi `evaluate_post_workout()`; `progress_analytics.py` dùng
`evaluate_minimum_streak()` để tính cùng một quy tắc trên lịch sử. API nhận
`completion_rate` theo thang 0–100, giữ độ chính xác thập phân khi có dữ liệu
gốc trong lịch sử và chuyển sang ratio 0–1 tại ranh giới helper.

Khi bật `auto_apply`, backend ưu tiên khớp bài tập theo ID; nếu không có ID khớp,
chỉ dùng nhóm cơ chính (không dùng nhóm cơ phụ) để tìm buổi kế tiếp chưa hoàn
thành. Khi ID không có trong catalog, ID từ buổi tập/lịch vẫn được giữ để tìm
đúng bài trong lịch. Chuỗi reps không nhận diện được được giữ nguyên; định dạng
được hỗ trợ (số, khoảng như `"10-12"` hoặc thời lượng như `"45s"`) giữ kiểu khi
scale, dùng `ROUND_HALF_UP`, không tăng reps/thời lượng khi deload. Thời gian
nghỉ tăng 15 giây khi có giá trị hợp lệ, nếu không dùng mặc định 75 giây. Điều
kiện Streak dùng dữ liệu buổi
hoàn tất: cần có reps thực tế lớn hơn 0 và đạt `rho >= 50%` hoặc thời lượng vận
động ít nhất 600 giây (600s đạt); buổi bỏ dở, completion rate
ngoài miền, hoặc không có reps không được tính. Các ngày Rest Day có trong lịch
tuần được xem là trung tính khi duy trì Streak.
