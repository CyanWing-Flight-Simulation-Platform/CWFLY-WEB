"""ATC 培养学院 MVP 与 R3 Go/No-Go 硬门禁（CWFLY-ADOPT-001 E 模块）。

职责：
- 学院配置与公开门禁（R3：enabled + 至少 1 名有效 atc.instructor + 至少 1 名有效
  atc.examiner + active 理论题数量 >= minTheoryQuestions）；
- 全流程：applied → interview_scheduled → interview_passed → exam_passed →
  sim_training → sim_exam_passed → final_review → released（任一阶段 rejected /
  withdrawn）；
- 所有写操作参数化 SQL、事务边界清晰并写 audit_log；
- 纯规则函数（状态机 / 门禁判定 / 理论判分 / 冲突回避 / 审批计数）不依赖 DB，供单测。

安全约束：
- **绝不 seed 教员、考官或理论题**：R3 只能由真实内容 / 人力开启；ensure_schema 只写
  `growth_academy_settings` 的 enabled=0 默认行；
- 理论题 correctIndex / explanation 永不下发给考生（仅管理端题库接口返回）；
- 放行双人审批：审批人必须当前持有有效 atc.examiner 或 atc.instructor 资格，且不能
  是申请人或已签批人；达到 2 名不同审核人后才调用 access_engine.grant_qualification。
"""
from __future__ import annotations

import datetime as dt
import json
import logging
from typing import Any, Iterable, Optional, Sequence

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.access_engine import (
    get_qualifications,
    grant_qualification,
    has_qualification,
)
from app.services.audit_log import write as audit_write
from app.utils.json_compat import js_iso

log = logging.getLogger("cwfly.academy")

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------
SEAT_POSITIONS: tuple[str, ...] = ("GND", "DEL", "TWR", "APP", "CTR")
SEAT_QUALIFICATIONS: tuple[str, ...] = tuple(f"atc.seat.{p}" for p in SEAT_POSITIONS)

STATUSES: tuple[str, ...] = (
    "applied",
    "interview_scheduled",
    "interview_passed",
    "exam_passed",
    "sim_training",
    "sim_exam_passed",
    "final_review",
    "released",
    "rejected",
    "withdrawn",
)
# 申请进行中（占用「只能一个 active 申请」名额）。released 视为已结束，可再申请其它席位。
ACTIVE_APPLICATION_STATUSES: tuple[str, ...] = (
    "applied",
    "interview_scheduled",
    "interview_passed",
    "exam_passed",
    "sim_training",
    "sim_exam_passed",
    "final_review",
)
TERMINAL_STATUSES: tuple[str, ...] = ("released", "rejected", "withdrawn")

BOOKING_KINDS: tuple[str, ...] = ("training", "exam")
BOOKING_STATUSES: tuple[str, ...] = ("requested", "approved", "completed", "failed", "cancelled")
BOOKING_OCCUPYING_STATUSES: tuple[str, ...] = ("requested", "approved", "completed")

MAX_THEORY_ATTEMPTS = 3
REQUIRED_RELEASE_APPROVALS = 2
MAX_SLOT_DURATION = dt.timedelta(hours=24)
SLOT_PAST_GRACE = dt.timedelta(minutes=5)

# 合法状态迁移表（rejected / withdrawn 在除终态外的任意阶段允许）。
STATUS_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "applied": ("interview_scheduled", "interview_passed", "rejected", "withdrawn"),
    # interview_scheduled → interview_scheduled 表示改约面试时间。
    "interview_scheduled": ("interview_scheduled", "interview_passed", "rejected", "withdrawn"),
    "interview_passed": ("exam_passed", "rejected", "withdrawn"),
    "exam_passed": ("sim_training", "rejected", "withdrawn"),
    "sim_training": ("sim_exam_passed", "rejected", "withdrawn"),
    "sim_exam_passed": ("final_review", "rejected", "withdrawn"),
    "final_review": ("released", "rejected", "withdrawn"),
    "released": (),
    "rejected": (),
    "withdrawn": (),
}

# 默认配置：enabled=0（R3 必须由管理员显式开启，且仍需真实教员/考官/题库）。
DEFAULT_SETTINGS: dict[str, Any] = {
    "enabled": False,
    "passScore": 80,
    "minPilotMinutes": 60,
    "minAccountAgeHours": 24,
    "minInternshipMinutes": 60,
    "minTheoryQuestions": 5,
    "updatedBy": "",
    "updatedAt": None,
}
SETTINGS_KEYS: tuple[str, ...] = (
    "enabled",
    "passScore",
    "minPilotMinutes",
    "minAccountAgeHours",
    "minInternshipMinutes",
    "minTheoryQuestions",
)
SETTINGS_INT_BOUNDS: dict[str, tuple[int, int]] = {
    "passScore": (1, 100),
    "minPilotMinutes": (0, 100000),
    "minAccountAgeHours": (0, 100000),
    "minInternshipMinutes": (0, 1000000),
    "minTheoryQuestions": (1, 500),  # 硬门禁：至少 1 题，避免 0 题也能开放
}

QUESTION_PROMPT_MAX = 500
QUESTION_OPTION_MAX = 200
QUESTION_OPTIONS_MIN = 2
QUESTION_OPTIONS_MAX = 8
QUESTION_EXPLANATION_MAX = 1000
TEXT_MAX = 2000
NOTE_MAX = 1000


# ---------------------------------------------------------------------------
# 错误类型
# ---------------------------------------------------------------------------
class AcademyError(Exception):
    """业务错误：router 统一转成 `{success:false, message, code?, ...extra}`。"""

    def __init__(
        self,
        status_code: int,
        message: str,
        *,
        code: str = "",
        extra: Optional[dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.status_code = int(status_code)
        self.message = str(message)
        self.code = str(code or "")
        self.extra = dict(extra or {})


# ---------------------------------------------------------------------------
# 纯工具
# ---------------------------------------------------------------------------
def now_utc() -> dt.datetime:
    """UTC naive（与 MySQL DATETIME(3) 存储约定一致）。"""
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


def parse_dt(value: Any) -> Optional[dt.datetime]:
    """把 ISO 字符串 / datetime 解析为 UTC naive datetime；无法解析返回 None。"""
    if value is None or value == "":
        return None
    if isinstance(value, dt.datetime):
        if value.tzinfo is not None:
            return value.astimezone(dt.timezone.utc).replace(tzinfo=None)
        return value
    if isinstance(value, dt.date):
        return dt.datetime(value.year, value.month, value.day)
    raw = str(value).strip()
    if not raw:
        return None
    try:
        if raw.endswith(("Z", "z")):
            raw = raw[:-1] + "+00:00"
        parsed = dt.datetime.fromisoformat(raw)
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(dt.timezone.utc).replace(tzinfo=None)
    return parsed


def to_iso(value: Any) -> Any:
    """datetime → JS 风格 ISO（UTC、毫秒、Z）；其它值原样返回。"""
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return js_iso(value)
    if isinstance(value, dt.date):
        return value.isoformat()
    return value


def _as_int(value: Any, default: Optional[int] = None) -> Optional[int]:
    """宽松整数转换（排除 bool）；失败返回 default。"""
    if isinstance(value, bool) or value is None:
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else default
    if isinstance(value, str):
        raw = value.strip()
        if raw and (raw.isdigit() or (raw[0] == "-" and raw[1:].isdigit())):
            try:
                return int(raw)
            except ValueError:
                return default
    return default


def as_bool_flag(value: Any, default: bool = False) -> bool:
    """配置开关语义：1/true/yes/on 为真，0/false/no/off 为假。"""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        raw = value.strip().lower()
        if raw in ("1", "true", "yes", "on"):
            return True
        if raw in ("0", "false", "no", "off", ""):
            return False
    return default


def parse_passed(value: Any) -> Optional[bool]:
    """解析 `passed` 布尔值；无法识别返回 None。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        raw = value.strip().lower()
        if raw in ("true", "1", "yes"):
            return True
        if raw in ("false", "0", "no"):
            return False
    return None


def _text(value: Any, limit: int = TEXT_MAX) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        value = str(value)
    return value.strip()[:limit]


def _mapping(row: Any) -> dict[str, Any]:
    if row is None:
        return {}
    if hasattr(row, "_mapping"):
        return dict(row._mapping)
    if isinstance(row, dict):
        return row
    return {}


# ---------------------------------------------------------------------------
# 纯规则：席位 / 状态机 / 面试
# ---------------------------------------------------------------------------
def seat_qualification(position: Any) -> str:
    """意向席位 → 对应资格名称。"""
    return f"atc.seat.{str(position or '').strip().upper()}"


def valid_seat_qualification(qualification: Any) -> bool:
    return str(qualification or "").strip() in SEAT_QUALIFICATIONS


def can_transition(current: Any, target: Any) -> bool:
    """纯状态机：current 能否迁移到 target。"""
    cur = str(current or "")
    tgt = str(target or "")
    return tgt in STATUS_TRANSITIONS.get(cur, ())


def can_withdraw(status: Any) -> bool:
    return str(status or "") in ACTIVE_APPLICATION_STATUSES


def next_statuses(status: Any) -> tuple[str, ...]:
    return STATUS_TRANSITIONS.get(str(status or ""), ())


def interview_action(
    current_status: Any, result: Any, at: Optional[dt.datetime] = None
) -> tuple[bool, str, str]:
    """纯函数：面试动作 → (ok, target_status, 错误信息)。

    - scheduled：必须提供 at，仅 applied / interview_scheduled 可安排（支持改约）；
    - passed：applied（直接通过）或 interview_scheduled → interview_passed；
    - rejected：任意非终态 → rejected；
    - no_show：仅 interview_scheduled 可记录，状态保持（可由管理员改约或拒绝）。
    """
    cur = str(current_status or "")
    action = str(result or "")
    if action == "scheduled":
        if at is None:
            return False, cur, "安排面试需提供有效的面试时间 at"
        if cur not in ("applied", "interview_scheduled"):
            return False, cur, "当前状态不可安排面试"
        return True, "interview_scheduled", ""
    if action == "passed":
        if cur not in ("applied", "interview_scheduled"):
            return False, cur, "当前状态不可记录面试通过"
        return True, "interview_passed", ""
    if action == "rejected":
        if cur in TERMINAL_STATUSES:
            return False, cur, "申请已结束，无法再变更"
        return True, "rejected", ""
    if action == "no_show":
        if cur != "interview_scheduled":
            return False, cur, "仅已安排面试的申请可记录未到场"
        return True, cur, ""
    return False, cur, "无效的面试结果（scheduled/passed/rejected/no_show）"


def validate_application_payload(payload: Any) -> tuple[Optional[dict[str, str]], list[str]]:
    """申请表单校验（纯函数）。"""
    if not isinstance(payload, dict):
        return None, ["请求体必须为对象"]
    errors: list[str] = []
    position = str(payload.get("targetPosition") or "").strip().upper()
    if position not in SEAT_POSITIONS:
        errors.append("意向席位必须为 GND/DEL/TWR/APP/CTR 之一")
    motivation_raw = payload.get("motivation")
    motivation = motivation_raw.strip() if isinstance(motivation_raw, str) else ""
    if not motivation:
        errors.append("请填写申请动机")
    elif len(motivation) > TEXT_MAX:
        errors.append(f"申请动机过长（最多 {TEXT_MAX} 字）")
    experience_raw = payload.get("experience")
    experience = experience_raw.strip() if isinstance(experience_raw, str) else ""
    if len(experience) > TEXT_MAX:
        errors.append(f"经历说明过长（最多 {TEXT_MAX} 字）")
    if errors:
        return None, errors
    return (
        {"targetPosition": position, "motivation": motivation, "experience": experience},
        [],
    )


# ---------------------------------------------------------------------------
# 纯规则：R3 门禁
# ---------------------------------------------------------------------------
def evaluate_gate(
    settings: dict[str, Any],
    instructor_count: int,
    examiner_count: int,
    question_count: int,
) -> dict[str, Any]:
    """纯函数：R3 Go/No-Go 判定。四项全满足才 open。

    - enabled=1；
    - 至少 1 名有效 atc.instructor（不同 cid）；
    - 至少 1 名有效 atc.examiner（不同 cid）；
    - active 理论题数量 >= max(1, minTheoryQuestions)。
    """
    reasons: list[str] = []
    enabled = as_bool_flag((settings or {}).get("enabled"), default=False)
    min_questions = _as_int((settings or {}).get("minTheoryQuestions"))
    if min_questions is None:
        min_questions = int(DEFAULT_SETTINGS["minTheoryQuestions"])
    min_questions = max(1, min_questions)

    if not enabled:
        reasons.append("管理员尚未启用 ATC 培养学院（settings.enabled=0）")
    if int(instructor_count or 0) < 1:
        reasons.append("缺少有效的 atc.instructor 教员资格（至少 1 名）")
    if int(examiner_count or 0) < 1:
        reasons.append("缺少有效的 atc.examiner 考官资格（至少 1 名）")
    if int(question_count or 0) < min_questions:
        reasons.append(
            f"有效理论题不足：当前 {int(question_count or 0)} 题，至少需要 {min_questions} 题"
        )
    return {
        "open": not reasons,
        "reasons": reasons,
        "minTheoryQuestions": min_questions,
    }


def public_settings(settings: Optional[dict[str, Any]]) -> dict[str, Any]:
    src = settings or {}
    out: dict[str, Any] = {"enabled": as_bool_flag(src.get("enabled"), default=False)}
    for key in SETTINGS_KEYS:
        if key == "enabled":
            continue
        value = _as_int(src.get(key))
        out[key] = value if value is not None else int(DEFAULT_SETTINGS[key])
    return out


def public_gate_status(gate: dict[str, Any]) -> dict[str, Any]:
    """把 gate_status 投影为公开安全版本：不包含任何 cid / updatedBy 等标识。"""
    instructors = gate.get("instructors")
    examiners = gate.get("examiners")
    instructor_count = gate.get("instructorCount")
    examiner_count = gate.get("examinerCount")
    if instructor_count is None:
        instructor_count = len(instructors or [])
    if examiner_count is None:
        examiner_count = len(examiners or [])
    min_q = _as_int(gate.get("minTheoryQuestions"))
    if min_q is None:
        min_q = max(1, _as_int((gate.get("settings") or {}).get("minTheoryQuestions")) or 5)
    return {
        "open": bool(gate.get("open")),
        "reasons": [str(r) for r in (gate.get("reasons") or [])],
        "instructorCount": int(instructor_count or 0),
        "examinerCount": int(examiner_count or 0),
        "theoryQuestionCount": int(gate.get("theoryQuestionCount") or 0),
        "minTheoryQuestions": int(min_q),
        "requiredApprovals": REQUIRED_RELEASE_APPROVALS,
        "settings": public_settings(gate.get("settings") or {}),
    }


# ---------------------------------------------------------------------------
# 纯规则：配置 / 题库校验
# ---------------------------------------------------------------------------
def validate_settings_patch(
    existing: Optional[dict[str, Any]], patch: Any
) -> tuple[Optional[dict[str, Any]], list[str]]:
    """合并并校验学院配置补丁；返回 (merged_core_settings, errors)。"""
    if not isinstance(patch, dict):
        return None, ["请求体必须为对象"]
    base_src = existing or {}
    merged: dict[str, Any] = {
        "enabled": as_bool_flag(base_src.get("enabled", DEFAULT_SETTINGS["enabled"])),
    }
    for key in SETTINGS_INT_BOUNDS:
        value = _as_int(base_src.get(key))
        merged[key] = value if value is not None else int(DEFAULT_SETTINGS[key])

    known = [k for k in SETTINGS_KEYS if k in patch]
    if not known:
        return None, ["缺少可更新的配置字段"]

    errors: list[str] = []
    if "enabled" in patch:
        merged["enabled"] = as_bool_flag(patch.get("enabled"), default=False)
    for key, (low, high) in SETTINGS_INT_BOUNDS.items():
        if key not in patch:
            continue
        raw = patch.get(key)
        if isinstance(raw, bool):
            errors.append(f"{key} 必须为整数")
            continue
        value = _as_int(raw)
        if value is None:
            errors.append(f"{key} 必须为整数")
            continue
        if value < low or value > high:
            errors.append(f"{key} 必须在 {low}–{high} 之间")
            continue
        merged[key] = value
    if errors:
        return None, errors
    return merged, []


def validate_question(payload: Any) -> tuple[Optional[dict[str, Any]], list[str]]:
    """校验单道理论题（纯函数）。"""
    if not isinstance(payload, dict):
        return None, ["题目必须为对象"]
    errors: list[str] = []
    prompt_raw = payload.get("prompt")
    prompt = prompt_raw.strip() if isinstance(prompt_raw, str) else ""
    if not prompt:
        errors.append("题干不能为空")
    elif len(prompt) > QUESTION_PROMPT_MAX:
        errors.append(f"题干过长（最多 {QUESTION_PROMPT_MAX} 字）")

    options_raw = payload.get("options")
    options: Optional[list[str]] = None
    if not isinstance(options_raw, list):
        errors.append("options 必须为字符串数组")
    else:
        if len(options_raw) < QUESTION_OPTIONS_MIN:
            errors.append(f"选项至少 {QUESTION_OPTIONS_MIN} 个")
        elif len(options_raw) > QUESTION_OPTIONS_MAX:
            errors.append(f"选项最多 {QUESTION_OPTIONS_MAX} 个")
        cleaned: list[str] = []
        bad_option = False
        for item in options_raw:
            if not isinstance(item, str) or not item.strip():
                bad_option = True
                break
            text_value = item.strip()
            if len(text_value) > QUESTION_OPTION_MAX:
                errors.append(f"单个选项过长（最多 {QUESTION_OPTION_MAX} 字）")
                bad_option = True
                break
            cleaned.append(text_value)
        if bad_option:
            errors.append("选项不能为空且必须为字符串")
        else:
            options = cleaned

    correct = payload.get("correctIndex")
    if isinstance(correct, bool) or _as_int(correct) is None:
        errors.append("correctIndex 必须为整数")
    elif options is not None and not (0 <= _as_int(correct) < len(options)):  # type: ignore[operator]
        errors.append("correctIndex 超出选项范围")

    explanation_raw = payload.get("explanation")
    explanation = explanation_raw.strip() if isinstance(explanation_raw, str) else ""
    if len(explanation) > QUESTION_EXPLANATION_MAX:
        errors.append(f"解析过长（最多 {QUESTION_EXPLANATION_MAX} 字）")

    active = as_bool_flag(payload.get("active", True), default=True)

    if errors:
        return None, errors
    return (
        {
            "prompt": prompt,
            "options": options or [],
            "correctIndex": int(_as_int(correct) or 0),
            "explanation": explanation,
            "active": active,
        },
        [],
    )


# ---------------------------------------------------------------------------
# 纯规则：理论判分
# ---------------------------------------------------------------------------
def parse_options(raw: Any) -> list[str]:
    """optionsJson / options 数组 → 字符串列表。"""
    if isinstance(raw, list):
        return [str(x) for x in raw]
    if isinstance(raw, (bytes, bytearray)):
        try:
            raw = raw.decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            return []
    if isinstance(raw, str):
        try:
            value = json.loads(raw)
        except (TypeError, ValueError):
            return []
        if isinstance(value, list):
            return [str(x) for x in value]
    return []


def _question_options(question: dict[str, Any]) -> list[str]:
    if isinstance(question.get("options"), list):
        return [str(x) for x in question["options"]]
    return parse_options(question.get("optionsJson"))


def _coerce_index(value: Any, option_count: int) -> Optional[int]:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        idx = value
    elif isinstance(value, float) and value.is_integer():
        idx = int(value)
    elif isinstance(value, str):
        raw = value.strip()
        if not raw or not (raw.isdigit() or (raw[0] == "-" and raw[1:].isdigit())):
            return None
        idx = int(raw)
    else:
        return None
    if 0 <= idx < option_count:
        return idx
    return None


def normalize_theory_answers(
    answers: Any, questions: Sequence[dict[str, Any]]
) -> list[Optional[int]]:
    """把 answers（数组 / {questionId: index} / [{id, chosen}]）对齐到题目顺序。

    未作答、越界、类型错误一律视为 None（错误），不抛异常。
    """
    chosen_raw: list[Any] = [None] * len(questions)
    if isinstance(answers, dict):
        for i, q in enumerate(questions):
            qid = q.get("id")
            for key in (str(qid), qid):
                if key in answers:
                    chosen_raw[i] = answers[key]
                    break
    elif isinstance(answers, (list, tuple)):
        for i, q in enumerate(questions):
            if i >= len(answers):
                break
            item = answers[i]
            if isinstance(item, dict):
                chosen_raw[i] = (
                    item.get("chosen")
                    if "chosen" in item
                    else item.get("answer", item.get("index"))
                )
            else:
                chosen_raw[i] = item
    return [
        _coerce_index(value, len(_question_options(q)))
        for q, value in zip(questions, chosen_raw)
    ]


def score_theory(
    questions: Sequence[dict[str, Any]], answers: Any, pass_score: int = 80
) -> dict[str, Any]:
    """服务端判分（纯函数）。只返回分数/通过/正确数，不含任何正确答案或解析。"""
    total = len(list(questions))
    if total == 0:
        return {
            "score": 0,
            "passed": False,
            "correctCount": 0,
            "total": 0,
            "passScore": int(pass_score),
        }
    chosen = normalize_theory_answers(answers, questions)
    correct = 0
    for q, picked in zip(questions, chosen):
        right = _as_int(q.get("correctIndex"))
        if right is not None and picked is not None and picked == right:
            correct += 1
    score = int(round(100.0 * correct / total))
    return {
        "score": score,
        "passed": score >= int(pass_score),
        "correctCount": correct,
        "total": total,
        "passScore": int(pass_score),
    }


def can_start_theory(app_status: Any, attempts_used: Any) -> tuple[bool, str]:
    """纯函数：能否开始/提交理论考试。"""
    status = str(app_status or "")
    used = _as_int(attempts_used) or 0
    if status == "exam_passed":
        return False, "理论考试已通过，无需重复参加"
    if status != "interview_passed":
        return False, "仅面试通过后可参加理论考试"
    if used >= MAX_THEORY_ATTEMPTS:
        return False, f"理论考试机会已用完（最多 {MAX_THEORY_ATTEMPTS} 次）"
    return True, ""


# ---------------------------------------------------------------------------
# 纯规则：预约时段 / 回避 / 完成权限
# ---------------------------------------------------------------------------
def validate_slot(
    start: Optional[dt.datetime],
    end: Optional[dt.datetime],
    now: Optional[dt.datetime] = None,
) -> tuple[bool, str]:
    """纯函数：预约时段合法性。"""
    if start is None or end is None:
        return False, "预约时段格式无效（slotStart/slotEnd 需为 ISO 时间）"
    current = now or now_utc()
    if end <= start:
        return False, "预约结束时间必须晚于开始时间"
    if start < current - SLOT_PAST_GRACE:
        return False, "预约开始时间不能早于当前时间"
    if end - start > MAX_SLOT_DURATION:
        return False, "单次预约时长不能超过 24 小时"
    return True, ""


def slots_overlap(a_start: dt.datetime, a_end: dt.datetime, b_start: dt.datetime, b_end: dt.datetime) -> bool:
    return a_start < b_end and b_start < a_end


def check_examiner_avoidance(
    examiner_cid: Any,
    applicant_cid: Any,
    training_trainer_cids: Iterable[Any],
) -> tuple[bool, str]:
    """纯函数：考官回避规则（本人 / 本申请的带教教员不得担任考官）。"""
    examiner = str(examiner_cid or "").strip()
    applicant = str(applicant_cid or "").strip()
    if not examiner:
        return False, "请选择考官（examinerCid）"
    if applicant and examiner == applicant:
        return False, "考官不能是申请人本人"
    trainers = {str(t or "").strip() for t in (training_trainer_cids or []) if str(t or "").strip()}
    if examiner in trainers:
        return False, "考官不能与本次申请的带教教员为同一人（回避）"
    return True, ""


def booking_eligibility(
    kind: Any, app_status: Any, sim_training_done: Any
) -> tuple[bool, str]:
    """纯函数：预约类型对应的申请阶段要求。

    - training：exam_passed 起可约；已进入 sim_training 后允许复训/重约；
    - exam：必须处于 sim_training 且已完成至少一次培训（simTrainingDone=1）。
    """
    k = str(kind or "")
    status = str(app_status or "")
    if k == "training":
        if status not in ("exam_passed", "sim_training"):
            return False, "仅理论考试通过后可预约模拟机培训"
        return True, ""
    if k == "exam":
        if status != "sim_training":
            return False, "仅模拟机培训阶段可预约考核"
        if not as_bool_flag(sim_training_done, default=False):
            return False, "请先完成模拟机培训，再预约考核"
        return True, ""
    return False, "预约类型必须为 training 或 exam"


def can_complete_booking(
    *,
    kind: Any,
    reviewer_cid: Any,
    applicant_cid: Any,
    trainer_cid: Any,
    examiner_cid: Any,
    trainer_qualified: bool,
    examiner_qualified: bool,
    reviewer_is_manager: bool,
) -> tuple[bool, str]:
    """纯函数：管理员/导师确认预约结果的 reviewer 身份规则。

    - training：指定教员（当前持有效 atc.instructor）或学院管理员（atc.academy.manage）；
    - exam：指定考官（当前持有效 atc.examiner）或学院管理员；并且 booking.examinerCid
      本身必须当前仍持有效 atc.examiner 资格（最终考试必须由合格考官承接）；
    - 任何情况下申请人不能为自己的考核评分。
    """
    kind_s = str(kind or "")
    reviewer = str(reviewer_cid or "").strip()
    applicant = str(applicant_cid or "").strip()
    trainer = str(trainer_cid or "").strip()
    examiner = str(examiner_cid or "").strip()
    if not reviewer:
        return False, "缺少审核人"
    if applicant and reviewer == applicant:
        return False, "不能为自己的培训/考核评分"
    if kind_s == "training":
        if reviewer and reviewer == trainer:
            if not trainer_qualified:
                return False, "指定带教教员当前不具备有效 atc.instructor 资格"
            return True, ""
        if reviewer_is_manager:
            return True, ""
        return False, "只有指定带教教员或学院管理员可确认培训结果"
    if kind_s == "exam":
        if not examiner_qualified:
            return False, "指定考官当前不具备有效 atc.examiner 资格"
        if reviewer and reviewer == examiner:
            return True, ""
        if reviewer_is_manager:
            return True, ""
        return False, "只有指定考官或学院管理员可确认考核结果"
    return False, "未知预约类型"


# ---------------------------------------------------------------------------
# 纯规则：放行双人审批
# ---------------------------------------------------------------------------
def release_progress(
    approver_cids: Iterable[Any],
    candidate_cid: Any = None,
    required: int = REQUIRED_RELEASE_APPROVALS,
) -> dict[str, Any]:
    """纯函数：审批计数（按 cid 去重；required 最小为 2）。"""
    seen: list[str] = []
    for item in approver_cids or []:
        cid = str(item or "").strip()
        if cid and cid not in seen:
            seen.append(cid)
    candidate = str(candidate_cid or "").strip()
    duplicate = bool(candidate) and candidate in seen
    if candidate and not duplicate:
        seen.append(candidate)
    req = max(2, int(required or REQUIRED_RELEASE_APPROVALS))
    count = len(seen)
    return {
        "count": count,
        "required": req,
        "pending": count < req,
        "ready": count >= req,
        "duplicate": duplicate,
        "approvers": seen,
    }


def validate_release_approval(
    *,
    reviewer_cid: Any,
    applicant_cid: Any,
    qualified: bool,
    qualification: Any,
    target_position: Any,
    existing_qualifications: Iterable[Any] = (),
) -> tuple[bool, str, int]:
    """纯函数：校验放行审批人 / 放行资格；返回 (ok, message, http_status)。"""
    reviewer = str(reviewer_cid or "").strip()
    applicant = str(applicant_cid or "").strip()
    if not reviewer:
        return False, "缺少审批人", 403
    if applicant and reviewer == applicant:
        return False, "申请人不能审批自己的放行", 403
    if not qualified:
        return False, "审批人需具备有效 atc.examiner 或 atc.instructor 资格", 403
    qual = str(qualification or "").strip()
    if qual not in SEAT_QUALIFICATIONS:
        return False, "放行资格必须为 atc.seat.GND/DEL/TWR/APP/CTR 之一", 400
    expected = seat_qualification(target_position)
    if qual != expected:
        return False, "放行资格必须与申请目标席位一致（atc.seat.<席位>）", 400
    for item in existing_qualifications or []:
        if str(item or "").strip() != qual:
            return False, "本申请已有审批记录使用了不同的放行资格", 409
    return True, "", 200


# ---------------------------------------------------------------------------
# 行归一化
# ---------------------------------------------------------------------------
def normalize_settings(row: Any) -> dict[str, Any]:
    base = dict(DEFAULT_SETTINGS)
    data = _mapping(row)
    if not data:
        return base
    base["enabled"] = as_bool_flag(data.get("enabled"), default=False)
    for key in SETTINGS_INT_BOUNDS:
        value = _as_int(data.get(key))
        if value is not None:
            base[key] = value
    base["updatedBy"] = str(data.get("updatedBy") or "")
    base["updatedAt"] = to_iso(data.get("updatedAt"))
    return base


def normalize_application(row: Any) -> dict[str, Any]:
    data = _mapping(row)
    out: dict[str, Any] = {
        "id": _as_int(data.get("id")) or 0,
        "cid": str(data.get("cid") or ""),
        "targetPosition": str(data.get("targetPosition") or ""),
        "motivation": data.get("motivation") or "",
        "experience": data.get("experience") or "",
        "status": str(data.get("status") or ""),
        "interviewAt": to_iso(data.get("interviewAt")),
        "interviewBy": str(data.get("interviewBy") or ""),
        "interviewNote": data.get("interviewNote") or "",
        "theoryAttempts": _as_int(data.get("theoryAttempts")) or 0,
        "simTrainingDone": as_bool_flag(data.get("simTrainingDone"), default=False),
        "simExamScore": _as_int(data.get("simExamScore")),
        "simExamBy": str(data.get("simExamBy") or ""),
        "simExamAt": to_iso(data.get("simExamAt")),
        "internshipMinutes": _as_int(data.get("internshipMinutes")) or 0,
        "internshipNote": data.get("internshipNote") or "",
        "releasedAt": to_iso(data.get("releasedAt")),
        "createdAt": to_iso(data.get("createdAt")),
        "updatedAt": to_iso(data.get("updatedAt")),
    }
    out["targetQualification"] = seat_qualification(out["targetPosition"])
    if "username" in data and data.get("username") is not None:
        out["username"] = str(data.get("username") or "")
    return out


def normalize_booking(row: Any) -> dict[str, Any]:
    data = _mapping(row)
    return {
        "id": _as_int(data.get("id")) or 0,
        "applicationId": _as_int(data.get("applicationId")) or 0,
        "cid": str(data.get("cid") or ""),
        "kind": str(data.get("kind") or ""),
        "trainerCid": str(data.get("trainerCid") or ""),
        "examinerCid": str(data.get("examinerCid") or ""),
        "slotStart": to_iso(data.get("slotStart")),
        "slotEnd": to_iso(data.get("slotEnd")),
        "status": str(data.get("status") or ""),
        "resultScore": _as_int(data.get("resultScore")),
        "note": data.get("note") or "",
        "reviewedBy": str(data.get("reviewedBy") or ""),
        "reviewedAt": to_iso(data.get("reviewedAt")),
        "createdAt": to_iso(data.get("createdAt")),
    }


def normalize_question(row: Any, include_answer: bool = True) -> dict[str, Any]:
    data = _mapping(row)
    out: dict[str, Any] = {
        "id": _as_int(data.get("id")) or 0,
        "prompt": str(data.get("prompt") or ""),
        "options": parse_options(data.get("optionsJson", data.get("options"))),
    }
    if include_answer:
        out["correctIndex"] = _as_int(data.get("correctIndex"))
        out["explanation"] = str(data.get("explanation") or "")
        out["active"] = as_bool_flag(data.get("active"), default=True)
        out["createdBy"] = str(data.get("createdBy") or "")
        out["createdAt"] = to_iso(data.get("createdAt"))
    return out


def normalize_approval(row: Any) -> dict[str, Any]:
    data = _mapping(row)
    out: dict[str, Any] = {
        "id": _as_int(data.get("id")) or 0,
        "applicationId": _as_int(data.get("applicationId")) or 0,
        "cid": str(data.get("cid") or ""),
        "qualification": str(data.get("qualification") or ""),
        "note": data.get("note") or "",
        "createdAt": to_iso(data.get("createdAt")),
    }
    if "username" in data and data.get("username") is not None:
        out["username"] = str(data.get("username") or "")
    return out


def normalize_review(row: Any) -> dict[str, Any]:
    data = _mapping(row)
    out: dict[str, Any] = {
        "id": _as_int(data.get("id")) or 0,
        "applicationId": _as_int(data.get("applicationId")) or 0,
        "cid": str(data.get("cid") or ""),
        "stage": str(data.get("stage") or ""),
        "decision": str(data.get("decision") or ""),
        "note": data.get("note") or "",
        "createdAt": to_iso(data.get("createdAt")),
    }
    if "username" in data and data.get("username") is not None:
        out["username"] = str(data.get("username") or "")
    return out


def normalize_attempt(row: Any) -> dict[str, Any]:
    data = _mapping(row)
    return {
        "id": _as_int(data.get("id")) or 0,
        "applicationId": _as_int(data.get("applicationId")) or 0,
        "cid": str(data.get("cid") or ""),
        "answersJson": data.get("answersJson") or "",
        "score": _as_int(data.get("score")) or 0,
        "passed": as_bool_flag(data.get("passed"), default=False),
        "submittedAt": to_iso(data.get("submittedAt")),
    }


# ---------------------------------------------------------------------------
# Schema（幂等；不 seed 教员/考官/题库）
# ---------------------------------------------------------------------------
SCHEMA_STATEMENTS: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS `growth_academy_settings` ("
    "`id` TINYINT NOT NULL,"
    "`enabled` TINYINT(1) NOT NULL DEFAULT 0,"
    "`passScore` INT NOT NULL DEFAULT 80,"
    "`minPilotMinutes` INT NOT NULL DEFAULT 60,"
    "`minAccountAgeHours` INT NOT NULL DEFAULT 24,"
    "`minInternshipMinutes` INT NOT NULL DEFAULT 60,"
    "`minTheoryQuestions` INT NOT NULL DEFAULT 5,"
    "`updatedBy` VARCHAR(24) NOT NULL DEFAULT '',"
    "`updatedAt` DATETIME(3) NOT NULL,"
    "PRIMARY KEY (`id`)"
    ") DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci",
    "CREATE TABLE IF NOT EXISTS `growth_academy_applications` ("
    "`id` BIGINT NOT NULL AUTO_INCREMENT,"
    "`cid` VARCHAR(24) NOT NULL,"
    "`targetPosition` VARCHAR(8) NOT NULL,"
    "`motivation` TEXT NULL,"
    "`experience` TEXT NULL,"
    "`status` VARCHAR(32) NOT NULL DEFAULT 'applied',"
    "`interviewAt` DATETIME(3) NULL,"
    "`interviewBy` VARCHAR(24) NOT NULL DEFAULT '',"
    "`interviewNote` TEXT NULL,"
    "`theoryAttempts` INT NOT NULL DEFAULT 0,"
    "`simTrainingDone` TINYINT(1) NOT NULL DEFAULT 0,"
    "`simExamScore` INT NULL,"
    "`simExamBy` VARCHAR(24) NOT NULL DEFAULT '',"
    "`simExamAt` DATETIME(3) NULL,"
    "`internshipMinutes` INT NOT NULL DEFAULT 0,"
    "`internshipNote` TEXT NULL,"
    "`releasedAt` DATETIME(3) NULL,"
    "`createdAt` DATETIME(3) NOT NULL,"
    "`updatedAt` DATETIME(3) NOT NULL,"
    "PRIMARY KEY (`id`),"
    "KEY `idx_growth_academy_app_cid` (`cid`,`status`),"
    "KEY `idx_growth_academy_app_status` (`status`)"
    ") DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci",
    "CREATE TABLE IF NOT EXISTS `growth_academy_theory_questions` ("
    "`id` BIGINT NOT NULL AUTO_INCREMENT,"
    "`prompt` VARCHAR(500) NOT NULL,"
    "`optionsJson` TEXT NOT NULL,"
    "`correctIndex` INT NOT NULL,"
    "`explanation` VARCHAR(1000) NOT NULL DEFAULT '',"
    "`active` TINYINT(1) NOT NULL DEFAULT 1,"
    "`createdBy` VARCHAR(24) NOT NULL DEFAULT '',"
    "`createdAt` DATETIME(3) NOT NULL,"
    "PRIMARY KEY (`id`),"
    "KEY `idx_growth_academy_question_active` (`active`)"
    ") DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci",
    "CREATE TABLE IF NOT EXISTS `growth_academy_theory_attempts` ("
    "`id` BIGINT NOT NULL AUTO_INCREMENT,"
    "`applicationId` BIGINT NOT NULL,"
    "`cid` VARCHAR(24) NOT NULL,"
    "`answersJson` TEXT NULL,"
    "`score` INT NOT NULL DEFAULT 0,"
    "`passed` TINYINT(1) NOT NULL DEFAULT 0,"
    "`submittedAt` DATETIME(3) NOT NULL,"
    "PRIMARY KEY (`id`),"
    "KEY `idx_growth_academy_attempt_app` (`applicationId`),"
    "KEY `idx_growth_academy_attempt_cid` (`cid`)"
    ") DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci",
    "CREATE TABLE IF NOT EXISTS `growth_academy_bookings` ("
    "`id` BIGINT NOT NULL AUTO_INCREMENT,"
    "`applicationId` BIGINT NOT NULL,"
    "`cid` VARCHAR(24) NOT NULL,"
    "`kind` VARCHAR(16) NOT NULL,"
    "`trainerCid` VARCHAR(24) NOT NULL DEFAULT '',"
    "`examinerCid` VARCHAR(24) NOT NULL DEFAULT '',"
    "`slotStart` DATETIME(3) NOT NULL,"
    "`slotEnd` DATETIME(3) NOT NULL,"
    "`status` VARCHAR(16) NOT NULL DEFAULT 'requested',"
    "`resultScore` INT NULL,"
    "`note` TEXT NULL,"
    "`reviewedBy` VARCHAR(24) NOT NULL DEFAULT '',"
    "`reviewedAt` DATETIME(3) NULL,"
    "`createdAt` DATETIME(3) NOT NULL,"
    "PRIMARY KEY (`id`),"
    "KEY `idx_growth_academy_booking_app` (`applicationId`),"
    "KEY `idx_growth_academy_booking_status` (`status`),"
    "KEY `idx_growth_academy_booking_trainer` (`trainerCid`),"
    "KEY `idx_growth_academy_booking_examiner` (`examinerCid`)"
    ") DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci",
    "CREATE TABLE IF NOT EXISTS `growth_academy_reviews` ("
    "`id` BIGINT NOT NULL AUTO_INCREMENT,"
    "`applicationId` BIGINT NOT NULL,"
    "`cid` VARCHAR(24) NOT NULL DEFAULT '',"
    "`stage` VARCHAR(32) NOT NULL,"
    "`decision` VARCHAR(32) NOT NULL,"
    "`note` TEXT NULL,"
    "`createdAt` DATETIME(3) NOT NULL,"
    "PRIMARY KEY (`id`),"
    "KEY `idx_growth_academy_review_app` (`applicationId`)"
    ") DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci",
    "CREATE TABLE IF NOT EXISTS `growth_academy_release_approvals` ("
    "`id` BIGINT NOT NULL AUTO_INCREMENT,"
    "`applicationId` BIGINT NOT NULL,"
    "`cid` VARCHAR(24) NOT NULL,"
    "`qualification` VARCHAR(64) NOT NULL,"
    "`note` TEXT NULL,"
    "`createdAt` DATETIME(3) NOT NULL,"
    "PRIMARY KEY (`id`),"
    "UNIQUE KEY `uq_growth_academy_release` (`applicationId`,`cid`),"
    "KEY `idx_growth_academy_release_app` (`applicationId`)"
    ") DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci",
)

# 仅写 settings id=1 默认行（enabled=0）；不 seed 教员 / 考官 / 题库。
DEFAULT_SETTINGS_INSERT = (
    "INSERT IGNORE INTO `growth_academy_settings` "
    "(`id`, `enabled`, `passScore`, `minPilotMinutes`, `minAccountAgeHours`, "
    "`minInternshipMinutes`, `minTheoryQuestions`, `updatedBy`, `updatedAt`) "
    "VALUES (1, 0, 80, 60, 24, 60, 5, '', :now)"
)


async def _apply_schema(db: AsyncSession) -> None:
    try:
        for statement in SCHEMA_STATEMENTS:
            await db.execute(text(statement))
        await db.execute(text(DEFAULT_SETTINGS_INSERT), {"now": now_utc()})
        await db.commit()
    except Exception:
        await db.rollback()
        raise


async def ensure_schema(db: Optional[AsyncSession] = None) -> None:
    """幂等建表（CREATE TABLE IF NOT EXISTS）并补 settings 默认行。"""
    if db is not None:
        await _apply_schema(db)
        return
    from app.db.session import SessionLocal

    async with SessionLocal() as session:
        await _apply_schema(session)


# ---------------------------------------------------------------------------
# DB 行读取 helper
# ---------------------------------------------------------------------------
APP_COLUMNS = (
    "id",
    "cid",
    "targetPosition",
    "motivation",
    "experience",
    "status",
    "interviewAt",
    "interviewBy",
    "interviewNote",
    "theoryAttempts",
    "simTrainingDone",
    "simExamScore",
    "simExamBy",
    "simExamAt",
    "internshipMinutes",
    "internshipNote",
    "releasedAt",
    "createdAt",
    "updatedAt",
)
APP_SELECT_PLAIN = ", ".join(f"`{c}`" for c in APP_COLUMNS)
APP_SELECT_ALIASED = ", ".join(f"a.`{c}`" for c in APP_COLUMNS)

BOOKING_COLUMNS = (
    "id",
    "applicationId",
    "cid",
    "kind",
    "trainerCid",
    "examinerCid",
    "slotStart",
    "slotEnd",
    "status",
    "resultScore",
    "note",
    "reviewedBy",
    "reviewedAt",
    "createdAt",
)
BOOKING_SELECT_PLAIN = ", ".join(f"`{c}`" for c in BOOKING_COLUMNS)

QUESTION_COLUMNS = (
    "id",
    "prompt",
    "optionsJson",
    "correctIndex",
    "explanation",
    "active",
    "createdBy",
    "createdAt",
)
QUESTION_SELECT_PLAIN = ", ".join(f"`{c}`" for c in QUESTION_COLUMNS)


def _last_insert_id(result: Any) -> int:
    try:
        value = getattr(result, "lastrowid", None)
        if value:
            return int(value)
    except (TypeError, ValueError):
        pass
    return 0


async def _insert_id(db: AsyncSession, result: Any) -> int:
    value = _last_insert_id(result)
    if value:
        return value
    row = (await db.execute(text("SELECT LAST_INSERT_ID() AS id"))).first()
    return int(_mapping(row).get("id") or 0)


async def _insert_review(
    db: AsyncSession,
    application_id: int,
    cid: str,
    stage: str,
    decision: str,
    note: str,
    now: dt.datetime,
) -> None:
    await db.execute(
        text(
            "INSERT INTO `growth_academy_reviews` "
            "(`applicationId`, `cid`, `stage`, `decision`, `note`, `createdAt`) "
            "VALUES (:aid, :cid, :stage, :decision, :note, :now)"
        ),
        {
            "aid": int(application_id),
            "cid": str(cid or "")[:24],
            "stage": str(stage or "")[:32],
            "decision": str(decision or "")[:32],
            "note": str(note or "")[:NOTE_MAX],
            "now": now,
        },
    )


async def _audit(
    db: AsyncSession,
    action: str,
    detail: str,
    operator: str,
    app_id: Any = "",
) -> None:
    """业务事务提交后再写审计（audit_log.write 内部吞错并自行 commit）。"""
    await audit_write(
        db,
        action,
        detail,
        str(operator or ""),
        target_type="academy_application",
        target_id=app_id,
    )


async def _fetch_application(
    db: AsyncSession, application_id: int, *, for_update: bool = False
) -> Optional[dict[str, Any]]:
    sql = (
        f"SELECT {APP_SELECT_PLAIN} FROM `growth_academy_applications` WHERE `id`=:id"
    )
    if for_update:
        sql += " FOR UPDATE"
    row = (await db.execute(text(sql), {"id": int(application_id)})).first()
    return normalize_application(row) if row is not None else None


async def _fetch_booking(
    db: AsyncSession, booking_id: int, *, for_update: bool = False
) -> Optional[dict[str, Any]]:
    sql = f"SELECT {BOOKING_SELECT_PLAIN} FROM `growth_academy_bookings` WHERE `id`=:id"
    if for_update:
        sql += " FOR UPDATE"
    row = (await db.execute(text(sql), {"id": int(booking_id)})).first()
    return normalize_booking(row) if row is not None else None


async def get_application(db: AsyncSession, application_id: int) -> Optional[dict[str, Any]]:
    return await _fetch_application(db, application_id)


async def get_owned_application(
    db: AsyncSession, application_id: int, cid: str, *, for_update: bool = False
) -> dict[str, Any]:
    app = await _fetch_application(db, application_id, for_update=for_update)
    if app is None:
        raise AcademyError(404, "申请不存在")
    if app["cid"] != str(cid or ""):
        raise AcademyError(403, "无权访问该申请")
    return app


async def get_booking(db: AsyncSession, booking_id: int) -> Optional[dict[str, Any]]:
    return await _fetch_booking(db, booking_id)


# ---------------------------------------------------------------------------
# 配置 / 门禁
# ---------------------------------------------------------------------------
async def get_settings(db: AsyncSession) -> dict[str, Any]:
    """读取 settings id=1；读失败（表不存在等）时按 fail-closed 返回默认（enabled=0）。"""
    try:
        row = (
            await db.execute(
                text(
                    "SELECT `id`, `enabled`, `passScore`, `minPilotMinutes`, "
                    "`minAccountAgeHours`, `minInternshipMinutes`, `minTheoryQuestions`, "
                    "`updatedBy`, `updatedAt` FROM `growth_academy_settings` WHERE `id`=1"
                )
            )
        ).first()
    except Exception as exc:  # noqa: BLE001
        log.warning("[academy] 读取 settings 失败，按未开放处理: %s", exc)
        return dict(DEFAULT_SETTINGS)
    if row is None:
        return dict(DEFAULT_SETTINGS)
    return normalize_settings(row)


async def _active_holders(
    db: AsyncSession, qualification: str, now: dt.datetime
) -> list[dict[str, Any]]:
    """真实查询 growth_qualifications：active 且未过期（每人只计一次）。"""
    sql = (
        "SELECT `cid`, `qualification`, `scope`, `expiresAt` FROM `growth_qualifications` "
        "WHERE `qualification`=:q AND `status`='active' "
        "AND (`expiresAt` IS NULL OR `expiresAt` > :now) "
        "ORDER BY `cid` ASC, `expiresAt` DESC"
    )
    try:
        rows = (await db.execute(text(sql), {"q": qualification, "now": now})).all()
    except Exception as exc:  # noqa: BLE001
        log.warning("[academy] 读取 %s 资格失败: %s", qualification, exc)
        return []
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for row in rows:
        data = _mapping(row)
        cid = str(data.get("cid") or "").strip()
        if not cid or cid in seen:
            continue
        seen.add(cid)
        out.append(
            {
                "cid": cid,
                "qualification": str(data.get("qualification") or qualification),
                "scope": str(data.get("scope") or ""),
                "expiresAt": to_iso(data.get("expiresAt")),
            }
        )
    return out


async def count_active_questions(db: AsyncSession) -> int:
    try:
        row = (
            await db.execute(
                text(
                    "SELECT COUNT(*) AS `cnt` FROM `growth_academy_theory_questions` "
                    "WHERE `active`=1"
                )
            )
        ).first()
    except Exception as exc:  # noqa: BLE001
        log.warning("[academy] 统计理论题失败: %s", exc)
        return 0
    return int(_mapping(row).get("cnt") or 0)


async def gate_status(db: AsyncSession) -> dict[str, Any]:
    """R3 Go/No-Go 硬门禁（真实查询；缺任何一项均 open=False 并给出 reasons）。

    返回：{open, reasons, instructors:[{cid,qualification,scope,expiresAt}],
          examiners:[...], instructorCount, examinerCount, theoryQuestionCount,
          minTheoryQuestions, settings}
    """
    settings = await get_settings(db)
    now = now_utc()
    instructors = await _active_holders(db, "atc.instructor", now)
    examiners = await _active_holders(db, "atc.examiner", now)
    question_count = await count_active_questions(db)
    evaluated = evaluate_gate(
        settings, len(instructors), len(examiners), question_count
    )
    return {
        "open": bool(evaluated["open"]),
        "reasons": list(evaluated["reasons"]),
        "instructors": instructors,
        "examiners": examiners,
        "instructorCount": len(instructors),
        "examinerCount": len(examiners),
        "theoryQuestionCount": question_count,
        "minTheoryQuestions": int(evaluated["minTheoryQuestions"]),
        "settings": settings,
    }


async def require_open(db: AsyncSession) -> dict[str, Any]:
    """门禁未开时抛 403 ACADEMY_NOT_OPEN（附 reasons）。"""
    gate = await gate_status(db)
    if not gate["open"]:
        raise AcademyError(
            403,
            "ATC 学院尚未开放",
            code="ACADEMY_NOT_OPEN",
            extra={"reasons": gate["reasons"]},
        )
    return gate


async def update_settings(
    db: AsyncSession, patch: Any, actor_cid: str
) -> dict[str, Any]:
    """管理员更新学院配置；返回最新 gate_status。"""
    existing = await get_settings(db)
    merged, errors = validate_settings_patch(existing, patch)
    if errors or merged is None:
        raise AcademyError(400, "；".join(errors or ["配置校验失败"]))
    now = now_utc()
    await db.execute(
        text(
            "INSERT INTO `growth_academy_settings` "
            "(`id`, `enabled`, `passScore`, `minPilotMinutes`, `minAccountAgeHours`, "
            "`minInternshipMinutes`, `minTheoryQuestions`, `updatedBy`, `updatedAt`) "
            "VALUES (1, :enabled, :passScore, :minPilotMinutes, :minAccountAgeHours, "
            ":minInternshipMinutes, :minTheoryQuestions, :by, :now) "
            "ON DUPLICATE KEY UPDATE `enabled`=VALUES(`enabled`), "
            "`passScore`=VALUES(`passScore`), `minPilotMinutes`=VALUES(`minPilotMinutes`), "
            "`minAccountAgeHours`=VALUES(`minAccountAgeHours`), "
            "`minInternshipMinutes`=VALUES(`minInternshipMinutes`), "
            "`minTheoryQuestions`=VALUES(`minTheoryQuestions`), "
            "`updatedBy`=VALUES(`updatedBy`), `updatedAt`=VALUES(`updatedAt`)"
        ),
        {
            "enabled": 1 if merged["enabled"] else 0,
            "passScore": int(merged["passScore"]),
            "minPilotMinutes": int(merged["minPilotMinutes"]),
            "minAccountAgeHours": int(merged["minAccountAgeHours"]),
            "minInternshipMinutes": int(merged["minInternshipMinutes"]),
            "minTheoryQuestions": int(merged["minTheoryQuestions"]),
            "by": str(actor_cid or "")[:24],
            "now": now,
        },
    )
    await db.commit()
    changed = {
        k: merged[k] for k in SETTINGS_KEYS if merged.get(k) != existing.get(k)
    }
    await audit_write(
        db,
        "academy.config.update",
        f"更新 ATC 学院配置：{json.dumps(changed, ensure_ascii=False)}",
        str(actor_cid or ""),
        target_type="academy_settings",
        target_id=1,
    )
    return await gate_status(db)


# ---------------------------------------------------------------------------
# 资格提示（仅提示，不阻断申请）
# ---------------------------------------------------------------------------
async def eligibility_hints(
    db: AsyncSession, cid: str, settings: dict[str, Any]
) -> dict[str, Any]:
    pilot_minutes = 0
    account_age_hours = 0.0
    now = now_utc()
    try:
        row = (
            await db.execute(
                text(
                    "SELECT `createdAt`, `totalPilotTime` FROM `User` WHERE `cid`=:cid LIMIT 1"
                ),
                {"cid": str(cid)},
            )
        ).first()
        data = _mapping(row)
        created = parse_dt(data.get("createdAt"))
        if created is not None:
            account_age_hours = max(0.0, (now - created).total_seconds() / 3600.0)
        pilot_minutes = _as_int(data.get("totalPilotTime")) or 0
    except Exception as exc:  # noqa: BLE001
        log.debug("[academy] eligibility 查询失败: %s", exc)
    try:
        mins = _as_int((settings or {}).get("minPilotMinutes")) or 0
        age_h = _as_int((settings or {}).get("minAccountAgeHours")) or 0
    except Exception:  # noqa: BLE001
        mins, age_h = 0, 0
    missing: list[str] = []
    hints: list[str] = []
    if pilot_minutes < mins:
        short = mins - pilot_minutes
        hints.append(f"累计飞行时长要求 {mins} 分钟（当前 {pilot_minutes} 分钟，还差 {short} 分钟）")
        missing.append(f"累计飞行时长还差 {short} 分钟")
    if account_age_hours < age_h:
        short_h = round(age_h - account_age_hours, 1)
        hints.append(f"账号注册时长要求 {age_h} 小时（当前 {round(account_age_hours, 1)} 小时）")
        missing.append(f"账号注册时长还差 {short_h} 小时")
    return {
        "eligible": not missing,
        "pilotMinutes": int(pilot_minutes),
        "accountAgeHours": round(account_age_hours, 1),
        "minPilotMinutes": int(mins),
        "minAccountAgeHours": int(age_h),
        "missing": missing,
        "hints": hints,
    }


# ---------------------------------------------------------------------------
# 申请
# ---------------------------------------------------------------------------
async def list_my_applications(db: AsyncSession, cid: str) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                f"SELECT {APP_SELECT_PLAIN} FROM `growth_academy_applications` "
                "WHERE `cid`=:cid ORDER BY `id` DESC LIMIT 50"
            ),
            {"cid": str(cid)},
        )
    ).all()
    return [normalize_application(r) for r in rows]


async def apply(
    db: AsyncSession, cid: str, payload: Any, actor_cid: Optional[str] = None
) -> dict[str, Any]:
    """提交申请（gate 开放 + 单活跃申请 + 校验表单）。"""
    await require_open(db)
    form, errors = validate_application_payload(payload)
    if errors or form is None:
        raise AcademyError(400, "；".join(errors or ["申请表单校验失败"]))
    cid_s = str(cid or "")
    placeholders = ", ".join(f":s{i}" for i in range(len(ACTIVE_APPLICATION_STATUSES)))
    params: dict[str, Any] = {"cid": cid_s}
    params.update({f"s{i}": st for i, st in enumerate(ACTIVE_APPLICATION_STATUSES)})
    existing = (
        await db.execute(
            text(
                "SELECT `id` FROM `growth_academy_applications` "
                f"WHERE `cid`=:cid AND `status` IN ({placeholders}) ORDER BY `id` DESC LIMIT 1"
            ),
            params,
        )
    ).first()
    if existing is not None:
        raise AcademyError(409, "您已有进行中的申请，请先完成或撤回后再提交")
    now = now_utc()
    result = await db.execute(
        text(
            "INSERT INTO `growth_academy_applications` "
            "(`cid`, `targetPosition`, `motivation`, `experience`, `status`, "
            "`theoryAttempts`, `simTrainingDone`, `internshipMinutes`, `createdAt`, `updatedAt`) "
            "VALUES (:cid, :pos, :motivation, :experience, 'applied', 0, 0, 0, :now, :now)"
        ),
        {
            "cid": cid_s,
            "pos": form["targetPosition"],
            "motivation": form["motivation"],
            "experience": form["experience"],
            "now": now,
        },
    )
    app_id = await _insert_id(db, result)
    await db.commit()
    await _audit(
        db,
        "academy.apply",
        f"提交 ATC 培养学院申请（意向 {form['targetPosition']}）",
        actor_cid or cid_s,
        app_id,
    )
    app = await get_application(db, app_id)
    if app is None:
        raise AcademyError(500, "申请创建失败，请稍后重试")
    return app


async def get_me(db: AsyncSession, cid: str) -> dict[str, Any]:
    gate = await gate_status(db)
    applications = await list_my_applications(db, cid)
    current_app: Optional[dict[str, Any]] = None
    for item in applications:
        if item.get("status") in ACTIVE_APPLICATION_STATUSES:
            current_app = item
            break
    if current_app is None and applications:
        current_app = applications[0]
    bookings = await list_my_bookings(db, cid)
    eligibility = await eligibility_hints(db, cid, gate["settings"])
    try:
        qualifications = await get_qualifications(db, str(cid))
    except Exception:  # noqa: BLE001
        qualifications = []
    return {
        "application": current_app,
        "applications": applications,
        "bookings": bookings,
        "eligibility": eligibility,
        "qualifications": qualifications,
        "gate": public_gate_status(gate),
    }


async def withdraw(
    db: AsyncSession, application_id: int, cid: str, actor_cid: Optional[str] = None
) -> dict[str, Any]:
    await require_open(db)
    app = await get_owned_application(db, application_id, cid, for_update=True)
    if not can_withdraw(app["status"]):
        raise AcademyError(409, "当前申请状态不可撤回")
    now = now_utc()
    await db.execute(
        text(
            "UPDATE `growth_academy_applications` SET `status`='withdrawn', "
            "`updatedAt`=:now WHERE `id`=:id"
        ),
        {"id": int(application_id), "now": now},
    )
    await _insert_review(
        db, application_id, cid, "withdraw", "withdrawn", "申请人撤回申请", now
    )
    await db.commit()
    await _audit(
        db,
        "academy.withdraw",
        f"撤回 ATC 学院申请（原状态 {app['status']}）",
        actor_cid or cid,
        application_id,
    )
    return await get_application(db, application_id) or {}


# ---------------------------------------------------------------------------
# 理论题管理（管理员）
# ---------------------------------------------------------------------------
async def list_questions_admin(db: AsyncSession) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                f"SELECT {QUESTION_SELECT_PLAIN} FROM `growth_academy_theory_questions` "
                "ORDER BY `id` ASC LIMIT 500"
            )
        )
    ).all()
    return [normalize_question(r, include_answer=True) for r in rows]


async def _load_active_questions(db: AsyncSession) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                f"SELECT {QUESTION_SELECT_PLAIN} FROM `growth_academy_theory_questions` "
                "WHERE `active`=1 ORDER BY `id` ASC LIMIT 500"
            )
        )
    ).all()
    return [normalize_question(r, include_answer=True) for r in rows]


async def create_question(
    db: AsyncSession, payload: Any, actor_cid: str
) -> dict[str, Any]:
    question, errors = validate_question(payload)
    if errors or question is None:
        raise AcademyError(400, "；".join(errors or ["题目校验失败"]))
    now = now_utc()
    result = await db.execute(
        text(
            "INSERT INTO `growth_academy_theory_questions` "
            "(`prompt`, `optionsJson`, `correctIndex`, `explanation`, `active`, `createdBy`, `createdAt`) "
            "VALUES (:prompt, :options, :correct, :explanation, :active, :by, :now)"
        ),
        {
            "prompt": question["prompt"],
            "options": json.dumps(question["options"], ensure_ascii=False),
            "correct": int(question["correctIndex"]),
            "explanation": question["explanation"],
            "active": 1 if question["active"] else 0,
            "by": str(actor_cid or "")[:24],
            "now": now,
        },
    )
    qid = await _insert_id(db, result)
    await db.commit()
    await audit_write(
        db,
        "academy.theory.question.create",
        f"新增理论题 #{qid}",
        str(actor_cid or ""),
        target_type="academy_theory_question",
        target_id=qid,
    )
    row = (
        await db.execute(
            text(
                f"SELECT {QUESTION_SELECT_PLAIN} FROM `growth_academy_theory_questions` WHERE `id`=:id"
            ),
            {"id": qid},
        )
    ).first()
    return normalize_question(row, include_answer=True)


async def update_question(
    db: AsyncSession, question_id: int, payload: Any, actor_cid: str
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                f"SELECT {QUESTION_SELECT_PLAIN} FROM `growth_academy_theory_questions` WHERE `id`=:id"
            ),
            {"id": int(question_id)},
        )
    ).first()
    if row is None:
        raise AcademyError(404, "理论题不存在")
    existing = normalize_question(row, include_answer=True)
    if not isinstance(payload, dict):
        raise AcademyError(400, "请求体必须为对象")
    merged_payload = {
        "prompt": existing["prompt"],
        "options": existing["options"],
        "correctIndex": existing["correctIndex"],
        "explanation": existing["explanation"],
        "active": existing["active"],
    }
    for key in ("prompt", "options", "correctIndex", "explanation", "active"):
        if key in payload:
            merged_payload[key] = payload[key]
    question, errors = validate_question(merged_payload)
    if errors or question is None:
        raise AcademyError(400, "；".join(errors or ["题目校验失败"]))
    await db.execute(
        text(
            "UPDATE `growth_academy_theory_questions` SET `prompt`=:prompt, "
            "`optionsJson`=:options, `correctIndex`=:correct, `explanation`=:explanation, "
            "`active`=:active WHERE `id`=:id"
        ),
        {
            "prompt": question["prompt"],
            "options": json.dumps(question["options"], ensure_ascii=False),
            "correct": int(question["correctIndex"]),
            "explanation": question["explanation"],
            "active": 1 if question["active"] else 0,
            "id": int(question_id),
        },
    )
    await db.commit()
    await audit_write(
        db,
        "academy.theory.question.update",
        f"更新理论题 #{question_id}",
        str(actor_cid or ""),
        target_type="academy_theory_question",
        target_id=question_id,
    )
    updated = (
        await db.execute(
            text(
                f"SELECT {QUESTION_SELECT_PLAIN} FROM `growth_academy_theory_questions` WHERE `id`=:id"
            ),
            {"id": int(question_id)},
        )
    ).first()
    return normalize_question(updated, include_answer=True)


async def delete_question(
    db: AsyncSession, question_id: int, actor_cid: str
) -> dict[str, Any]:
    result = await db.execute(
        text("DELETE FROM `growth_academy_theory_questions` WHERE `id`=:id"),
        {"id": int(question_id)},
    )
    if int(getattr(result, "rowcount", 0) or 0) == 0:
        await db.rollback()
        raise AcademyError(404, "理论题不存在")
    await db.commit()
    await audit_write(
        db,
        "academy.theory.question.delete",
        f"删除理论题 #{question_id}",
        str(actor_cid or ""),
        target_type="academy_theory_question",
        target_id=question_id,
    )
    return {"deleted": True, "id": int(question_id)}


async def import_questions(
    db: AsyncSession, payload: Any, actor_cid: str
) -> dict[str, Any]:
    """批量导入理论题（管理员提供；本模块不 seed 任何题目）。"""
    questions_raw = payload.get("questions") if isinstance(payload, dict) else None
    if not isinstance(questions_raw, list) or not questions_raw:
        raise AcademyError(400, "questions 必须为非空数组")
    if len(questions_raw) > 500:
        raise AcademyError(400, "单次最多导入 500 题")
    cleaned: list[dict[str, Any]] = []
    error_messages: list[str] = []
    for index, item in enumerate(questions_raw):
        question, errors = validate_question(item)
        if errors or question is None:
            error_messages.append(f"第 {index + 1} 题：{'；'.join(errors)}")
        elif question is not None:
            cleaned.append(question)
    if error_messages:
        raise AcademyError(400, "题库校验失败：" + " | ".join(error_messages[:5]))
    now = now_utc()
    for question in cleaned:
        await db.execute(
            text(
                "INSERT INTO `growth_academy_theory_questions` "
                "(`prompt`, `optionsJson`, `correctIndex`, `explanation`, `active`, `createdBy`, `createdAt`) "
                "VALUES (:prompt, :options, :correct, :explanation, :active, :by, :now)"
            ),
            {
                "prompt": question["prompt"],
                "options": json.dumps(question["options"], ensure_ascii=False),
                "correct": int(question["correctIndex"]),
                "explanation": question["explanation"],
                "active": 1 if question["active"] else 0,
                "by": str(actor_cid or "")[:24],
                "now": now,
            },
        )
    await db.commit()
    total = await count_active_questions(db)
    await audit_write(
        db,
        "academy.theory.questions.import",
        f"批量导入理论题 {len(cleaned)} 题",
        str(actor_cid or ""),
        target_type="academy_theory_question",
        target_id="batch",
    )
    return {"imported": len(cleaned), "theoryQuestionCount": total, "total": total}


# ---------------------------------------------------------------------------
# 理论考试
# ---------------------------------------------------------------------------
async def start_theory(
    db: AsyncSession, application_id: int, cid: str
) -> dict[str, Any]:
    await require_open(db)
    app = await get_owned_application(db, application_id, cid)
    status = app["status"]
    used = int(app.get("theoryAttempts") or 0)
    ok, reason = can_start_theory(status, used)
    if not ok:
        if status == "interview_passed" and used >= MAX_THEORY_ATTEMPTS:
            raise AcademyError(
                429, reason, code="THEORY_ATTEMPTS_EXCEEDED"
            )
        raise AcademyError(409, reason)
    settings = await get_settings(db)
    questions = await _load_active_questions(db)
    if not questions:
        raise AcademyError(409, "暂无可用理论题，请联系管理员")
    pass_score = int(_as_int(settings.get("passScore")) or 80)
    return {
        "questions": [
            {"id": q["id"], "prompt": q["prompt"], "options": q["options"]}
            for q in questions
        ],
        "passScore": pass_score,
        "total": len(questions),
        "attemptNo": used + 1,
        "maxAttempts": MAX_THEORY_ATTEMPTS,
        "remainingAttempts": max(0, MAX_THEORY_ATTEMPTS - used),
    }


async def submit_theory(
    db: AsyncSession, application_id: int, cid: str, payload: Any
) -> dict[str, Any]:
    """服务端判分并落库；不下发正确答案 / 解析；限制最多 3 次。"""
    await require_open(db)
    app = await get_owned_application(db, application_id, cid, for_update=True)
    status = app["status"]
    used = int(app.get("theoryAttempts") or 0)
    ok, reason = can_start_theory(status, used)
    if not ok:
        if status == "interview_passed" and used >= MAX_THEORY_ATTEMPTS:
            raise AcademyError(429, reason, code="THEORY_ATTEMPTS_EXCEEDED")
        raise AcademyError(409, reason)
    answers = payload.get("answers") if isinstance(payload, dict) else None
    if not isinstance(answers, (list, dict)):
        raise AcademyError(400, "请提交 answers 数组（按题目顺序）或 {questionId: index} 对象")
    settings = await get_settings(db)
    pass_score = int(_as_int(settings.get("passScore")) or 80)
    questions = await _load_active_questions(db)
    if not questions:
        raise AcademyError(409, "暂无可用理论题，请联系管理员")
    result = score_theory(questions, answers, pass_score)
    chosen = normalize_theory_answers(answers, questions)
    passed = bool(result["passed"])
    new_attempts = used + 1
    new_status = "exam_passed" if passed else status
    now = now_utc()
    await db.execute(
        text(
            "INSERT INTO `growth_academy_theory_attempts` "
            "(`applicationId`, `cid`, `answersJson`, `score`, `passed`, `submittedAt`) "
            "VALUES (:aid, :cid, :answers, :score, :passed, :now)"
        ),
        {
            "aid": int(application_id),
            "cid": str(cid or "")[:24],
            "answers": json.dumps(chosen, ensure_ascii=False),
            "score": int(result["score"]),
            "passed": 1 if passed else 0,
            "now": now,
        },
    )
    await db.execute(
        text(
            "UPDATE `growth_academy_applications` SET `theoryAttempts`=:attempts, "
            "`status`=:status, `updatedAt`=:now WHERE `id`=:id"
        ),
        {
            "attempts": new_attempts,
            "status": new_status,
            "now": now,
            "id": int(application_id),
        },
    )
    await _insert_review(
        db,
        application_id,
        cid,
        "theory",
        "passed" if passed else "failed",
        f"第 {new_attempts} 次理论考试，得分 {result['score']}（{result['correctCount']}/{result['total']}）",
        now,
    )
    await db.commit()
    await _audit(
        db,
        "academy.theory.passed" if passed else "academy.theory.failed",
        f"理论考试第 {new_attempts} 次：得分 {result['score']}，{'通过' if passed else '未通过'}",
        cid or app["cid"],
        application_id,
    )
    return {
        "score": int(result["score"]),
        "passed": passed,
        "correctCount": int(result["correctCount"]),
        "total": int(result["total"]),
        "passScore": pass_score,
        "attemptsUsed": new_attempts,
        "attemptsRemaining": max(0, MAX_THEORY_ATTEMPTS - new_attempts),
        "status": new_status,
    }


# ---------------------------------------------------------------------------
# 预约
# ---------------------------------------------------------------------------
async def list_my_bookings(db: AsyncSession, cid: str) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                f"SELECT {BOOKING_SELECT_PLAIN} FROM `growth_academy_bookings` "
                "WHERE `cid`=:cid ORDER BY `id` DESC LIMIT 200"
            ),
            {"cid": str(cid)},
        )
    ).all()
    return [normalize_booking(r) for r in rows]


async def list_bookings_for_application(
    db: AsyncSession, application_id: int
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                f"SELECT {BOOKING_SELECT_PLAIN} FROM `growth_academy_bookings` "
                "WHERE `applicationId`=:aid ORDER BY `id` DESC LIMIT 200"
            ),
            {"aid": int(application_id)},
        )
    ).all()
    return [normalize_booking(r) for r in rows]


async def _training_trainers(db: AsyncSession, application_id: int) -> list[str]:
    rows = (
        await db.execute(
            text(
                "SELECT DISTINCT `trainerCid` FROM `growth_academy_bookings` "
                "WHERE `applicationId`=:aid AND `kind`='training' "
                "AND `status` IN ('requested','approved','completed') "
                "AND `trainerCid` <> ''"
            ),
            {"aid": int(application_id)},
        )
    ).all()
    out: list[str] = []
    for row in rows:
        cid = str(_mapping(row).get("trainerCid") or "").strip()
        if cid and cid not in out:
            out.append(cid)
    return out


async def _staff_slot_conflict(
    db: AsyncSession,
    staff_cid: str,
    slot_start: dt.datetime,
    slot_end: dt.datetime,
) -> bool:
    """同一教员/考官在重叠时段是否已有占用中的预约（requested/approved/completed）。"""
    row = (
        await db.execute(
            text(
                "SELECT `id` FROM `growth_academy_bookings` "
                "WHERE `status` IN ('requested','approved','completed') "
                "AND `slotStart` < :s_end AND `slotEnd` > :s_start "
                "AND (`trainerCid`=:cid OR `examinerCid`=:cid) LIMIT 1"
            ),
            {"s_end": slot_end, "s_start": slot_start, "cid": str(staff_cid or "")},
        )
    ).first()
    return row is not None


async def create_booking(
    db: AsyncSession,
    application_id: int,
    cid: str,
    payload: Any,
    actor_cid: Optional[str] = None,
) -> dict[str, Any]:
    """学员预约培训 / 考核。"""
    await require_open(db)
    app = await get_owned_application(db, application_id, cid, for_update=True)
    body = payload if isinstance(payload, dict) else {}
    kind = str(body.get("kind") or "").strip().lower()
    if kind not in BOOKING_KINDS:
        raise AcademyError(400, "预约类型必须为 training 或 exam")
    slot_start = parse_dt(body.get("slotStart"))
    slot_end = parse_dt(body.get("slotEnd"))
    ok_slot, slot_reason = validate_slot(slot_start, slot_end)
    if not ok_slot or slot_start is None or slot_end is None:
        raise AcademyError(400, slot_reason)
    note_raw = body.get("note")
    note = note_raw.strip() if isinstance(note_raw, str) else ""
    if len(note) > NOTE_MAX:
        raise AcademyError(400, f"备注过长（最多 {NOTE_MAX} 字）")
    ok_phase, phase_reason = booking_eligibility(
        kind, app["status"], app.get("simTrainingDone")
    )
    if not ok_phase:
        raise AcademyError(409, phase_reason)

    trainer_cid = str(body.get("trainerCid") or "").strip()[:24]
    examiner_cid = str(body.get("examinerCid") or "").strip()[:24]
    now = now_utc()

    if kind == "training":
        if not trainer_cid or trainer_cid == app["cid"]:
            raise AcademyError(400, "请选择带教教员（trainerCid 不能为本人）")
        if not await has_qualification(db, trainer_cid, "atc.instructor"):
            raise AcademyError(400, "所选带教教员不具备有效的 atc.instructor 资格")
        if await _staff_slot_conflict(db, trainer_cid, slot_start, slot_end):
            raise AcademyError(409, "该教员在所选时段已有其他预约，请改选时段")
        examiner_cid = ""
    else:
        if not examiner_cid:
            raise AcademyError(400, "请选择考官（examinerCid）")
        if not await has_qualification(db, examiner_cid, "atc.examiner"):
            raise AcademyError(400, "所选考官不具备有效的 atc.examiner 资格")
        trainers = await _training_trainers(db, application_id)
        ok_avoid, avoid_reason = check_examiner_avoidance(
            examiner_cid, app["cid"], trainers
        )
        if not ok_avoid:
            raise AcademyError(400, avoid_reason, code="EXAMINER_CONFLICT")
        if await _staff_slot_conflict(db, examiner_cid, slot_start, slot_end):
            raise AcademyError(409, "该考官在所选时段已有其他预约，请改选时段")
        trainer_cid = ""

    result = await db.execute(
        text(
            "INSERT INTO `growth_academy_bookings` "
            "(`applicationId`, `cid`, `kind`, `trainerCid`, `examinerCid`, `slotStart`, `slotEnd`, "
            "`status`, `note`, `createdAt`) "
            "VALUES (:aid, :cid, :kind, :trainer, :examiner, :s_start, :s_end, 'requested', :note, :now)"
        ),
        {
            "aid": int(application_id),
            "cid": app["cid"],
            "kind": kind,
            "trainer": trainer_cid,
            "examiner": examiner_cid,
            "s_start": slot_start,
            "s_end": slot_end,
            "note": note,
            "now": now,
        },
    )
    booking_id = await _insert_id(db, result)
    if kind == "training" and app["status"] == "exam_passed":
        await db.execute(
            text(
                "UPDATE `growth_academy_applications` SET `status`='sim_training', "
                "`updatedAt`=:now WHERE `id`=:id"
            ),
            {"now": now, "id": int(application_id)},
        )
    await db.commit()
    await _audit(
        db,
        f"academy.booking.{kind}.create",
        f"预约 {kind}（{slot_start.isoformat()} ~ {slot_end.isoformat()}）",
        actor_cid or cid,
        application_id,
    )
    return {
        "booking": await _fetch_booking(db, booking_id) or {},
        "application": await get_application(db, application_id) or {},
    }


async def cancel_booking(
    db: AsyncSession, booking_id: int, actor_cid: str, is_admin: bool = False
) -> dict[str, Any]:
    """取消预约（本人或管理员）。仅 requested / approved 可取消。"""
    if not is_admin:
        await require_open(db)
    booking = await _fetch_booking(db, booking_id, for_update=True)
    if booking is None:
        raise AcademyError(404, "预约不存在")
    if not is_admin and booking["cid"] != str(actor_cid or ""):
        raise AcademyError(403, "无权取消该预约")
    if booking["status"] not in ("requested", "approved"):
        raise AcademyError(409, "该预约当前状态不可取消")
    now = now_utc()
    await db.execute(
        text(
            "UPDATE `growth_academy_bookings` SET `status`='cancelled', "
            "`reviewedBy`=:by, `reviewedAt`=:now WHERE `id`=:id"
        ),
        {"by": str(actor_cid or "")[:24], "now": now, "id": int(booking_id)},
    )
    await db.commit()
    await _audit(
        db,
        "academy.booking.cancel",
        f"取消预约 #{booking_id}（{booking['kind']}）",
        actor_cid,
        booking["applicationId"],
    )
    return await _fetch_booking(db, booking_id) or {}


async def complete_booking(
    db: AsyncSession,
    booking_id: int,
    payload: Any,
    reviewer_cid: str,
    is_manager: bool = False,
) -> dict[str, Any]:
    """管理员/导师确认预约结果（培训通过 / 考核通过或未通过）。"""
    booking = await _fetch_booking(db, booking_id, for_update=True)
    if booking is None:
        raise AcademyError(404, "预约不存在")
    app = await _fetch_application(db, booking["applicationId"], for_update=True)
    if app is None:
        raise AcademyError(404, "预约关联的申请不存在")
    if booking["status"] not in ("requested", "approved"):
        raise AcademyError(409, "该预约已处理或已取消，不能重复完成")
    body = payload if isinstance(payload, dict) else {}
    passed = parse_passed(body.get("passed"))
    if passed is None:
        raise AcademyError(400, "请填写考核结果 passed（true/false）")
    score_raw = body.get("score")
    score: Optional[int] = None
    if score_raw is not None and score_raw != "":
        score = _as_int(score_raw)
        if score is None or score < 0 or score > 100:
            raise AcademyError(400, "score 必须为 0–100 的整数")
    note_raw = body.get("note")
    note = note_raw.strip() if isinstance(note_raw, str) else ""
    if len(note) > NOTE_MAX:
        raise AcademyError(400, f"备注过长（最多 {NOTE_MAX} 字）")

    kind = booking["kind"]
    now = now_utc()
    if kind == "training":
        if app["status"] != "sim_training":
            raise AcademyError(409, "申请当前状态不可完成该培训预约")
        trainer_qualified = False
        if booking["trainerCid"]:
            trainer_qualified = await has_qualification(
                db, booking["trainerCid"], "atc.instructor"
            )
        ok, reason = can_complete_booking(
            kind="training",
            reviewer_cid=reviewer_cid,
            applicant_cid=app["cid"],
            trainer_cid=booking["trainerCid"],
            examiner_cid=booking["examinerCid"],
            trainer_qualified=trainer_qualified,
            examiner_qualified=False,
            reviewer_is_manager=is_manager,
        )
        if not ok:
            raise AcademyError(403, reason)
        new_booking_status = "completed" if passed else "failed"
        await db.execute(
            text(
                "UPDATE `growth_academy_bookings` SET `status`=:st, `resultScore`=:score, "
                "`note`=:note, `reviewedBy`=:by, `reviewedAt`=:now WHERE `id`=:id"
            ),
            {
                "st": new_booking_status,
                "score": score,
                "note": note,
                "by": str(reviewer_cid or "")[:24],
                "now": now,
                "id": int(booking_id),
            },
        )
        if passed:
            await db.execute(
                text(
                    "UPDATE `growth_academy_applications` SET `simTrainingDone`=1, "
                    "`updatedAt`=:now WHERE `id`=:id"
                ),
                {"now": now, "id": int(app["id"])},
            )
        await _insert_review(
            db,
            app["id"],
            reviewer_cid,
            "sim_training",
            "passed" if passed else "failed",
            f"模拟机培训{'通过' if passed else '未通过'}" + (f"；{note}" if note else ""),
            now,
        )
        detail = f"模拟机培训{'通过' if passed else '未通过'}"
    else:
        if app["status"] != "sim_training":
            raise AcademyError(409, "申请当前状态不可完成该考核预约")
        examiner_qualified = False
        if booking["examinerCid"]:
            examiner_qualified = await has_qualification(
                db, booking["examinerCid"], "atc.examiner"
            )
        ok, reason = can_complete_booking(
            kind="exam",
            reviewer_cid=reviewer_cid,
            applicant_cid=app["cid"],
            trainer_cid=booking["trainerCid"],
            examiner_cid=booking["examinerCid"],
            trainer_qualified=False,
            examiner_qualified=examiner_qualified,
            reviewer_is_manager=is_manager,
        )
        if not ok:
            raise AcademyError(403, reason)
        new_booking_status = "completed" if passed else "failed"
        await db.execute(
            text(
                "UPDATE `growth_academy_bookings` SET `status`=:st, `resultScore`=:score, "
                "`note`=:note, `reviewedBy`=:by, `reviewedAt`=:now WHERE `id`=:id"
            ),
            {
                "st": new_booking_status,
                "score": score,
                "note": note,
                "by": str(reviewer_cid or "")[:24],
                "now": now,
                "id": int(booking_id),
            },
        )
        new_app_status = "sim_exam_passed" if passed else "sim_training"
        await db.execute(
            text(
                "UPDATE `growth_academy_applications` SET `status`=:st, "
                "`simExamScore`=:score, `simExamBy`=:by, `simExamAt`=:now, `updatedAt`=:now "
                "WHERE `id`=:id"
            ),
            {
                "st": new_app_status,
                "score": score,
                "by": str(reviewer_cid or "")[:24],
                "now": now,
                "id": int(app["id"]),
            },
        )
        await _insert_review(
            db,
            app["id"],
            reviewer_cid,
            "sim_exam",
            "passed" if passed else "failed",
            f"模拟机考核{'通过' if passed else '未通过'}"
            + (f"，得分 {score}" if score is not None else "")
            + (f"；{note}" if note else ""),
            now,
        )
        detail = (
            f"模拟机考核{'通过' if passed else '未通过'}"
            + (f"，得分 {score}" if score is not None else "")
        )
    await db.commit()
    await _audit(
        db,
        f"academy.booking.{kind}.complete",
        f"预约 #{booking_id} {detail}",
        reviewer_cid,
        app["id"],
    )
    return {
        "booking": await _fetch_booking(db, booking_id) or {},
        "application": await get_application(db, app["id"]) or {},
    }


# ---------------------------------------------------------------------------
# 实习 / 放行
# ---------------------------------------------------------------------------
async def record_internship(
    db: AsyncSession, application_id: int, payload: Any, reviewer_cid: str
) -> dict[str, Any]:
    """登记实习（累计分钟数达到 minInternshipMinutes 才允许通过）。"""
    app = await _fetch_application(db, application_id, for_update=True)
    if app is None:
        raise AcademyError(404, "申请不存在")
    if app["status"] != "sim_exam_passed":
        raise AcademyError(409, "仅模拟机考核通过后可登记实习")
    body = payload if isinstance(payload, dict) else {}
    minutes = _as_int(body.get("minutes"))
    if minutes is None or minutes < 0 or minutes > 100000:
        raise AcademyError(400, "minutes 必须为非负整数")
    passed = parse_passed(body.get("passed"))
    if passed is None:
        raise AcademyError(400, "请填写实习结果 passed（true/false）")
    note_raw = body.get("note")
    note = note_raw.strip() if isinstance(note_raw, str) else ""
    if len(note) > NOTE_MAX:
        raise AcademyError(400, f"备注过长（最多 {NOTE_MAX} 字）")
    settings = await get_settings(db)
    required = int(_as_int(settings.get("minInternshipMinutes")) or 0)
    total = int(app.get("internshipMinutes") or 0) + minutes
    if total < required:
        raise AcademyError(
            400,
            f"实习时长不足：累计 {total} 分钟，至少需要 {required} 分钟",
            code="INTERNSHIP_MINUTES_NOT_MET",
        )
    new_status = "final_review" if passed else app["status"]
    now = now_utc()
    new_note = note if note else (app.get("internshipNote") or "")
    await db.execute(
        text(
            "UPDATE `growth_academy_applications` SET `internshipMinutes`=:minutes, "
            "`internshipNote`=:note, `status`=:st, `updatedAt`=:now WHERE `id`=:id"
        ),
        {
            "minutes": total,
            "note": new_note,
            "st": new_status,
            "now": now,
            "id": int(application_id),
        },
    )
    await _insert_review(
        db,
        application_id,
        reviewer_cid,
        "internship",
        "passed" if passed else "failed",
        f"实习 {minutes} 分钟（累计 {total} 分钟）" + (f"；{note}" if note else ""),
        now,
    )
    await db.commit()
    await _audit(
        db,
        "academy.internship.passed" if passed else "academy.internship.failed",
        f"实习登记 {minutes} 分钟（累计 {total}/{required} 分钟），{'通过' if passed else '未通过'}",
        reviewer_cid,
        application_id,
    )
    return await get_application(db, application_id) or {}


async def list_release_approvals(
    db: AsyncSession, application_id: int
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                "SELECT a.`id`, a.`applicationId`, a.`cid`, a.`qualification`, a.`note`, "
                "a.`createdAt`, u.`username` AS `username` "
                "FROM `growth_academy_release_approvals` a "
                "LEFT JOIN `User` u ON u.`cid` = a.`cid` "
                "WHERE a.`applicationId`=:aid ORDER BY a.`id` ASC"
            ),
            {"aid": int(application_id)},
        )
    ).all()
    return [normalize_approval(r) for r in rows]


async def list_reviews(db: AsyncSession, application_id: int) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                "SELECT r.`id`, r.`applicationId`, r.`cid`, r.`stage`, r.`decision`, r.`note`, "
                "r.`createdAt`, u.`username` AS `username` "
                "FROM `growth_academy_reviews` r "
                "LEFT JOIN `User` u ON u.`cid` = r.`cid` "
                "WHERE r.`applicationId`=:aid ORDER BY r.`id` ASC"
            ),
            {"aid": int(application_id)},
        )
    ).all()
    return [normalize_review(r) for r in rows]


async def list_attempts(
    db: AsyncSession, application_id: int
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                "SELECT `id`, `applicationId`, `cid`, `answersJson`, `score`, `passed`, `submittedAt` "
                "FROM `growth_academy_theory_attempts` WHERE `applicationId`=:aid ORDER BY `id` ASC"
            ),
            {"aid": int(application_id)},
        )
    ).all()
    return [normalize_attempt(r) for r in rows]


async def approve_release(
    db: AsyncSession, application_id: int, reviewer_cid: str, payload: Any
) -> dict[str, Any]:
    """放行双人复核：2 名不同且当前有效的教员/考官（非申请人）签批后授予席位资格。"""
    app = await _fetch_application(db, application_id, for_update=True)
    if app is None:
        raise AcademyError(404, "申请不存在")
    if app["status"] != "final_review":
        raise AcademyError(409, "仅最终复核（final_review）阶段可进行放行审批")
    body = payload if isinstance(payload, dict) else {}
    qualification = str(body.get("qualification") or "").strip()
    note_raw = body.get("note")
    note = note_raw.strip() if isinstance(note_raw, str) else ""
    if len(note) > NOTE_MAX:
        raise AcademyError(400, f"备注过长（最多 {NOTE_MAX} 字）")
    reviewer = str(reviewer_cid or "")
    approvals = await list_release_approvals(db, application_id)
    approver_cids = [a["cid"] for a in approvals]
    existing_quals = [a["qualification"] for a in approvals]

    # 审批人资格：当前有效 atc.examiner 或 atc.instructor（不是仅看 rating）。
    qualified = bool(
        await has_qualification(db, reviewer, "atc.examiner")
        or await has_qualification(db, reviewer, "atc.instructor")
    )
    ok, message, http_status = validate_release_approval(
        reviewer_cid=reviewer,
        applicant_cid=app["cid"],
        qualified=qualified,
        qualification=qualification,
        target_position=app["targetPosition"],
        existing_qualifications=existing_quals,
    )
    if not ok:
        raise AcademyError(http_status, message)

    progress = release_progress(
        approver_cids, reviewer, required=REQUIRED_RELEASE_APPROVALS
    )
    if progress["duplicate"] and not progress["ready"]:
        raise AcademyError(409, "您已签批过该申请，请等待另一位合格审核人签批")
    now = now_utc()

    if not progress["duplicate"]:
        await db.execute(
            text(
                "INSERT INTO `growth_academy_release_approvals` "
                "(`applicationId`, `cid`, `qualification`, `note`, `createdAt`) "
                "VALUES (:aid, :cid, :qual, :note, :now)"
            ),
            {
                "aid": int(application_id),
                "cid": reviewer[:24],
                "qual": qualification[:64],
                "note": note,
                "now": now,
            },
        )

    if not progress["ready"]:
        await db.commit()
        await _audit(
            db,
            "academy.release.approve",
            f"放行审批 {progress['count']}/{progress['required']}（{qualification}）",
            reviewer,
            application_id,
        )
        return {
            "pending": True,
            "released": False,
            "approvals": int(progress["count"]),
            "required": int(progress["required"]),
            "qualification": qualification,
            "application": await get_application(db, application_id) or {},
        }

    # 达到 2 名不同审核人：调用 access_engine.grant_qualification 授予席位资格。
    # 注意：grant_qualification 内部会 commit（且 ensure_schema 可能触发 DDL 隐式提交），
    # 因此先授予资格，再更新申请状态；若后续步骤失败，可凭已有的 2 条审批重试（幂等）。
    try:
        granted = await grant_qualification(
            db,
            app["cid"],
            qualification,
            scope="",
            evidence=f"academy:{application_id}",
            granted_by="academy",
        )
    except Exception as exc:  # noqa: BLE001
        try:
            await db.rollback()
        except Exception:  # noqa: BLE001
            pass
        log.error("[academy] grant_qualification 失败（申请 #%s）: %s", application_id, exc)
        raise AcademyError(500, "席位资格授予失败，请稍后重试", code="GRANT_FAILED") from exc

    now = now_utc()
    await db.execute(
        text(
            "UPDATE `growth_academy_applications` SET `status`='released', "
            "`releasedAt`=:now, `updatedAt`=:now WHERE `id`=:id"
        ),
        {"now": now, "id": int(application_id)},
    )
    await _insert_review(
        db,
        application_id,
        reviewer,
        "release",
        "released",
        f"双人复核通过，放行 {qualification}（审批人：{', '.join(progress['approvers'])}）",
        now,
    )
    await db.commit()
    await _audit(
        db,
        "academy.release",
        f"双人复核通过，放行 {qualification}；审批人 {', '.join(progress['approvers'])}；"
        f"证据 academy:{application_id}",
        reviewer,
        application_id,
    )
    return {
        "pending": False,
        "released": True,
        "approvals": int(progress["count"]),
        "required": int(progress["required"]),
        "qualification": qualification,
        "granted": granted,
        "application": await get_application(db, application_id) or {},
    }


# ---------------------------------------------------------------------------
# 管理员：列表 / 详情 / 面试
# ---------------------------------------------------------------------------
async def list_applications_admin(
    db: AsyncSession, status: str = "", limit: Any = 50, offset: Any = 0
) -> dict[str, Any]:
    lim = max(1, min(_as_int(limit) or 50, 200))
    off = max(0, min(_as_int(offset) or 0, 100000))
    where = ""
    params: dict[str, Any] = {}
    status_filter = str(status or "").strip()
    if status_filter:
        if status_filter not in STATUSES:
            raise AcademyError(400, "无效的申请状态筛选")
        where = " WHERE a.`status`=:status"
        params["status"] = status_filter
    total_row = (
        await db.execute(
            text(
                "SELECT COUNT(*) AS `cnt` FROM `growth_academy_applications` a" + where
            ),
            dict(params),
        )
    ).first()
    total = int(_mapping(total_row).get("cnt") or 0)
    query_params = dict(params)
    query_params.update({"lim": lim, "off": off})
    rows = (
        await db.execute(
            text(
                f"SELECT {APP_SELECT_ALIASED}, u.`username` AS `username` "
                "FROM `growth_academy_applications` a "
                "LEFT JOIN `User` u ON u.`cid` = a.`cid`"
                + where
                + " ORDER BY a.`id` DESC LIMIT :lim OFFSET :off"
            ),
            query_params,
        )
    ).all()
    return {
        "applications": [normalize_application(r) for r in rows],
        "total": total,
        "limit": lim,
        "offset": off,
    }


async def get_application_detail(
    db: AsyncSession, application_id: int
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                f"SELECT {APP_SELECT_ALIASED}, u.`username` AS `username` "
                "FROM `growth_academy_applications` a "
                "LEFT JOIN `User` u ON u.`cid` = a.`cid` WHERE a.`id`=:id"
            ),
            {"id": int(application_id)},
        )
    ).first()
    if row is None:
        raise AcademyError(404, "申请不存在")
    return {
        "application": normalize_application(row),
        "bookings": await list_bookings_for_application(db, application_id),
        "approvals": await list_release_approvals(db, application_id),
        "reviews": await list_reviews(db, application_id),
        "attempts": await list_attempts(db, application_id),
        "requiredApprovals": REQUIRED_RELEASE_APPROVALS,
    }


async def interview(
    db: AsyncSession, application_id: int, payload: Any, reviewer_cid: str
) -> dict[str, Any]:
    """管理员记录面试安排 / 结果。"""
    app = await _fetch_application(db, application_id, for_update=True)
    if app is None:
        raise AcademyError(404, "申请不存在")
    body = payload if isinstance(payload, dict) else {}
    result = str(body.get("result") or "").strip().lower()
    if result not in ("scheduled", "passed", "rejected", "no_show"):
        raise AcademyError(400, "无效的面试结果（scheduled/passed/rejected/no_show）")
    at_raw = body.get("at")
    at = parse_dt(at_raw)
    if at_raw not in (None, "") and at is None:
        raise AcademyError(400, "面试时间格式无效")
    if result == "scheduled" and at is None:
        raise AcademyError(400, "安排面试需提供有效的面试时间 at")
    ok, target, reason = interview_action(app["status"], result, at)
    if not ok:
        raise AcademyError(409, reason)
    note_raw = body.get("note")
    note = note_raw.strip() if isinstance(note_raw, str) else ""
    if len(note) > NOTE_MAX:
        raise AcademyError(400, f"备注过长（最多 {NOTE_MAX} 字）")
    new_at = at if at is not None else parse_dt(app.get("interviewAt"))
    new_note = note if note else (app.get("interviewNote") or "")
    now = now_utc()
    await db.execute(
        text(
            "UPDATE `growth_academy_applications` SET `status`=:st, `interviewAt`=:at, "
            "`interviewBy`=:by, `interviewNote`=:note, `updatedAt`=:now WHERE `id`=:id"
        ),
        {
            "st": target,
            "at": new_at,
            "by": str(reviewer_cid or "")[:24],
            "note": new_note,
            "now": now,
            "id": int(application_id),
        },
    )
    await _insert_review(
        db,
        application_id,
        reviewer_cid,
        "interview",
        result,
        note or f"面试结果：{result}",
        now,
    )
    await db.commit()
    await _audit(
        db,
        f"academy.interview.{result}",
        f"面试 {result}（{app['status']} → {target}）",
        reviewer_cid,
        application_id,
    )
    return await get_application(db, application_id) or {}


__all__ = [
    # constants
    "SEAT_POSITIONS",
    "SEAT_QUALIFICATIONS",
    "STATUSES",
    "ACTIVE_APPLICATION_STATUSES",
    "TERMINAL_STATUSES",
    "BOOKING_KINDS",
    "BOOKING_STATUSES",
    "MAX_THEORY_ATTEMPTS",
    "REQUIRED_RELEASE_APPROVALS",
    "STATUS_TRANSITIONS",
    "DEFAULT_SETTINGS",
    "SETTINGS_KEYS",
    "SCHEMA_STATEMENTS",
    "DEFAULT_SETTINGS_INSERT",
    "AcademyError",
    # pure
    "now_utc",
    "parse_dt",
    "to_iso",
    "as_bool_flag",
    "parse_passed",
    "seat_qualification",
    "valid_seat_qualification",
    "can_transition",
    "can_withdraw",
    "next_statuses",
    "interview_action",
    "validate_application_payload",
    "evaluate_gate",
    "public_settings",
    "public_gate_status",
    "validate_settings_patch",
    "validate_question",
    "parse_options",
    "normalize_theory_answers",
    "score_theory",
    "can_start_theory",
    "validate_slot",
    "slots_overlap",
    "check_examiner_avoidance",
    "booking_eligibility",
    "can_complete_booking",
    "release_progress",
    "validate_release_approval",
    # normalize
    "normalize_settings",
    "normalize_application",
    "normalize_booking",
    "normalize_question",
    "normalize_approval",
    "normalize_review",
    "normalize_attempt",
    # db
    "ensure_schema",
    "get_settings",
    "update_settings",
    "gate_status",
    "require_open",
    "eligibility_hints",
    "apply",
    "get_application",
    "get_owned_application",
    "get_booking",
    "get_me",
    "list_my_applications",
    "withdraw",
    "list_questions_admin",
    "create_question",
    "update_question",
    "delete_question",
    "import_questions",
    "start_theory",
    "submit_theory",
    "list_my_bookings",
    "list_bookings_for_application",
    "create_booking",
    "cancel_booking",
    "complete_booking",
    "record_internship",
    "list_release_approvals",
    "list_reviews",
    "list_attempts",
    "approve_release",
    "list_applications_admin",
    "get_application_detail",
    "interview",
]
