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

Hệ số tải mới là \(\alpha = 0.85\). Khi deload, `weight_kg` được làm tròn đến
bước 0.5 kg gần nhất (nửa bước làm tròn lên); `reps`/`target_reps` có sàn 1;
`duration_sec`, `hold_sec` và `hold_seconds` có sàn 5 giây. Các trường không
liên quan được giữ nguyên.

Streak đủ điều kiện khi:

\[
\text{Qualified} \iff (\rho \ge 0.50) \lor (T_{\text{active}} \ge 10)
\]

Buổi đủ điều kiện cùng ngày không cộng thêm streak; ngày liền sau cộng 1; nếu
ngày đủ điều kiện cách lần gần nhất hơn một ngày thì bắt đầu lại từ 1. Buổi không
đủ điều kiện giữ streak nếu chưa quá một ngày kể từ lần đạt gần nhất; nếu đã quá
một ngày thì streak mới là 0. Ngày đạt gần nhất không đổi trong nhánh không đủ
điều kiện.

## Hợp đồng đầu vào

- Khối lượng và thời gian phải là số hữu hạn, không nhận `bool`; khối lượng thực tế
  không âm và khối lượng kế hoạch phải dương.
- `completion_ratio` phải thuộc `[0, 1]`; RPE thuộc `[1, 10]`; thời gian hoạt động
  không âm.
- `current_streak` là số nguyên không âm; ngày đầu vào là `datetime.date` (không
  nhận `datetime.datetime`), ngày đạt gần nhất không được nằm sau ngày hiện tại.
- Danh sách bài tập phải là danh sách dictionary. Các tải trọng số phải không âm;
  reps/thời lượng phải là số nguyên không âm.
- Đầu vào sai kiểu gây `TypeError`; giá trị ngoài miền gây `ValueError`.

## Mã giả

```text
ALGORITHM EvaluatePostWorkout(V_actual, V_planned, RPE, T_active,
                              S_curr, D_last, D_curr, Exercises)
INPUT:
    V_actual, V_planned : khối lượng thực tế và kế hoạch
    RPE                  : gắng sức cảm nhận trong [1, 10]
    T_active             : số phút vận động thực tế
    S_curr               : streak hiện tại
    D_last, D_curr       : ngày đạt streak gần nhất và ngày đánh giá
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
            Scale reps and target_reps; enforce minimum 1
            Scale duration_sec, hold_sec, hold_seconds; enforce minimum 5
        END FOR
    ELSE
        should_deload <- FALSE
        factor <- 1.00
        adjusted_exercises <- DEEP_COPY(Exercises)
    END IF

    qualified <- (rho >= 0.50) OR (T_active >= 10)
    IF qualified THEN
        IF D_last IS NULL THEN
            new_streak <- 1
        ELSE IF D_curr == D_last THEN
            new_streak <- MAX(1, S_curr)       // idempotent cùng ngày
        ELSE IF D_curr - D_last == 1 day THEN
            new_streak <- S_curr + 1
        ELSE
            new_streak <- 1                    // streak bắt đầu lại
        END IF
        last_qualified_date <- D_curr
    ELSE
        IF D_last IS NOT NULL AND D_curr - D_last > 1 day THEN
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
    A([Bắt đầu]) --> B[/Nhận V_actual, V_planned, RPE, T_active,<br/>S_curr, D_last, D_curr, Exercises/]
    B --> C[Kiểm tra kiểu, miền giá trị và ngày]
    C --> C1{"Đầu vào hợp lệ?"}
    C1 -- Không --> X[/Phát sinh TypeError hoặc ValueError/]
    C1 -- Có --> D["rho = clamp(V_actual / V_planned, 0, 1)"]
    D --> E{"rho < 0.70<br/>hoặc RPE >= 9?"}
    E -- Có --> F["factor = 0.85<br/>Deep-copy và scale tải bài tập"]
    E -- Không --> G["factor = 1.00<br/>Deep-copy bài tập"]
    F --> H{"rho >= 0.50<br/>hoặc T_active >= 10?"}
    G --> H
    H -- Không --> I{"D_last tồn tại và<br/>D_curr - D_last > 1 ngày?"}
    I -- Có --> J["new_streak = 0<br/>Giữ D_last"]
    I -- Không --> K["new_streak = S_curr<br/>Giữ D_last"]
    H -- Có --> L{"D_last là NULL?"}
    L -- Có --> M["new_streak = 1<br/>last_qualified_date = D_curr"]
    L -- Không --> N{"D_curr - D_last"}
    N -- "0 ngày" --> O["new_streak = max(1, S_curr)<br/>Không cộng trùng"]
    N -- "1 ngày" --> P["new_streak = S_curr + 1"]
    N -- "> 1 ngày" --> Q["new_streak = 1<br/>Bắt đầu streak mới"]
    O --> R[/Xuất rho, DeloadProposal, StreakResult/]
    P --> R
    Q --> R
    M --> R
    J --> R
    K --> R
    R --> S([Kết thúc])
    X --> S
```

## Kiểm thử

Chạy unittest tập trung:

```powershell
python -m unittest discover -s tests -p test_adaptive_deload.py -v
```

Bộ test bao gồm biên `rho = 0.69/0.70`, `RPE = 8.9/9`, `rho = 0.50`,
`T_active = 10`, làm tròn và sàn tải trọng, đầu vào sai kiểu/ngoài miền, không
đột biến dữ liệu, streak cùng ngày/ngày liên tiếp/đứt chuỗi và hàm tổng hợp.

## Phạm vi tích hợp

`evaluate_adaptive_deload()` là nguồn quyết định deload dùng chung cho endpoint
FastAPI `/api/progress/evaluate` và luồng đánh giá Streamlit. API nhận
`completion_rate` theo thang 0–100; trước khi gọi helper, backend đổi sang ratio
0–1. Các tier giảm nhẹ, duy trì và tăng tải tiếp tục theo chính sách hiện có.
Khi bật `auto_apply`, backend dùng hệ số từ proposal để cập nhật các buổi chưa
hoàn thành, đồng thời giữ adapter hiện tại cho reps dạng chuỗi và sàn tối thiểu.

Giao diện web vẫn hiển thị preview khi người dùng thay đổi slider; quyết định
được lưu và áp dụng lấy từ response backend. `evaluate_post_workout()` vẫn là
hàm tổng hợp thuần, không tự ghi session hay cơ sở dữ liệu. Quy tắc streak 10
phút chưa được nối vào streak dùng chung vì cần thống nhất với regression
SCRUM-24 trước.
