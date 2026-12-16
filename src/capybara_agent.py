"""Capybara's Vietnamese chat response and action proposals for SCRUM-30."""

from datetime import date, timedelta
from functools import lru_cache
import json
import re
import unicodedata
from typing import Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_serializer

from src.adaptive_weekly_plan import DAYS
from src.exercise_library import EQUIPMENT, FALLBACK_PAIN_MUSCLES, INJURIES, MUSCLES, PAIN_REGION_LABELS, load_catalog
from src.local_ai import LocalAIServiceError, active_ai_provider, complete_with_ollama
from src.planner_generation import (
    _canonical_gender_label,
    _canonical_goal_label,
    _canonical_level_label,
    _equipment_code_from_label,
    restriction_label_to_injury,
)


Intent = Literal["QA_FITNESS_APP", "INJURY_REPORT", "RESCHEDULE_DELOAD"]
Joint = Literal[
    "knee", "wrist", "shoulder", "lower_back", "neck", "ankle",
    "elbow", "hip", "chest", "upper_back", "core", "glutes", "thigh", "calf", "arm",
]
Action = Literal[
    "swap_exercise_for_injury",
    "remove_injury_restriction",
    "move_workout_day",
    "apply_instant_deload",
    "update_profile",
    "adjust_exercise",
]

Skill = Literal["legs_today", "rest_days", "workout_brief", "weekly_review"]
OnlineSkill = Literal[
    Skill,
    "shoulder_today",
    "report_injury",
    "clear_injury",
    "move_workout",
    "deload_today",
    "update_profile",
    "adjust_exercise",
]
ResponseMode = Literal["offline", "ollama", "gemini", "fit_ai", "fit_ai_fallback"]
ProfileGoalKey = Literal["muscle", "fat_loss", "endurance", "flexibility"]
ProfileLevelKey = Literal["Beginner", "Intermediate", "Advanced"]
ProfileGenderKey = Literal["Nam", "Nữ", "Khác"]
ProfileEquipmentKey = Literal["mat", "chair", "band"]
OfficialInjuryKey = Literal["knee", "wrist", "shoulder", "lower_back", "neck", "ankle"]


def _active_response_mode() -> ResponseMode:
    return "gemini" if active_ai_provider() == "gemini" else "ollama"


SIGNATURE = "🦫✨"
CAPYBARA_SYSTEM_PROMPT = """
Bạn là Capybara của FitSense, trợ lý calisthenics nói tiếng Việt. Trả lời ngay điều người dùng đang hỏi, bằng lời cụ thể và dễ áp dụng.
Trả về duy nhất JSON hợp lệ có trường intent, reply và hai trường tùy chọn skill, params (không trả field thừa).
- report_injury: người dùng báo ĐANG đau, nhức, mỏi hoặc chấn thương ở bất kỳ vùng nào (khớp gối, cổ tay, khớp vai, lưng/thắt lưng, cổ/vai gáy, cổ chân, khuỷu tay, hông, cơ ngực, đùi, bắp chân...). Đặt params.joint là một trong: knee, wrist, shoulder, lower_back, neck, ankle, elbow, hip, chest, upper_back, core, glutes, thigh, calf, arm. FitSense sẽ xem trước cả việc thêm hạn chế vào Hồ sơ (với 6 vùng chuẩn) và đổi bài tập an toàn tương ứng.
- clear_injury: người dùng báo ĐÃ HẾT đau / khỏi đau hoặc yêu cầu gỡ/xóa hạn chế chấn thương ở một vùng cụ thể khỏi Hồ sơ. Đặt params.joint tương ứng.
- update_profile: người dùng yêu cầu CẬP NHẬT hoặc SỬA thông tin Hồ sơ cá nhân (tên hiển thị, cân nặng, chiều cao, tuổi, giới tính, trình độ Beginner/Intermediate/Advanced, mục tiêu tập luyện, số ngày tập/tuần, thời lượng buổi tập, môi trường tập, dụng cụ được hỗ trợ mat/chair/band/bodyweight, hoặc thêm/gỡ/xóa hết hạn chế chấn thương chính thức). Đặt intent="RESCHEDULE_DELOAD", skill="update_profile" và điền params.profile_patch (chỉ điền các trường người dùng thực sự muốn sửa). Nếu người dùng chỉ nói chung chung muốn sửa hồ sơ mà chưa nêu cụ thể trường nào, trả intent="QA_FITNESS_APP" (không chọn skill) và liệt kê ngay các mục sửa được qua chat (cân nặng, chiều cao, tuổi, giới tính, trình độ, mục tiêu, dụng cụ hỗ trợ, hạn chế chấn thương) để hỏi người dùng muốn đổi mục nào.
- adjust_exercise: người dùng yêu cầu chỉnh bài tập cụ thể hoặc theo nhóm cơ trong lịch từ hôm nay đến cuối tuần:
  * đổi một bài cụ thể sang bài khác (mode="swap_exercise", điền exercise_id và optional target_day),
  * xóa/bỏ một bài cụ thể (mode="remove_exercise", điền exercise_id và optional target_day),
  * bỏ các bài theo nhóm cơ trong tuần này (mode="skip_muscle_week", điền muscle_group in legs/chest/back/shoulders/arms/core),
  * đổi số rep bài cụ thể hoặc tăng tải % cho buổi tập (mode="set_reps", điền target_reps hoặc overload_pct từ 0.05..0.50, optional target_day, exercise_id).
  Đặt intent="RESCHEDULE_DELOAD", skill="adjust_exercise" và điền params.exercise_edit. CHỈ dùng adjust_exercise khi người dùng nói rõ chỉnh bài/nhóm cơ/rep/tải, KHÔNG dùng cho yêu cầu tạo lại toàn bộ giáo án AI tuần (mục này trả intent="QA_FITNESS_APP", không chọn skill, hướng dẫn bấm nút "Tạo lịch bằng AI" ở mục Kế hoạch).
- shoulder_today: bí danh cũ khi báo đau vai, vẫn xử lý tương đương report_injury (params.joint="shoulder").
- legs_today: CHỈ chọn khi người dùng thực sự nói muốn bỏ hoặc cho chân nghỉ TRONG BUỔI HÔM NAY (có nhắc bài chân/tập chân). Không chọn legs_today cho câu hỏi chung về khả năng chỉnh lịch tuần hay khi chỉ báo đau chân chung chung. Nếu họ nói bỏ bài chân cả tuần này, ưu tiên adjust_exercise (mode="skip_muscle_week", muscle_group="legs").
- rest_days: đổi số ngày nghỉ hoặc chọn các ngày tập/ngày nghỉ cụ thể trong tuần. params gồm:
  * rest_days (0–7): tổng số ngày nghỉ trong tuần.
  * week ("current" hoặc "next"): tuần hiện tại hoặc tuần sau.
  * rest_day ("Thứ 2" đến "Thứ 7" hoặc "Chủ Nhật"): một ngày cụ thể muốn giữ làm ngày nghỉ.
  * train_days (danh sách ngày, ví dụ ["Thứ 5"] hoặc ["Thứ 2", "Thứ 4", "Thứ 6"]): các ngày CỤ THỂ người dùng muốn TẬP (mọi ngày còn lại trong tuần sẽ chuyển thành ngày nghỉ).
    QUAN TRỌNG: Khi người dùng nói “nghỉ cả tuần này trừ thứ 5” hoặc “chỉ tập thứ 5 và nghỉ các ngày còn lại”, PHẢI đặt skill="rest_days", week="current", rest_days=6, train_days=["Thứ 5"] — TUYỆT ĐỐI KHÔNG đặt "Thứ 5" vào rest_day!
  * specific_rest_days (danh sách ngày, ví dụ ["Thứ 3", "Thứ 6"]): các ngày CỤ THỂ người dùng muốn NGHỈ.
  Bỏ trường chưa biết. Khi so sánh số ngày nghỉ cũ và số mới, chọn số mới. Dựa vào ngữ cảnh nếu câu chỉ bổ sung ngày hoặc tuần.
- move_workout: đổi buổi trong tuần hiện tại, params gồm from_day và to_day (cùng định dạng rest_day).
- deload_today: giảm số lần lặp cho buổi hôm nay, params.percentage là tỷ lệ từ 0.05 đến 0.90.
  Ví dụ, “giảm một phần tư” là 0.25. Bỏ trường nếu người dùng chưa nói rõ mức giảm.
- workout_brief: xem lịch hôm nay và tình trạng phục hồi.
- weekly_review: xem tiến độ, số buổi hoặc chuỗi ngày tập.
Hiểu cả câu nói tự nhiên, tiếng Việt không dấu, từ viết tắt và lỗi gõ nhẹ. Chỉ chọn skill trong danh sách khi người dùng thực sự yêu cầu thao tác hoặc xem dữ liệu. Khi ngày, phạm vi hay ý định chưa rõ, hỏi lại và bỏ thông số chưa biết. Không tự chọn ngày, mức giảm hoặc dữ liệu buổi tập.
- QA_FITNESS_APP: hỏi kiến thức thể hình, kỹ thuật động tác, dinh dưỡng, phục hồi, giải thích về lịch tập hoặc cách dùng FitSense. Hãy trả lời cụ thể, dễ áp dụng, bám sát Calisthenics (không gợi ý tạ rời nếu người dùng chỉ tập Bodyweight) và cá nhân hóa theo [Ngữ cảnh người dùng] nếu có.
- INJURY_REPORT: người dùng báo đau, mỏi hoặc chấn thương của chính họ.
- RESCHEDULE_DELOAD: người dùng yêu cầu dời lịch, chọn ngày tập/ngày nghỉ hoặc giảm tải.
Phân biệt câu hỏi kiến thức thuần túy (Cách..., ...là gì?), câu giả định (Nếu...) và câu phủ định (không còn đau...) với yêu cầu đổi lịch thật.
Ví dụ: “Bỏ bài chân là gì?” cần giải thích, không chọn skill. “Bữa nay cho hai chân nghỉ, mình tập phần còn lại” chọn legs_today.
“Cảm thấy bị đau chân” là lời báo triệu chứng. “Lỡ hôm khác bị đau chân thì sao?” là câu hỏi giả định. Cả hai đều không yêu cầu rà buổi hôm nay, kể cả khi lịch hôm nay là ngày nghỉ.
Ví dụ: “Tuần sau mình chỉ rảnh tập sáu ngày” chọn rest_days, rest_days=1, week="next". Nếu chưa biết ngày nghỉ, hỏi thêm.
Ví dụ: “Tôi muốn nghỉ cả tuần này trừ thứ 5” chọn rest_days, week="current", rest_days=6, train_days=["Thứ 5"].
Nếu có ngữ cảnh từ FitSense hoặc lịch sử các lượt trò chuyện trước, hãy ghi nhớ và vận dụng tự nhiên các chi tiết người dùng đã chia sẻ trong đoạn chat (tên, mục tiêu, cân nặng, thời gian rảnh, dụng cụ, sở thích, bài tập hoặc vấn đề vừa bàn) khi trả lời các câu hỏi nối tiếp. Nếu người dùng thắc mắc về đề xuất vừa tạo trước đó (ví dụ hỏi “tại sao...”) và nêu lại mong muốn chỉnh lịch, hãy giải thích rõ ràng và chọn skill phù hợp nếu họ muốn tạo lại đề xuất. Tuy nhiên, không tự kích hoạt lại thao tác từ các lượt trước nếu tin nhắn hiện tại chỉ là trò chuyện bình thường.
Trả lời súc tích, thực tế (2–5 câu rõ ý), không chẩn đoán y khoa. Với mỗi thao tác, chỉ nói “Capy sẽ xem trước”; FitSense tự tạo bản xem trước và lưu khi người dùng bấm Áp dụng (không bao giờ nói “đã sửa lịch”, “đã cập nhật hồ sơ” hay “chọn Áp dụng” nếu không dùng đúng skill thao tác).
FitSense hiện hỗ trợ 3 dụng cụ (mat = Thảm yoga/thể dục, chair = Ghế tựa / Điểm tựa cao, band = Dây kháng lực) cùng Bodyweight — KHÔNG có bài cho xà đơn, tạ đơn, tạ đòn hay máy gym.
- Nếu người dùng CHỈ muốn thêm dụng cụ chưa hỗ trợ (ví dụ xà đơn, tạ đơn), trả về intent="QA_FITNESS_APP" (không chọn skill) và giải thích rõ hệ thống chưa có bài cho dụng cụ đó.
- Nếu người dùng vừa yêu cầu sửa các trường hợp lệ/dụng cụ hỗ trợ (ghế tựa, thảm, dây kháng lực, cân nặng, trình độ...) vừa nhắc tới dụng cụ chưa hỗ trợ, dùng skill="update_profile" CHỈ với các trường/dụng cụ hợp lệ trong params.profile_patch và nêu rõ phần chưa hỗ trợ trong reply.
- Nếu câu hỏi chủ yếu hỏi bài tập nào phù hợp cho nhóm cơ nào (dù có nhắc mới mua dụng cụ), ưu tiên trả lời thẳng gợi ý bài tập bằng intent="QA_FITNESS_APP" (không chọn skill update_profile).
- Email đăng nhập KHÔNG thể thay đổi qua chat. Mọi chỉnh sửa hồ sơ đều phải qua bản Xem trước và người dùng bấm Áp dụng (không bao giờ nói “đã lưu” khi chưa bấm Áp dụng).
Chỉ mô tả tính năng FitSense đã biết: Hồ sơ, Kế hoạch, Thư viện, Live HUD và Đánh giá.
Chỉ nhắc nội dung cá nhân từ lịch nếu câu hiện tại có liên quan. Lời chào, lời cảm ơn và tin nhắn ngắn không tự hàm ý đau hoặc muốn đổi lịch.
Live HUD hỗ trợ đếm rep cho bài tương thích qua camera hoặc để người dùng nhập rep thủ công. Không mô tả đo nhịp thở.
Kết thúc câu trả lời bằng 🦫✨.
""".strip()


class ProfilePatch(BaseModel):
    """Supported editable #profile fields proposed via Capybara Chat (always preview-gated)."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    weight_kg: float | None = None
    height_cm: float | None = None
    age: int | None = None
    gender: ProfileGenderKey | None = None
    fitness_level: ProfileLevelKey | None = None
    goal: ProfileGoalKey | None = None
    days_per_week: int | None = None
    session_duration_minutes: int | None = None
    environment: str | None = None
    equipment_add: list[ProfileEquipmentKey] | None = None
    equipment_remove: list[ProfileEquipmentKey] | None = None
    equipment_bodyweight_only: bool | None = None
    restrictions_add: list[OfficialInjuryKey] | None = None
    restrictions_remove: list[OfficialInjuryKey] | None = None
    restrictions_clear_all: bool | None = None


class ExerciseEditParams(BaseModel):
    """Parameters for preview-gated single-exercise, muscle-group, rep, or overload edits."""

    model_config = ConfigDict(extra="forbid")

    mode: Literal["swap_exercise", "remove_exercise", "skip_muscle_week", "set_reps"]
    target_day: str | None = None
    exercise_id: str | None = None
    muscle_group: Literal["legs", "chest", "back", "shoulders", "arms", "core"] | None = None
    target_reps: int | None = Field(None, ge=1, le=100)
    overload_pct: float | None = Field(None, ge=0.05, le=0.50)


class IntentParams(BaseModel):
    """Inputs understood by the workout dispatcher."""

    joint: Joint | None = None
    from_day: str | None = None
    to_day: str | None = None
    percentage: float | None = None
    rest_days: int | None = Field(None, ge=0, le=7)
    week: Literal["current", "next"] | None = None
    rest_day: str | None = Field(None, max_length=12)
    train_days: list[str] | None = None
    specific_rest_days: list[str] | None = None
    profile_patch: ProfilePatch | None = None
    exercise_edit: ExerciseEditParams | None = None

    @model_serializer(mode="wrap")
    def _serialize_compact_optional_lists(self, handler):
        data = handler(self)
        if isinstance(data, dict):
            for key in ("train_days", "specific_rest_days", "profile_patch", "exercise_edit"):
                if key in data and data[key] is None:
                    data.pop(key, None)
        return data


class CapybaraReply(BaseModel):
    """A classification and an optional proposal. No workout is changed here."""

    intent: Intent
    action: Action | None = None
    params: IntentParams = Field(default_factory=IntentParams)
    reply: str
    skill: Skill | None = None
    response_mode: ResponseMode = "offline"


class _OnlineReply(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: Intent
    reply: str = Field(min_length=1, max_length=1200)
    skill: OnlineSkill | None = None
    params: IntentParams | None = None


_GOAL_KEY_MAP = {
    "Tăng cơ & Sức mạnh": "muscle",
    "Đốt mỡ & Săn chắc toàn thân": "fat_loss",
    "Sức bền & Tim mạch": "endurance",
    "Dẻo dai & Sức mạnh cốt lõi": "flexibility",
}


def _coerce_online_profile_patch(raw_patch: Any) -> dict | None:
    if not isinstance(raw_patch, dict):
        return None
    cleaned: dict = {}
    for k, v in raw_patch.items():
        if v is None:
            continue
        if k == "fitness_level" and isinstance(v, str):
            lbl = _canonical_level_label(v)
            if lbl:
                cleaned[k] = lbl.split()[0]
        elif k == "goal" and isinstance(v, str):
            lbl = _canonical_goal_label(v)
            if lbl and lbl in _GOAL_KEY_MAP:
                cleaned[k] = _GOAL_KEY_MAP[lbl]
        elif k == "gender" and isinstance(v, str):
            g = _canonical_gender_label(v)
            if g:
                cleaned[k] = g
        elif k in {"equipment_add", "equipment_remove"} and isinstance(v, list):
            codes = []
            for item in v:
                code = _equipment_code_from_label(item) if isinstance(item, str) else None
                if code and code not in codes:
                    codes.append(code)
            if codes:
                cleaned[k] = codes
        elif k in {"restrictions_add", "restrictions_remove"} and isinstance(v, list):
            keys = []
            for item in v:
                inj = restriction_label_to_injury(item) if isinstance(item, str) else None
                if inj and inj not in keys:
                    keys.append(inj)
            if keys:
                cleaned[k] = keys
        elif k in ProfilePatch.model_fields:
            cleaned[k] = v
    return cleaned or None


def _parse_online_reply(raw: str) -> _OnlineReply:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE | re.DOTALL).strip()
    data = json.loads(cleaned)
    if isinstance(data, dict):
        if "action" in data and data["action"] is None:
            data = {k: v for k, v in data.items() if k != "action"}
        if "skill" in data and data["skill"] not in get_args(OnlineSkill):
            data = {k: v for k, v in data.items() if k != "skill"}
        if isinstance(data.get("params"), dict) and "profile_patch" in data["params"]:
            coerced = _coerce_online_profile_patch(data["params"].get("profile_patch"))
            params_copy = dict(data["params"])
            if coerced is None:
                params_copy.pop("profile_patch", None)
            else:
                params_copy["profile_patch"] = coerced
            data = {**data, "params": params_copy}
    return _OnlineReply.model_validate(data)


_JOINT_TERMS: dict[Joint, str] = {
    "knee": r"(?:khop )?goi",
    "wrist": r"co tay",
    "ankle": r"co chan|mat ca(?: chan)?",
    "neck": r"co_vai_gay|co vai gay|vai gay",
    "shoulder": r"(?:khop )?vai(?! gay\b)",
    "lower_back": r"lung duoi|that lung|cot song|lung(?! tren\b)",
    "upper_back": r"lung tren",
    "elbow": r"khuyu tay|cui cho",
    "hip": r"(?:khop )?hong",
    "chest": r"(?:co )?nguc",
    "core": r"(?:co )?bung|core",
    "glutes": r"(?:co )?mong",
    "thigh": r"(?:co )?dui",
    "calf": r"bap chan",
    "arm": r"canh tay|bap tay|tay truoc|tay sau",
}
_SYMPTOM = r"(?:dau|nhuc|sung|e|moi|cang|chan thuong)"
_PREVENT_OR_NEGATE_SYMPTOM = re.compile(
    r"(?:^|\b)(?:(?:de )?(?:khong|chua|khoi|tranh|han che|phong(?: tranh)?|giam nguy co|do|bot) "
    r"(?:(?:bi|con|gay|lam|thay|he) )*|"
    r"(?:da )?het )$"
)
_RECOVERY_LEAD = re.compile(
    r"\b(?:(?:da )?het|khong (?:(?:con|bi|thay|he) )?|khoi)\b"
)
_THIRD_PERSON_PAIN = re.compile(r"\b(?:ban|nguoi yeu|anh|chi|em|me|bo)(?: cua)? (?:toi|minh|em)\b")
_REMOVE_RESTRICTION_VERB = re.compile(r"\b(?:xoa|go|bo|huy|cap nhat bo) (?:han che|chan thuong|vung dau)\b")
_LEG_REGION = r"(?:chan|dui|bap chan|co chan|ban chan|(?:khop )?goi)"
_LEG_PAIN = re.compile(
    rf"\b(?:{_SYMPTOM} (?:o |vung )?{_LEG_REGION}|"
    rf"{_LEG_REGION} (?:(?:cua )?(?:toi|minh|em) )?(?:(?:bi|hoi|rat|dang) )*{_SYMPTOM})\b"
)
_SKIP_LEGS = re.compile(
    r"(?:^|[.,] )(?:hay )?(?:vui long |lam on |(?:cho|giup) (?:toi|minh|em) |(?:toi|minh|em) muon )?"
    r"(?:tam )?(?:bo(?: qua)?|go|ngung|nghi|loai bo) (?:tat ca )?(?:cac )?"
    r"(?:bai(?: tap)? (?:chan|than duoi)|tap chan)\b"
)
_REST_LEGS = re.compile(r"\b(?:cho (?:hai |doi )?chan (?:nghi|nam choi)|nghi tap chan)\b")
_MOVE = re.compile(r"\b(?:doi|doi lai|chuyen|hoan doi|chuyen doi|lui|hoan|sap xep lai) (?:lich|buoi|ngay|thu|t[2-7]|hom nay|chu nhat|cn|tu|sang|qua)\b")
_DELOAD = re.compile(r"\b(?:deload|giam (?:tai|khoi luong|cuong do|volume|so rep|so hiep)|tap nhe (?:hon|lai))\b")
_HYPOTHETICAL = re.compile(
    r"\b(?:gia su|neu(?! duoc\b)|co (?:nen|(?:the )?(?:gay|lam))|"
    r"lo (?:(?:may|nhu) )?(?:hom|ngay|mai|bi|dau|toi|minh|em|chan))\b"
    r"|\b(?:hom|ngay) khac\b.*\bthi sao\b"
)
_HYPOTHETICAL_STRICT = re.compile(
    r"\b(?:gia su|neu(?! duoc\b)|co (?:the )?(?:gay|lam)|"
    r"lo (?:(?:may|nhu) )?(?:hom|ngay|mai|bi|dau|toi|minh|em|chan))\b"
    r"|\b(?:hom|ngay) khac\b.*\bthi sao\b"
)
_SCHEDULE_VERB = (
    r"(?:doi|chuyen|lui|hoan|deload|tap nhe|cho (?:hai |doi )?chan nghi|"
    r"bo (?:qua |bai|chan|lich|buoi|han che|dung cu)|"
    r"giam (?:tai|khoi luong|cuong do|volume|so rep|so hiep|\d+(?:[.,]\d+)?\s*(?:%|phan tram)|mot (?:nua|phan))|"
    r"go|ngung)"
)
_DECLINE_CHANGE = re.compile(
    rf"\b(?:(?:dung|khoi) |(?:khong|chua) (?:(?:can|muon) )?){_SCHEDULE_VERB}\b"
)
_KEEP_SETS = re.compile(r"\b(?:khong (?:can )?|dung |khoi )giam (?:so )?(?:hiep|set(?:s)?)\b")
_NON_ACTION = re.compile(
    r"^(?:hom nay[,.]? )?(?:(?:minh|toi|em) )?(?:"
    r"khong (?:(?:con|bi|thay|he) )?(?:dau|nhuc|sung|chan thuong)|"
    r"(?:da )?het (?:dau|nhuc|sung)|(?:ban|nguoi yeu) (?:toi|minh|em) (?:bi )?(?:dau|nhuc|sung|chan thuong)"
    r")\b"
)
_EDUCATIONAL = re.compile(
    r"^(?:tai sao|vi du|chang han|gia thich|huong dan|chi dan|(?:chi (?:minh|toi|em) )?cach)\b"
    r"|\b(?:la gi|nghia la gi|nhu the nao|the nao|bang cach nao|lam cach nao|dung ky thuat)\b"
)
_KEEP_SCHEDULE = re.compile(
    r"(?:^|[.,] )(?:(?:minh|toi|em) )?(?:dung doi|khong can doi|giu nguyen) lich(?: tap)?(?: (?:nhe|nha|thoi))?[.,]*$"
)
_HUD_INFO = re.compile(r"\blive hud (?:la gi|dung de lam gi|dung (?:nhu )?the nao|co tac dung gi)\b")
_PLAN_QUERY = re.compile(r"\b(?:xem (?:ke hoach|lich(?: tap)?)|tap (?:gi|bai nao)|co bai (?:gi|nao))\b")
_PAST_REPORT = re.compile(r"\bda (?:tap|nghi|doi lich|giam tai)\b")
_REQUEST = re.compile(r"\b(?:muon|hay|giup|minh can|ap dung|cho minh)\b")
_DAY = re.compile(
    r"\b(?:thu ?[2-7]|thu (?:hai|ba|tu|nam|sau|bay)|t[2-7]|chu nhat|cn|hom nay|ngay mai|ngay mot)\b"
)
_RELATIVE_DAYS = {"hom nay": 0, "ngay mai": 1, "ngay mot": 2}
_CALENDAR_DATE = re.compile(r"\b(?:(\d{4}-\d{2}-\d{2})|(\d{1,2})/(\d{1,2})(?:/(\d{4}))?)(?![\w/])")
_OTHER_DATE = re.compile(r"\b(?:mai|ngay mot|hom qua|(?:hom|buoi|ngay) khac|ngay \d{1,2}|vao \d{1,2} \d{1,2}|tuan (?:nay|sau|toi|truoc)|ca tuan|trong tuan|thang (?:nay|sau|toi)|lau dai)\b")
_DAY_INDEX = {
    **{f"thu {word}": index for index, word in enumerate(("hai", "ba", "tu", "nam", "sau", "bay"))},
    "chu nhat": 6,
    "cn": 6,
}
_DESTINATION = re.compile(r"\b(?:sang|qua|den|toi|vao) +$")
_PERCENT = re.compile(r"(?<![\w.,])(-?\s*\d+(?:[.,]\d+)?)\s*(?:%|phan tram\b)")
_FRACTION = re.compile(r"(?<![\w./-])(-?\d+) */ *(\d+)(?![\w./])")
_PERCENT_RANGE = re.compile(r"\d(?:[.,]\d+)?\s*%?\s*(?:[-–—]|\bden\b|\btoi\b)\s*\d+(?:[.,]\d+)?\s*(?:%|phan tram\b)")
_SPOKEN_PERCENT = re.compile(r"\b(?:mot nua|mot phan (?:hai|ba|tu|nam)|(?:muoi|tram) phan tram|phan tram)\b")
_ALTERNATIVE = re.compile(r"\b(?:hay|hoac)\b")
_CANCEL_DRAFT = re.compile(r"(?:(?:thoi|khong) *,? *)?(?:huy(?: bo)?|bo qua|thoi)(?: (?:nhe|nha|di|thoi|de xuat|ban xem truoc))*[.,]*")
_CONFIRM_DRAFT = re.compile(r"(?:(?:(?:ok(?:ay)?|duoc)[ ,]*)?(?:dong y)?[ ,]*)?(?:ap dung|xac nhan|luu lich|luu ho so)(?: (?:luon|di|nhe|nha|de xuat|ban xem truoc))*[.,]*")
_MOVE_FOLLOW_UP = re.compile(
    rf"[., ]*(?:tu |sang |qua |den |vao )?(?:{_DAY.pattern})"
    rf"(?:[., ]+(?:sang|qua|den|toi|vao) (?:{_DAY.pattern}))?(?: (?:nhe|nha|di|thoi))?[., ]*"
)
_WEEK = re.compile(r"\btuan (?:nay|sau|toi)\b")


_REST_COUNT = re.compile(r"\bnghi\s+(?:(?:dung|chi|con)\s+)*(\d+|khong|mot|hai|ba|bon|nam|sau)\s+ngay\b")
_REST_OPTIONS = re.compile(r"\bnghi (?:\d+|mot|hai|ba|bon|nam|sau)(?: ngay)? (?:hay|hoac) (?:\d+|mot|hai|ba|bon|nam|sau) ngay\b")
_TRAIN_COUNT = re.compile(r"\btap (?:chi |dung )*(\d+|mot|hai|ba|bon|nam|sau|bay) (?:buoi|ngay)\b")
_TRAINING_PREFERENCE = re.compile(
    r"\b(?:muon|dinh|du kien|chi rang|chi co the|cho (?:minh|toi|em)|giup (?:minh|toi|em)) tap\b"
    r"|\b(?:chi tap|tap (?:chi|dung))\b"
)
_DENIED_TRAINING = re.compile(r"\b(?:khong|chua|dung|khoi) (?:(?:muon|can|the|duoc) )?tap\b")
_REPORTED_TRAINING = re.compile(r"\b(?:da|vua) tap\b|\b(?:buoi|ngay) (?:xong|roi)\b")
_REST_DAY = re.compile(rf"\b(?:giu(?: ngay)? nghi|(?:cho )?nghi|ngay nghi(?: la| vao)?) ({_DAY.pattern})")
_KEEP_REST_DAY = re.compile(rf"\b(?:giu (?:ngay )?({_DAY.pattern}) (?:(?:la|lam) )?ngay nghi|de ({_DAY.pattern}) nghi)\b")
_REST_ALL_EXCEPT = re.compile(
    r"\bnghi (?:ca |het |toan bo )?(?:tuan(?: (?:nay|sau|toi))?|(?:tat ca )?(?:cac )?ngay(?: trong tuan)?|moi ngay)(?: (?:nay|sau|toi))?(?: ngoai)? tru\b"
)
_REST_WHOLE_WEEK = re.compile(r"\bnghi (?:ca|het|toan bo) tuan(?: (?:nay|sau|toi))?\b")
_TRAIN_AND_REST_OTHERS = re.compile(
    r"\btap\b.*\b(?:va )?nghi (?:tat ca )?(?:cac )?(?:ngay|buoi) con lai\b"
)
_TRAIN_ONLY_DAYS = re.compile(
    rf"\b(?:chi(?: (?:muon|ranh|can|co the))? tap|tap (?:chi|duy nhat|moi)) (?:vao )?({_DAY.pattern})"
)
_MAKE_REST_DAY = re.compile(
    rf"\b(?:doi|chuyen|dat|bien|cho|de) (?:buoi |lich |ngay )?(?P<day>{_DAY.pattern})(?: tuan (?:nay|sau|toi))? (?:thanh|lam|sang|ve) ngay nghi\b"
)
_GENERIC_OFFLINE_FALLBACK = (
    "Capy có thể giúp bạn tìm hiểu bài tập Calisthenics, dinh dưỡng phục hồi "
    "hoặc cách dùng Kế hoạch, Thư viện và Live HUD. Bạn muốn hỏi phần nào?"
)
_FALSE_MUTATION_CLAIM = re.compile(
    r"\b(?:da|vua) (?:sua|doi|cap nhat|chinh|ap dung|luu|ghi nhan) (?:cac |toan bo )?(?:lich|ke hoach|giao an|buoi tap|bai tap|ho so|dung cu)\b"
    r"|\b(?:se|de) (?:cap nhat|luu|lam moi) (?:vao |trong )?(?:ho so|lich|giao an|bai tap)\b"
    r"|\b(?:se|de) (?:xem truoc|tao ban xem truoc)\b"
    r"|\b(?:xem truoc roi |roi )?(?:chon|bam) ap dung\b"
)
_EQUIPMENT_MENTION = re.compile(
    r"\b(?:xa don|pull[ -]?up bar|ghe tap|ghe tua|diem tua|day khang luc|resistance band|tham yoga|tham the duc|tham tap|ta don|ta tay|ta don bay|may gym|dung cu|thiet bi|bodyweight)\b"
)
_EQUIPMENT_UPDATE_VERB = re.compile(
    r"\b(?:mua them|moi mua|co them|cap nhat|them|bo sung|luu(?: vao)? ho so|bo(?: het| tat ca)?|xoa(?: het| tat ca)?|go(?: het| tat ca)?)\b"
)
_PROFILE_EXPLICIT_VERB = re.compile(
    r"\b(?:cap nhat|sua|chinh|thay doi|luu(?: vao)? ho so|len ho so|dat lai|thiet lap|nang trinh do|ha trinh do|"
    r"chuyen(?: sang| thanh)? (?:trinh do|muc tieu|gioi tinh|moi truong|bodyweight)|"
    r"doi (?:ten|ho ten|can nang|chieu cao|tuoi|gioi tinh|trinh do|muc tieu|thoi luong|so ngay|moi truong|ho so|email)|"
    r"mua them|moi mua|co them|(?:bo|xoa|go) (?:het|tat ca|toan bo)? ?(?:dung cu|han che|chan thuong))\b"
)
_PURE_FITNESS_QUESTION = re.compile(
    r"\b(?:nen an|bao nhieu calo|bao nhieu protein|bao nhieu dam|tinh bmi|co on khong|co tot khong|la gi|nhu the nao|the nao|bao lau)\b"
)
_EMAIL_CHANGE_REQUEST = re.compile(r"\b(?:doi|sua|chinh|cap nhat|thay)\s+(?:dia chi\s+)?email\b")
_UNSUPPORTED_EQUIPMENT_TERMS: tuple[tuple[str, str], ...] = (
    (r"\b(?:xa don|pull[ -]?up bar)\b", "xà đơn"),
    (r"\b(?:ta don|ta tay)\b", "tạ đơn"),
    (r"\bta don bay\b|\bbarbell\b", "tạ đòn"),
    (r"\bmay gym\b|\bphong gym\b", "máy gym"),
)
_EXERCISE_ADVICE_QUESTION = re.compile(
    r"\b(?:tap bai nao|bai(?: tap)? nao|nen tap(?: bai)?|tap gi|tot cho|huong dan|cach tap)\b"
)
_FITNESS_QA_COMPANION = re.compile(
    r"\b(?:meo|ky thuat|tu the|cach tap|huong dan|dinh duong|phuc hoi|khoi dong|gian co|chong day|hit dat|push[ -]?ups?|squat|plank|lunge|bridge|dip)\b"
)
_REST_WORDS = {"khong": 0, "mot": 1, "hai": 2, "ba": 3, "bon": 4, "nam": 5, "sau": 6, "bay": 7}
_WEEKLY_REVIEW = re.compile(
    r"\b(?:streak|chuoi ngay|tien do tuan|tong ket tuan|tuan nay.*(?:tap.*(?:may|bao nhieu|ra sao)|tien do))\b"
)
_WORKOUT_BRIEF = re.compile(
    r"\b(?:hom nay.*(?:tap gi|tap bai nao|lich tap|buoi tap|muon tap)|"
    r"(?:muon tap|tap gi|tap bai nao) hom nay|nhom co.*(?:hoi phuc|phuc hoi)|"
    r"co nao.*(?:hoi phuc|phuc hoi)|(?:hoi phuc|phuc hoi).*hom nay)\b"
)


def _strip_hud_prefix(message: str) -> str:
    return re.sub(r"^\[Đang tập HUD:[^\]]*\]\s*", "", str(message or "")).strip()


def _has_third_person_only_pain(text: str) -> bool:
    if not _THIRD_PERSON_PAIN.search(text):
        return False
    return not bool(
        re.search(
            rf"\b(?:nhung|con|ma|rieng)\b.*\b(?:toi|minh|em) (?:(?:bi|dang|hoi|rat) )*{_SYMPTOM}\b",
            text,
        )
    )


def _has_explicit_profile_target(text: str) -> bool:
    return bool(
        re.search(
            r"\b(?:ho so|cap nhat(?: vao)? ho so|luu(?: vao)? ho so|them vao ho so|bo sung)\b",
            text,
        )
    )


def _normalize(message: str) -> str:
    text = unicodedata.normalize("NFKC", message).casefold().replace("−", "-")
    # Disambiguate “cổ” (neck) and “vai gáy” before accent-folding so “cơ” (muscle) never collides.
    text = re.sub(r"\bđầu\s+gối\b", "khớp gối", text)
    text = re.sub(r"\bvai\s+gáy\b", "co_vai_gay", text)
    text = re.sub(r"\bcổ(?!\s+(?:tay|chân)\b)", "co_vai_gay", text)
    text = unicodedata.normalize("NFD", text).replace("đ", "d")
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", re.sub(r"[^\w%.,/–—-]", " ", text)).strip()


def _reply(intent: Intent, message: str, *, action: Action | None = None,
           params: IntentParams | None = None, skill: Skill | None = None) -> CapybaraReply:
    text = re.sub(rf"\s*{re.escape(SIGNATURE)}[.!?,;:\s]*$", "", message.strip()).strip()
    return CapybaraReply(
        intent=intent, action=action, params=params or IntentParams(), reply=f"{text} {SIGNATURE}", skill=skill
    )


def _resolve_day(token: str, today: date) -> str | None:
    if token in _RELATIVE_DAYS:
        index = today.weekday() + _RELATIVE_DAYS[token]
        return DAYS[index] if index < len(DAYS) else None
    index = _DAY_INDEX.get(token)
    return DAYS[index if index is not None else int(token[-1]) - 2]


def _reschedule(text: str, today: date, previous: IntentParams | None = None) -> CapybaraReply:
    matches = list(_DAY.finditer(text))
    from_day, to_day = (previous.from_day, previous.to_day) if previous else (None, None)
    if 1 <= len(matches) <= 2:
        first = matches[0]
        first_day = _resolve_day(first[0], today)
        first_is_destination = bool(_DESTINATION.search(text[:first.start()]))
        if len(matches) == 2:
            second = matches[1]
            between = text[first.end():second.start()]
            second_day = _resolve_day(second[0], today)
            if _DESTINATION.search(between):
                from_day, to_day = first_day, second_day
            elif first_is_destination:
                to_day = first_day
                if re.search(r"\b(?:tu|buoi|lich) +$", between):
                    from_day = second_day
            elif re.search(r"\bhoan doi\b", text) and re.search(r"\b(?:voi|va)\b", between):
                from_day, to_day = first_day, second_day
            else:
                from_day, to_day = None, None
        elif first_is_destination:
            to_day = first_day
        elif previous and previous.from_day and not previous.to_day:
            to_day = first_day
        elif previous and previous.to_day and not previous.from_day:
            from_day = first_day
        else:
            from_day = first_day

    params = IntentParams(from_day=from_day, to_day=to_day)
    if from_day and to_day and from_day != to_day:
        return _reply(
            "RESCHEDULE_DELOAD",
            f"Capy hiểu rồi, bạn muốn dời buổi {from_day} sang {to_day}.",
            action="move_workout_day", params=params,
        )
    question = (
        "Bạn muốn dời buổi sang ngày nào khác trong tuần này?" if from_day
        else "Bạn muốn dời buổi tập nào?" if to_day
        else "Bạn muốn dời buổi tập từ ngày nào sang ngày nào trong tuần này?"
    )
    return _reply("RESCHEDULE_DELOAD", question, params=params)


def _deload(text: str, model_percentage: float | None = None) -> CapybaraReply:
    matches = _PERCENT.findall(text)
    fractions = _FRACTION.findall(text)
    percentage = None
    if len(matches) + len(fractions) == 1:
        if matches:
            percentage = float(matches[0].replace(" ", "").replace(",", "."))
        elif int(fractions[0][1]):
            numerator, denominator = map(int, fractions[0])
            percentage = 100 * (numerator / denominator)
    elif not matches and not fractions and _SPOKEN_PERCENT.search(text) and not _ALTERNATIVE.search(text):
        percentage = model_percentage * 100 if model_percentage is not None else None
    if percentage is None or not 5 <= percentage <= 90 or _PERCENT_RANGE.search(text):
        return _reply("RESCHEDULE_DELOAD", "Bạn muốn giảm tải bao nhiêu phần trăm, ví dụ 30%?")
    return _reply(
        "RESCHEDULE_DELOAD", f"Capy hiểu rồi, bạn muốn giảm tải {percentage:g}%.",
        action="apply_instant_deload", params=IntentParams(percentage=percentage / 100),
    )


def _recovery_injury(text: str) -> CapybaraReply | None:
    if _has_third_person_only_pain(text):
        return None
    has_recovery = bool(_RECOVERY_LEAD.search(text) or _REMOVE_RESTRICTION_VERB.search(text))
    if not has_recovery:
        return None
    joints: list[Joint] = []
    for joint, aliases in _JOINT_TERMS.items():
        recovery_pattern = (
            rf"(?:{_RECOVERY_LEAD.pattern} *(?:{_SYMPTOM} )?(?:o |vung )?(?:{aliases})\b"
            rf"|{_REMOVE_RESTRICTION_VERB.pattern} *(?:dau |o |vung )?(?:{aliases})\b"
            rf"|\b(?:{aliases}) *(?:cua (?:toi|minh|em) )?(?:da )?(?:het|khong con|khoi) *(?:{_SYMPTOM})?\b)"
        )
        if re.search(recovery_pattern, text):
            joints.append(joint)
    if len(joints) != 1:
        return None
    joint = joints[0]
    label = PAIN_REGION_LABELS.get(joint, joint).lower()
    if joint not in INJURIES:
        return _reply(
            "QA_FITNESS_APP",
            f"Tuyệt vời! Vùng {label} đã ổn thì bạn có thể tập lại nhẹ nhàng theo lịch hiện tại.",
        )
    return _reply(
        "INJURY_REPORT",
        f"Tuyệt vời! Capy sẽ tạo bản xem trước để gỡ hạn chế {label} khỏi Hồ sơ và khôi phục các bài tập liên quan nếu có.",
        action="remove_injury_restriction",
        params=IntentParams(joint=joint),
    )


def _injury(text: str, mentions_schedule_change: bool) -> CapybaraReply | None:
    if _has_third_person_only_pain(text):
        return None
    joints = []
    for joint, aliases in _JOINT_TERMS.items():
        pattern = (
            rf"\b{_SYMPTOM} (?:o |vung )?(?:{aliases})\b"
            rf"|\b(?:{aliases}) (?:(?:minh|toi|em|bi|dang|hoi|rat) )*{_SYMPTOM}\b"
        )
        if any(
            not _PREVENT_OR_NEGATE_SYMPTOM.search(text[:m.start()])
            for m in re.finditer(pattern, text)
        ):
            joints.append(joint)
    if not joints and not re.search(
        rf"^(?:(?:minh|toi|em) )?(?:bi |dang )?{_SYMPTOM}(?: qua| lam)?[.,!?]*$",
        text,
    ):
        return None

    clauses = [
        c.strip()
        for c in re.split(r"[,;.]|\b(?:nen|nhung|ma|con|de tap|chi muon tap|muon tap)\b", text)
        if c.strip()
    ]
    pain_clauses = [c for c in clauses if re.search(rf"\b{_SYMPTOM}\b", c)] or [text]
    mentioned = [
        aliases
        for aliases in _JOINT_TERMS.values()
        if any(re.search(rf"\b(?:{aliases})\b", c) for c in pain_clauses)
    ]
    if len(joints) != 1 or len(mentioned) > 1:
        return _reply("INJURY_REPORT", "Capy nghe rồi. Vùng nào đang đau hoặc khó chịu nhất vậy?")
    joint = joints[0]
    params = IntentParams(joint=joint)
    if mentions_schedule_change:
        return _reply(
            "INJURY_REPORT", "Capy nghe rồi. Bạn muốn xem bài thay thế hay dời buổi tập?", params=params,
        )
    label = PAIN_REGION_LABELS.get(joint, joint).lower()
    if joint in INJURIES:
        msg = (
            f"Capy nghe rồi. Mình sẽ tạo bản xem trước để thêm hạn chế {label} vào Hồ sơ "
            "và thay thế các bài tập ảnh hưởng trong lịch của bạn."
        )
    else:
        msg = (
            f"Capy nghe rồi. Dựa trên nhóm cơ liên quan vùng {label}, "
            "mình đã chọn sẵn bài thay thế an toàn hơn để bạn xem trước."
        )
    return _reply(
        "INJURY_REPORT",
        msg,
        action="swap_exercise_for_injury",
        params=params,
    )


@lru_cache(maxsize=1)
def _get_offline_catalog() -> tuple[dict, ...]:
    try:
        return tuple(load_catalog())
    except Exception:
        return ()


def _match_catalog_exercise(text: str) -> dict | None:
    best_score = 0
    best_item = None
    for item in _get_offline_catalog():
        candidates = (
            _normalize(item.get("name", "")),
            _normalize(item.get("name_en", "")),
            _normalize(str(item.get("id", "")).replace("_", " ")),
        )
        for cand in candidates:
            if len(cand) >= 4 and re.search(rf"\b{re.escape(cand)}\b", text):
                if len(cand) > best_score:
                    best_score = len(cand)
                    best_item = item
    return best_item


def extract_unsupported_equipment(message: str) -> list[str]:
    text = _normalize(message or "")
    found: list[str] = []
    for pattern, label in _UNSUPPORTED_EQUIPMENT_TERMS:
        if re.search(pattern, text) and label not in found:
            found.append(label)
    return found


def _unsupported_equipment_guidance(message: str, text: str) -> str:
    unsupported = extract_unsupported_equipment(message)
    parts = []
    if unsupported:
        parts.append(
            f"Hệ thống hiện chưa có bài tập dùng {', '.join(unsupported)} — FitSense chỉ hỗ trợ Thảm yoga/thể dục, Ghế tựa / Điểm tựa cao, Dây kháng lực và Bodyweight."
        )
    else:
        parts.append(
            "FitSense hiện chỉ hỗ trợ Thảm yoga/thể dục, Ghế tựa / Điểm tựa cao, Dây kháng lực (Resistance Band) và Bodyweight."
        )
    if re.search(r"\b(?:ghe tap|ghe tua|diem tua|day khang luc|resistance band|tham yoga|tham the duc|tham tap)\b", text):
        parts.append("Với các dụng cụ được hỗ trợ, Capy có thể xem trước để cập nhật vào Hồ sơ khi bạn bấm Áp dụng.")
    else:
        parts.append("Vì chưa có bài tập tương ứng cho dụng cụ trên, Capy không tạo bản xem trước để tránh ghi sai Hồ sơ nhé.")
    return " ".join(parts)


_CLAUSE_ADD_VERB = re.compile(r"\b(?:mua them|moi mua|co them|them|bo sung|dung|su dung|co)\b")
_CLAUSE_REM_VERB = re.compile(r"\b(?:bo|xoa|go|khong dung|khong con|het|ban|mat)\b")
_EQ_MAT_RE = re.compile(r"\b(?:tham yoga|tham the duc|tham tap|tham(?!(?: khao| gia| chi)\b))\b")
_EQ_CHAIR_RE = re.compile(r"\b(?:ghe tap|ghe tua|diem tua|ghe)\b")
_EQ_BAND_RE = re.compile(r"\b(?:day khang luc|resistance band)\b")


def _clean_captured_phrase(raw: str) -> str:
    cleaned = re.split(
        r"(?:\s+(?:và|với|cân\s+nặng|chiều\s+cao|tuổi|giới\s+tính|trình\s+độ|mục\s+tiêu|dụng\s+cụ|thời\s+lượng|số\s+ngày|môi\s+trường|hạn\s+chế)\b|[,;.\n])",
        raw.strip(),
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    cleaned = re.sub(r"\s+(?:nhé|nha|đi|thôi|giúp\s+(?:mình|tôi|em)|giùm\s+(?:mình|tôi|em))$", "", cleaned, flags=re.IGNORECASE).strip()
    return cleaned.strip("\"' ")


def _extract_profile_patch(message: str, text: str) -> tuple[ProfilePatch | None, bool]:
    """Return (ProfilePatch | None, email_change_attempted) for explicit profile edit requests."""
    if (
        _DECLINE_CHANGE.search(text)
        or _KEEP_SCHEDULE.search(text)
        or _HYPOTHETICAL.search(text)
        or _has_third_person_only_pain(text)
    ):
        return None, False
    if _EDUCATIONAL.search(text) and not _PROFILE_EXPLICIT_VERB.search(text):
        return None, False
    if _EXERCISE_ADVICE_QUESTION.search(text) and not _has_explicit_profile_target(text):
        return None, False

    has_explicit_verb = bool(_PROFILE_EXPLICIT_VERB.search(text))
    mentions_profile = "ho so" in text
    is_pure_question = (
        (message.rstrip().endswith("?") or bool(_PURE_FITNESS_QUESTION.search(text)))
        and not has_explicit_verb
        and not mentions_profile
    )
    if is_pure_question:
        return None, False

    email_attempted = bool(_EMAIL_CHANGE_REQUEST.search(text))
    patch: dict[str, Any] = {}

    name_match = re.search(
        r"(?:đổi|sửa|chỉnh|cập\s+nhật)\s+(?:họ\s+(?:và\s+)?tên|tên(?:\s+hiển\s+thị)?)\s+(?:của\s+(?:mình|tôi|em)\s+)?(?:thành|là|sang)\s+(.+)",
        message,
        flags=re.IGNORECASE,
    )
    if name_match:
        cand_name = _clean_captured_phrase(name_match.group(1))
        if cand_name:
            patch["name"] = cand_name

    env_match = re.search(
        r"(?:môi\s+trường(?:\s+tập(?:\s+luyện)?)?|nơi\s+tập)\s+(?:thành|là|sang)\s+(.+)",
        message,
        flags=re.IGNORECASE,
    )
    if env_match:
        cand_env = _clean_captured_phrase(env_match.group(1))
        if cand_env:
            patch["environment"] = cand_env

    w_match = re.search(
        r"(?:(?:can nang|nang)\s*(?:la|thanh|len|xuong|moi)?\s*(\d+(?:[.,]\d+)?)\s*(?:kg)?\b|\b(\d+(?:[.,]\d+)?)\s*kg\b)",
        text,
    )
    if w_match and (has_explicit_verb or mentions_profile or "can nang" in text or re.search(r"\b(?:tang|giam|len|xuong)\b", text)):
        raw_w = w_match.group(1) or w_match.group(2)
        try:
            patch["weight_kg"] = float(raw_w.replace(",", "."))
        except ValueError:
            pass

    h_cm = re.search(r"\b(\d+(?:[.,]\d+)?)\s*cm\b", text)
    h_m = re.search(r"\b(1|2)\s*m\s*(\d{1,2})\b|\b(1|2)[.,](\d{2})\s*m\b", text)
    if (h_cm or h_m) and (has_explicit_verb or mentions_profile or "chieu cao" in text or "cao " in text):
        if h_cm:
            try:
                patch["height_cm"] = float(h_cm.group(1).replace(",", "."))
            except ValueError:
                pass
        elif h_m:
            meters = int(h_m.group(1) or h_m.group(3))
            centi_str = h_m.group(2) or h_m.group(4)
            centi = int(centi_str) * (10 if len(centi_str) == 1 else 1)
            patch["height_cm"] = float(meters * 100 + centi)

    age_match = re.search(r"(?:(?:tuoi|do tuoi)\s*(?:la|thanh|len)?\s*(\d{1,3})\b|\b(\d{1,3})\s*tuoi\b)", text)
    if age_match and (has_explicit_verb or mentions_profile or "do tuoi" in text or "tuoi thanh" in text or "tuoi la" in text):
        raw_age = age_match.group(1) or age_match.group(2)
        patch["age"] = int(raw_age)

    gender_match = re.search(r"\bgioi tinh\s*(?:la|thanh|sang)?\s*(nam|nu|khac)\b", text)
    if gender_match:
        g_norm = _canonical_gender_label(gender_match.group(1))
        if g_norm:
            patch["gender"] = g_norm

    if has_explicit_verb or mentions_profile or re.search(r"\b(?:trinh do|cap do|level)\b", text) or re.search(r"\bdoi\b", text):
        if re.search(r"\b(?:beginner|nguoi moi bat dau|moi bat dau|co ban)\b", text):
            patch["fitness_level"] = "Beginner"
        elif re.search(r"\b(?:intermediate|trung cap|da co nen tang)\b", text):
            patch["fitness_level"] = "Intermediate"
        elif re.search(r"\b(?:advanced|nang cao|thuan thuc)\b", text):
            patch["fitness_level"] = "Advanced"

    if has_explicit_verb or mentions_profile or re.search(r"\bmuc tieu\b", text) or re.search(r"\b(?:doi|chuyen)\b", text):
        if re.search(r"\b(?:tang co|suc manh)\b", text):
            patch["goal"] = "muscle"
        elif re.search(r"\b(?:dot mo|giam mo|san chac)\b", text):
            patch["goal"] = "fat_loss"
        elif re.search(r"\b(?:suc ben|tim mach)\b", text):
            patch["goal"] = "endurance"
        elif re.search(r"\b(?:deo dai|cot loi)\b", text):
            patch["goal"] = "flexibility"

    dur_match = re.search(
        r"(?:(?:thoi luong|moi buoi|buoi tap)\s*(?:la|thanh|len|xuong)?\s*(\d{1,3})\s*phut|\b(\d{1,3})\s*phut\s*(?:/|moi)?\s*buoi)\b",
        text,
    )
    if dur_match and (has_explicit_verb or mentions_profile or "thoi luong" in text or "moi buoi" in text):
        patch["session_duration_minutes"] = int(dur_match.group(1) or dur_match.group(2))

    if not _DAY.search(text) and not _WEEK.search(text) and not _REST_COUNT.search(text) and (
        has_explicit_verb or mentions_profile or re.search(r"\b(?:so ngay tap|muc tieu|tang|giam|chuyen)\b", text)
    ):
        days_match = re.search(
            r"(?:(?:so ngay tap|tap(?:\s+luyen)?)\s*(?:moi tuan|tuan)?\s*(?:thanh|len|xuong|la)?\s*(\d+|mot|hai|ba|bon|nam|sau|bay|tam)\s*(?:ngay|buoi)(?:\s*(?:/|moi)?\s*tuan)?|"
            r"(\d+|mot|hai|ba|bon|nam|sau|bay|tam)\s*(?:ngay|buoi)\s*(?:/|moi)\s*tuan)",
            text,
        )
        if days_match:
            word = days_match.group(1) or days_match.group(2)
            word_map = {**_REST_WORDS, "bay": 7, "tam": 8}
            val = int(word) if word.isdigit() else word_map.get(word)
            if val is not None:
                patch["days_per_week"] = val

    # Equipment extraction (Bodyweight-only or per-clause add/remove for mat/chair/band)
    if re.search(
        r"\b(?:chi tap bodyweight|khong co dung cu|khong dung dung cu|bo(?: het| tat ca)? dung cu|xoa(?: het| tat ca)? dung cu|go(?: het| tat ca)? dung cu)\b",
        text,
    ):
        patch["equipment_bodyweight_only"] = True
    elif _EQUIPMENT_MENTION.search(text) and (_EQUIPMENT_UPDATE_VERB.search(text) or mentions_profile):
        add_eq: list[ProfileEquipmentKey] = []
        rem_eq: list[ProfileEquipmentKey] = []
        mode = "remove" if (_CLAUSE_REM_VERB.search(text) and not _CLAUSE_ADD_VERB.search(text)) else "add"
        for clause in re.split(r"(?:[,;.]|\b(?:va|nhung|roi)\b)", text):
            clause = clause.strip()
            if not clause:
                continue
            has_rem = bool(_CLAUSE_REM_VERB.search(clause))
            has_add = bool(_CLAUSE_ADD_VERB.search(clause))
            if has_rem and not has_add:
                mode = "remove"
            elif has_add and not has_rem:
                mode = "add"
            elif has_add and has_rem:
                # Choose whichever verb appeared last before mentioning items
                add_pos = max((m.start() for m in _CLAUSE_ADD_VERB.finditer(clause)), default=-1)
                rem_pos = max((m.start() for m in _CLAUSE_REM_VERB.finditer(clause)), default=-1)
                mode = "remove" if rem_pos > add_pos else "add"
            found_codes: list[ProfileEquipmentKey] = []
            if _EQ_MAT_RE.search(clause):
                found_codes.append("mat")
            if _EQ_CHAIR_RE.search(clause):
                found_codes.append("chair")
            if _EQ_BAND_RE.search(clause):
                found_codes.append("band")
            target = rem_eq if mode == "remove" else add_eq
            for code in found_codes:
                if code not in target:
                    target.append(code)
        if add_eq:
            patch["equipment_add"] = add_eq
        if rem_eq:
            patch["equipment_remove"] = rem_eq

    # Restriction batch/profile extraction when explicitly talking about profile / clear-all
    if re.search(r"\b(?:xoa|bo|go)\s+(?:het|tat ca|toan bo)\s+(?:han che|chan thuong|vung dau)\b", text):
        patch["restrictions_clear_all"] = True
    elif (mentions_profile or bool(patch)) and re.search(r"\b(?:han che|chan thuong)\b", text):
        add_inj: list[OfficialInjuryKey] = []
        rem_inj: list[OfficialInjuryKey] = []
        mode = "remove" if (_CLAUSE_REM_VERB.search(text) and not _CLAUSE_ADD_VERB.search(text)) else "add"
        for clause in re.split(r"(?:[,;.]|\b(?:va|nhung|roi)\b)", text):
            clause = clause.strip()
            if not clause:
                continue
            if _CLAUSE_REM_VERB.search(clause):
                mode = "remove"
            elif _CLAUSE_ADD_VERB.search(clause) or re.search(rf"\b{_SYMPTOM}\b", clause):
                mode = "add"
            for inj_key in INJURIES:
                aliases = _JOINT_TERMS[inj_key]
                if re.search(rf"\b(?:{aliases})\b", clause):
                    target = rem_inj if mode == "remove" else add_inj
                    if inj_key not in target:
                        target.append(inj_key)  # type: ignore[arg-type]
        if add_inj:
            patch["restrictions_add"] = add_inj
        if rem_inj:
            patch["restrictions_remove"] = rem_inj

    if not patch:
        return None, email_attempted
    return ProfilePatch.model_validate(patch), email_attempted


def _merge_profile_patches(
    online_patch: ProfilePatch | None,
    local_patch: ProfilePatch | None,
) -> ProfilePatch | None:
    merged: dict[str, Any] = {}
    if online_patch is not None:
        merged.update(online_patch.model_dump(exclude_none=True))
    if local_patch is not None:
        # Deterministic regex extraction overrides on overlapping explicit fields
        merged.update(local_patch.model_dump(exclude_none=True))
    return ProfilePatch.model_validate(merged) if merged else None


def _offline_qa(text: str, raw_message: str = "") -> CapybaraReply:
    if _EMAIL_CHANGE_REQUEST.search(text):
        return _reply(
            "QA_FITNESS_APP",
            "Email đăng nhập gắn với tài khoản nên không thể đổi qua Capy để bảo vệ tài khoản của bạn.",
        )
    if (
        _EQUIPMENT_MENTION.search(text)
        and _EQUIPMENT_UPDATE_VERB.search(text)
        and not _EXERCISE_ADVICE_QUESTION.search(text)
    ):
        return _reply("QA_FITNESS_APP", _unsupported_equipment_guidance(raw_message or text, text))
    if (
        re.search(r"\b(?:sua|chinh|cap nhat|doi|thay doi)\b", text)
        and re.search(r"\bho so\b", text)
        and not _EDUCATIONAL.search(text)
    ):
        return _reply(
            "QA_FITNESS_APP",
            "Capy có thể giúp bạn xem trước và cập nhật ngay các mục trong Hồ sơ: tên hiển thị, cân nặng (kg), chiều cao (cm), tuổi, giới tính, trình độ, mục tiêu tập luyện, số buổi/tuần, thời lượng/buổi, dụng cụ hỗ trợ (Thảm, Ghế tựa, Dây kháng lực, Bodyweight) và hạn chế chấn thương. Bạn muốn đổi mục nào?",
        )
    if _SKIP_LEGS.search(text) and _EDUCATIONAL.search(text):
        answer = (
            "Tạm bỏ bài chân là bỏ các bài dùng chân khỏi buổi hôm nay. "
            "Capy sẽ cho bạn xem những bài bị ảnh hưởng trước, rồi bạn chọn Áp dụng hoặc Bỏ qua."
        )
    elif re.search(r"\b(?:chong day|hit dat|push[ -]?ups?)\b", text) and not _injury(text, False):
        answer = "Khi chống đẩy, thử giữ thân người thẳng và hạ xuống có kiểm soát. Bạn muốn hỏi thêm về tư thế hay số rep?"
    elif re.search(r"\b(?:thu vien|tim bai tap)\b", text):
        answer = "Mở mục Thư viện để tìm bài tập theo tên, nhóm cơ hoặc dụng cụ bạn có."
    elif re.search(r"\b(?:danh gia|tien do|lich su tap)\b", text):
        answer = "Mở mục Đánh giá để xem lịch sử tập và theo dõi tiến độ của mình."
    elif _MOVE.search(text):
        answer = "Dời buổi tập là chuyển buổi đã lên lịch sang ngày khác trong tuần. Capy có thể cho bạn xem trước hai ngày bị ảnh hưởng."
    elif re.search(r"\b(?:ke hoach|lich tap)\b", text):
        answer = "Bạn có thể mở mục Kế hoạch để xem lịch tuần và chọn buổi muốn tập."
    elif re.search(r"\b(?:live hud|camera|dem rep)\b", text):
        answer = "Mở Live HUD rồi chọn tập với camera để đếm rep, hoặc chọn chế độ nhập rep thủ công."
    elif re.search(r"\b(?:deload|giam tai)\b", text):
        answer = "Giảm tải là giảm khối lượng hoặc độ khó của buổi tập. Bạn muốn hỏi cách giảm tải hay đề nghị điều chỉnh lịch?"
    else:
        matched_ex = _match_catalog_exercise(text)
        if matched_ex:
            steps = matched_ex.get("steps") or []
            mistakes = matched_ex.get("common_mistakes") or []
            step_text = ". ".join(s.rstrip(".") for s in steps[:2]) + "." if steps else matched_ex.get("description", "")
            mistake_text = f" Tránh lỗi: {mistakes[0]}" if mistakes else ""
            safety = f" Lưu ý an toàn: {matched_ex['safety_notes']}" if matched_ex.get("safety_notes") else ""
            answer = f"{matched_ex['name']}: {step_text}{mistake_text}{safety}".strip()
        elif re.search(r"\b(?:khoi dong|warm up)\b", text):
            answer = "Trước buổi tập nên khởi động 5–7 phút bằng xoay khớp cổ tay, vai, hông, gối và vài hiệp bài nhẹ để tăng lưu thông máu."
        elif re.search(r"\b(?:gian co|stretch)\b", text):
            answer = "Sau buổi tập hãy giãn các nhóm cơ vừa tập 20–30 giây mỗi động tác, kết hợp hít thở chậm để giảm căng cơ."
        elif re.search(r"\b(?:dinh duong|protein|an gi|calo|uong nuoc)\b", text):
            answer = "Sau buổi tập 1–2 giờ nên bổ sung đủ đạm (trứng, ức gà, cá, đậu) kèm tinh bột vừa phải và uống đủ nước để cơ phục hồi tốt."
        elif re.search(r"\b(?:hit tho|tho khi tap)\b", text):
            answer = "Nguyên tắc chung là hít vào khi hạ người hoặc chuẩn bị, và thở ra đều khi dùng lực đẩy hoặc kéo lên."
        elif re.search(r"\b(?:doms|nhuc moi co|phuc hoi)\b", text):
            answer = "Đau mỏi cơ nhẹ sau tập là phản ứng bình thường khi cơ hồi phục. Bạn nên ngủ đủ, uống nước và xem đồng hồ phục hồi ở mục Đánh giá."
        else:
            answer = _GENERIC_OFFLINE_FALLBACK
    return _reply("QA_FITNESS_APP", answer)


def _extract_days_from_segment(segment: str, today: date) -> list[str]:
    result: list[str] = []
    for match in _DAY.finditer(segment):
        resolved = _resolve_day(match[0], today)
        if resolved and resolved not in result:
            result.append(resolved)
    return result


def _canonical_day_list(values: list[str] | None, today: date) -> list[str] | None:
    if not values:
        return None
    cleaned: list[str] = []
    for item in values:
        canonical = _canonical_reply_day(item, today)
        if canonical and canonical not in cleaned:
            cleaned.append(canonical)
    return cleaned or None


def _requested_training_counts(text: str) -> list[str]:
    if _DENIED_TRAINING.search(text) or _REPORTED_TRAINING.search(text) or _ALTERNATIVE.search(text):
        return []
    if _TRAINING_PREFERENCE.search(text) or _KEEP_REST_DAY.search(text) or _REST_DAY.search(text):
        return _TRAIN_COUNT.findall(text)
    return []


def _rest_preferences(text: str, today: date, previous: IntentParams | None) -> IntentParams | None:
    weeks = _WEEK.findall(text)
    week = ("current" if weeks[-1] == "tuan nay" else "next") if weeks else None
    values = previous.model_dump(exclude_none=True) if previous else {}

    except_match = _REST_ALL_EXCEPT.search(text)
    if except_match:
        train_days = _extract_days_from_segment(text[except_match.end():], today)
        if train_days:
            values.pop("rest_day", None)
            values.pop("specific_rest_days", None)
            values["train_days"] = train_days
            values["rest_days"] = 7 - len(train_days)
            if week:
                values["week"] = None if len(set(weeks)) > 1 and _ALTERNATIVE.search(text) else week
            return IntentParams.model_validate(values)

    if _TRAIN_AND_REST_OTHERS.search(text):
        rest_pos = text.find("nghi")
        train_segment = text[:rest_pos] if rest_pos > 0 else text
        train_days = _extract_days_from_segment(train_segment, today)
        if train_days:
            values.pop("rest_day", None)
            values.pop("specific_rest_days", None)
            values["train_days"] = train_days
            values["rest_days"] = 7 - len(train_days)
            if week:
                values["week"] = None if len(set(weeks)) > 1 and _ALTERNATIVE.search(text) else week
            return IntentParams.model_validate(values)

    only_match = _TRAIN_ONLY_DAYS.search(text)
    if only_match and not _DENIED_TRAINING.search(text) and not _REPORTED_TRAINING.search(text):
        train_days = _extract_days_from_segment(text[only_match.start():], today)
        if train_days:
            values.pop("rest_day", None)
            values.pop("specific_rest_days", None)
            values["train_days"] = train_days
            values["rest_days"] = 7 - len(train_days)
            if week:
                values["week"] = None if len(set(weeks)) > 1 and _ALTERNATIVE.search(text) else week
            return IntentParams.model_validate(values)

    if _REST_WHOLE_WEEK.search(text) and not except_match and not _PAST_REPORT.search(text):
        values.pop("rest_day", None)
        values.pop("train_days", None)
        values.pop("specific_rest_days", None)
        values["rest_days"] = 7
        if week:
            values["week"] = None if len(set(weeks)) > 1 and _ALTERNATIVE.search(text) else week
        return IntentParams.model_validate(values)

    make_rest_match = _MAKE_REST_DAY.search(text)
    if make_rest_match and not _PAST_REPORT.search(text):
        day_token = make_rest_match.group("day")
        rest_day_name = _resolve_day(day_token, today)
        if rest_day_name:
            values.pop("rest_day", None)
            values.pop("train_days", None)
            values.pop("rest_days", None)
            values["specific_rest_days"] = [rest_day_name]
            if week:
                values["week"] = None if len(set(weeks)) > 1 and _ALTERNATIVE.search(text) else week
            elif day_token in _RELATIVE_DAYS:
                values["week"] = "current"
            return IntentParams.model_validate(values)

    # Natural multi-day requests: "tuần này tôi muốn tập Thứ 2, Thứ 4, Thứ 6" / "cho tôi nghỉ Thứ 5 và Thứ 7 tuần này"
    counts = _REST_COUNT.findall(text)
    if (
        not counts
        and not _MOVE.search(text)
        and not _DELOAD.search(text)
        and not _PAST_REPORT.search(text)
        and not _ALTERNATIVE.search(text)
        and not _DENIED_TRAINING.search(text)
        and not _REPORTED_TRAINING.search(text)
    ):
        all_days = _extract_days_from_segment(text, today)
        if re.search(r"\b(?:muon|dinh|chon|sap|xep|len lich|chi|du kien) tap\b", text) and len(all_days) >= 2:
            values.pop("rest_day", None)
            values.pop("specific_rest_days", None)
            values["train_days"] = all_days
            values["rest_days"] = 7 - len(all_days)
            if week:
                values["week"] = None if len(set(weeks)) > 1 and _ALTERNATIVE.search(text) else week
            elif "tuan nay" in text:
                values["week"] = "current"
            return IntentParams.model_validate(values)
        rest_verb_match = re.search(r"\b(?:cho (?:toi|minh|em) |muon |xin )?nghi\b", text)
        if rest_verb_match:
            rest_days_after = _extract_days_from_segment(text[rest_verb_match.end():], today)
            if len(rest_days_after) >= 2 or (len(rest_days_after) == 1 and week):
                values.pop("rest_day", None)
                values.pop("train_days", None)
                values.pop("rest_days", None)
                values["specific_rest_days"] = rest_days_after
                if week:
                    values["week"] = None if len(set(weeks)) > 1 and _ALTERNATIVE.search(text) else week
                elif "tuan nay" in text:
                    values["week"] = "current"
                return IntentParams.model_validate(values)

    short_day = re.sub(r"[.,!? ]*(?:nhe|di|thoi|a)?[.,!? ]*$", "", text).strip()
    keep_day = _KEEP_REST_DAY.search(text)
    rest_day = _REST_DAY.search(text)
    short_match = _DAY.fullmatch(short_day)
    day = next(filter(None, keep_day.groups())) if keep_day else rest_day[1] if rest_day else short_match[0] if short_match else None
    training_counts = _requested_training_counts(text) if week else []
    is_week_answer = bool(_WEEK.fullmatch(short_day))
    if not counts and not training_counts and not (previous and (day or is_week_answer)):
        return None
    if counts:
        word = counts[-1]
        count = int(word) if word.isdigit() else _REST_WORDS[word]
        if not 0 <= count <= 7:
            return IntentParams()
        values["rest_days"] = count
        values.pop("train_days", None)
    elif training_counts:
        word = training_counts[-1]
        count = int(word) if word.isdigit() else _REST_WORDS[word]
        if not 1 <= count <= 7:
            return IntentParams()
        values["rest_days"] = 7 - count
        values.pop("train_days", None)
    if week:
        values["week"] = None if len(set(weeks)) > 1 and _ALTERNATIVE.search(text) else week
    if day:
        values["rest_day"] = _resolve_day(day, today)
    return IntentParams.model_validate(values)


def _asks_about_another_day(text: str, today: date) -> bool:
    return bool(
        _OTHER_DATE.search(text)
        or any(_resolve_day(day[0], today) != DAYS[today.weekday()] for day in _DAY.finditer(text))
    )


def requests_preview_confirmation(message: str) -> bool:
    return bool(_CONFIRM_DRAFT.fullmatch(_normalize(message)))


def requested_schedule_day(message: str, today: date) -> date | None:
    text = _normalize(message)
    if not _PLAN_QUERY.search(text) or _MOVE.search(text) or _DELOAD.search(text):
        return None
    tokens = [match[0] for match in _DAY.finditer(text)]
    calendar_dates = list(_CALENDAR_DATE.finditer(text))
    monday = today - timedelta(days=today.weekday())
    if calendar_dates:
        if len(calendar_dates) != 1:
            raise ValueError("Bạn muốn xem lịch tập của ngày nào? Cho Capy một ngày cụ thể nhé.")
        iso, day, month, year = calendar_dates[0].groups()
        try:
            if iso:
                requested = date.fromisoformat(iso)
            else:
                requested = date(int(year) if year else today.year, int(month), int(day))
                if not year and abs((requested - today).days) > 350:
                    nearby_year = today.year + (1 if requested < today else -1)
                    requested = requested.replace(year=nearby_year)
        except ValueError:
            raise ValueError("Ngày bạn nhập chưa hợp lệ. Bạn kiểm tra lại ngày, tháng và năm nhé.") from None
        for token in tokens:
            matches = (requested - today).days == _RELATIVE_DAYS[token] if token in _RELATIVE_DAYS else (
                _resolve_day(token, today) == DAYS[requested.weekday()]
            )
            if not matches:
                raise ValueError(f"Ngày {requested:%d/%m/%Y} là {DAYS[requested.weekday()]}. Bạn muốn xem lịch theo thứ hay theo ngày đã nhập?")
        return requested
    if _move_outside_week(text, today):
        return None
    days = {_resolve_day(token, today) for token in tokens}
    if len(days) == 1 and None not in days:
        return monday + timedelta(days=DAYS.index(days.pop()))
    return None


def _move_outside_week(text: str, today: date) -> bool:
    return bool(
        re.search(r"\b(?:tuan (?:sau|toi|truoc)|thang (?:sau|toi|truoc))\b", text)
        or (today.weekday() == 6 and re.search(r"\b(?:ngay mai|mai)\b", text))
        or (today.weekday() >= 5 and "ngay mot" in text)
    )


def _keep_sets_when_deloading(text: str) -> str:
    without_constraint = _KEEP_SETS.sub("", text)
    if _DELOAD.search(without_constraint) and not re.search(r"\bgiam (?:so )?(?:hiep|set(?:s)?)\b", without_constraint):
        return without_constraint
    return text


def _canonical_reply_day(value: str | None, today: date) -> str | None:
    day = _DAY.fullmatch(_normalize(value)) if value else None
    return _resolve_day(day[0], today) if day else None


def _extract_exercise_edit(text: str, raw_message: str, today: date) -> CapybaraReply | None:
    if (
        _DECLINE_CHANGE.search(text)
        or _KEEP_SCHEDULE.search(text)
        or _HYPOTHETICAL.search(text)
        or _EXERCISE_ADVICE_QUESTION.search(text)
    ):
        return None
    if _EDUCATIONAL.search(text) and not re.search(r"\b(?:doi|thay|bo|xoa|tang|chinh|sua)\b", text):
        return None

    day_matches = list(_DAY.finditer(text))
    target_day = _resolve_day(day_matches[-1][0], today) if day_matches else None

    # 1. Overload or exact rep target edit
    if re.search(r"\b(?:tang tai|tang khoi luong|tang cuong do|tang do kho|overload)\b", text):
        pct_matches = _PERCENT.findall(text)
        pct_val = None
        if len(pct_matches) == 1:
            try:
                raw_pct = float(pct_matches[0].replace(" ", "").replace(",", "."))
                if 5 <= raw_pct <= 50:
                    pct_val = raw_pct / 100.0
            except ValueError:
                pct_val = None
        if pct_val is not None:
            return _reply(
                "RESCHEDULE_DELOAD",
                f"Capy đã chuẩn bị bản xem trước tăng tải {pct_val * 100:g}% cho buổi tập.",
                action="adjust_exercise",
                params=IntentParams(
                    exercise_edit=ExerciseEditParams(
                        mode="set_reps",
                        target_day=target_day or DAYS[today.weekday()],
                        overload_pct=pct_val,
                    )
                ),
            )
        return _reply("RESCHEDULE_DELOAD", "Bạn muốn tăng tải bao nhiêu phần trăm (5%–50%), ví dụ 20%?")

    if re.search(r"\b(?:tang|giam|chinh|sua|dat|cap nhat)\b", text) and re.search(r"\breps?\b", text):
        rep_match = re.search(r"\b(?:len|thanh|toi|xuong|la)\s+(\d{1,3})\b", text)
        matched_ex = _match_catalog_exercise(text)
        if not matched_ex and re.search(r"\b(?:hit dat|chong day|push[ -]?up)\b", text):
            matched_ex = {"id": "push_up", "name": "Hít đất chuẩn"}
        if rep_match and matched_ex:
            rep_val = int(rep_match.group(1))
            if 1 <= rep_val <= 100:
                return _reply(
                    "RESCHEDULE_DELOAD",
                    f"Capy đã chuẩn bị bản xem trước chỉnh bài {matched_ex['name']} thành {rep_val} reps.",
                    action="adjust_exercise",
                    params=IntentParams(
                        exercise_edit=ExerciseEditParams(
                            mode="set_reps",
                            target_day=target_day,
                            exercise_id=matched_ex["id"],
                            target_reps=rep_val,
                        )
                    ),
                )

    # 2. Skip a muscle group across the week (legs for whole week, or chest/back/shoulders/arms/core)
    if re.search(r"\b(?:bo(?: qua)?|go|loai bo|ngung|tam bo)\b", text):
        whole_week = bool(re.search(r"\b(?:tuan nay|ca tuan|trong tuan|ca lich)\b", text))
        muscle_group: Literal["legs", "chest", "back", "shoulders", "arms", "core"] | None = None
        if whole_week and re.search(r"\b(?:bai(?: tap)? (?:chan|than duoi)|tap chan|chan)\b", text):
            muscle_group = "legs"
        elif re.search(r"\b(?:bai(?: tap)? )?(?:co )?nguc\b", text):
            muscle_group = "chest"
        elif re.search(r"\b(?:bai(?: tap)? )?(?:co )?lung(?: xo)?\b", text):
            muscle_group = "back"
        elif re.search(r"\b(?:bai(?: tap)? )?(?:khop |co )?vai\b", text):
            muscle_group = "shoulders"
        elif re.search(r"\b(?:bai(?: tap)? )?(?:canh |bap )?tay\b", text):
            muscle_group = "arms"
        elif re.search(r"\b(?:bai(?: tap)? )?(?:bung|core)\b", text):
            muscle_group = "core"
        if muscle_group is not None and not _match_catalog_exercise(text):
            return _reply(
                "RESCHEDULE_DELOAD",
                "Capy đã chuẩn bị bản xem trước điều chỉnh các bài thuộc nhóm cơ bạn yêu cầu từ hôm nay đến cuối tuần.",
                action="adjust_exercise",
                params=IntentParams(
                    exercise_edit=ExerciseEditParams(
                        mode="skip_muscle_week",
                        muscle_group=muscle_group,
                        target_day=target_day if not whole_week else None,
                    )
                ),
            )

    # 3. Swap or remove a single catalog exercise by name
    is_swap = bool(re.search(r"\b(?:doi|thay(?: the)?)\b", text))
    is_remove = bool(re.search(r"\b(?:bo|xoa|loai bo|go)\b", text))
    if (is_swap or is_remove) and not (raw_message.rstrip().endswith("?") and not re.search(r"\b(?:giup|gium|cho)\b", text)):
        matched_ex = _match_catalog_exercise(text)
        if matched_ex:
            mode = "swap_exercise" if is_swap else "remove_exercise"
            verb_label = "đổi" if is_swap else "bỏ"
            return _reply(
                "RESCHEDULE_DELOAD",
                f"Capy đã chuẩn bị bản xem trước {verb_label} bài {matched_ex['name']} theo yêu cầu.",
                action="adjust_exercise",
                params=IntentParams(
                    exercise_edit=ExerciseEditParams(
                        mode=mode,
                        target_day=target_day,
                        exercise_id=matched_ex["id"],
                    )
                ),
            )
    return None


def classify_intent(message: str, *, today: date | None = None,
                    rest_context: IntentParams | None = None,
                    move_context: IntentParams | None = None) -> CapybaraReply:
    """Check recognized requests against FitSense's scheduling rules."""
    today = today or date.today()
    clean_message = _strip_hud_prefix(message)
    text = _keep_sets_when_deloading(_normalize(clean_message))
    if (_DECLINE_CHANGE.search(text) or _KEEP_SCHEDULE.search(text)) and not _CANCEL_DRAFT.fullmatch(text):
        has_qa = bool(
            _match_catalog_exercise(text) or _EDUCATIONAL.search(text) or _FITNESS_QA_COMPANION.search(text)
        )
        if has_qa:
            qa_reply = _offline_qa(text, clean_message).reply.removesuffix(SIGNATURE).strip()
            return _reply("QA_FITNESS_APP", f"Capy sẽ giữ nguyên lịch tập của bạn. {qa_reply}")
        return _offline_qa(text, clean_message)
    if _DECLINE_CHANGE.search(text) or _KEEP_SCHEDULE.search(text):
        return _offline_qa(text, clean_message)
    if _HYPOTHETICAL.search(text):
        concrete_co_nen_pain = (
            not _HYPOTHETICAL_STRICT.search(text)
            and bool(re.search(rf"\b(?:toi|minh|em) (?:(?:bi|dang|hoi|rat) )+{_SYMPTOM}\b", text))
            and _injury(text, mentions_schedule_change=False) is not None
        )
        if not concrete_co_nen_pain:
            leg_pain = _LEG_PAIN.search(text)
            if leg_pain or _injury(text, mentions_schedule_change=False):
                region = " chân" if leg_pain else ""
                return _reply(
                    "QA_FITNESS_APP",
                    f"Nếu thấy đau{region} khi tập, bạn nên dừng động tác gây đau. "
                    "Khi đó, hãy cho Capy biết vị trí đau và bài đang tập để cùng xem lại buổi tập.",
                )
            return _offline_qa(text, clean_message)
    if _EDUCATIONAL.search(text) and not _PROFILE_EXPLICIT_VERB.search(text):
        injury_with_ask = (
            not re.match(r"^(?:tai sao|vi du|chang han|gia thich|huong dan|chi dan|cach)\b", text)
            and "la gi" not in text
            and bool(re.search(r"\b(?:doi|chinh|sua|thay|cap nhat|giup)\b", text))
            and _injury(text, mentions_schedule_change=False) is not None
        )
        if not injury_with_ask:
            return _offline_qa(text, clean_message)

    if _has_third_person_only_pain(text):
        return _offline_qa(text, clean_message)

    profile_patch, email_attempted = _extract_profile_patch(clean_message, text)
    if profile_patch is not None:
        unsupported = extract_unsupported_equipment(clean_message)
        extra = (
            f" Lưu ý: FitSense chưa có bài cho {', '.join(unsupported)}, nên Capy chỉ đưa phần được hỗ trợ vào bản xem trước nhé."
            if unsupported
            else ""
        )
        return _reply(
            "RESCHEDULE_DELOAD",
            f"Capy đã chuẩn bị bản xem trước cập nhật Hồ sơ cho bạn rồi.{extra}",
            action="update_profile",
            params=IntentParams(profile_patch=profile_patch),
        )
    if (
        _EQUIPMENT_MENTION.search(text)
        and _EQUIPMENT_UPDATE_VERB.search(text)
        and not _EXERCISE_ADVICE_QUESTION.search(text)
    ):
        return _reply("QA_FITNESS_APP", _unsupported_equipment_guidance(clean_message, text))
    if email_attempted:
        return _reply(
            "QA_FITNESS_APP",
            "Email đăng nhập gắn với tài khoản nên không thể đổi qua Capy để bảo vệ tài khoản của bạn.",
        )

    recovery = _recovery_injury(text)
    if recovery is not None:
        return recovery
    if _NON_ACTION.search(text):
        return _offline_qa(text, clean_message)
    if (_SKIP_LEGS.search(text) or _REST_LEGS.search(text)) and not re.search(
        r"\b(?:tuan nay|ca tuan|trong tuan|ca lich)\b", text
    ):
        if _asks_about_another_day(text, today):
            return _reply("INJURY_REPORT", "Capy chỉ có thể xem trước tạm bỏ bài chân trong buổi hôm nay. Với các buổi khác, bạn có thể mở mục Kế hoạch để chọn bài cần chỉnh.")
        return _reply("INJURY_REPORT", "Capy sẽ rà các bài tập chân trong buổi hôm nay.", skill="legs_today")
    move, deload = bool(_MOVE.search(text)), bool(_DELOAD.search(text))
    injury = _injury(text, move or deload)
    if injury:
        return injury
    if _LEG_PAIN.search(text) and not (move or deload):
        return _reply(
            "INJURY_REPORT",
            "Bạn đang đau ở đâu trên chân, chẳng hạn ở đùi, đầu gối hay cổ chân? "
            "Cơn đau xuất hiện khi tập bài nào hay cả lúc đi lại?",
        )
    ex_edit = _extract_exercise_edit(text, clean_message, today)
    if ex_edit is not None:
        return ex_edit
    if _WEEKLY_REVIEW.search(text):
        return _reply("QA_FITNESS_APP", "Capy sẽ xem lịch sử tập của bạn.", skill="weekly_review")
    if _WORKOUT_BRIEF.search(text):
        return _reply("QA_FITNESS_APP", "Capy sẽ xem buổi tập và tình trạng phục hồi.", skill="workout_brief")
    rest = _rest_preferences(text, today, rest_context)
    if rest is not None:
        return _reply("RESCHEDULE_DELOAD", "Capy sẽ xem lại số ngày nghỉ trong lịch.",
                      params=rest, skill="rest_days")
    if move and deload:
        return _reply("RESCHEDULE_DELOAD", "Bạn muốn dời lịch hay giảm tải buổi tập trước?")
    if move or (move_context is not None and _MOVE_FOLLOW_UP.fullmatch(text)):
        proposal = _reschedule(text, today, previous=move_context)
        if _move_outside_week(text, today):
            return _reply(
                "RESCHEDULE_DELOAD", "Capy chỉ hỗ trợ dời buổi trong tuần này. Bạn có thể chỉnh các tuần khác ở mục Kế hoạch.",
                params=IntentParams(from_day=proposal.params.from_day),
            )
        return proposal
    if deload:
        if _asks_about_another_day(text, today):
            return _reply("RESCHEDULE_DELOAD", "Capy chỉ có thể xem trước giảm tải cho buổi hôm nay.")
        return _deload(text)
    return _offline_qa(text, clean_message)


def _model_plan(online: _OnlineReply, local: CapybaraReply, text: str,
                 today: date, rest_context: IntentParams | None,
                 move_context: IntentParams | None,
                 raw_message: str = "") -> CapybaraReply | None:
    skill = online.skill
    params = online.params or IntentParams()
    if skill == "adjust_exercise":
        if local.action == "adjust_exercise":
            return _reply("RESCHEDULE_DELOAD", online.reply, action=local.action, params=local.params)
        has_exercise_terms = bool(
            re.search(r"\b(?:bai|rep|reps|tang tai|nhom co|chan|nguc|lung|vai|tay|bung|core)\b", text)
        )
        if params.exercise_edit is not None and has_exercise_terms and "giao an" not in text:
            return _reply("RESCHEDULE_DELOAD", online.reply, action="adjust_exercise", params=IntentParams(exercise_edit=params.exercise_edit))
        if online.reply and not _FALSE_MUTATION_CLAIM.search(_normalize(online.reply)):
            return _reply("QA_FITNESS_APP", online.reply)
        return None
    if skill == "update_profile":
        if _EXERCISE_ADVICE_QUESTION.search(text) and not _has_explicit_profile_target(text):
            if online.reply and not _FALSE_MUTATION_CLAIM.search(_normalize(online.reply)):
                return _reply("QA_FITNESS_APP", online.reply)
            return None
        merged_patch = _merge_profile_patches(params.profile_patch, local.params.profile_patch)
        if merged_patch is not None:
            return _reply(
                "RESCHEDULE_DELOAD",
                online.reply,
                action="update_profile",
                params=IntentParams(profile_patch=merged_patch),
            )
        if (
            _EQUIPMENT_MENTION.search(text)
            and _EQUIPMENT_UPDATE_VERB.search(text)
            and not _EXERCISE_ADVICE_QUESTION.search(text)
        ):
            return _reply("QA_FITNESS_APP", _unsupported_equipment_guidance(raw_message or text, text))
        if _EMAIL_CHANGE_REQUEST.search(text):
            return _reply(
                "QA_FITNESS_APP",
                "Email đăng nhập gắn với tài khoản nên không thể đổi qua Capy để bảo vệ tài khoản của bạn.",
            )
        return None
    if skill in {"report_injury", "shoulder_today"}:
        joint = params.joint or local.params.joint or ("shoulder" if skill == "shoulder_today" else None)
        if joint and (joint in INJURIES or joint in FALLBACK_PAIN_MUSCLES):
            return _reply(
                "INJURY_REPORT",
                online.reply,
                action="swap_exercise_for_injury",
                params=IntentParams(joint=joint),
            )
        if local.action == "swap_exercise_for_injury":
            return local
        return _reply("INJURY_REPORT", "Capy nghe rồi. Vùng nào đang đau hoặc khó chịu nhất vậy?")
    if skill == "clear_injury":
        joint = params.joint or local.params.joint
        if joint and joint in INJURIES:
            return _reply(
                "INJURY_REPORT",
                online.reply,
                action="remove_injury_restriction",
                params=IntentParams(joint=joint),
            )
        if local.action == "remove_injury_restriction":
            return local
        return None
    if skill == "legs_today":
        if not re.search(r"\b(?:chan|dui|bap chan|than duoi|squat|lunge)\b", text):
            return None
        if _asks_about_another_day(text, today):
            return _reply("INJURY_REPORT", "Capy chỉ có thể rà bài trong buổi hôm nay. Bạn có thể chỉnh các buổi khác ở mục Kế hoạch.")
        return _reply("INJURY_REPORT", online.reply, skill=skill)
    if skill == "rest_days":
        if _TRAIN_COUNT.search(text) and not (
            _requested_training_counts(text)
            or _REST_COUNT.search(text)
            or params.train_days
            or params.specific_rest_days
        ):
            return None
        if local.skill == "rest_days" and not (
            (params.train_days and not local.params.train_days)
            or (params.specific_rest_days and not local.params.specific_rest_days)
        ):
            return local
        values = rest_context.model_dump(exclude_none=True) if rest_context else {}
        if local.skill == "rest_days":
            values.update(local.params.model_dump(exclude_none=True))
        values.update(
            params.model_dump(
                include={"rest_days", "week", "rest_day", "train_days", "specific_rest_days"},
                exclude_none=True,
            )
        )
        if "rest_day" in values:
            values["rest_day"] = _canonical_reply_day(values["rest_day"], today)
        if "train_days" in values:
            canonical_train = _canonical_day_list(values["train_days"], today)
            if canonical_train:
                values["train_days"] = canonical_train
                values["rest_days"] = 7 - len(canonical_train)
                values.pop("specific_rest_days", None)
                if values.get("rest_day") in canonical_train:
                    values.pop("rest_day", None)
            else:
                values.pop("train_days", None)
        if "specific_rest_days" in values:
            canonical_rest = _canonical_day_list(values["specific_rest_days"], today)
            if canonical_rest:
                values["specific_rest_days"] = canonical_rest
                values.pop("train_days", None)
                values.pop("rest_day", None)
            else:
                values.pop("specific_rest_days", None)
        return _reply("RESCHEDULE_DELOAD", online.reply, skill=skill, params=IntentParams.model_validate(values))
    if skill == "move_workout":
        if _move_outside_week(text, today):
            return _reply("RESCHEDULE_DELOAD", "Capy chỉ hỗ trợ dời buổi trong tuần này. Bạn có thể chỉnh các tuần khác ở mục Kế hoạch.")
        if local.action == "move_workout_day":
            return _reply("RESCHEDULE_DELOAD", online.reply, action=local.action, params=local.params)
        if _MOVE.search(text) or (move_context and _MOVE_FOLLOW_UP.fullmatch(text)):
            return local
        mentioned_days = {_resolve_day(match[0], today) for match in _DAY.finditer(text)}
        source = _canonical_reply_day(params.from_day, today)
        target = _canonical_reply_day(params.to_day, today)
        source = source if source in mentioned_days else None
        target = target if target in mentioned_days else None
        move = IntentParams(from_day=source, to_day=target)
        if move.from_day and move.to_day and move.from_day != move.to_day:
            return _reply("RESCHEDULE_DELOAD", online.reply, action="move_workout_day", params=move)
        return _reply("RESCHEDULE_DELOAD", "Bạn muốn dời buổi tập từ ngày nào sang ngày nào trong tuần này?", params=move)
    if skill == "deload_today":
        if _asks_about_another_day(text, today):
            return _reply("RESCHEDULE_DELOAD", "Capy hiện chỉ có thể xem trước giảm tải cho buổi hôm nay. Bạn có thể chỉnh các buổi khác ở mục Kế hoạch.")
        return _deload(text, params.percentage)
    if skill == "workout_brief":
        if "hom qua" in text or "tuan truoc" in text or _asks_about_another_day(text, today):
            if not _FALSE_MUTATION_CLAIM.search(_normalize(online.reply)):
                return _reply("QA_FITNESS_APP", online.reply)
            return None
        return _reply("QA_FITNESS_APP", online.reply, skill=skill)
    if skill == "weekly_review":
        if "tuan truoc" in text:
            if not _FALSE_MUTATION_CLAIM.search(_normalize(online.reply)):
                return _reply("QA_FITNESS_APP", online.reply)
            return None
        return _reply("QA_FITNESS_APP", online.reply, skill=skill)
    return None


def respond_to_message(
    message: str,
    *,
    today: date | None = None,
    rest_context: IntentParams | None = None,
    move_context: IntentParams | None = None,
    user_context: str | None = None,
    chat_history: list[dict] | None = None,
    timeout: tuple[float, float] = (3.0, 120.0),
    max_tokens: int = 600,
) -> CapybaraReply:
    """Ask the configured AI model to interpret every message with multi-turn memory and validate plan proposals."""
    today = today or date.today()
    context = {"message": message}
    if rest_context is not None:
        context["pending_rest_preferences"] = rest_context.model_dump(
            include={"rest_days", "week", "rest_day", "train_days", "specific_rest_days"}, exclude_none=True,
        )
    elif move_context is not None:
        context["pending_move_preferences"] = move_context.model_dump(include={"from_day", "to_day"}, exclude_none=True)
    if user_context:
        context["fit_sense_context"] = user_context
    prompt = json.dumps(context, ensure_ascii=False) if len(context) > 1 else message

    system_prompt = f"{CAPYBARA_SYSTEM_PROMPT}\nNgày hiện tại: {DAYS[today.weekday()]}, {today:%d/%m/%Y}."
    completion_kwargs: dict = {
        "system_prompt": system_prompt,
        "response_schema": _OnlineReply.model_json_schema(),
        "max_tokens": max_tokens,
        "context_window": 8192,
        "timeout": timeout,
    }
    if chat_history:
        completion_kwargs["chat_history"] = chat_history
    raw = complete_with_ollama(prompt, **completion_kwargs)
    try:
        online = _parse_online_reply(raw)
    except (ValidationError, ValueError) as exc:
        raise LocalAIServiceError("Ollama gửi phản hồi sai định dạng. Bạn thử gửi lại nhé.") from exc
    if not online.reply.strip().removesuffix(SIGNATURE).strip():
        raise LocalAIServiceError("Ollama chưa có nội dung trả lời. Bạn thử gửi lại nhé.")

    active_mode = _active_response_mode()
    clean_message = _strip_hud_prefix(message)
    local = classify_intent(clean_message, today=today, rest_context=rest_context, move_context=move_context)
    local.response_mode = active_mode
    text = _keep_sets_when_deloading(_normalize(clean_message))
    if (
        _EQUIPMENT_MENTION.search(text)
        and _EQUIPMENT_UPDATE_VERB.search(text)
        and local.action != "update_profile"
        and not _EXERCISE_ADVICE_QUESTION.search(text)
    ):
        return CapybaraReply(
            intent="QA_FITNESS_APP",
            reply=f"{_unsupported_equipment_guidance(clean_message, text)} {SIGNATURE}",
            response_mode=active_mode,
        )
    if _EMAIL_CHANGE_REQUEST.search(text) and local.action != "update_profile":
        return CapybaraReply(
            intent="QA_FITNESS_APP",
            reply=f"Email đăng nhập gắn với tài khoản nên không thể đổi qua Capy để bảo vệ tài khoản của bạn. {SIGNATURE}",
            response_mode=active_mode,
        )
    if _KEEP_SCHEDULE.search(text) or _DECLINE_CHANGE.search(text) or _CANCEL_DRAFT.fullmatch(text):
        is_pure_cancel = bool(_CANCEL_DRAFT.fullmatch(text))
        has_qa = not is_pure_cancel and bool(
            _match_catalog_exercise(text) or _EDUCATIONAL.search(text) or _FITNESS_QA_COMPANION.search(text)
        )
        if has_qa:
            clean_online = online.reply.strip()
            if (
                online.skill is None
                and clean_online
                and not _FALSE_MUTATION_CLAIM.search(_normalize(clean_online))
            ):
                base_online = clean_online.removesuffix(SIGNATURE).strip()
                prefix = "" if "giu nguyen" in _normalize(base_online) else "Capy sẽ giữ nguyên lịch tập của bạn. "
                return CapybaraReply(
                    intent="QA_FITNESS_APP",
                    reply=f"{prefix}{base_online} {SIGNATURE}",
                    response_mode=active_mode,
                )
            qa_body = _offline_qa(text).reply.removesuffix(SIGNATURE).strip()
            return CapybaraReply(
                intent="QA_FITNESS_APP",
                reply=f"Capy sẽ giữ nguyên lịch tập của bạn. {qa_body} {SIGNATURE}",
                response_mode=active_mode,
            )
        return CapybaraReply(
            intent="QA_FITNESS_APP", reply=f"Capy sẽ giữ nguyên lịch tập của bạn. {SIGNATURE}", response_mode=active_mode,
        )
    if _HUD_INFO.search(text):
        return local
    if requests_preview_confirmation(message):
        return CapybaraReply(
            intent="RESCHEDULE_DELOAD", reply=f"Bạn cần bấm Áp dụng trên bản xem trước để lưu lịch. {SIGNATURE}",
            response_mode=active_mode,
        )
    if not re.search(r"\w", text):
        return CapybaraReply(
            intent="QA_FITNESS_APP", reply=f"Capy chưa hiểu câu này. Bạn gửi lại bằng vài từ được không? {SIGNATURE}",
            response_mode=active_mode,
        )
    if (_SKIP_LEGS.search(text) or _REST_LEGS.search(text)) and (_EDUCATIONAL.search(text) or (_asks_about_another_day(text, today) and local.action != "adjust_exercise")):
        return local
    if _HYPOTHETICAL.search(text) and local.action is None and _injury(text, mentions_schedule_change=False):
        return local
    if _LEG_PAIN.search(text) and not local.action and not local.skill and (
        _HYPOTHETICAL.search(text) or local.intent == "INJURY_REPORT"
    ):
        return local
    if _MOVE.search(text) and _DELOAD.search(text) and local.intent == "RESCHEDULE_DELOAD":
        return local
    if _REST_OPTIONS.search(text):
        return CapybaraReply(
            intent="RESCHEDULE_DELOAD",
            reply=f"Bạn muốn chọn bao nhiêu ngày nghỉ trong tuần? Cho Capy một con số nhé. {SIGNATURE}",
            response_mode=active_mode,
        )
    explicit_schedule_override = bool(
        re.search(r"\b(?:toi|minh|em) muon\b", text)
        and (
            _REST_ALL_EXCEPT.search(text)
            or _TRAIN_AND_REST_OTHERS.search(text)
            or _TRAIN_ONLY_DAYS.search(text)
            or _REST_WHOLE_WEEK.search(text)
            or _MAKE_REST_DAY.search(text)
            or _REST_COUNT.search(text)
        )
    )
    is_recovery_action = local.action == "remove_injury_restriction"
    concrete_co_nen_pain = (
        not _HYPOTHETICAL_STRICT.search(text)
        and local.action == "swap_exercise_for_injury"
    )
    edu_with_injury_ask = (
        _EDUCATIONAL.search(text)
        and not re.match(r"^(?:tai sao|vi du|chang han|gia thich|huong dan|chi dan|cach)\b", text)
        and "la gi" not in text
        and bool(re.search(r"\b(?:doi|chinh|sua|thay|cap nhat|giup)\b", text))
        and local.action == "swap_exercise_for_injury"
    )
    non_action = bool(
        (_NON_ACTION.search(text) and not is_recovery_action)
        or _has_third_person_only_pain(text)
        or (_HYPOTHETICAL.search(text) and not concrete_co_nen_pain)
        or (_EDUCATIONAL.search(text) and not explicit_schedule_override and not edu_with_injury_ask and local.action != "update_profile")
    )
    if _PAST_REPORT.search(text) and not _REQUEST.search(text):
        local = _offline_qa(text, clean_message)
        local.response_mode = active_mode
        non_action = True
    if _PLAN_QUERY.search(text) and not (_MOVE.search(text) or local.action or local.skill):
        non_action = True
    local_skill = local.skill or {
        "move_workout_day": "move_workout",
        "apply_instant_deload": "deload_today",
        "swap_exercise_for_injury": "report_injury",
        "remove_injury_restriction": "clear_injury",
        "update_profile": "update_profile",
        "adjust_exercise": "adjust_exercise",
    }.get(local.action)
    compatible_skills = {local_skill}
    if local.action == "swap_exercise_for_injury" and local.params.joint == "shoulder":
        compatible_skills.add("shoulder_today")
    result = None
    if not non_action and (local_skill is None or online.skill in compatible_skills):
        result = _model_plan(online, local, text, today, rest_context, move_context, raw_message=clean_message)
    if result is None and not non_action and _MOVE.search(text):
        return local
    model_answered_question = (
        online.intent == "QA_FITNESS_APP"
        and online.skill is None
        and clean_message.rstrip().endswith("?")
        and local.action not in {"update_profile", "adjust_exercise"}
    )
    if result is None and local_skill and not (non_action or model_answered_question):
        return local
    if result is None and online.intent == "QA_FITNESS_APP" and online.skill is None:
        result = _reply(online.intent, online.reply)
    elif result is None and non_action:
        local_is_generic = _GENERIC_OFFLINE_FALLBACK in local.reply
        if (online.skill is None or local_is_generic) and not _FALSE_MUTATION_CLAIM.search(_normalize(online.reply)):
            result = _reply("QA_FITNESS_APP", online.reply)
    elif result is None and not non_action and online.intent == "INJURY_REPORT":
        result = _reply(online.intent, online.reply)
    elif result is None and not non_action and online.intent == "RESCHEDULE_DELOAD":
        if _FALSE_MUTATION_CLAIM.search(_normalize(online.reply)):
            result = _reply(online.intent, "Bạn muốn dời buổi tập hay giảm tải? Cho Capy thêm chi tiết nha.")
        else:
            result = _reply(online.intent, online.reply)
    if result is None:
        return local
    is_skip_legs_edu = (_SKIP_LEGS.search(text) or _REST_LEGS.search(text)) and _EDUCATIONAL.search(text)
    if (
        result.action is None
        and result.skill is None
        and not is_skip_legs_edu
        and _FALSE_MUTATION_CLAIM.search(_normalize(result.reply))
    ):
        local_norm = _normalize(local.reply)
        safe_fallback = (
            local.reply
            if local.action is None and local.skill is None and not _FALSE_MUTATION_CLAIM.search(local_norm)
            else f"{_GENERIC_OFFLINE_FALLBACK} {SIGNATURE}"
        )
        result = CapybaraReply(
            intent="QA_FITNESS_APP" if result.intent == "QA_FITNESS_APP" else result.intent,
            reply=safe_fallback,
        )
    result.response_mode = active_mode
    return result
