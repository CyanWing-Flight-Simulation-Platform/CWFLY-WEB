"""首连与规则入门服务（CWFLY-ADOPT-001 A 模块）。

职责：
- 首连规则题库版本化（默认 v1：8 题 / 80 分 / 10 分钟 / 每小时最多 3 次）；
- 作答开始、超时拒收、一次性提交、服务端判分、通过落库；
- 老用户自动豁免（有 FlightLog 记录或 User 累计飞行/管制时长 > 0）与管理员豁免；
- 对外提供 `is_passed_or_exempt(db, cid)` 与 `check_fsd_gate(db, cid)` 门禁。

约定：
- 表统一 `growth_` 前缀，`ensure_schema` 幂等；传入 db 用调用方会话，db=None 自建 SessionLocal。
- 判分、时限、限流、豁免判断、入参校验均为不依赖 DB 的纯函数，便于单测。
- 所有 SQL 用 `text()` 参数化；时间存 UTC naive `DATETIME(3)`，输出 ISO 字符串。
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import math
import re
from typing import Any, Iterable, Optional, Sequence

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.utils.json_compat import js_iso

log = logging.getLogger("cwfly.onboarding")

# ---------------------------------------------------------------------------
# 规则常量
# ---------------------------------------------------------------------------
SEED_VERSION = "v1"
DEFAULT_PASS_SCORE = 80
DEFAULT_TIME_LIMIT_SEC = 600
PASS_SCORE_MIN, PASS_SCORE_MAX = 1, 100
TIME_LIMIT_MIN_SEC, TIME_LIMIT_MAX_SEC = 60, 3600
ATTEMPTS_PER_HOUR = 3
ATTEMPT_WINDOW_SEC = 3600
MAX_QUESTIONS = 100
MIN_OPTIONS = 2
MAX_OPTIONS = 6
MAX_PROMPT_LEN = 500
MAX_OPTION_LEN = 200
MAX_EXPLANATION_LEN = 1000
MAX_REASON_LEN = 200
MAX_CID_LEN = 24

_VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$")
_CID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,23}$")

# 首连规则题 v1：generic 模拟飞行规则（不绑定具体机场/机型/活动）。
# 每题 4 个选项、1 个正确项，解释用于提交后的复盘。
DEFAULT_QUESTIONS: tuple[dict[str, Any], ...] = (
    {
        "prompt": "首次连入 FSD 并准备进入管制席位频道时，以下做法最恰当的是？",
        "options": [
            "直接在公频连续呼叫“有人吗”，直到有人回应",
            "关闭耳机声音以免通话干扰，需要时再打开",
            "先确认席位与频率并保持监听，用简明、完整的标准用语报出自身呼号、位置与意图",
            "只在私聊里联系管制员，不需要在公频通报",
        ],
        "correctIndex": 2,
        "explanation": "连入后先确认频率并保持监听，按标准用语报出呼号、位置和意图；避免刷屏、重复呼叫或只走私聊，以免占用公频和漏听关键指令。",
    },
    {
        "prompt": "模拟飞行中的标准陆空无线电通话，应遵循的基本原则是？",
        "options": [
            "尽量用口语和自创缩写，越短越好",
            "先报对方呼号，再报自身呼号与位置/意图，用语清晰、简洁、标准，关键指令按要求复诵",
            "只要管制员能听懂，可以随意使用任何语言和不规范缩写",
            "为了不干扰别人，尽量不说话，等管制员主动问起再回答",
        ],
        "correctIndex": 1,
        "explanation": "标准通话结构可概括为“对方呼号 + 自身呼号 + 位置/意图”，用语清晰简洁；关键指令必须复诵，有疑问立即请求确认。",
    },
    {
        "prompt": "收到包含跑道、高度、航向、速度或放行许可的管制指令时，正确的做法是？",
        "options": [
            "只回复“收到”，不必重复关键内容",
            "等飞机离地后再找时间复诵",
            "完整复诵关键要素（如跑道、高度、航向、许可），有疑问立即请求确认",
            "只有管制员再次要求时才需要复诵",
        ],
        "correctIndex": 2,
        "explanation": "跑道、高度、航向、速度、放行许可等关键指令必须完整复诵；复诵有误或听不清时立刻请求“Say again”或确认，避免听错指令造成冲突。",
    },
    {
        "prompt": "在机场地面滑行时，机组应当怎么做？",
        "options": [
            "以最快速度滑行，忽略滑行道边线和等待点",
            "获得滑行许可后沿指定滑行道滑行，控制速度，注意其他航空器与地面车辆，未经许可不穿越跑道",
            "可以随意穿越任何跑道，只要没有看到飞机",
            "滑行时无需开启航行灯或应答机，也不用监听频率",
        ],
        "correctIndex": 1,
        "explanation": "滑行必须持有许可并严格在授权范围内（尤其不得擅自穿越跑道）；控制速度、保持观察、持续监听，避免与航空器或车辆发生冲突。",
    },
    {
        "prompt": "准备起飞时，在收到“可以起飞”许可之前，航空器应处于什么状态？",
        "options": [
            "在跑道外等待点完成检查，获得起飞许可后再进入跑道并对准中线起飞",
            "可以先进入跑道并对准中线等候，许可稍后再说",
            "只要没有其他航空器，就可以自行进入跑道起飞",
            "可以边滑行边直接起飞，不需要起飞许可",
        ],
        "correctIndex": 0,
        "explanation": "未经“可以起飞”许可不得进入跑道；应在跑道外等待点完成起飞前检查、保持监听，获得许可后再进跑道起飞。",
    },
    {
        "prompt": "在 FSD 活动中，GND（地面）、TWR（塔台）、APP（进近）、CTR（区域）席位的基本分工，以下哪项正确？",
        "options": [
            "GND 负责进近排序，TWR 负责区域航路",
            "所有席位职责完全相同，可以任意越权指挥",
            "GND 负责地面滑行与放行协调，TWR 负责跑道与起落航线，APP 负责进近与离场引导，CTR 负责区域航路",
            "TWR 可以直接指挥区域航路，无需经 CTR 协调",
        ],
        "correctIndex": 2,
        "explanation": "各席位各司其职：GND 地面、TWR 跑道与起落航线、APP 进近/离场、CTR 区域航路；按协议完成移交与协调，不越权指挥。",
    },
    {
        "prompt": "两架航空器在进近或起降阶段接近、可能发生冲突时，机组应当怎么做？",
        "options": [
            "保持航向和速度不变，等待对方先避让",
            "保持情景意识，按管制指令或 TCAS/避让规则及时避让，有疑问立即询问并报告",
            "立即做大幅机动脱离，不必报告管制员",
            "关闭应答机，避免被系统识别为冲突目标",
        ],
        "correctIndex": 1,
        "explanation": "遇到冲突应保持情景意识：听从管制指令，TCAS 决断提示（RA）须立即按提示操作并尽快报告；不要沉默机动或关闭应答机。",
    },
    {
        "prompt": "进近中决定复飞时，机组的正确处置是？",
        "options": [
            "已接近跑道，应继续强行落地",
            "立即设置复飞推力/姿态爬升，按复飞程序飞行，并尽快向管制员报告复飞",
            "关闭无线电安静复飞，落地后再说明",
            "只有在跑道头上空才允许复飞",
        ],
        "correctIndex": 1,
        "explanation": "复飞是保障安全的正常操作：立即按复飞程序加推力、爬升并保持净空，同时报告管制员复飞，配合后续指令重新进近；任何阶段感到不稳定都应果断复飞。",
    },
)


# ---------------------------------------------------------------------------
# 业务异常（路由按 status_code / code / extra 转成统一响应）
# ---------------------------------------------------------------------------
class OnboardingError(Exception):
    status_code = 400
    code = "ONBOARDING_ERROR"

    def __init__(self, message: str, *, code: Optional[str] = None, extra: Optional[dict[str, Any]] = None):
        super().__init__(message)
        self.message = str(message)
        if code:
            self.code = code
        self.extra: dict[str, Any] = dict(extra or {})


class ValidationError(OnboardingError):
    status_code = 400
    code = "INVALID_INPUT"


class NotFoundError(OnboardingError):
    status_code = 404
    code = "NOT_FOUND"


class ConflictError(OnboardingError):
    status_code = 409
    code = "CONFLICT"


class RateLimitedError(OnboardingError):
    status_code = 429
    code = "RATE_LIMITED"


class ServiceUnavailableError(OnboardingError):
    status_code = 503
    code = "ONBOARDING_UNAVAILABLE"


# ---------------------------------------------------------------------------
# 时间工具
# ---------------------------------------------------------------------------
def utcnow() -> dt.datetime:
    """UTC naive（与 MySQL DATETIME(3) 存储约定一致）。"""
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


def _as_naive_utc(value: Any) -> Optional[dt.datetime]:
    if isinstance(value, dt.datetime):
        if value.tzinfo is not None:
            return value.astimezone(dt.timezone.utc).replace(tzinfo=None)
        return value
    if isinstance(value, str) and value.strip():
        raw = value.strip().replace("Z", "+00:00")
        try:
            parsed = dt.datetime.fromisoformat(raw)
        except ValueError:
            return None
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(dt.timezone.utc).replace(tzinfo=None)
        return parsed
    return None


def to_iso(value: Any) -> Any:
    if isinstance(value, dt.datetime):
        # 与 JSJSONResponse / Node Date.toISOString() 一致：UTC 毫秒 + Z
        return js_iso(value)
    if isinstance(value, dt.date):
        return value.isoformat()
    return value


# ---------------------------------------------------------------------------
# 纯规则：入参校验
# ---------------------------------------------------------------------------
def _as_strict_int(value: Any) -> Optional[int]:
    """只接受整数（拒绝 bool / 小数 / 字符串），用于管理端入参。"""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def normalize_question(raw: Any, index: int) -> dict[str, Any]:
    """校验并规整一道题；index 为 0 起始的提交顺序。"""
    if not isinstance(raw, dict):
        raise ValidationError(f"第 {index + 1} 题格式不正确")
    prompt = str(raw.get("prompt") or "").strip()
    if not prompt:
        raise ValidationError(f"第 {index + 1} 题缺少题干")
    if len(prompt) > MAX_PROMPT_LEN:
        raise ValidationError(f"第 {index + 1} 题题干过长（最多 {MAX_PROMPT_LEN} 字）")
    options_raw = raw.get("options")
    if not isinstance(options_raw, list) or not (MIN_OPTIONS <= len(options_raw) <= MAX_OPTIONS):
        raise ValidationError(f"第 {index + 1} 题需要 {MIN_OPTIONS}–{MAX_OPTIONS} 个选项")
    options: list[str] = []
    for opt in options_raw:
        if not isinstance(opt, str):
            raise ValidationError(f"第 {index + 1} 题的选项必须为文本")
        cleaned = opt.strip()
        if not cleaned:
            raise ValidationError(f"第 {index + 1} 题存在空选项")
        if len(cleaned) > MAX_OPTION_LEN:
            raise ValidationError(f"第 {index + 1} 题选项过长（最多 {MAX_OPTION_LEN} 字）")
        options.append(cleaned)
    if len(set(options)) != len(options):
        raise ValidationError(f"第 {index + 1} 题存在重复选项")
    correct_index = _as_strict_int(raw.get("correctIndex"))
    if correct_index is None or not (0 <= correct_index < len(options)):
        raise ValidationError(f"第 {index + 1} 题正确答案序号不合法")
    explanation = raw.get("explanation", "")
    if explanation is None:
        explanation = ""
    if not isinstance(explanation, str):
        raise ValidationError(f"第 {index + 1} 题的解析必须为文本")
    explanation = explanation.strip()
    if len(explanation) > MAX_EXPLANATION_LEN:
        raise ValidationError(f"第 {index + 1} 题解析过长（最多 {MAX_EXPLANATION_LEN} 字）")
    order_raw = raw.get("orderNo")
    if order_raw is None:
        order_no = index + 1
    else:
        order_no = _as_strict_int(order_raw)
        if order_no is None or order_no < 1 or order_no > 999:
            raise ValidationError(f"第 {index + 1} 题顺序号不合法")
    return {
        "prompt": prompt,
        "options": options,
        "correctIndex": correct_index,
        "explanation": explanation,
        "orderNo": order_no,
    }


def validate_version_payload(payload: Any) -> dict[str, Any]:
    """校验管理端“发布新题库版本”入参。"""
    if not isinstance(payload, dict):
        raise ValidationError("请求体格式不正确")
    version = str(payload.get("version") or "").strip()
    if not _VERSION_RE.fullmatch(version):
        raise ValidationError("版本号格式不正确（1–32 位字母、数字、点、下划线或连字符）")
    pass_score_raw = payload.get("passScore", DEFAULT_PASS_SCORE)
    if pass_score_raw is None:
        pass_score_raw = DEFAULT_PASS_SCORE
    pass_score = _as_strict_int(pass_score_raw)
    if pass_score is None or not (PASS_SCORE_MIN <= pass_score <= PASS_SCORE_MAX):
        raise ValidationError(f"及格分需为 {PASS_SCORE_MIN}–{PASS_SCORE_MAX} 的整数")
    time_limit_raw = payload.get("timeLimitSec", DEFAULT_TIME_LIMIT_SEC)
    if time_limit_raw is None:
        time_limit_raw = DEFAULT_TIME_LIMIT_SEC
    time_limit = _as_strict_int(time_limit_raw)
    if time_limit is None or not (TIME_LIMIT_MIN_SEC <= time_limit <= TIME_LIMIT_MAX_SEC):
        raise ValidationError(f"答题时限需为 {TIME_LIMIT_MIN_SEC}–{TIME_LIMIT_MAX_SEC} 秒的整数")
    questions_raw = payload.get("questions")
    if not isinstance(questions_raw, list) or not questions_raw:
        raise ValidationError("请至少提供 1 道题目")
    if len(questions_raw) > MAX_QUESTIONS:
        raise ValidationError(f"题目数量不能超过 {MAX_QUESTIONS} 道")
    questions = [normalize_question(item, i) for i, item in enumerate(questions_raw)]
    order_nos = [q["orderNo"] for q in questions]
    if len(set(order_nos)) != len(order_nos):
        raise ValidationError("题目顺序号不能重复")
    questions.sort(key=lambda q: (q["orderNo"], q["prompt"]))
    return {
        "version": version,
        "passScore": pass_score,
        "timeLimitSec": time_limit,
        "questions": questions,
    }


def validate_exemption_payload(payload: Any) -> dict[str, str]:
    if not isinstance(payload, dict):
        raise ValidationError("请求体格式不正确")
    cid = str(payload.get("cid") or "").strip()
    if not _CID_RE.fullmatch(cid):
        raise ValidationError("用户 CID 格式不正确")
    reason = str(payload.get("reason") or "").strip()
    if not reason:
        raise ValidationError("请填写豁免原因")
    if len(reason) > MAX_REASON_LEN:
        raise ValidationError(f"豁免原因过长（最多 {MAX_REASON_LEN} 字）")
    return {"cid": cid, "reason": reason}


# ---------------------------------------------------------------------------
# 纯规则：答案归一化与判分
# ---------------------------------------------------------------------------
def _coerce_chosen(value: Any) -> Optional[int]:
    """把提交的选项序号宽松转为非负 int；无法识别返回 None。"""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float):
        if math.isfinite(value) and value.is_integer() and value >= 0:
            return int(value)
        return None
    if isinstance(value, str):
        raw = value.strip()
        if raw.isdigit():
            return int(raw)
        return None
    return None


def normalize_answer_map(answers: Any, question_ids: Sequence[int]) -> dict[int, Optional[int]]:
    """把两种提交格式统一成 `{questionId: chosenIndex|null}`。

    - `answers` 为 list：按 `question_ids` 的题目顺序（即 orderNo 升序）逐位对应；
    - `answers` 为 dict：key 为 questionId，未知 key 忽略；
    - 缺失 / 非法值记 None（判为未答对），不抛错。
    """
    qids = [int(q) for q in question_ids]
    qid_set = set(qids)
    out: dict[int, Optional[int]] = {qid: None for qid in qids}
    if isinstance(answers, dict):
        for key, value in answers.items():
            try:
                qid = int(str(key).strip())
            except (TypeError, ValueError):
                continue
            if qid not in qid_set:
                continue
            out[qid] = _coerce_chosen(value)
    elif isinstance(answers, (list, tuple)):
        for i, qid in enumerate(qids):
            if i < len(answers):
                out[qid] = _coerce_chosen(answers[i])
    return out


def _question_view(q: Any) -> dict[str, Any]:
    """把 DB 行 / 纯字典统一成判分所需结构（options 始终为 list）。"""
    if isinstance(q, dict):
        item = dict(q)
    else:
        item = dict(getattr(q, "_mapping", q))
    options = item.get("options")
    if options is None:
        raw = item.get("optionsJson")
        if isinstance(raw, str):
            try:
                options = json.loads(raw)
            except (ValueError, TypeError):
                options = []
        elif isinstance(raw, (list, tuple)):
            options = list(raw)
        else:
            options = []
    if not isinstance(options, list):
        options = []
    try:
        correct_index = int(item.get("correctIndex") if item.get("correctIndex") is not None else -1)
    except (TypeError, ValueError):
        correct_index = -1
    return {
        "id": item.get("id"),
        "orderNo": item.get("orderNo"),
        "prompt": str(item.get("prompt") or ""),
        "options": [str(o) for o in options],
        "correctIndex": correct_index,
        "explanation": str(item.get("explanation") or ""),
    }


def grade_attempt(answers: Any, questions: Sequence[Any], pass_score: int = DEFAULT_PASS_SCORE) -> dict[str, Any]:
    """服务端判分（纯函数）：返回 score(0–100 四舍五入)、passed、correctCount、total、results。"""
    views = [_question_view(q) for q in questions]
    views.sort(key=lambda v: (v.get("orderNo") if isinstance(v.get("orderNo"), int) else 0, v.get("id") or 0))
    qids = [v["id"] for v in views]
    normalized = normalize_answer_map(answers, qids)
    results: list[dict[str, Any]] = []
    correct_count = 0
    for view in views:
        qid = view["id"]
        chosen_raw = normalized.get(qid)
        option_count = len(view["options"])
        chosen = chosen_raw if (chosen_raw is not None and 0 <= chosen_raw < option_count) else None
        correct = chosen is not None and chosen == view["correctIndex"]
        if correct:
            correct_count += 1
        results.append(
            {
                "id": qid,
                "chosen": chosen,
                "correctIndex": view["correctIndex"],
                "correct": bool(correct),
                "explanation": view["explanation"],
            }
        )
    total = len(views)
    if total <= 0:
        score = 0
    else:
        # 四舍五入（half-up），避免 Python 银行家舍入在边界上的歧义
        score = (correct_count * 100 + total // 2) // total
    try:
        threshold = int(pass_score)
    except (TypeError, ValueError):
        threshold = DEFAULT_PASS_SCORE
    return {
        "score": int(score),
        "passed": bool(total > 0 and score >= threshold),
        "correctCount": correct_count,
        "total": total,
        "results": results,
    }


# ---------------------------------------------------------------------------
# 纯规则：时限与每小时限流
# ---------------------------------------------------------------------------
def attempt_is_expired(started_at: Any, time_limit_sec: Any, now: Any) -> bool:
    """到达/超过时限即视为超时（超时提交会被拒收）。"""
    started = _as_naive_utc(started_at)
    current = _as_naive_utc(now)
    if started is None or current is None:
        return True
    try:
        limit = int(time_limit_sec)
    except (TypeError, ValueError):
        limit = DEFAULT_TIME_LIMIT_SEC
    limit = max(0, limit)
    elapsed = (current - started).total_seconds()
    return elapsed >= limit


def attempt_duration_seconds(started_at: Any, now: Any, time_limit_sec: Any) -> int:
    """作答耗时（秒），限制在 [0, timeLimitSec]。"""
    started = _as_naive_utc(started_at)
    current = _as_naive_utc(now)
    if started is None or current is None:
        return 0
    try:
        limit = max(0, int(time_limit_sec))
    except (TypeError, ValueError):
        limit = DEFAULT_TIME_LIMIT_SEC
    elapsed = int((current - started).total_seconds())
    return max(0, min(elapsed, limit))


def _recent_started_times(started_times: Iterable[Any], now: Any, window_seconds: int) -> list[dt.datetime]:
    current = _as_naive_utc(now)
    if current is None:
        return []
    window = max(1, int(window_seconds))
    recent: list[dt.datetime] = []
    for raw in started_times or []:
        started = _as_naive_utc(raw)
        if started is None:
            continue
        delta = (current - started).total_seconds()
        if 0 <= delta < window:
            recent.append(started)
    recent.sort()
    return recent


def count_attempts_last_hour(started_times: Iterable[Any], now: Any, window_seconds: int = ATTEMPT_WINDOW_SEC) -> int:
    """统计 [now-window, now] 内的作答次数（纯函数，按 startedAt）。"""
    return len(_recent_started_times(started_times, now, window_seconds))


def remaining_attempts(
    started_times: Iterable[Any],
    now: Any,
    limit: int = ATTEMPTS_PER_HOUR,
    window_seconds: int = ATTEMPT_WINDOW_SEC,
) -> int:
    return max(0, int(limit) - count_attempts_last_hour(started_times, now, window_seconds))


def retry_after_seconds(
    started_times: Iterable[Any],
    now: Any,
    limit: int = ATTEMPTS_PER_HOUR,
    window_seconds: int = ATTEMPT_WINDOW_SEC,
) -> int:
    """限流时距下一次可开始作答的秒数；未限流返回 0。"""
    current = _as_naive_utc(now)
    if current is None:
        return 0
    recent = _recent_started_times(started_times, current, window_seconds)
    if len(recent) < int(limit):
        return 0
    # 需要等第 (len-limit+1) 早的那次滑出窗口
    idx = len(recent) - int(limit)
    unblock_at = recent[idx] + dt.timedelta(seconds=int(window_seconds))
    wait = math.ceil((unblock_at - current).total_seconds())
    return max(1, int(wait))


# ---------------------------------------------------------------------------
# 纯规则：老用户自动豁免
# ---------------------------------------------------------------------------
def legacy_exempt_reason(has_flight_log: Any, total_pilot_time: Any, total_atc_time: Any) -> Optional[str]:
    """老账号自动豁免原因；不满足时返回 None。

    规则（任一满足）：FlightLog 有记录、User.totalPilotTime > 0、User.totalAtcTime > 0。
    """
    if bool(has_flight_log):
        return "老用户自动豁免：已有飞行/管制记录"
    pilot = 0.0
    atc = 0.0
    try:
        pilot = float(total_pilot_time or 0)
    except (TypeError, ValueError):
        pilot = 0.0
    try:
        atc = float(total_atc_time or 0)
    except (TypeError, ValueError):
        atc = 0.0
    if math.isfinite(pilot) and pilot > 0:
        return "老用户自动豁免：已有累计飞行时长"
    if math.isfinite(atc) and atc > 0:
        return "老用户自动豁免：已有累计管制时长"
    return None


# ---------------------------------------------------------------------------
# 纯规则：公开投影
# ---------------------------------------------------------------------------
def public_question(row: Any) -> dict[str, Any]:
    """返回给作答者的题目投影：绝不包含 correctIndex / explanation。"""
    view = _question_view(row)
    return {
        "id": view["id"],
        "prompt": view["prompt"],
        "options": list(view["options"]),
        "orderNo": view["orderNo"],
    }


def attempt_summary(row: Any) -> Optional[dict[str, Any]]:
    if row is None:
        return None
    m = row._mapping if hasattr(row, "_mapping") else row
    return {
        "id": int(m.get("id") or 0),
        "versionId": int(m.get("versionId") or 0),
        "score": int(m.get("score") or 0),
        "passed": bool(m.get("passed")),
        "startedAt": to_iso(m.get("startedAt")),
        "submittedAt": to_iso(m.get("submittedAt")),
        "durationSec": int(m.get("durationSec") or 0),
    }


def version_view(row: Any, *, with_questions: Optional[list[dict[str, Any]]] = None) -> dict[str, Any]:
    m = row._mapping if hasattr(row, "_mapping") else row
    data: dict[str, Any] = {
        "id": int(m.get("id") or 0),
        "version": str(m.get("version") or ""),
        "active": bool(m.get("active")),
        "passScore": int(m.get("passScore") or DEFAULT_PASS_SCORE),
        "timeLimitSec": int(m.get("timeLimitSec") or DEFAULT_TIME_LIMIT_SEC),
        "createdAt": to_iso(m.get("createdAt")),
    }
    if "questionCount" in m:
        data["questionCount"] = int(m.get("questionCount") or 0)
    if with_questions is not None:
        data["questions"] = with_questions
    return data


# ---------------------------------------------------------------------------
# DDL 与 seed（全部 growth_ 前缀；幂等）
# ---------------------------------------------------------------------------
SCHEMA_STATEMENTS: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS `growth_onboarding_versions` ("
    "`id` BIGINT NOT NULL AUTO_INCREMENT,"
    "`version` VARCHAR(32) NOT NULL,"
    "`active` TINYINT(1) NOT NULL DEFAULT 0,"
    "`passScore` INT NOT NULL DEFAULT 80,"
    "`timeLimitSec` INT NOT NULL DEFAULT 600,"
    "`createdAt` DATETIME(3) NOT NULL,"
    "PRIMARY KEY (`id`),"
    "UNIQUE KEY `uq_growth_onboarding_version` (`version`),"
    "KEY `idx_growth_onboarding_active` (`active`)"
    ") DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci",
    "CREATE TABLE IF NOT EXISTS `growth_onboarding_questions` ("
    "`id` BIGINT NOT NULL AUTO_INCREMENT,"
    "`versionId` BIGINT NOT NULL,"
    "`orderNo` INT NOT NULL DEFAULT 1,"
    "`prompt` VARCHAR(512) NOT NULL,"
    "`optionsJson` TEXT NOT NULL,"
    "`correctIndex` INT NOT NULL DEFAULT 0,"
    "`explanation` TEXT NULL,"
    "PRIMARY KEY (`id`),"
    "UNIQUE KEY `uq_growth_onboarding_question_order` (`versionId`,`orderNo`),"
    "KEY `idx_growth_onboarding_question_version` (`versionId`)"
    ") DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci",
    "CREATE TABLE IF NOT EXISTS `growth_onboarding_attempts` ("
    "`id` BIGINT NOT NULL AUTO_INCREMENT,"
    "`cid` VARCHAR(24) NOT NULL,"
    "`versionId` BIGINT NOT NULL,"
    "`answersJson` LONGTEXT NOT NULL,"
    "`score` INT NOT NULL DEFAULT 0,"
    "`passed` TINYINT(1) NOT NULL DEFAULT 0,"
    "`startedAt` DATETIME(3) NOT NULL,"
    "`submittedAt` DATETIME(3) NULL,"
    "`durationSec` INT NOT NULL DEFAULT 0,"
    "PRIMARY KEY (`id`),"
    "KEY `idx_growth_onboarding_attempt_cid` (`cid`,`startedAt`),"
    "KEY `idx_growth_onboarding_attempt_version` (`versionId`)"
    ") DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci",
    "CREATE TABLE IF NOT EXISTS `growth_user_onboarding` ("
    "`cid` VARCHAR(24) NOT NULL,"
    "`versionId` BIGINT NOT NULL,"
    "`attemptId` BIGINT NOT NULL,"
    "`completedAt` DATETIME(3) NOT NULL,"
    "PRIMARY KEY (`cid`),"
    "KEY `idx_growth_user_onboarding_version` (`versionId`)"
    ") DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci",
    "CREATE TABLE IF NOT EXISTS `growth_onboarding_exemptions` ("
    "`cid` VARCHAR(24) NOT NULL,"
    "`reason` VARCHAR(255) NOT NULL,"
    "`grantedBy` VARCHAR(24) NOT NULL DEFAULT '',"
    "`grantedAt` DATETIME(3) NOT NULL,"
    "PRIMARY KEY (`cid`),"
    "KEY `idx_growth_onboarding_exempt_granted` (`grantedAt`)"
    ") DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci",
)

SCHEMA_TABLES: tuple[str, ...] = (
    "growth_onboarding_versions",
    "growth_onboarding_questions",
    "growth_onboarding_attempts",
    "growth_user_onboarding",
    "growth_onboarding_exemptions",
)

_schema_ready = False
_user_time_columns: Optional[bool] = None


def reset_schema_cache() -> None:
    """测试/重连辅助：清除“已建表”进程内缓存（不会改数据库）。"""
    global _schema_ready, _user_time_columns
    _schema_ready = False
    _user_time_columns = None


def _own_session() -> AsyncSession:
    from app.db.session import SessionLocal

    return SessionLocal()


async def ensure_schema(db: Optional[AsyncSession] = None) -> None:
    """幂等建表 + 没有任何 active version 时 seed 默认 v1（8 题/80 分/600 秒）。"""
    global _schema_ready
    if _schema_ready:
        return
    if db is None:
        async with _own_session() as session:
            await _ensure_schema(session)
        return
    await _ensure_schema(db)


async def _ensure_schema(db: AsyncSession) -> None:
    global _schema_ready
    if _schema_ready:
        return
    try:
        for stmt in SCHEMA_STATEMENTS:
            await db.execute(text(stmt))
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    # 没有任何 active version → seed v1（若 v1 存在但 inactive，则重新激活）
    try:
        active = (
            await db.execute(
                text("SELECT id FROM `growth_onboarding_versions` WHERE active = 1 ORDER BY id DESC LIMIT 1")
            )
        ).first()
        if active is None:
            existing = (
                await db.execute(
                    text("SELECT id FROM `growth_onboarding_versions` WHERE version = :v LIMIT 1"),
                    {"v": SEED_VERSION},
                )
            ).first()
            if existing is not None:
                await db.execute(
                    text("UPDATE `growth_onboarding_versions` SET active = 1 WHERE id = :id"),
                    {"id": int(existing[0])},
                )
                await db.commit()
            else:
                await _seed_default_version(db)
    except IntegrityError:
        # 并发 seed 竞争：另一进程已写入，回滚后确认有 active 即可
        await db.rollback()
        active = (
            await db.execute(
                text("SELECT id FROM `growth_onboarding_versions` WHERE active = 1 LIMIT 1")
            )
        ).first()
        if active is None:
            raise
    _schema_ready = True


async def _seed_default_version(db: AsyncSession) -> None:
    now = utcnow()
    result = await db.execute(
        text(
            "INSERT INTO `growth_onboarding_versions` (`version`, active, `passScore`, `timeLimitSec`, `createdAt`) "
            "VALUES (:v, 1, :ps, :tl, :now)"
        ),
        {"v": SEED_VERSION, "ps": DEFAULT_PASS_SCORE, "tl": DEFAULT_TIME_LIMIT_SEC, "now": now},
    )
    version_id = int(result.lastrowid or 0)
    for idx, q in enumerate(DEFAULT_QUESTIONS, start=1):
        await db.execute(
            text(
                "INSERT INTO `growth_onboarding_questions` "
                "(`versionId`, `orderNo`, prompt, `optionsJson`, `correctIndex`, explanation) "
                "VALUES (:vid, :ord, :prompt, :options, :ci, :expl)"
            ),
            {
                "vid": version_id,
                "ord": idx,
                "prompt": q["prompt"],
                "options": json.dumps(list(q["options"]), ensure_ascii=False),
                "ci": int(q["correctIndex"]),
                "expl": q["explanation"],
            },
        )
    await db.commit()
    log.info("[onboarding] seeded default version %s (%d questions)", SEED_VERSION, len(DEFAULT_QUESTIONS))


# ---------------------------------------------------------------------------
# DB 读取
# ---------------------------------------------------------------------------
async def get_active_version(db: AsyncSession) -> Optional[dict[str, Any]]:
    row = (
        await db.execute(
            text(
                "SELECT id, `version`, active, `passScore`, `timeLimitSec`, `createdAt` "
                "FROM `growth_onboarding_versions` WHERE active = 1 ORDER BY id DESC LIMIT 1"
            )
        )
    ).first()
    return version_view(row) if row else None


async def get_version(db: AsyncSession, version_id: int) -> Optional[dict[str, Any]]:
    row = (
        await db.execute(
            text(
                "SELECT id, `version`, active, `passScore`, `timeLimitSec`, `createdAt` "
                "FROM `growth_onboarding_versions` WHERE id = :id LIMIT 1"
            ),
            {"id": int(version_id)},
        )
    ).first()
    return version_view(row) if row else None


async def list_questions(db: AsyncSession, version_id: int) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                "SELECT id, `versionId`, `orderNo`, prompt, `optionsJson`, `correctIndex`, explanation "
                "FROM `growth_onboarding_questions` WHERE `versionId` = :vid "
                "ORDER BY `orderNo` ASC, id ASC"
            ),
            {"vid": int(version_id)},
        )
    ).all()
    out: list[dict[str, Any]] = []
    for row in rows:
        m = row._mapping
        try:
            options = json.loads(m.get("optionsJson") or "[]")
        except (ValueError, TypeError):
            options = []
        out.append(
            {
                "id": int(m.get("id")),
                "versionId": int(m.get("versionId") or 0),
                "orderNo": int(m.get("orderNo") or 0),
                "prompt": str(m.get("prompt") or ""),
                "options": [str(o) for o in options] if isinstance(options, list) else [],
                "correctIndex": int(m.get("correctIndex") if m.get("correctIndex") is not None else 0),
                "explanation": str(m.get("explanation") or ""),
            }
        )
    return out


async def _get_completion(db: AsyncSession, cid: str) -> Optional[dict[str, Any]]:
    row = (
        await db.execute(
            text(
                "SELECT c.cid, c.`versionId`, c.`attemptId`, c.`completedAt`, v.`version` "
                "FROM `growth_user_onboarding` c "
                "LEFT JOIN `growth_onboarding_versions` v ON v.id = c.`versionId` "
                "WHERE c.cid = :cid LIMIT 1"
            ),
            {"cid": str(cid)},
        )
    ).first()
    if not row:
        return None
    m = row._mapping
    return {
        "cid": str(m.get("cid") or ""),
        "versionId": int(m.get("versionId") or 0),
        "attemptId": int(m.get("attemptId") or 0),
        "completedAt": m.get("completedAt"),
        "version": str(m.get("version") or ""),
    }


async def _get_exemption(db: AsyncSession, cid: str) -> Optional[dict[str, Any]]:
    row = (
        await db.execute(
            text(
                "SELECT cid, reason, `grantedBy`, `grantedAt` FROM `growth_onboarding_exemptions` "
                "WHERE cid = :cid LIMIT 1"
            ),
            {"cid": str(cid)},
        )
    ).first()
    if not row:
        return None
    m = row._mapping
    return {
        "cid": str(m.get("cid") or ""),
        "reason": str(m.get("reason") or ""),
        "grantedBy": str(m.get("grantedBy") or ""),
        "grantedAt": to_iso(m.get("grantedAt")),
    }


async def _has_user_time_columns(db: AsyncSession) -> bool:
    """User.totalPilotTime / totalAtcTime 可能尚未随历史库迁移；按 information_schema 探测并缓存。"""
    global _user_time_columns
    if _user_time_columns is not None:
        return _user_time_columns
    try:
        rows = (
            await db.execute(
                text(
                    "SELECT COLUMN_NAME AS name FROM information_schema.columns "
                    "WHERE table_schema = DATABASE() AND table_name = 'User' "
                    "AND COLUMN_NAME IN ('totalPilotTime', 'totalAtcTime')"
                )
            )
        ).all()
        names = {str(r._mapping.get("name") or "") for r in rows}
        _user_time_columns = {"totalPilotTime", "totalAtcTime"} <= names
    except Exception as exc:  # noqa: BLE001
        log.warning("[onboarding] 累计时长列探测失败（按无该列处理）: %s", exc)
        _user_time_columns = False
    return bool(_user_time_columns)


async def _legacy_exempt_reason(db: AsyncSession, cid: str) -> Optional[str]:
    """查 DB 判断是否老用户（FlightLog 任意记录 或 User 累计时长 > 0）。

    两个来源分别兜底：任一查询失败（例如历史库尚未补 totalPilotTime 列）不影响另一个来源；
    都不可用时返回 None（由调用方按未通过处理，不误放行）。
    """
    has_flight_log = False
    try:
        row = (
            await db.execute(
                text("SELECT 1 AS x FROM `FlightLog` WHERE `userId` = :cid LIMIT 1"),
                {"cid": str(cid)},
            )
        ).first()
        has_flight_log = row is not None
    except Exception as exc:  # noqa: BLE001
        log.warning("[onboarding] FlightLog 查询失败（按无记录处理）: %s", exc)
    pilot_total: Any = 0
    atc_total: Any = 0
    if has_flight_log is False and await _has_user_time_columns(db):
        try:
            row = (
                await db.execute(
                    text(
                        "SELECT `totalPilotTime`, `totalAtcTime` FROM `User` WHERE cid = :cid LIMIT 1"
                    ),
                    {"cid": str(cid)},
                )
            ).first()
            if row is not None:
                m = row._mapping
                pilot_total = m.get("totalPilotTime")
                atc_total = m.get("totalAtcTime")
        except Exception as exc:  # noqa: BLE001
            log.warning("[onboarding] User 累计时长查询失败（按 0 处理）: %s", exc)
    return legacy_exempt_reason(has_flight_log, pilot_total, atc_total)


async def _attempt_start_times_last_hour(
    db: AsyncSession, cid: str, now: dt.datetime, window_seconds: int = ATTEMPT_WINDOW_SEC
) -> list[dt.datetime]:
    cutoff = now - dt.timedelta(seconds=int(window_seconds))
    rows = (
        await db.execute(
            text(
                "SELECT `startedAt` FROM `growth_onboarding_attempts` "
                "WHERE cid = :cid AND `startedAt` > :cutoff ORDER BY `startedAt` ASC"
            ),
            {"cid": str(cid), "cutoff": cutoff},
        )
    ).all()
    return [row._mapping.get("startedAt") for row in rows if row._mapping.get("startedAt") is not None]


# ---------------------------------------------------------------------------
# 对外：状态 / 门禁
# ---------------------------------------------------------------------------
async def get_status(db: AsyncSession, cid: str) -> dict[str, Any]:
    await ensure_schema(db)
    now = utcnow()
    active = await get_active_version(db)
    completion = await _get_completion(db, cid)
    exemption = await _get_exemption(db, cid)
    legacy_reason: Optional[str] = None
    if exemption is None:
        legacy_reason = await _legacy_exempt_reason(db, cid)
    passed = completion is not None
    exempt = exemption is not None or legacy_reason is not None
    exempt_reason = (exemption or {}).get("reason") or legacy_reason
    starts = await _attempt_start_times_last_hour(db, cid, now)
    attempts_last_hour = count_attempts_last_hour(starts, now)
    latest_row = (
        await db.execute(
            text(
                "SELECT id, `versionId`, score, passed, `startedAt`, `submittedAt`, `durationSec` "
                "FROM `growth_onboarding_attempts` WHERE cid = :cid ORDER BY id DESC LIMIT 1"
            ),
            {"cid": str(cid)},
        )
    ).first()
    return {
        "required": bool(not passed and not exempt),
        "passed": passed,
        "exempt": exempt,
        "exemptReason": exempt_reason,
        "activeVersion": active["version"] if active else None,
        "activeVersionId": active["id"] if active else None,
        "passScore": active["passScore"] if active else DEFAULT_PASS_SCORE,
        "timeLimitSec": active["timeLimitSec"] if active else DEFAULT_TIME_LIMIT_SEC,
        "attemptsLastHour": attempts_last_hour,
        "remainingAttempts": max(0, ATTEMPTS_PER_HOUR - attempts_last_hour),
        "attemptsLimitPerHour": ATTEMPTS_PER_HOUR,
        "passedVersion": completion["version"] if completion else None,
        "passedAt": to_iso(completion["completedAt"]) if completion else None,
        "latest": attempt_summary(latest_row),
    }


async def is_passed_or_exempt(db: AsyncSession, cid: str) -> bool:
    """其他模块的门禁：通过考试、管理员豁免或老用户自动豁免 → True。"""
    if not cid:
        return False
    await ensure_schema(db)
    cid = str(cid)
    row = (
        await db.execute(
            text("SELECT 1 AS x FROM `growth_user_onboarding` WHERE cid = :cid LIMIT 1"),
            {"cid": cid},
        )
    ).first()
    if row is not None:
        return True
    row = (
        await db.execute(
            text("SELECT 1 AS x FROM `growth_onboarding_exemptions` WHERE cid = :cid LIMIT 1"),
            {"cid": cid},
        )
    ).first()
    if row is not None:
        return True
    return (await _legacy_exempt_reason(db, cid)) is not None


async def check_fsd_gate(db: AsyncSession, cid: str) -> bool:
    """领取 FSD Token 前的门禁：True 表示允许签发。"""
    return await is_passed_or_exempt(db, cid)


# ---------------------------------------------------------------------------
# 作答：开始 / 提交
# ---------------------------------------------------------------------------
async def start_attempt(db: AsyncSession, cid: str) -> dict[str, Any]:
    await ensure_schema(db)
    active = await get_active_version(db)
    if not active:
        raise ServiceUnavailableError("首连规则题库尚未初始化，请稍后再试", code="ONBOARDING_UNAVAILABLE")
    now = utcnow()
    starts = await _attempt_start_times_last_hour(db, cid, now)
    if count_attempts_last_hour(starts, now) >= ATTEMPTS_PER_HOUR:
        wait = retry_after_seconds(starts, now)
        raise RateLimitedError(
            f"1 小时内最多作答 {ATTEMPTS_PER_HOUR} 次，请在 {max(1, wait)} 秒后再试",
            code="ONBOARDING_RATE_LIMITED",
            extra={
                "attemptsLastHour": count_attempts_last_hour(starts, now),
                "remainingAttempts": 0,
                "retryAfterSec": max(1, wait),
            },
        )
    # 重新开始：旧的未提交作答一律自动关闭（耗时可保留为实际经过时间，按各自版本时限截断）
    open_rows = (
        await db.execute(
            text(
                "SELECT a.id, a.`startedAt`, v.`timeLimitSec` FROM `growth_onboarding_attempts` a "
                "LEFT JOIN `growth_onboarding_versions` v ON v.id = a.`versionId` "
                "WHERE a.cid = :cid AND a.`submittedAt` IS NULL"
            ),
            {"cid": str(cid)},
        )
    ).all()
    for row in open_rows:
        m = row._mapping
        limit = int(m.get("timeLimitSec") or DEFAULT_TIME_LIMIT_SEC)
        duration = attempt_duration_seconds(m.get("startedAt"), now, limit)
        await db.execute(
            text(
                "UPDATE `growth_onboarding_attempts` SET `submittedAt` = :now, `durationSec` = :dur "
                "WHERE id = :id AND `submittedAt` IS NULL"
            ),
            {"now": now, "dur": duration, "id": int(m.get("id"))},
        )
    result = await db.execute(
        text(
            "INSERT INTO `growth_onboarding_attempts` "
            "(cid, `versionId`, `answersJson`, score, passed, `startedAt`, `submittedAt`, `durationSec`) "
            "VALUES (:cid, :vid, '{}', 0, 0, :now, NULL, 0)"
        ),
        {"cid": str(cid), "vid": active["id"], "now": now},
    )
    attempt_id = int(result.lastrowid or 0)
    await db.commit()
    questions = await list_questions(db, active["id"])
    expires_at = now + dt.timedelta(seconds=int(active["timeLimitSec"]))
    return {
        "attemptId": attempt_id,
        "versionId": active["id"],
        "version": active["version"],
        "questions": [public_question(q) for q in questions],
        "passScore": active["passScore"],
        "timeLimitSec": active["timeLimitSec"],
        "expiresAt": to_iso(expires_at),
        "startedAt": to_iso(now),
    }


async def submit_attempt(db: AsyncSession, cid: str, attempt_id: int, answers: Any) -> dict[str, Any]:
    if not isinstance(answers, (list, tuple, dict)):
        raise ValidationError("请提交答案（answers 需为数组或对象）", code="INVALID_ANSWERS")
    await ensure_schema(db)
    now = utcnow()
    row = (
        await db.execute(
            text(
                "SELECT a.id, a.cid, a.`versionId`, a.`answersJson`, a.score, a.passed, a.`startedAt`, "
                "a.`submittedAt`, a.`durationSec`, v.`passScore`, v.`timeLimitSec`, v.`version` "
                "FROM `growth_onboarding_attempts` a "
                "LEFT JOIN `growth_onboarding_versions` v ON v.id = a.`versionId` "
                "WHERE a.id = :id LIMIT 1"
            ),
            {"id": int(attempt_id)},
        )
    ).first()
    if row is None:
        raise NotFoundError("作答记录不存在", code="ATTEMPT_NOT_FOUND")
    m = row._mapping
    if str(m.get("cid") or "") != str(cid):
        raise NotFoundError("作答记录不存在", code="ATTEMPT_NOT_FOUND")
    if m.get("submittedAt") is not None:
        raise ConflictError("该次作答已提交，不能重复提交", code="ATTEMPT_ALREADY_SUBMITTED")
    version_id = int(m.get("versionId") or 0)
    pass_score = int(m.get("passScore") if m.get("passScore") is not None else DEFAULT_PASS_SCORE)
    time_limit = int(m.get("timeLimitSec") if m.get("timeLimitSec") is not None else DEFAULT_TIME_LIMIT_SEC)
    questions = await list_questions(db, version_id)
    normalized = normalize_answer_map(answers, [q["id"] for q in questions])
    answers_json = json.dumps({str(k): v for k, v in normalized.items()}, ensure_ascii=False)

    if attempt_is_expired(m.get("startedAt"), time_limit, now):
        duration = attempt_duration_seconds(m.get("startedAt"), now, time_limit)
        result = await db.execute(
            text(
                "UPDATE `growth_onboarding_attempts` SET `answersJson` = :aj, score = 0, passed = 0, "
                "`submittedAt` = :now, `durationSec` = :dur "
                "WHERE id = :id AND `submittedAt` IS NULL"
            ),
            {"aj": answers_json, "now": now, "dur": duration, "id": int(attempt_id)},
        )
        await db.commit()
        if int(result.rowcount or 0) == 0:
            raise ConflictError("该次作答已提交，不能重复提交", code="ATTEMPT_ALREADY_SUBMITTED")
        # 已超时：本次作答作废并关闭，不允许再提交
        raise ConflictError("作答已超时，本次提交未被接受，请重新开始", code="ATTEMPT_EXPIRED")

    graded = grade_attempt(answers, questions, pass_score)
    duration = attempt_duration_seconds(m.get("startedAt"), now, time_limit)
    result = await db.execute(
        text(
            "UPDATE `growth_onboarding_attempts` SET `answersJson` = :aj, score = :score, passed = :passed, "
            "`submittedAt` = :now, `durationSec` = :dur "
            "WHERE id = :id AND `submittedAt` IS NULL"
        ),
        {
            "aj": answers_json,
            "score": int(graded["score"]),
            "passed": 1 if graded["passed"] else 0,
            "now": now,
            "dur": duration,
            "id": int(attempt_id),
        },
    )
    if int(result.rowcount or 0) == 0:
        await db.rollback()
        raise ConflictError("该次作答已提交，不能重复提交", code="ATTEMPT_ALREADY_SUBMITTED")
    if graded["passed"]:
        await db.execute(
            text(
                "INSERT INTO `growth_user_onboarding` (cid, `versionId`, `attemptId`, `completedAt`) "
                "VALUES (:cid, :vid, :aid, :now) "
                "ON DUPLICATE KEY UPDATE `versionId` = VALUES(`versionId`), "
                "`attemptId` = VALUES(`attemptId`), `completedAt` = VALUES(`completedAt`)"
            ),
            {"cid": str(cid), "vid": version_id, "aid": int(attempt_id), "now": now},
        )
    await db.commit()

    if graded["passed"]:
        # 通过是重要里程碑：写审计（失败不阻塞，audit_write 内部吞错）
        try:
            from app.services.audit_log import write as audit_write

            await audit_write(
                db,
                "首连规则入门通过",
                f"version={m.get('version') or version_id} score={graded['score']} attempt={attempt_id}",
                str(cid),
                category="content",
                target_type="onboarding_attempt",
                target_id=str(attempt_id),
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("[onboarding] 审计写入失败: %s", exc)

    return {
        "score": int(graded["score"]),
        "passed": bool(graded["passed"]),
        "correctCount": int(graded["correctCount"]),
        "total": int(graded["total"]),
        "results": graded["results"],
        "completedAt": to_iso(now) if graded["passed"] else None,
        "attemptId": int(attempt_id),
        "versionId": version_id,
        "passScore": pass_score,
        "durationSec": duration,
    }


# ---------------------------------------------------------------------------
# 管理端
# ---------------------------------------------------------------------------
async def create_version(db: AsyncSession, payload: Any, operator: str) -> dict[str, Any]:
    data = validate_version_payload(payload)
    await ensure_schema(db)
    existing = (
        await db.execute(
            text("SELECT id FROM `growth_onboarding_versions` WHERE `version` = :v LIMIT 1"),
            {"v": data["version"]},
        )
    ).first()
    if existing is not None:
        raise ConflictError("该题库版本号已存在", code="VERSION_EXISTS")
    now = utcnow()
    try:
        await db.execute(text("UPDATE `growth_onboarding_versions` SET active = 0 WHERE active = 1"))
        result = await db.execute(
            text(
                "INSERT INTO `growth_onboarding_versions` (`version`, active, `passScore`, `timeLimitSec`, `createdAt`) "
                "VALUES (:v, 1, :ps, :tl, :now)"
            ),
            {"v": data["version"], "ps": data["passScore"], "tl": data["timeLimitSec"], "now": now},
        )
        version_id = int(result.lastrowid or 0)
        for q in data["questions"]:
            await db.execute(
                text(
                    "INSERT INTO `growth_onboarding_questions` "
                    "(`versionId`, `orderNo`, prompt, `optionsJson`, `correctIndex`, explanation) "
                    "VALUES (:vid, :ord, :prompt, :options, :ci, :expl)"
                ),
                {
                    "vid": version_id,
                    "ord": q["orderNo"],
                    "prompt": q["prompt"],
                    "options": json.dumps(q["options"], ensure_ascii=False),
                    "ci": q["correctIndex"],
                    "expl": q["explanation"],
                },
            )
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise ConflictError("该题库版本号已存在或题目保存冲突", code="VERSION_EXISTS")
    except Exception:
        await db.rollback()
        raise

    questions = await list_questions(db, version_id)
    try:
        from app.services.audit_log import write as audit_write

        await audit_write(
            db,
            "发布首连规则题库版本",
            f"version={data['version']} questions={len(questions)} passScore={data['passScore']} timeLimitSec={data['timeLimitSec']}",
            operator,
            category="admin",
            target_type="onboarding_version",
            target_id=str(version_id),
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("[onboarding] 审计写入失败: %s", exc)
    return {
        "id": version_id,
        "version": data["version"],
        "active": True,
        "passScore": data["passScore"],
        "timeLimitSec": data["timeLimitSec"],
        "createdAt": to_iso(now),
        "questionCount": len(questions),
        "questions": questions,
    }


async def grant_exemption(db: AsyncSession, payload: Any, operator: str) -> dict[str, Any]:
    data = validate_exemption_payload(payload)
    await ensure_schema(db)
    user_row = (
        await db.execute(
            text("SELECT cid FROM `User` WHERE cid = :cid LIMIT 1"), {"cid": data["cid"]}
        )
    ).first()
    if user_row is None:
        raise NotFoundError("用户不存在", code="USER_NOT_FOUND")
    now = utcnow()
    try:
        await db.execute(
            text(
                "INSERT INTO `growth_onboarding_exemptions` (cid, reason, `grantedBy`, `grantedAt`) "
                "VALUES (:cid, :reason, :by, :now) "
                "ON DUPLICATE KEY UPDATE reason = VALUES(reason), `grantedBy` = VALUES(`grantedBy`), "
                "`grantedAt` = VALUES(`grantedAt`)"
            ),
            {"cid": data["cid"], "reason": data["reason"], "by": str(operator)[:24], "now": now},
        )
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    try:
        from app.services.audit_log import write as audit_write

        await audit_write(
            db,
            "首连规则管理员豁免",
            f"cid={data['cid']} reason={data['reason']}",
            operator,
            category="admin",
            target_type="user",
            target_id=data["cid"],
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("[onboarding] 审计写入失败: %s", exc)
    return {
        "cid": data["cid"],
        "exempt": True,
        "reason": data["reason"],
        "grantedBy": str(operator),
        "grantedAt": to_iso(now),
    }


async def admin_overview(db: AsyncSession, limit: int = 20, operator: str = "") -> dict[str, Any]:
    await ensure_schema(db)
    try:
        lim = int(limit)
    except (TypeError, ValueError):
        lim = 20
    lim = max(1, min(lim, 100))

    version_rows = (
        await db.execute(
            text(
                "SELECT v.id, v.`version`, v.active, v.`passScore`, v.`timeLimitSec`, v.`createdAt`, "
                "(SELECT COUNT(*) FROM `growth_onboarding_questions` q WHERE q.`versionId` = v.id) AS `questionCount` "
                "FROM `growth_onboarding_versions` v ORDER BY v.id DESC"
            )
        )
    ).all()
    versions = [version_view(r) for r in version_rows]
    active = next((v for v in versions if v.get("active")), None)

    stats_row = (
        await db.execute(
            text(
                "SELECT COUNT(*) AS total, "
                "COALESCE(SUM(CASE WHEN passed = 1 THEN 1 ELSE 0 END), 0) AS passed, "
                "COUNT(DISTINCT cid) AS users "
                "FROM `growth_onboarding_attempts`"
            )
        )
    ).first()
    stats_m = stats_row._mapping if stats_row is not None else {}
    total_attempts = int(stats_m.get("total") or 0)
    passed_attempts = int(stats_m.get("passed") or 0)
    unique_users = int(stats_m.get("users") or 0)
    passed_users = int(
        (
            await db.execute(text("SELECT COUNT(*) AS c FROM `growth_user_onboarding`"))
        ).scalar_one()
        or 0
    )
    exempt_users = int(
        (
            await db.execute(text("SELECT COUNT(*) AS c FROM `growth_onboarding_exemptions`"))
        ).scalar_one()
        or 0
    )

    attempt_rows = (
        await db.execute(
            text(
                "SELECT a.id, a.cid, a.`versionId`, v.`version`, a.score, a.passed, a.`startedAt`, "
                "a.`submittedAt`, a.`durationSec`, u.username "
                "FROM `growth_onboarding_attempts` a "
                "LEFT JOIN `growth_onboarding_versions` v ON v.id = a.`versionId` "
                "LEFT JOIN `User` u ON u.cid = a.cid "
                "ORDER BY a.id DESC LIMIT :lim"
            ),
            {"lim": lim},
        )
    ).all()
    recent_attempts = []
    for r in attempt_rows:
        m = r._mapping
        recent_attempts.append(
            {
                "id": int(m.get("id") or 0),
                "cid": str(m.get("cid") or ""),
                "username": str(m.get("username") or ""),
                "versionId": int(m.get("versionId") or 0),
                "version": str(m.get("version") or ""),
                "score": int(m.get("score") or 0),
                "passed": bool(m.get("passed")),
                "startedAt": to_iso(m.get("startedAt")),
                "submittedAt": to_iso(m.get("submittedAt")),
                "durationSec": int(m.get("durationSec") or 0),
            }
        )

    exemption_rows = (
        await db.execute(
            text(
                "SELECT e.cid, e.reason, e.`grantedBy`, e.`grantedAt`, u.username "
                "FROM `growth_onboarding_exemptions` e "
                "LEFT JOIN `User` u ON u.cid = e.cid "
                "ORDER BY e.`grantedAt` DESC, e.cid ASC"
            )
        )
    ).all()
    exemptions = []
    for r in exemption_rows:
        m = r._mapping
        exemptions.append(
            {
                "cid": str(m.get("cid") or ""),
                "username": str(m.get("username") or ""),
                "reason": str(m.get("reason") or ""),
                "grantedBy": str(m.get("grantedBy") or ""),
                "grantedAt": to_iso(m.get("grantedAt")),
            }
        )

    pass_rate = round(passed_attempts * 100.0 / total_attempts, 1) if total_attempts else 0.0
    return {
        "versions": versions,
        "activeVersion": active,
        "stats": {
            "totalAttempts": total_attempts,
            "passedAttempts": passed_attempts,
            "passRate": pass_rate,
            "passRateRatio": round(passed_attempts / total_attempts, 4) if total_attempts else 0.0,
            "uniqueUsers": unique_users,
            "passedUsers": passed_users,
            "exemptUsers": exempt_users,
        },
        "recentAttempts": recent_attempts,
        "exemptions": exemptions,
    }


__all__ = [
    "ATTEMPTS_PER_HOUR",
    "ATTEMPT_WINDOW_SEC",
    "DEFAULT_PASS_SCORE",
    "DEFAULT_QUESTIONS",
    "DEFAULT_TIME_LIMIT_SEC",
    "SCHEMA_STATEMENTS",
    "SCHEMA_TABLES",
    "ConflictError",
    "NotFoundError",
    "OnboardingError",
    "RateLimitedError",
    "ServiceUnavailableError",
    "ValidationError",
    "admin_overview",
    "attempt_duration_seconds",
    "attempt_is_expired",
    "attempt_summary",
    "check_fsd_gate",
    "count_attempts_last_hour",
    "create_version",
    "ensure_schema",
    "get_active_version",
    "get_status",
    "grade_attempt",
    "grant_exemption",
    "is_passed_or_exempt",
    "legacy_exempt_reason",
    "list_questions",
    "normalize_answer_map",
    "normalize_question",
    "public_question",
    "remaining_attempts",
    "retry_after_seconds",
    "start_attempt",
    "submit_attempt",
    "validate_exemption_payload",
    "validate_version_payload",
]
