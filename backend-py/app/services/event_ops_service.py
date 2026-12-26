"""B 模块：活动 2.0（growth_event_* 表 + Event/EventRegistration 兼容读写）。

能力边界：
- 报名仍写既有 ``EventRegistration``（events_service.create_registration），旧 UI 可读；
- 活动规则/席位/到场/申诉/积分明细写 ``growth_event_*``；
- 积分统一通过 ``community_points.award_points`` 幂等发到既有
  ``point_transactions`` / ``UserPoint`` 账本（key = ``event:{id}:attendance:{cid}``，
  申诉补偿 key = ``appeal:{id}``）；
- 自动到场：按 settings 时间窗 + 有效 ``growth_flight_sessions`` 重叠分钟（同 cid+role
  合并区间去重）；阈值 = 显式 attendanceMinMinutes，否则短活动公式
  ``min(15, max(5, 20% * window分钟))``（长活动封顶 15，窗口缺失时 15）。

纯规则函数（can_transition / attendance_threshold / compute_coverage / build_prefill /
match_seat / seat_requirement_errors / build_occupancy / appeal_window_state 等）
不访问数据库，供离线单测。
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import math
from typing import Any, Iterable, Mapping, Sequence
from urllib.parse import quote

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import community_points as cp
from app.services import events_service as ev
from app.services import flight_sessions as fs
from app.services.access_engine import get_qualifications

log = logging.getLogger("cwfly.event_ops")

# =====================================================================
# 常量
# =====================================================================
LIFECYCLE_STATES: tuple[str, ...] = (
    "draft",
    "published",
    "registration_open",
    "registration_closed",
    "live",
    "completed",
    "cancelled",
)
LIFECYCLE_FILTER_VALUES: tuple[str, ...] = LIFECYCLE_STATES + ("legacy",)
LIFECYCLE_ORDER: tuple[str, ...] = (
    "draft",
    "published",
    "registration_open",
    "registration_closed",
    "live",
    "completed",
)
ALLOWED_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "draft": ("published", "cancelled"),
    "published": ("registration_open", "cancelled"),
    "registration_open": ("registration_closed", "cancelled"),
    "registration_closed": ("live", "cancelled"),
    "live": ("completed", "cancelled"),
    "completed": (),
    "cancelled": (),
}
DEFAULT_ATTENDANCE_MINUTES = 15
MIN_ATTENDANCE_MINUTES = 5
MAX_ATTENDANCE_MINUTES = 15
MAX_POINTS_REWARD = 100000
APPEAL_WINDOW_HOURS = 48
APPEAL_STATUSES = ("pending", "accepted", "rejected")
SEAT_ROLES = ("pilot", "controller")
MAX_POINTS_ADJUST = 100000

DDL: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS `growth_event_templates` (
      `id` INT NOT NULL AUTO_INCREMENT,
      `name` VARCHAR(191) NOT NULL,
      `description` TEXT NULL,
      `defaultsJson` TEXT NULL,
      `active` TINYINT(1) NOT NULL DEFAULT 1,
      `createdBy` VARCHAR(191) NOT NULL DEFAULT '',
      `createdAt` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
      PRIMARY KEY (`id`),
      KEY `growth_event_templates_active_idx` (`active`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS `growth_event_settings` (
      `eventId` INT NOT NULL,
      `templateId` INT NULL,
      `lifecycle` VARCHAR(32) NOT NULL DEFAULT 'draft',
      `registrationOpenAt` DATETIME(3) NULL,
      `registrationCloseAt` DATETIME(3) NULL,
      `windowStartAt` DATETIME(3) NULL,
      `windowEndAt` DATETIME(3) NULL,
      `attendanceMinMinutes` INT NULL,
      `pointsReward` INT NOT NULL DEFAULT 0,
      `qualificationRequired` VARCHAR(191) NOT NULL DEFAULT '',
      `autoSettle` TINYINT(1) NOT NULL DEFAULT 0,
      `settledAt` DATETIME(3) NULL,
      `createdAt` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
      `updatedAt` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
      PRIMARY KEY (`eventId`),
      KEY `growth_event_settings_lifecycle_idx` (`lifecycle`, `autoSettle`, `windowEndAt`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS `growth_event_seats` (
      `id` INT NOT NULL AUTO_INCREMENT,
      `eventId` INT NOT NULL,
      `position` VARCHAR(64) NOT NULL,
      `role` VARCHAR(16) NOT NULL DEFAULT 'controller',
      `minRating` INT NOT NULL DEFAULT 0,
      `minFsdLevel` INT NOT NULL DEFAULT 0,
      `requiredQualification` VARCHAR(191) NOT NULL DEFAULT '',
      `capacity` INT NOT NULL DEFAULT 1,
      `sortNo` INT NOT NULL DEFAULT 0,
      PRIMARY KEY (`id`),
      KEY `growth_event_seats_event_idx` (`eventId`, `sortNo`),
      KEY `growth_event_seats_role_idx` (`eventId`, `role`, `position`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS `growth_event_attendance` (
      `id` BIGINT NOT NULL AUTO_INCREMENT,
      `eventId` INT NOT NULL,
      `cid` VARCHAR(191) NOT NULL,
      `role` VARCHAR(16) NOT NULL DEFAULT 'pilot',
      `sessionId` VARCHAR(255) NOT NULL DEFAULT '',
      `minutes` INT NOT NULL DEFAULT 0,
      `auto` TINYINT(1) NOT NULL DEFAULT 1,
      `tier` VARCHAR(16) NOT NULL DEFAULT 'auto',
      `eligible` TINYINT(1) NOT NULL DEFAULT 0,
      `reason` VARCHAR(255) NOT NULL DEFAULT '',
      `pointsAwarded` INT NOT NULL DEFAULT 0,
      `createdAt` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
      `updatedAt` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
      PRIMARY KEY (`id`),
      UNIQUE KEY `growth_event_attendance_event_cid_uq` (`eventId`, `cid`),
      KEY `growth_event_attendance_event_idx` (`eventId`, `tier`, `eligible`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS `growth_event_appeals` (
      `id` BIGINT NOT NULL AUTO_INCREMENT,
      `eventId` INT NOT NULL,
      `cid` VARCHAR(191) NOT NULL,
      `reason` TEXT NULL,
      `status` VARCHAR(16) NOT NULL DEFAULT 'pending',
      `resolution` VARCHAR(500) NOT NULL DEFAULT '',
      `reviewedBy` VARCHAR(191) NOT NULL DEFAULT '',
      `createdAt` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
      `reviewedAt` DATETIME(3) NULL,
      PRIMARY KEY (`id`),
      UNIQUE KEY `growth_event_appeals_event_cid_uq` (`eventId`, `cid`),
      KEY `growth_event_appeals_status_idx` (`status`, `createdAt`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS `growth_event_points` (
      `id` BIGINT NOT NULL AUTO_INCREMENT,
      `eventId` INT NOT NULL,
      `cid` VARCHAR(191) NOT NULL,
      `amount` INT NOT NULL DEFAULT 0,
      `reason` VARCHAR(255) NOT NULL DEFAULT '',
      `idempotencyKey` VARCHAR(191) NOT NULL,
      `createdBy` VARCHAR(191) NOT NULL DEFAULT 'system',
      `createdAt` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
      PRIMARY KEY (`id`),
      UNIQUE KEY `growth_event_points_key_uq` (`idempotencyKey`),
      KEY `growth_event_points_event_idx` (`eventId`),
      KEY `growth_event_points_cid_idx` (`cid`, `eventId`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
)

_SETTINGS_COLS = (
    "eventId, templateId, lifecycle, registrationOpenAt, registrationCloseAt, "
    "windowStartAt, windowEndAt, attendanceMinMinutes, pointsReward, "
    "qualificationRequired, autoSettle, settledAt, createdAt, updatedAt"
)
_SEAT_COLS = (
    "id, eventId, position, role, minRating, minFsdLevel, requiredQualification, "
    "capacity, sortNo"
)
_REG_COLS = (
    "id, eventId, userId, type, callsign, aircraft, position, frequency, "
    "status, createdAt, updatedAt"
)
_ATT_COLS = (
    "id, eventId, cid, role, sessionId, minutes, auto, tier, eligible, reason, "
    "pointsAwarded, createdAt, updatedAt"
)
_APPEAL_COLS = (
    "id, eventId, cid, reason, status, resolution, reviewedBy, createdAt, reviewedAt"
)


class EventOpsError(Exception):
    """业务校验错误（router 转成 4xx JSON）。"""

    def __init__(self, message: str, status_code: int = 400, code: str | None = None) -> None:
        self.message = message
        self.status_code = status_code
        self.code = code
        super().__init__(message)


# =====================================================================
# 纯规则函数（不访问 DB）
# =====================================================================
def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def can_transition(current: Any, target: Any) -> bool:
    """生命周期迁移：仅允许相邻向前一步，或任意未完成状态 → cancelled；
    completed / cancelled 为终态（不可再迁移，同状态也不算合法迁移）。"""
    cur = str(current or "").strip().lower()
    tgt = str(target or "").strip().lower()
    return tgt in ALLOWED_TRANSITIONS.get(cur, ())


def next_states(current: Any) -> list[str]:
    return list(ALLOWED_TRANSITIONS.get(str(current or "").strip().lower(), ()))


def normalize_lifecycle_filter(value: Any) -> str | None:
    """列表 ?lifecycle= 过滤值校验；空 → None；非法抛 400。"""
    if value is None or str(value).strip() == "":
        return None
    key = str(value).strip().lower()
    if key not in LIFECYCLE_FILTER_VALUES:
        raise EventOpsError(
            "lifecycle 仅支持 " + " / ".join(LIFECYCLE_FILTER_VALUES), 400
        )
    return key


def attendance_threshold(window_minutes: Any, configured: Any = None) -> int:
    """到场分钟阈值（纯函数）。

    - ``configured`` 为正整数 → 管理员的显式设置优先；
    - 否则：短活动公式 ``min(15, max(5, floor(20% * window分钟)))``；
    - 窗口缺失/非法（<=0）→ 默认 15。
    """
    if configured is not None and not isinstance(configured, bool):
        try:
            conf_int = int(configured)
        except (TypeError, ValueError):
            conf_int = 0
        if conf_int > 0:
            return conf_int
    try:
        minutes = float(window_minutes or 0)
    except (TypeError, ValueError):
        minutes = 0.0
    if not math.isfinite(minutes) or minutes <= 0:
        return DEFAULT_ATTENDANCE_MINUTES
    short = int(math.floor(minutes * 0.2 + 1e-9))
    return min(MAX_ATTENDANCE_MINUTES, max(MIN_ATTENDANCE_MINUTES, short))


def normalize_points_reward(value: Any) -> int:
    """活动积分奖励：0..100000 的整数（纯函数；非法抛 ValueError）。"""
    if value is None or value == "":
        return 0
    if isinstance(value, bool):
        raise ValueError("积分奖励必须为整数")
    if isinstance(value, float):
        if not value.is_integer():
            raise ValueError("积分奖励必须为整数")
        amount = int(value)
    elif isinstance(value, int):
        amount = value
    else:
        try:
            amount = int(str(value).strip())
        except (TypeError, ValueError):
            raise ValueError("积分奖励必须为整数")
    if amount < 0:
        raise ValueError("积分奖励不能为负数")
    if amount > MAX_POINTS_REWARD:
        raise ValueError(f"积分奖励不能超过 {MAX_POINTS_REWARD}")
    return amount


def normalize_attendance_minutes(value: Any) -> int | None:
    """活动手动阈值：None/空/0 → None（走短活动公式）；范围 0..1440（纯函数）。"""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("到场阈值分钟必须为整数")
    if isinstance(value, float):
        if not value.is_integer():
            raise ValueError("到场阈值分钟必须为整数")
        amount = int(value)
    elif isinstance(value, int):
        amount = value
    else:
        try:
            amount = int(str(value).strip())
        except (TypeError, ValueError):
            raise ValueError("到场阈值分钟必须为整数")
    if amount < 0:
        raise ValueError("到场阈值分钟不能为负数")
    if amount > 1440:
        raise ValueError("到场阈值分钟不能超过 1440")
    if amount == 0:
        return None
    return amount


def compute_coverage(auto_eligible: Any, registrations: Any) -> float:
    """自动覆盖率 = auto=1 且 eligible 的到场数 / 报名数（0..1，4 位小数）。"""
    try:
        auto_count = int(auto_eligible or 0)
        total = int(registrations or 0)
    except (TypeError, ValueError):
        return 0.0
    if total <= 0 or auto_count <= 0:
        return 0.0
    ratio = auto_count / total
    return round(max(0.0, min(1.0, ratio)), 4)


def build_attendance_key(event_id: Any, cid: Any) -> str:
    """自动到场积分幂等键：event:{eventId}:attendance:{cid}。"""
    return f"event:{int(event_id)}:attendance:{str(cid).strip()}"


def build_appeal_key(appeal_id: Any) -> str:
    """申诉补偿积分幂等键：appeal:{appealId}。"""
    return f"appeal:{int(appeal_id)}"


def split_qualifications(raw: Any) -> list[str]:
    """把逗号/竖线/分号分隔的资格要求拆成去重列表（保持顺序）。"""
    if raw is None:
        return []
    if isinstance(raw, (list, tuple, set)):
        parts = [str(item).strip() for item in raw]
    else:
        text_value = str(raw).replace("|", ",").replace(";", ",").replace("，", ",")
        parts = [part.strip() for part in text_value.split(",")]
    out: list[str] = []
    for part in parts:
        if part and part not in out:
            out.append(part)
    return out


def match_seat(
    seats: Sequence[Mapping[str, Any]],
    role: Any,
    position: Any = "",
    callsign: Any = "",
) -> tuple[dict[str, Any] | None, str | None]:
    """按角色/席位名/呼号匹配席位（纯函数）。

    - 该角色没有配置任何席位 → (None, None)：走旧 atcPositions 兼容路径；
    - 该角色配置了席位 → 必须匹配一个（position 或 callsign，大小写不敏感）；
      只有一个空 position 的席位时可自动匹配；否则返回中文错误消息。
    """
    role_key = str(role or "").strip().lower()
    role_seats = [s for s in seats if str(s.get("role") or "").strip().lower() == role_key]
    if not role_seats:
        return (None, None)
    pos = str(position or "").strip().lower()
    cs = str(callsign or "").strip().lower()

    def _find(value: str) -> dict[str, Any] | None:
        if not value:
            return None
        for seat in role_seats:
            if str(seat.get("position") or "").strip().lower() == value:
                return seat
        return None

    found = _find(pos) or _find(cs)
    if found is not None:
        return (found, None)
    if len(role_seats) == 1 and not str(role_seats[0].get("position") or "").strip():
        return (role_seats[0], None)
    if not pos and not cs:
        return (None, "请选择席位")
    return (None, "所选席位不属于该活动")


def seat_requirement_errors(
    seat: Mapping[str, Any] | None,
    rating: Any,
    fsd_level: Any,
    qualification_names: Iterable[str],
    required_qualifications: Sequence[str] = (),
) -> list[str]:
    """校验席位/活动资格要求，返回中文错误列表（空 = 通过；纯函数）。"""
    errors: list[str] = []
    try:
        user_rating = int(rating or 0)
    except (TypeError, ValueError):
        user_rating = 0
    try:
        user_fsd = int(fsd_level or 0)
    except (TypeError, ValueError):
        user_fsd = 0
    names = {str(item).strip() for item in qualification_names if str(item).strip()}
    if seat:
        try:
            min_rating = int(seat.get("minRating") or 0)
        except (TypeError, ValueError):
            min_rating = 0
        try:
            min_fsd = int(seat.get("minFsdLevel") or 0)
        except (TypeError, ValueError):
            min_fsd = 0
        if user_rating < min_rating:
            errors.append(f"席位要求等级 ≥ {min_rating}（当前 {user_rating}）")
        if user_fsd < min_fsd:
            errors.append(f"席位要求 FSD 等级 ≥ {min_fsd}（当前 {user_fsd}）")
    wanted: list[str] = []
    if seat:
        for q in split_qualifications(seat.get("requiredQualification")):
            if q not in wanted:
                wanted.append(q)
    for q in required_qualifications or ():
        key = str(q or "").strip()
        if key and key not in wanted:
            wanted.append(key)
    for qual in wanted:
        if qual not in names:
            errors.append(f"缺少所需资格：{qual}")
    return errors


def build_occupancy(
    seats: Sequence[Mapping[str, Any]],
    registrations: Iterable[Mapping[str, Any]],
) -> dict[str, Any]:
    """按席统计占用：返回 席位占用列表 + capacity/used/fillRate（纯函数）。"""
    counts: dict[tuple[str, str], int] = {}
    for reg in registrations:
        key = (str(reg.get("type") or "").strip().lower(), str(reg.get("position") or "").strip())
        counts[key] = counts.get(key, 0) + 1
    occupancy: list[dict[str, Any]] = []
    capacity_total = 0
    used_total = 0
    for seat in seats:
        try:
            capacity = max(0, int(seat.get("capacity") or 0))
        except (TypeError, ValueError):
            capacity = 0
        role = str(seat.get("role") or "").strip().lower()
        position = str(seat.get("position") or "")
        taken = counts.get((role, position), 0)
        capacity_total += capacity
        used_total += taken
        occupancy.append(
            {
                "seatId": seat.get("id"),
                "position": position,
                "role": role,
                "capacity": capacity,
                "taken": taken,
                "remaining": max(0, capacity - taken),
            }
        )
    fill_rate = round(min(1.0, used_total / capacity_total), 4) if capacity_total > 0 else 0.0
    return {
        "occupancy": occupancy,
        "capacity": capacity_total,
        "used": used_total,
        "fillRate": fill_rate,
    }


def appeal_deadline(window_end: Any) -> dt.datetime | None:
    """申诉截止时间 = 活动窗口结束 + 48 小时（UTC naive）。"""
    end = fs.to_naive_utc(window_end)
    if end is None:
        return None
    return end + dt.timedelta(hours=APPEAL_WINDOW_HOURS)


def appeal_window_state(now: Any, window_end: Any) -> tuple[bool, str]:
    """申诉时间窗校验：窗口结束后 48 小时内（含边界）；返回 (ok, message)。"""
    end = fs.to_naive_utc(window_end)
    current = fs.to_naive_utc(now) or utcnow()
    if end is None:
        return (False, "活动未设置结束时间，暂不能申诉")
    if current < end:
        return (False, "活动尚未结束，暂不能申诉")
    if current > end + dt.timedelta(hours=APPEAL_WINDOW_HOURS):
        return (False, "申诉期限已过（活动结束后 48 小时内）")
    return (True, "")


def build_deeplink(event_id: Any, share_id: Any = None) -> str:
    """CWLink2 飞行计划导入 deep link。"""
    url = f"cwlink2://flight-plan/import?event={int(event_id)}"
    share = str(share_id or "").strip()
    if share:
        url += "&share=" + quote(share, safe="")
    return url


_PREFILL_PLAN_FIELDS: tuple[tuple[str, str], ...] = (
    ("dep", "depIcao"),
    ("arr", "arrIcao"),
    ("route", "route"),
    ("aircraft", "aircraft"),
    ("flightType", "flightType"),
    ("cruiseAlt", "cruiseAlt"),
    ("cruiseSpeed", "cruiseSpeed"),
    ("alternate", "alternate"),
    ("remarks", "remarks"),
    ("flightTime", "flightTime"),
    ("endurance", "endurance"),
)


def build_prefill(
    plan: Mapping[str, Any] | None, event: Mapping[str, Any]
) -> dict[str, Any]:
    """活动计划联动：优先用户最新 FlightPlan，空字段回退 Event；不修改 Q3 文件/接口。"""
    data: dict[str, Any] = {
        "dep": str(event.get("dep") or ""),
        "arr": str(event.get("arr") or ""),
        "route": str(event.get("route") or ""),
        "aircraft": "",
        "flightType": "",
        "cruiseAlt": "",
        "cruiseSpeed": "",
        "alternate": "",
        "remarks": str(event.get("notams") or ""),
        "flightTime": "",
        "endurance": "",
    }
    source = "event"
    share_id = ""
    if plan:
        source = "mine"
        share_id = str(plan.get("shareId") or "").strip()
        for output_key, plan_key in _PREFILL_PLAN_FIELDS:
            value = plan.get(plan_key)
            if value not in (None, ""):
                data[output_key] = str(value)
    try:
        event_id = int(event.get("id"))
    except (TypeError, ValueError):
        event_id = 0
    data.update(
        {
            "source": source,
            "shareId": share_id,
            "cwlink2_deeplink": build_deeplink(event_id, share_id),
        }
    )
    return data


# =====================================================================
# 行格式化 / 基础读取
# =====================================================================
def _mapping(row: Any) -> dict[str, Any]:
    if row is None:
        return {}
    if hasattr(row, "_mapping"):
        return dict(row._mapping)
    return dict(row)


def _int_or_none(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _settings_dict(row: Any) -> dict[str, Any] | None:
    m = _mapping(row)
    if not m:
        return None
    return {
        "eventId": int(m.get("eventId") or 0),
        "templateId": _int_or_none(m.get("templateId")),
        "lifecycle": str(m.get("lifecycle") or "draft"),
        "registrationOpenAt": m.get("registrationOpenAt"),
        "registrationCloseAt": m.get("registrationCloseAt"),
        "windowStartAt": m.get("windowStartAt"),
        "windowEndAt": m.get("windowEndAt"),
        "attendanceMinMinutes": _int_or_none(m.get("attendanceMinMinutes")),
        "pointsReward": int(m.get("pointsReward") or 0),
        "qualificationRequired": str(m.get("qualificationRequired") or ""),
        "autoSettle": bool(int(m.get("autoSettle") or 0)),
        "settledAt": m.get("settledAt"),
        "createdAt": m.get("createdAt"),
        "updatedAt": m.get("updatedAt"),
    }


def _seat_dict(row: Any) -> dict[str, Any]:
    m = _mapping(row)
    return {
        "id": int(m.get("id") or 0),
        "eventId": int(m.get("eventId") or 0),
        "position": str(m.get("position") or ""),
        "role": str(m.get("role") or "controller"),
        "minRating": int(m.get("minRating") or 0),
        "minFsdLevel": int(m.get("minFsdLevel") or 0),
        "requiredQualification": str(m.get("requiredQualification") or ""),
        "capacity": int(m.get("capacity") or 1),
        "sortNo": int(m.get("sortNo") or 0),
    }


def _registration_dict(row: Any) -> dict[str, Any]:
    m = _mapping(row)
    return {
        "id": int(m.get("id") or 0),
        "eventId": int(m.get("eventId") or 0),
        "userId": str(m.get("userId") or ""),
        "type": str(m.get("type") or "pilot"),
        "callsign": str(m.get("callsign") or ""),
        "aircraft": str(m.get("aircraft") or ""),
        "position": str(m.get("position") or ""),
        "frequency": str(m.get("frequency") or ""),
        "status": str(m.get("status") or ""),
        "createdAt": m.get("createdAt"),
        "updatedAt": m.get("updatedAt"),
    }


def _attendance_dict(row: Any) -> dict[str, Any]:
    m = _mapping(row)
    return {
        "id": int(m.get("id") or 0),
        "eventId": int(m.get("eventId") or 0),
        "cid": str(m.get("cid") or ""),
        "role": str(m.get("role") or ""),
        "sessionId": str(m.get("sessionId") or ""),
        "minutes": int(m.get("minutes") or 0),
        "auto": bool(int(m.get("auto") or 0)),
        "tier": str(m.get("tier") or "auto"),
        "eligible": bool(int(m.get("eligible") or 0)),
        "reason": str(m.get("reason") or ""),
        "pointsAwarded": int(m.get("pointsAwarded") or 0),
        "createdAt": m.get("createdAt"),
        "updatedAt": m.get("updatedAt"),
    }


def _appeal_dict(row: Any, admin: bool = False) -> dict[str, Any]:
    m = _mapping(row)
    out: dict[str, Any] = {
        "id": int(m.get("id") or 0),
        "eventId": int(m.get("eventId") or 0),
        "cid": str(m.get("cid") or ""),
        "reason": str(m.get("reason") or ""),
        "status": str(m.get("status") or "pending"),
        "resolution": str(m.get("resolution") or ""),
        "createdAt": m.get("createdAt"),
        "reviewedAt": m.get("reviewedAt"),
        "eventTitle": str(m.get("eventTitle") or ""),
        "eventDate": str(m.get("eventDate") or ""),
    }
    if admin:
        out["reviewedBy"] = str(m.get("reviewedBy") or "")
        out["username"] = str(m.get("username") or "")
    return out


def _template_dict(row: Any) -> dict[str, Any]:
    m = _mapping(row)
    raw = m.get("defaultsJson") or "{}"
    defaults: dict[str, Any] = {}
    if isinstance(raw, dict):
        defaults = raw
    else:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                defaults = parsed
        except (TypeError, ValueError):
            defaults = {}
    return {
        "id": int(m.get("id") or 0),
        "name": str(m.get("name") or ""),
        "description": str(m.get("description") or ""),
        "defaults": defaults,
        "defaultsJson": raw if isinstance(raw, str) else json.dumps(defaults, ensure_ascii=False),
        "active": bool(int(m.get("active") or 0)),
        "createdBy": str(m.get("createdBy") or ""),
        "createdAt": m.get("createdAt"),
    }


def _threshold_from_settings(settings: Mapping[str, Any] | None) -> int | None:
    if not settings:
        return None
    start = fs.to_naive_utc(settings.get("windowStartAt"))
    end = fs.to_naive_utc(settings.get("windowEndAt"))
    if start is not None and end is not None and end > start:
        return attendance_threshold(
            (end - start).total_seconds() / 60.0, settings.get("attendanceMinMinutes")
        )
    configured = settings.get("attendanceMinMinutes")
    if configured is not None:
        try:
            value = int(configured)
            if value > 0:
                return value
        except (TypeError, ValueError):
            pass
    return None


def _window_minutes_from_settings(settings: Mapping[str, Any] | None) -> int | None:
    if not settings:
        return None
    start = fs.to_naive_utc(settings.get("windowStartAt"))
    end = fs.to_naive_utc(settings.get("windowEndAt"))
    if start is None or end is None or end <= start:
        return None
    return int((end - start).total_seconds() // 60)


# =====================================================================
# Schema
# =====================================================================
async def ensure_schema(db: AsyncSession | None = None) -> None:
    """幂等建 growth_event_* 表（db=None 时自建会话）。"""
    if db is None:
        from app.db.session import SessionLocal

        async with SessionLocal() as own_db:
            await ensure_schema(own_db)
        return
    for ddl in DDL:
        await db.execute(text(ddl))
    await db.commit()


# =====================================================================
# 模板 CRUD
# =====================================================================
async def list_templates(db: AsyncSession, active_only: bool = True) -> list[dict[str, Any]]:
    where = "WHERE `active` = 1 " if active_only else ""
    rows = (
        await db.execute(
            text(
                "SELECT `id`, `name`, `description`, `defaultsJson`, `active`, `createdBy`, `createdAt` "
                f"FROM `growth_event_templates` {where}ORDER BY `id` DESC"
            )
        )
    ).all()
    return [_template_dict(r) for r in rows]


async def get_template(db: AsyncSession, template_id: int) -> dict[str, Any] | None:
    row = (
        await db.execute(
            text(
                "SELECT `id`, `name`, `description`, `defaultsJson`, `active`, `createdBy`, `createdAt` "
                "FROM `growth_event_templates` WHERE `id` = :id LIMIT 1"
            ),
            {"id": int(template_id)},
        )
    ).first()
    return _template_dict(row) if row is not None else None


def _normalize_template_defaults(value: Any) -> dict[str, Any]:
    if value is None or value == "":
        return {}
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError):
            raise EventOpsError("defaults 必须为 JSON 对象")
        value = parsed
    if not isinstance(value, dict):
        raise EventOpsError("defaults 必须为 JSON 对象")
    encoded = json.dumps(value, ensure_ascii=False)
    if len(encoded) > 20000:
        raise EventOpsError("defaults 过大")
    return value


async def create_template(
    db: AsyncSession, data: Mapping[str, Any], created_by: str = ""
) -> dict[str, Any]:
    name = str((data or {}).get("name") or "").strip()
    if not name:
        raise EventOpsError("请填写模板名称")
    if len(name) > 120:
        raise EventOpsError("模板名称不能超过 120 字")
    description = str((data or {}).get("description") or "").strip()
    if len(description) > 2000:
        raise EventOpsError("模板说明不能超过 2000 字")
    defaults = _normalize_template_defaults((data or {}).get("defaults"))
    active = 1 if _truthy((data or {}).get("active", 1)) else 0
    result = await db.execute(
        text(
            "INSERT INTO `growth_event_templates` "
            "(`name`, `description`, `defaultsJson`, `active`, `createdBy`, `createdAt`) "
            "VALUES (:name, :description, :defaultsJson, :active, :createdBy, NOW(3))"
        ),
        {
            "name": name,
            "description": description,
            "defaultsJson": json.dumps(defaults, ensure_ascii=False),
            "active": active,
            "createdBy": str(created_by or "")[:191],
        },
    )
    await db.commit()
    template_id = int(result.lastrowid or 0)
    created = await get_template(db, template_id)
    return created or {"id": template_id, "name": name, "description": description, "defaults": defaults, "active": bool(active)}


async def update_template(
    db: AsyncSession, template_id: int, data: Mapping[str, Any]
) -> dict[str, Any] | None:
    existing = await get_template(db, template_id)
    if existing is None:
        return None
    body = data if isinstance(data, Mapping) else {}
    sets: list[str] = []
    params: dict[str, Any] = {"id": int(template_id)}
    if "name" in body:
        name = str(body.get("name") or "").strip()
        if not name:
            raise EventOpsError("请填写模板名称")
        if len(name) > 120:
            raise EventOpsError("模板名称不能超过 120 字")
        sets.append("`name` = :name")
        params["name"] = name
    if "description" in body:
        description = str(body.get("description") or "").strip()
        if len(description) > 2000:
            raise EventOpsError("模板说明不能超过 2000 字")
        sets.append("`description` = :description")
        params["description"] = description
    if "defaults" in body:
        defaults = _normalize_template_defaults(body.get("defaults"))
        sets.append("`defaultsJson` = :defaultsJson")
        params["defaultsJson"] = json.dumps(defaults, ensure_ascii=False)
    if "active" in body:
        sets.append("`active` = :active")
        params["active"] = 1 if _truthy(body.get("active")) else 0
    if not sets:
        return existing
    await db.execute(
        text(f"UPDATE `growth_event_templates` SET {', '.join(sets)} WHERE `id` = :id"),
        params,
    )
    await db.commit()
    return await get_template(db, template_id)


async def delete_template(db: AsyncSession, template_id: int) -> bool:
    existing = await get_template(db, template_id)
    if existing is None:
        return False
    await db.execute(
        text("DELETE FROM `growth_event_templates` WHERE `id` = :id"),
        {"id": int(template_id)},
    )
    await db.commit()
    return True


# =====================================================================
# Settings / seats 读取
# =====================================================================
async def get_settings(db: AsyncSession, event_id: int) -> dict[str, Any] | None:
    row = (
        await db.execute(
            text(
                f"SELECT {_SETTINGS_COLS} FROM `growth_event_settings` "
                "WHERE `eventId` = :eid LIMIT 1"
            ),
            {"eid": int(event_id)},
        )
    ).first()
    return _settings_dict(row) if row is not None else None


async def list_settings_map(db: AsyncSession) -> dict[int, dict[str, Any]]:
    rows = (await db.execute(text(f"SELECT {_SETTINGS_COLS} FROM `growth_event_settings`"))).all()
    out: dict[int, dict[str, Any]] = {}
    for row in rows:
        item = _settings_dict(row)
        if item is not None:
            out[item["eventId"]] = item
    return out


async def list_seats(db: AsyncSession, event_id: int) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                f"SELECT {_SEAT_COLS} FROM `growth_event_seats` "
                "WHERE `eventId` = :eid ORDER BY `sortNo` ASC, `id` ASC"
            ),
            {"eid": int(event_id)},
        )
    ).all()
    return [_seat_dict(r) for r in rows]


async def list_all_seats_map(db: AsyncSession) -> dict[int, list[dict[str, Any]]]:
    rows = (
        await db.execute(
            text(f"SELECT {_SEAT_COLS} FROM `growth_event_seats` ORDER BY `eventId` ASC, `sortNo` ASC, `id` ASC")
        )
    ).all()
    out: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        item = _seat_dict(row)
        out.setdefault(item["eventId"], []).append(item)
    return out


async def _active_reg_rows(db: AsyncSession, event_id: int) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                f"SELECT {_REG_COLS} FROM `EventRegistration` "
                "WHERE `eventId` = :eid AND `status` <> :cancelled ORDER BY `id` ASC"
            ),
            {"eid": int(event_id), "cancelled": ev.STATUS_CANCELLED},
        )
    ).all()
    return [_registration_dict(r) for r in rows]


async def _all_active_reg_positions(db: AsyncSession) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                "SELECT `eventId`, `type`, `position` FROM `EventRegistration` "
                "WHERE `status` <> :cancelled"
            ),
            {"cancelled": ev.STATUS_CANCELLED},
        )
    ).all()
    return [
        {
            "eventId": int(r._mapping.get("eventId") or 0),
            "type": str(r._mapping.get("type") or ""),
            "position": str(r._mapping.get("position") or ""),
        }
        for r in rows
    ]


# =====================================================================
# 活动列表 / 详情（Event + settings + seats + 汇总）
# =====================================================================
def _compose_event_item(
    event: Mapping[str, Any],
    settings: Mapping[str, Any] | None,
    seats: Sequence[Mapping[str, Any]],
    registrations: Sequence[Mapping[str, Any]],
    counts: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    item: dict[str, Any] = dict(event)
    if settings:
        for key in (
            "templateId",
            "lifecycle",
            "registrationOpenAt",
            "registrationCloseAt",
            "windowStartAt",
            "windowEndAt",
            "attendanceMinMinutes",
            "pointsReward",
            "qualificationRequired",
            "autoSettle",
            "settledAt",
        ):
            item[key] = settings.get(key)
    else:
        item.update(
            {
                "templateId": None,
                "lifecycle": "legacy",
                "registrationOpenAt": None,
                "registrationCloseAt": None,
                "windowStartAt": None,
                "windowEndAt": None,
                "attendanceMinMinutes": None,
                "pointsReward": 0,
                "qualificationRequired": "",
                "autoSettle": False,
                "settledAt": None,
            }
        )
    item["thresholdMinutes"] = _threshold_from_settings(settings)
    item["seats"] = [dict(seat) for seat in seats]
    if counts is None:
        pilot_count = sum(1 for r in registrations if str(r.get("type")) == "pilot")
        controller_count = sum(1 for r in registrations if str(r.get("type")) == "controller")
        registration_count = len(registrations)
    else:
        pilot_count = int(counts.get("pilotCount") or 0)
        controller_count = int(counts.get("controllerCount") or 0)
        registration_count = int(
            counts.get("registrationCount") or (pilot_count + controller_count)
        )
    occ = build_occupancy(seats, registrations)
    item.update(
        {
            "pilotCount": pilot_count,
            "controllerCount": controller_count,
            "registrationCount": registration_count,
            **occ,
        }
    )
    item["settings"] = dict(settings) if settings else None
    return item


async def list_events(
    db: AsyncSession, lifecycle: str | None = None
) -> list[dict[str, Any]]:
    """活动 2.0 列表：Event 叠加 settings（无 settings → lifecycle='legacy'）。"""
    lifecycle_filter = normalize_lifecycle_filter(lifecycle)
    events = await ev.list_events(db)
    if not events:
        return []
    settings_map = await list_settings_map(db)
    seats_map = await list_all_seats_map(db)
    counts = await ev.registration_counts(db)
    reg_positions = await _all_active_reg_positions(db)
    regs_by_event: dict[int, list[dict[str, Any]]] = {}
    for reg in reg_positions:
        regs_by_event.setdefault(int(reg["eventId"]), []).append(reg)
    out: list[dict[str, Any]] = []
    for event in events:
        try:
            event_id = int(event.get("id") or 0)
        except (TypeError, ValueError):
            continue
        settings = settings_map.get(event_id)
        if lifecycle_filter is not None:
            if lifecycle_filter == "legacy":
                if settings is not None:
                    continue
            elif settings is None or settings.get("lifecycle") != lifecycle_filter:
                continue
        out.append(
            _compose_event_item(
                event,
                settings,
                seats_map.get(event_id, []),
                regs_by_event.get(event_id, []),
                counts.get(event_id),
            )
        )
    return out


async def get_event_detail(db: AsyncSession, event_id: int) -> dict[str, Any] | None:
    """GET /events/{id}：Event + settings + seats + 报名汇总（不含个人信息）。"""
    event = await ev.get_event(db, int(event_id))
    if event is None:
        return None
    settings = await get_settings(db, int(event_id))
    seats = await list_seats(db, int(event_id))
    regs = await _active_reg_rows(db, int(event_id))
    return _compose_event_item(event, settings, seats, regs, None)


# =====================================================================
# 配置 / 状态迁移
# =====================================================================
def _parse_event_dt_field(value: Any, field: str) -> dt.datetime | None:
    if value is None or value == "":
        return None
    parsed = fs.to_naive_utc(value)
    if parsed is None:
        raise EventOpsError(f"{field} 时间格式无效")
    return parsed


def _validate_seat_payload(raw_seats: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_seats, list):
        raise EventOpsError("seats 必须为数组")
    if len(raw_seats) > 100:
        raise EventOpsError("席位数量不能超过 100")
    clean: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_seats):
        if not isinstance(raw, Mapping):
            raise EventOpsError("席位格式错误")
        position = str(raw.get("position") or "").strip()
        if not position:
            raise EventOpsError("席位 position 不能为空")
        if len(position) > 64:
            raise EventOpsError("席位 position 不能超过 64 个字符")
        role = str(raw.get("role") or "controller").strip().lower()
        if role not in SEAT_ROLES:
            raise EventOpsError("席位 role 必须为 pilot 或 controller")
        try:
            min_rating = int(raw.get("minRating") if raw.get("minRating") not in (None, "") else 0)
            min_fsd = int(raw.get("minFsdLevel") if raw.get("minFsdLevel") not in (None, "") else 0)
            capacity = int(raw.get("capacity") if raw.get("capacity") not in (None, "") else 1)
            sort_no = int(raw.get("sortNo") if raw.get("sortNo") not in (None, "") else index)
        except (TypeError, ValueError):
            raise EventOpsError("席位数字字段格式错误")
        if min_rating < 0 or min_rating > 20:
            raise EventOpsError("席位最低等级需在 0–20 之间")
        if min_fsd < 0 or min_fsd > 20:
            raise EventOpsError("席位最低 FSD 等级需在 0–20 之间")
        if capacity < 1 or capacity > 10000:
            raise EventOpsError("席位容量需在 1–10000 之间")
        required_qualification = str(raw.get("requiredQualification") or "").strip()
        if len(required_qualification) > 191:
            raise EventOpsError("席位资格要求不能超过 191 个字符")
        clean.append(
            {
                "position": position,
                "role": role,
                "minRating": min_rating,
                "minFsdLevel": min_fsd,
                "requiredQualification": required_qualification,
                "capacity": capacity,
                "sortNo": sort_no,
            }
        )
    return clean


async def configure_event(
    db: AsyncSession, event_id: int, data: Mapping[str, Any]
) -> dict[str, Any]:
    """POST /events/{id}/configure：upsert settings + 可选替换 seats（不自动发布）。"""
    event = await ev.get_event(db, int(event_id))
    if event is None:
        raise EventOpsError("活动不存在", 404)
    body: dict[str, Any] = dict(data) if isinstance(data, Mapping) else {}
    settings = await get_settings(db, int(event_id))
    base: dict[str, Any] = dict(settings) if settings else {
        "eventId": int(event_id),
        "templateId": None,
        "lifecycle": "draft",
        "registrationOpenAt": None,
        "registrationCloseAt": None,
        "windowStartAt": None,
        "windowEndAt": None,
        "attendanceMinMinutes": None,
        "pointsReward": 0,
        "qualificationRequired": "",
        "autoSettle": False,
    }

    template_defaults: dict[str, Any] = {}
    if "templateId" in body:
        template_raw = body.get("templateId")
        if template_raw is None or template_raw == "":
            base["templateId"] = None
        else:
            try:
                template_id = int(template_raw)
            except (TypeError, ValueError):
                raise EventOpsError("模板 ID 无效")
            template = await get_template(db, template_id)
            if template is None:
                raise EventOpsError("模板不存在", 404)
            base["templateId"] = template_id
            template_defaults = template.get("defaults") or {}
    # 模板 defaults 只对 body 未显式给出的字段生效（白名单）。
    for key in ("attendanceMinMinutes", "pointsReward", "qualificationRequired", "autoSettle", "seats"):
        if key not in body and key in template_defaults:
            body[key] = template_defaults[key]

    if "lifecycle" in body and body.get("lifecycle") not in (None, ""):
        target = str(body.get("lifecycle")).strip().lower()
        if target not in LIFECYCLE_STATES:
            raise EventOpsError("未知的活动生命周期")
        current = str(base.get("lifecycle") or "draft")
        if target != current and not can_transition(current, target):
            raise EventOpsError(f"不允许的状态迁移：{current} → {target}")
        base["lifecycle"] = target

    for key in ("registrationOpenAt", "registrationCloseAt", "windowStartAt", "windowEndAt"):
        if key in body:
            base[key] = _parse_event_dt_field(body.get(key), key)

    ro, rc = base.get("registrationOpenAt"), base.get("registrationCloseAt")
    if ro is not None and rc is not None and rc <= ro:
        raise EventOpsError("报名截止时间必须晚于报名开始时间")
    ws, we = base.get("windowStartAt"), base.get("windowEndAt")
    if ws is not None and we is not None and we <= ws:
        raise EventOpsError("活动结束时间必须晚于开始时间")

    if "attendanceMinMinutes" in body:
        try:
            base["attendanceMinMinutes"] = normalize_attendance_minutes(body.get("attendanceMinMinutes"))
        except ValueError as exc:
            raise EventOpsError(str(exc))
    if "pointsReward" in body:
        try:
            base["pointsReward"] = normalize_points_reward(body.get("pointsReward"))
        except ValueError as exc:
            raise EventOpsError(str(exc))
    if "autoSettle" in body:
        base["autoSettle"] = _truthy(body.get("autoSettle"))
    if "qualificationRequired" in body:
        qual = str(body.get("qualificationRequired") or "").strip()
        if len(qual) > 191:
            raise EventOpsError("资格要求不能超过 191 个字符")
        base["qualificationRequired"] = qual

    seats_new: list[dict[str, Any]] | None = None
    if "seats" in body and body.get("seats") is not None:
        seats_new = _validate_seat_payload(body.get("seats"))

    params: dict[str, Any] = {
        "eventId": int(event_id),
        "templateId": base.get("templateId"),
        "lifecycle": str(base.get("lifecycle") or "draft"),
        "registrationOpenAt": base.get("registrationOpenAt"),
        "registrationCloseAt": base.get("registrationCloseAt"),
        "windowStartAt": base.get("windowStartAt"),
        "windowEndAt": base.get("windowEndAt"),
        "attendanceMinMinutes": base.get("attendanceMinMinutes"),
        "pointsReward": int(base.get("pointsReward") or 0),
        "qualificationRequired": str(base.get("qualificationRequired") or ""),
        "autoSettle": 1 if _truthy(base.get("autoSettle")) else 0,
    }
    await db.execute(
        text(
            "INSERT INTO `growth_event_settings` "
            "(`eventId`, `templateId`, `lifecycle`, `registrationOpenAt`, `registrationCloseAt`, "
            "`windowStartAt`, `windowEndAt`, `attendanceMinMinutes`, `pointsReward`, "
            "`qualificationRequired`, `autoSettle`, `createdAt`, `updatedAt`) VALUES "
            "(:eventId, :templateId, :lifecycle, :registrationOpenAt, :registrationCloseAt, "
            ":windowStartAt, :windowEndAt, :attendanceMinMinutes, :pointsReward, "
            ":qualificationRequired, :autoSettle, NOW(3), NOW(3)) "
            "ON DUPLICATE KEY UPDATE `templateId` = VALUES(`templateId`), "
            "`lifecycle` = VALUES(`lifecycle`), "
            "`registrationOpenAt` = VALUES(`registrationOpenAt`), "
            "`registrationCloseAt` = VALUES(`registrationCloseAt`), "
            "`windowStartAt` = VALUES(`windowStartAt`), `windowEndAt` = VALUES(`windowEndAt`), "
            "`attendanceMinMinutes` = VALUES(`attendanceMinMinutes`), "
            "`pointsReward` = VALUES(`pointsReward`), "
            "`qualificationRequired` = VALUES(`qualificationRequired`), "
            "`autoSettle` = VALUES(`autoSettle`), `updatedAt` = NOW(3)"
        ),
        params,
    )
    if seats_new is not None:
        await db.execute(
            text("DELETE FROM `growth_event_seats` WHERE `eventId` = :eid"),
            {"eid": int(event_id)},
        )
        for seat in seats_new:
            await db.execute(
                text(
                    "INSERT INTO `growth_event_seats` "
                    "(`eventId`, `position`, `role`, `minRating`, `minFsdLevel`, "
                    "`requiredQualification`, `capacity`, `sortNo`) VALUES "
                    "(:eid, :position, :role, :minRating, :minFsdLevel, "
                    ":requiredQualification, :capacity, :sortNo)"
                ),
                {"eid": int(event_id), **seat},
            )
    await db.commit()
    detail = await get_event_detail(db, int(event_id))
    return detail or {}


async def set_lifecycle(db: AsyncSession, event_id: int, target: Any) -> dict[str, Any]:
    """POST /events/{id}/status：校验生命周期迁移并写入 settings.lifecycle。"""
    event = await ev.get_event(db, int(event_id))
    if event is None:
        raise EventOpsError("活动不存在", 404)
    target_key = str(target or "").strip().lower()
    if target_key not in LIFECYCLE_STATES:
        raise EventOpsError("未知的目标状态")
    settings = await get_settings(db, int(event_id))
    current = str(settings.get("lifecycle") if settings else "draft")
    if not can_transition(current, target_key):
        raise EventOpsError(f"不允许的状态迁移：{current} → {target_key}")
    if settings is None:
        await db.execute(
            text(
                "INSERT INTO `growth_event_settings` (`eventId`, `lifecycle`, `createdAt`, `updatedAt`) "
                "VALUES (:eid, :lc, NOW(3), NOW(3))"
            ),
            {"eid": int(event_id), "lc": target_key},
        )
    else:
        await db.execute(
            text(
                "UPDATE `growth_event_settings` SET `lifecycle` = :lc, `updatedAt` = NOW(3) "
                "WHERE `eventId` = :eid"
            ),
            {"eid": int(event_id), "lc": target_key},
        )
    await db.commit()
    fresh = await get_settings(db, int(event_id))
    return {
        "eventId": int(event_id),
        "from": current,
        "to": target_key,
        "lifecycle": target_key,
        "settings": fresh,
    }


# =====================================================================
# 报名（写既有 EventRegistration）/ 取消 / 我的状态
# =====================================================================
async def _onboarding_gate(db: AsyncSession, cid: str) -> tuple[bool, str]:
    """返回 (ok, code)；code 为空表示通过，ONBOARDING_REQUIRED / ONBOARDING_UNAVAILABLE。"""
    try:
        from app.services.onboarding_service import is_passed_or_exempt
    except Exception as exc:  # noqa: BLE001 - 模块尚未部署时 fail-closed
        log.warning("[event_ops] onboarding_service 不可用: %s", exc)
        return (False, "ONBOARDING_UNAVAILABLE")
    try:
        passed = bool(await is_passed_or_exempt(db, cid))
    except Exception as exc:  # noqa: BLE001
        log.warning("[event_ops] onboarding gate 校验失败: %s", exc)
        try:
            await db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return (False, "ONBOARDING_UNAVAILABLE")
    return (True, "") if passed else (False, "ONBOARDING_REQUIRED")


def _parse_atc_positions(raw: Any) -> list[Any]:
    if isinstance(raw, list):
        return raw
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return []
    return parsed if isinstance(parsed, list) else []


async def _find_active_registration_any(
    db: AsyncSession, event_id: int, cid: str
) -> dict[str, Any] | None:
    row = (
        await db.execute(
            text(
                f"SELECT {_REG_COLS} FROM `EventRegistration` WHERE `eventId` = :eid "
                "AND `userId` = :uid AND `status` <> :cancelled ORDER BY `id` DESC LIMIT 1"
            ),
            {"eid": int(event_id), "uid": str(cid), "cancelled": ev.STATUS_CANCELLED},
        )
    ).first()
    return _registration_dict(row) if row is not None else None


async def _count_taken_at_position(
    db: AsyncSession, event_id: int, reg_type: str, position: str
) -> int:
    row = (
        await db.execute(
            text(
                "SELECT COUNT(*) AS c FROM `EventRegistration` WHERE `eventId` = :eid "
                "AND `type` = :type AND `position` = :pos AND `status` <> :cancelled"
            ),
            {
                "eid": int(event_id),
                "type": reg_type,
                "pos": position,
                "cancelled": ev.STATUS_CANCELLED,
            },
        )
    ).first()
    return int(row._mapping["c"] or 0) if row is not None else 0


async def join_event(
    db: AsyncSession,
    event_id: int,
    current: Any,
    data: Mapping[str, Any],
) -> dict[str, Any]:
    """POST /events/{id}/join：生命周期/入门/席位资格/容量校验后写 EventRegistration。"""
    event = await ev.get_event(db, int(event_id))
    if event is None:
        raise EventOpsError("活动不存在", 404)
    settings = await get_settings(db, int(event_id))
    if settings is None or str(settings.get("lifecycle") or "") != "registration_open":
        raise EventOpsError("活动当前未开放报名")
    body = data if isinstance(data, Mapping) else {}
    reg_type = str(body.get("type") or "pilot").strip().lower()
    if reg_type not in SEAT_ROLES:
        raise EventOpsError("报名类型必须为 pilot 或 controller")
    cid = str(getattr(current, "cid", "") or "").strip()
    if not cid:
        raise EventOpsError("请先登录", 401)
    callsign = str(body.get("callsign") or "").strip()[:64]
    aircraft = str(body.get("aircraft") or "").strip()[:64]
    position = str(body.get("position") or "").strip()[:64]

    ok, gate_code = await _onboarding_gate(db, cid)
    if not ok:
        if gate_code == "ONBOARDING_UNAVAILABLE":
            raise EventOpsError(
                "首连规则入门校验暂不可用，请稍后再试", 503, code="ONBOARDING_UNAVAILABLE"
            )
        raise EventOpsError(
            "请先完成首连规则入门", 403, code="ONBOARDING_REQUIRED"
        )

    existing = await _find_active_registration_any(db, int(event_id), cid)
    if existing is not None:
        raise EventOpsError("您已报名该活动", 409)

    seats = await list_seats(db, int(event_id))
    seat, seat_error = match_seat(seats, reg_type, position, callsign)
    if seat_error:
        raise EventOpsError(seat_error)

    try:
        qualifications = await get_qualifications(db, cid, active_only=True)
    except Exception:  # noqa: BLE001
        qualifications = []
    qual_names = {str(q.get("qualification") or "") for q in qualifications}
    required = split_qualifications(settings.get("qualificationRequired"))
    if seat is not None:
        for qual in split_qualifications(seat.get("requiredQualification")):
            if qual not in required:
                required.append(qual)
    errors = seat_requirement_errors(
        seat,
        getattr(current, "rating", 0),
        getattr(current, "fsdLevel", 0),
        qual_names,
        required,
    )
    if errors:
        raise EventOpsError("；".join(errors), 403)

    legacy_atc = _parse_atc_positions(event.get("atcPositions"))
    frequency = ""
    saved_callsign = callsign
    if seat is not None:
        saved_position = str(seat.get("position") or "")
        taken = await _count_taken_at_position(db, int(event_id), reg_type, saved_position)
        capacity = max(1, int(seat.get("capacity") or 1))
        if taken >= capacity:
            raise EventOpsError("该席位已满", 409)
    else:
        saved_position = position
        if reg_type == "controller" and position:
            if await ev.find_taken_position(db, int(event_id), position) is not None:
                raise EventOpsError("该席位已被报名", 409)

    if reg_type == "controller":
        probe_values = {
            str(saved_position or "").strip(),
            str(position or "").strip(),
            str(callsign or "").strip(),
        }
        for item in legacy_atc:
            if not isinstance(item, Mapping):
                continue
            keys = {
                str(item.get("callsign") or "").strip(),
                str(item.get("type") or "").strip(),
            }
            if probe_values & keys:
                if not saved_callsign:
                    saved_callsign = str(item.get("callsign") or saved_position or "")
                frequency = str(item.get("frequency") or "")
                break
    if not saved_callsign:
        saved_callsign = str(getattr(current, "username", "") or "").strip()[:64]
    if not saved_callsign:
        raise EventOpsError("请填写呼号")

    registration = await ev.create_registration(
        db,
        {
            "eventId": int(event_id),
            "userId": cid,
            "type": reg_type,
            "callsign": saved_callsign,
            "aircraft": aircraft,
            "position": saved_position,
            "frequency": frequency,
            "status": ev.STATUS_REGISTERED,
        },
    )
    type_label = "管制员" if reg_type == "controller" else "飞行员"
    try:
        await ev.create_notification(
            db,
            cid,
            "event",
            f"{type_label}报名成功：{event.get('title')}",
            f"您已成功以{type_label}身份报名「{event.get('title')}」。",
            "/events-v2",
        )
    except Exception:  # noqa: BLE001
        pass
    return {
        "registration": _registration_dict(registration),
        "seat": dict(seat) if seat is not None else None,
        "lifecycle": "registration_open",
    }


async def cancel_join(db: AsyncSession, event_id: int, cid: str) -> dict[str, Any]:
    """DELETE /events/{id}/join：取消自己的有效报名（已结算/已结束不可取消）。"""
    event = await ev.get_event(db, int(event_id))
    if event is None:
        raise EventOpsError("活动不存在", 404)
    settings = await get_settings(db, int(event_id))
    if settings is not None:
        if settings.get("settledAt") is not None:
            raise EventOpsError("活动已结算，无法取消报名", 409)
        if str(settings.get("lifecycle") or "") in ("completed", "cancelled"):
            raise EventOpsError("活动已结束，无法取消报名", 409)
    cancelled = await ev.cancel_registrations(db, int(event_id), str(cid))
    return {"cancelled": int(cancelled)}


async def _get_attendance_row(
    db: AsyncSession, event_id: int, cid: str
) -> dict[str, Any] | None:
    row = (
        await db.execute(
            text(
                f"SELECT {_ATT_COLS} FROM `growth_event_attendance` "
                "WHERE `eventId` = :eid AND `cid` = :cid LIMIT 1"
            ),
            {"eid": int(event_id), "cid": str(cid)},
        )
    ).first()
    return _mapping(row) if row is not None else None


async def _get_appeal_row_by_id(db: AsyncSession, appeal_id: int) -> dict[str, Any] | None:
    row = (
        await db.execute(
            text(
                "SELECT a.`id`, a.`eventId`, a.`cid`, a.`reason`, a.`status`, a.`resolution`, "
                "a.`reviewedBy`, a.`createdAt`, a.`reviewedAt`, e.`title` AS `eventTitle`, "
                "e.`date` AS `eventDate`, u.`username` AS `username` "
                "FROM `growth_event_appeals` a "
                "LEFT JOIN `Event` e ON e.`id` = a.`eventId` "
                "LEFT JOIN `User` u ON u.`cid` = a.`cid` "
                "WHERE a.`id` = :id LIMIT 1"
            ),
            {"id": int(appeal_id)},
        )
    ).first()
    return _mapping(row) if row is not None else None


async def _get_appeal_for_cid(
    db: AsyncSession, event_id: int, cid: str
) -> dict[str, Any] | None:
    row = (
        await db.execute(
            text(
                "SELECT a.`id`, a.`eventId`, a.`cid`, a.`reason`, a.`status`, a.`resolution`, "
                "a.`reviewedBy`, a.`createdAt`, a.`reviewedAt`, e.`title` AS `eventTitle`, "
                "e.`date` AS `eventDate`, u.`username` AS `username` "
                "FROM `growth_event_appeals` a "
                "LEFT JOIN `Event` e ON e.`id` = a.`eventId` "
                "LEFT JOIN `User` u ON u.`cid` = a.`cid` "
                "WHERE a.`eventId` = :eid AND a.`cid` = :cid LIMIT 1"
            ),
            {"eid": int(event_id), "cid": str(cid)},
        )
    ).first()
    return _mapping(row) if row is not None else None


async def get_my_event_state(
    db: AsyncSession, event_id: int, cid: str
) -> dict[str, Any]:
    """GET /events/{id}/me：登录用户自己的报名/到场/申诉状态（用于前端刷新恢复）。"""
    event = await ev.get_event(db, int(event_id))
    if event is None:
        raise EventOpsError("活动不存在", 404)
    settings = await get_settings(db, int(event_id))
    registration = await _find_active_registration_any(db, int(event_id), cid)
    attendance = await _get_attendance_row(db, int(event_id), cid)
    appeal = await _get_appeal_for_cid(db, int(event_id), cid)
    allowed, window_msg = appeal_window_state(
        utcnow(), settings.get("windowEndAt") if settings else None
    )
    can_appeal = bool(
        settings is not None and attendance is not None and appeal is None and allowed
    )
    appeal_reason = ""
    if appeal is not None:
        appeal_reason = "已提交申诉"
    elif not allowed:
        appeal_reason = window_msg
    elif attendance is None:
        appeal_reason = "活动尚未结算或无到场记录"
    lifecycle = str(settings.get("lifecycle") if settings else "legacy")
    if registration is None:
        can_cancel = False
    elif settings is None:
        can_cancel = True
    else:
        can_cancel = bool(
            settings.get("settledAt") is None
            and lifecycle not in ("completed", "cancelled")
        )
    return {
        "eventId": int(event_id),
        "lifecycle": lifecycle,
        "registration": registration,
        "attendance": _attendance_dict(attendance) if attendance is not None else None,
        "appeal": _appeal_dict(appeal, admin=False) if appeal is not None else None,
        "eligible": bool(int(attendance.get("eligible") or 0)) if attendance is not None else False,
        "canAppeal": can_appeal,
        "appealReason": appeal_reason,
        "canCancel": can_cancel,
    }


# =====================================================================
# 自动结算
# =====================================================================
async def _record_event_points(
    db: AsyncSession,
    event_id: int,
    cid: str,
    amount: int,
    reason: str,
    key: str,
    created_by: str,
) -> None:
    """写 growth_event_points（幂等键唯一；重复不新增、不改金额）。"""
    await db.execute(
        text(
            "INSERT INTO `growth_event_points` "
            "(`eventId`, `cid`, `amount`, `reason`, `idempotencyKey`, `createdBy`, `createdAt`) "
            "VALUES (:eid, :cid, :amount, :reason, :key, :by, NOW(3)) "
            "ON DUPLICATE KEY UPDATE `id` = `id`"
        ),
        {
            "eid": int(event_id),
            "cid": str(cid),
            "amount": int(amount),
            "reason": str(reason)[:255],
            "key": key[:191],
            "by": str(created_by or "system")[:191],
        },
    )


async def auto_settle_event(
    db: AsyncSession, event_id: int, operator: str = "system"
) -> dict[str, Any]:
    """结算活动：按有效会话重叠分钟自动到场 + 幂等发积分 + 写 settledAt。

    - 每个有效报名 cid（去重）计算与 [windowStartAt, windowEndAt] 的重叠分钟；
      session 必须 valid=1、>=300s，且 role 与报名角色一致；同 cid+role 重叠区间合并；
    - minutes >= 阈值 → eligible=1, auto=1, tier='auto'；
    - 人工更正行（tier='manual' 或 auto=0）在重复结算时保留，不被自动结果覆盖；
    - 积分通过 community_points.award_points 幂等发放（同一用户/幂等键只加一次）；
    - 重复调用幂等；无人达标也会写 settledAt 完成结算。
    """
    event = await ev.get_event(db, int(event_id))
    if event is None:
        raise EventOpsError("活动不存在", 404)
    settings = await get_settings(db, int(event_id))
    if settings is None:
        raise EventOpsError("活动尚未配置增强规则", 400)
    ws = fs.to_naive_utc(settings.get("windowStartAt"))
    we = fs.to_naive_utc(settings.get("windowEndAt"))
    if ws is None or we is None:
        raise EventOpsError("请先设置活动开始/结束时间窗", 400)
    if we <= ws:
        raise EventOpsError("活动时间窗无效：结束时间必须晚于开始时间", 400)
    window_minutes = (we - ws).total_seconds() / 60.0
    threshold = attendance_threshold(window_minutes, settings.get("attendanceMinMinutes"))

    reg_rows = await _active_reg_rows(db, int(event_id))
    role_by_cid: dict[str, str] = {}
    for reg in reg_rows:
        cid = str(reg.get("userId") or "").strip()
        if not cid:
            continue
        role_by_cid[cid] = "controller" if str(reg.get("type")) == "controller" else "pilot"
    registration_count = len(reg_rows)

    session_rows = (
        await db.execute(
            text(
                "SELECT `sessionId`, `cid`, `role`, `connectedAt`, `disconnectedAt`, `durationSeconds` "
                "FROM `growth_flight_sessions` WHERE `valid` = 1 AND `durationSeconds` >= 300 "
                "AND `role` IN ('pilot', 'controller') AND `connectedAt` < :we "
                "AND `disconnectedAt` IS NOT NULL AND `disconnectedAt` > :ws"
            ),
            {"ws": ws, "we": we},
        )
    ).all()
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in session_rows:
        m = _mapping(row)
        key = (str(m.get("cid") or ""), str(m.get("role") or ""))
        grouped.setdefault(key, []).append(m)

    minutes_by_cid: dict[str, int] = {}
    sessions_by_cid: dict[str, list[str]] = {}
    for cid, role in role_by_cid.items():
        items = grouped.get((cid, role), [])
        intervals = [(it.get("connectedAt"), it.get("disconnectedAt")) for it in items]
        minutes_by_cid[cid] = fs.merged_overlap_minutes(intervals, ws, we)
        sessions_by_cid[cid] = [
            str(it.get("sessionId") or "").strip()
            for it in items
            if str(it.get("sessionId") or "").strip()
        ]

    existing_rows = (
        await db.execute(
            text(
                "SELECT `cid`, `tier`, `auto`, `pointsAwarded` FROM `growth_event_attendance` "
                "WHERE `eventId` = :eid"
            ),
            {"eid": int(event_id)},
        )
    ).all()
    existing = {str(r._mapping.get("cid") or ""): _mapping(r) for r in existing_rows}

    reward = int(settings.get("pointsReward") or 0)
    awarded_count = 0
    awarded_points = 0
    skipped_manual = 0

    for cid in sorted(role_by_cid.keys()):
        role = role_by_cid[cid]
        prior = existing.get(cid)
        if prior is not None and (
            str(prior.get("tier") or "") == "manual" or int(prior.get("auto") or 0) == 0
        ):
            skipped_manual += 1
            continue
        minutes = int(minutes_by_cid.get(cid, 0))
        computed_eligible = minutes >= threshold
        prior_points = int(prior.get("pointsAwarded") or 0) if prior is not None else 0
        eligible = 1 if (computed_eligible or prior_points > 0) else 0
        session_text = ",".join(sessions_by_cid.get(cid, []))[:255]
        if computed_eligible:
            reason_text = f"自动到场：与活动时间窗重叠 {minutes} 分钟 ≥ 阈值 {threshold} 分钟"
        else:
            reason_text = f"未达标：与活动时间窗重叠 {minutes} 分钟 < 阈值 {threshold} 分钟"
        await db.execute(
            text(
                "INSERT INTO `growth_event_attendance` "
                "(`eventId`, `cid`, `role`, `sessionId`, `minutes`, `auto`, `tier`, "
                "`eligible`, `reason`, `pointsAwarded`, `createdAt`, `updatedAt`) VALUES "
                "(:eid, :cid, :role, :sid, :minutes, 1, 'auto', :eligible, :reason, 0, NOW(3), NOW(3)) "
                "ON DUPLICATE KEY UPDATE `role` = VALUES(`role`), "
                "`sessionId` = VALUES(`sessionId`), `minutes` = VALUES(`minutes`), "
                "`auto` = 1, `tier` = 'auto', `eligible` = VALUES(`eligible`), "
                "`reason` = VALUES(`reason`), `updatedAt` = NOW(3)"
            ),
            {
                "eid": int(event_id),
                "cid": cid,
                "role": role,
                "sid": session_text,
                "minutes": minutes,
                "eligible": eligible,
                "reason": reason_text[:255],
            },
        )
        await db.commit()

        if eligible and reward > 0:
            key = build_attendance_key(event_id, cid)
            award_reason = f"活动 #{int(event_id)} 到场积分奖励"
            reply = await cp.award_points(
                db, cid, reward, award_reason, key, created_by=str(operator or "system")
            )
            await _record_event_points(
                db, int(event_id), cid, reward, award_reason, key, operator
            )
            if reply.get("awarded"):
                awarded_count += 1
                awarded_points += reward
                await db.execute(
                    text(
                        "UPDATE `growth_event_attendance` SET `pointsAwarded` = `pointsAwarded` + :reward, "
                        "`updatedAt` = NOW(3) WHERE `eventId` = :eid AND `cid` = :cid"
                    ),
                    {"reward": reward, "eid": int(event_id), "cid": cid},
                )
            else:
                await db.execute(
                    text(
                        "UPDATE `growth_event_attendance` SET `pointsAwarded` = GREATEST(`pointsAwarded`, :reward), "
                        "`updatedAt` = NOW(3) WHERE `eventId` = :eid AND `cid` = :cid"
                    ),
                    {"reward": reward, "eid": int(event_id), "cid": cid},
                )
            await db.commit()

    settled_at = utcnow()
    await db.execute(
        text(
            "UPDATE `growth_event_settings` SET `settledAt` = :now, `updatedAt` = NOW(3) "
            "WHERE `eventId` = :eid"
        ),
        {"now": settled_at, "eid": int(event_id)},
    )
    await db.commit()

    final_rows = (
        await db.execute(
            text(
                f"SELECT {_ATT_COLS} FROM `growth_event_attendance` "
                "WHERE `eventId` = :eid ORDER BY `cid` ASC"
            ),
            {"eid": int(event_id)},
        )
    ).all()
    results = [_attendance_dict(r) for r in final_rows]
    eligible_count = sum(1 for r in results if r["eligible"])
    auto_eligible_count = sum(1 for r in results if r["eligible"] and r["auto"])
    manual_count = sum(1 for r in results if r["tier"] == "manual" or not r["auto"])
    attendance_points_total = sum(int(r.get("pointsAwarded") or 0) for r in results)
    return {
        "eventId": int(event_id),
        "settledAt": settled_at,
        "thresholdMinutes": threshold,
        "windowMinutes": int(window_minutes // 1),
        "registrationCount": registration_count,
        "participantCount": len(role_by_cid),
        "attendanceCount": len(results),
        "eligibleCount": eligible_count,
        "autoEligibleCount": auto_eligible_count,
        "manualCount": manual_count,
        "skippedManual": skipped_manual,
        "awardedCount": awarded_count,
        "awardedPoints": awarded_points,
        "pointsReward": reward,
        "attendancePointsTotal": attendance_points_total,
        "autoCoverage": compute_coverage(auto_eligible_count, registration_count),
        "results": results,
    }


async def auto_settle_due_events(
    db: AsyncSession, now: Any = None
) -> dict[str, Any]:
    """查看到期且未结算的自动活动并逐个结算（供 scheduler 每 60s 调用）。"""
    current = fs.to_naive_utc(now) or utcnow()
    rows = (
        await db.execute(
            text(
                "SELECT `eventId` FROM `growth_event_settings` WHERE "
                "`lifecycle` IN ('live', 'registration_closed', 'registration_open') "
                "AND `windowEndAt` IS NOT NULL AND `windowEndAt` < :now "
                "AND `autoSettle` = 1 AND `settledAt` IS NULL ORDER BY `eventId` ASC"
            ),
            {"now": current},
        )
    ).all()
    event_ids = [int(r._mapping.get("eventId") or 0) for r in rows]
    results: list[dict[str, Any]] = []
    settled = 0
    for eid in event_ids:
        try:
            summary = await auto_settle_event(db, eid, operator="system")
            settled += 1
            results.append(
                {
                    "eventId": eid,
                    "ok": True,
                    "eligibleCount": summary["eligibleCount"],
                    "autoEligibleCount": summary["autoEligibleCount"],
                    "awardedCount": summary["awardedCount"],
                    "awardedPoints": summary["awardedPoints"],
                    "thresholdMinutes": summary["thresholdMinutes"],
                }
            )
        except Exception as exc:  # noqa: BLE001 - 单个活动失败不影响其它活动
            try:
                await db.rollback()
            except Exception:  # noqa: BLE001
                pass
            log.warning("[event_ops] 自动结算活动 #%s 失败: %s", eid, exc)
            results.append({"eventId": eid, "ok": False, "error": str(exc)[:200]})
    return {"due": len(event_ids), "settled": settled, "results": results}


async def correct_attendance(
    db: AsyncSession,
    event_id: int,
    cid: str,
    minutes: Any,
    reason: Any,
    operator: str = "system",
) -> dict[str, Any]:
    """POST /events/{id}/attendance/{cid}/correct：人工更正到场（tier='manual', auto=0）。

    人工更正不计入自动覆盖率； eligible 仍按更正后的分钟与阈值判定，达标可补发积分
    （沿用 event:{id}:attendance:{cid} 幂等键，不重复发放）。
    """
    event = await ev.get_event(db, int(event_id))
    if event is None:
        raise EventOpsError("活动不存在", 404)
    settings = await get_settings(db, int(event_id))
    if settings is None:
        raise EventOpsError("活动尚未配置增强规则", 400)
    cid_text = str(cid or "").strip()
    if not cid_text:
        raise EventOpsError("缺少用户 CID")
    if isinstance(minutes, bool):
        raise EventOpsError("minutes 必须为整数")
    try:
        mins = int(minutes)
    except (TypeError, ValueError):
        raise EventOpsError("minutes 必须为整数")
    if mins < 0 or mins > 100000:
        raise EventOpsError("minutes 需在 0–100000 之间")
    reason_text = str(reason or "").strip()
    if not reason_text:
        raise EventOpsError("请填写更正原因")
    if len(reason_text) > 200:
        raise EventOpsError("更正原因不能超过 200 字")

    threshold = _threshold_from_settings(settings) or DEFAULT_ATTENDANCE_MINUTES
    regs = [
        r
        for r in await _active_reg_rows(db, int(event_id))
        if str(r.get("userId") or "") == cid_text
    ]
    prior = await _get_attendance_row(db, int(event_id), cid_text)
    if prior is None and not regs:
        raise EventOpsError("该用户未报名该活动", 404)
    role = (
        str(prior.get("role") or "")
        if prior is not None
        else (str(regs[-1].get("type") or "pilot") if regs else "pilot")
    )
    if role not in SEAT_ROLES:
        role = "pilot"
    eligible = 1 if mins >= threshold else 0
    stored_reason = f"人工更正：{reason_text}"[:255]
    if prior is None:
        await db.execute(
            text(
                "INSERT INTO `growth_event_attendance` "
                "(`eventId`, `cid`, `role`, `sessionId`, `minutes`, `auto`, `tier`, "
                "`eligible`, `reason`, `pointsAwarded`, `createdAt`, `updatedAt`) VALUES "
                "(:eid, :cid, :role, '', :minutes, 0, 'manual', :eligible, :reason, 0, NOW(3), NOW(3))"
            ),
            {
                "eid": int(event_id),
                "cid": cid_text,
                "role": role,
                "minutes": mins,
                "eligible": eligible,
                "reason": stored_reason,
            },
        )
    else:
        await db.execute(
            text(
                "UPDATE `growth_event_attendance` SET `role` = :role, `minutes` = :minutes, "
                "`auto` = 0, `tier` = 'manual', `eligible` = :eligible, `reason` = :reason, "
                "`updatedAt` = NOW(3) WHERE `eventId` = :eid AND `cid` = :cid"
            ),
            {
                "role": role,
                "minutes": mins,
                "eligible": eligible,
                "reason": stored_reason,
                "eid": int(event_id),
                "cid": cid_text,
            },
        )
    await db.commit()

    reward = int(settings.get("pointsReward") or 0)
    if eligible and reward > 0:
        key = build_attendance_key(event_id, cid_text)
        award_reason = f"活动 #{int(event_id)} 人工更正到场积分"
        reply = await cp.award_points(
            db, cid_text, reward, award_reason, key, created_by=str(operator or "system")
        )
        await _record_event_points(
            db, int(event_id), cid_text, reward, award_reason, key, operator
        )
        if reply.get("awarded"):
            await db.execute(
                text(
                    "UPDATE `growth_event_attendance` SET `pointsAwarded` = `pointsAwarded` + :reward, "
                    "`updatedAt` = NOW(3) WHERE `eventId` = :eid AND `cid` = :cid"
                ),
                {"reward": reward, "eid": int(event_id), "cid": cid_text},
            )
        else:
            await db.execute(
                text(
                    "UPDATE `growth_event_attendance` SET `pointsAwarded` = GREATEST(`pointsAwarded`, :reward), "
                    "`updatedAt` = NOW(3) WHERE `eventId` = :eid AND `cid` = :cid"
                ),
                {"reward": reward, "eid": int(event_id), "cid": cid_text},
            )
        await db.commit()

    fresh = await _get_attendance_row(db, int(event_id), cid_text)
    return _attendance_dict(fresh or {})


# =====================================================================
# 申诉
# =====================================================================
async def create_appeal(
    db: AsyncSession, event_id: int, cid: str, reason: Any
) -> dict[str, Any]:
    """POST /events/{id}/appeals：窗口结束后 48h 内、仅参与者、每活动一次。"""
    event = await ev.get_event(db, int(event_id))
    if event is None:
        raise EventOpsError("活动不存在", 404)
    settings = await get_settings(db, int(event_id))
    if settings is None:
        raise EventOpsError("该活动未启用增强规则", 400)
    reason_text = str(reason or "").strip()
    if not reason_text:
        raise EventOpsError("请填写申诉理由")
    if len(reason_text) > 2000:
        raise EventOpsError("申诉理由不能超过 2000 字")
    allowed, message = appeal_window_state(utcnow(), settings.get("windowEndAt"))
    if not allowed:
        raise EventOpsError(message, 400)
    attendance = await _get_attendance_row(db, int(event_id), str(cid))
    if attendance is None:
        raise EventOpsError("仅活动参与者可申诉", 403)
    existing = await _get_appeal_for_cid(db, int(event_id), str(cid))
    if existing is not None:
        raise EventOpsError("您已提交过该活动的申诉", 409)
    try:
        result = await db.execute(
            text(
                "INSERT INTO `growth_event_appeals` (`eventId`, `cid`, `reason`, `status`, `createdAt`) "
                "VALUES (:eid, :cid, :reason, 'pending', NOW(3))"
            ),
            {"eid": int(event_id), "cid": str(cid), "reason": reason_text},
        )
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise EventOpsError("您已提交过该活动的申诉", 409)
    appeal_id = int(result.lastrowid or 0)
    fresh = await _get_appeal_row_by_id(db, appeal_id)
    return _appeal_dict(fresh or {}, admin=False)


async def list_my_appeals(db: AsyncSession, cid: str) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                "SELECT a.`id`, a.`eventId`, a.`cid`, a.`reason`, a.`status`, a.`resolution`, "
                "a.`reviewedBy`, a.`createdAt`, a.`reviewedAt`, e.`title` AS `eventTitle`, "
                "e.`date` AS `eventDate` "
                "FROM `growth_event_appeals` a LEFT JOIN `Event` e ON e.`id` = a.`eventId` "
                "WHERE a.`cid` = :cid ORDER BY a.`id` DESC LIMIT 100"
            ),
            {"cid": str(cid)},
        )
    ).all()
    return [_appeal_dict(r, admin=False) for r in rows]


async def list_admin_appeals(
    db: AsyncSession, status: str = "", limit: int = 200
) -> list[dict[str, Any]]:
    status_key = str(status or "").strip().lower()
    if status_key in ("", "all"):
        status_key = ""
    elif status_key not in APPEAL_STATUSES:
        raise EventOpsError("status 仅支持 pending / accepted / rejected / all")
    try:
        lim = max(1, min(int(limit), 500))
    except (TypeError, ValueError):
        lim = 200
    where = "WHERE a.`status` = :status " if status_key else ""
    params: dict[str, Any] = {"lim": lim}
    if status_key:
        params["status"] = status_key
    rows = (
        await db.execute(
            text(
                "SELECT a.`id`, a.`eventId`, a.`cid`, a.`reason`, a.`status`, a.`resolution`, "
                "a.`reviewedBy`, a.`createdAt`, a.`reviewedAt`, e.`title` AS `eventTitle`, "
                "e.`date` AS `eventDate`, u.`username` AS `username` "
                "FROM `growth_event_appeals` a "
                "LEFT JOIN `Event` e ON e.`id` = a.`eventId` "
                "LEFT JOIN `User` u ON u.`cid` = a.`cid` "
                f"{where}ORDER BY a.`id` DESC LIMIT :lim"
            ),
            params,
        )
    ).all()
    return [_appeal_dict(r, admin=True) for r in rows]


async def resolve_appeal(
    db: AsyncSession,
    appeal_id: int,
    decision: Any,
    resolution: Any,
    bonus_points: Any,
    operator: str,
) -> dict[str, Any]:
    """POST /appeals/{id}/resolve：accepted/rejected；accepted 可补积分（key=appeal:{id}）。"""
    appeal = await _get_appeal_row_by_id(db, int(appeal_id))
    if appeal is None:
        raise EventOpsError("申诉不存在", 404)
    decision_key = str(decision or "").strip().lower()
    if decision_key not in ("accepted", "rejected"):
        raise EventOpsError("decision 必须为 accepted 或 rejected")
    if str(appeal.get("status") or "") != "pending":
        raise EventOpsError("该申诉已处理", 409)
    resolution_text = str(resolution or "").strip()
    if not resolution_text:
        raise EventOpsError("请填写处理说明")
    if len(resolution_text) > 500:
        raise EventOpsError("处理说明不能超过 500 字")
    try:
        bonus = normalize_points_reward(bonus_points)
    except ValueError as exc:
        raise EventOpsError(str(exc))
    if decision_key == "rejected":
        bonus = 0

    updated = await db.execute(
        text(
            "UPDATE `growth_event_appeals` SET `status` = :status, `resolution` = :resolution, "
            "`reviewedBy` = :by, `reviewedAt` = NOW(3) WHERE `id` = :id AND `status` = 'pending'"
        ),
        {
            "status": decision_key,
            "resolution": resolution_text,
            "by": str(operator or "")[:191],
            "id": int(appeal_id),
        },
    )
    await db.commit()
    if int(updated.rowcount or 0) != 1:
        raise EventOpsError("该申诉已处理", 409)

    awarded = False
    awarded_bonus = 0
    balance: int | None = None
    if decision_key == "accepted" and bonus > 0:
        key = build_appeal_key(appeal_id)
        reason_text = f"活动 #{int(appeal.get('eventId') or 0)} 申诉补偿"
        try:
            reply = await cp.award_points(
                db,
                str(appeal.get("cid") or ""),
                bonus,
                reason_text,
                key,
                created_by=str(operator or "system"),
            )
            await _record_event_points(
                db,
                int(appeal.get("eventId") or 0),
                str(appeal.get("cid") or ""),
                bonus,
                reason_text,
                key,
                operator,
            )
            if reply.get("awarded"):
                awarded = True
                awarded_bonus = bonus
                await db.execute(
                    text(
                        "UPDATE `growth_event_attendance` SET `pointsAwarded` = `pointsAwarded` + :bonus, "
                        "`updatedAt` = NOW(3) WHERE `eventId` = :eid AND `cid` = :cid"
                    ),
                    {
                        "bonus": bonus,
                        "eid": int(appeal.get("eventId") or 0),
                        "cid": str(appeal.get("cid") or ""),
                    },
                )
            await db.commit()
            balance = reply.get("balance")
        except Exception as exc:  # noqa: BLE001 - 补偿失败回滚申诉状态，允许管理员重试
            try:
                await db.rollback()
            except Exception:  # noqa: BLE001
                pass
            try:
                if isinstance(exc, cp.ShopError):
                    await db.execute(
                        text(
                            "UPDATE `growth_event_appeals` SET `status` = 'pending', "
                            "`resolution` = '', `reviewedBy` = '', `reviewedAt` = NULL "
                            "WHERE `id` = :id AND `reviewedBy` = :by"
                        ),
                        {"id": int(appeal_id), "by": str(operator or "")[:191]},
                    )
                    await db.commit()
            except Exception:  # noqa: BLE001
                pass
            if isinstance(exc, cp.ShopError):
                raise EventOpsError(f"补发积分失败：{exc.message}", exc.status_code)
            raise

    fresh = await _get_appeal_row_by_id(db, int(appeal_id))
    out = _appeal_dict(fresh or {}, admin=True)
    out.update(
        {
            "bonusPoints": bonus,
            "pointsAwarded": awarded_bonus,
            "awarded": awarded,
            "balance": balance,
        }
    )
    return out


# =====================================================================
# 指标 / 计划联动
# =====================================================================
async def get_event_stats(db: AsyncSession, event_id: int) -> dict[str, Any]:
    """GET /events/{id}/stats：报名/自动到场/eligible/手工更正/自动覆盖率/积分合计。"""
    event = await ev.get_event(db, int(event_id))
    if event is None:
        raise EventOpsError("活动不存在", 404)
    settings = await get_settings(db, int(event_id))
    lifecycle = str(settings.get("lifecycle")) if settings else "legacy"
    reg_rows = await _active_reg_rows(db, int(event_id))
    registration_count = len(reg_rows)
    participant_count = len({str(r.get("userId") or "") for r in reg_rows})
    pilot_count = sum(1 for r in reg_rows if str(r.get("type")) == "pilot")
    controller_count = sum(1 for r in reg_rows if str(r.get("type")) == "controller")

    att_rows = (
        await db.execute(
            text(
                "SELECT `auto`, `tier`, `eligible`, `minutes`, `pointsAwarded` "
                "FROM `growth_event_attendance` WHERE `eventId` = :eid"
            ),
            {"eid": int(event_id)},
        )
    ).all()
    att = [_mapping(r) for r in att_rows]
    attendance_count = len(att)
    eligible_count = sum(1 for r in att if int(r.get("eligible") or 0) == 1)
    auto_eligible_count = sum(
        1
        for r in att
        if int(r.get("auto") or 0) == 1 and int(r.get("eligible") or 0) == 1
    )
    auto_count = sum(1 for r in att if int(r.get("auto") or 0) == 1)
    manual_count = sum(
        1 for r in att if str(r.get("tier") or "auto") == "manual" or int(r.get("auto") or 0) == 0
    )
    ineligible_count = attendance_count - eligible_count
    total_minutes = sum(int(r.get("minutes") or 0) for r in att)
    attendance_points = sum(int(r.get("pointsAwarded") or 0) for r in att)

    points_row = (
        await db.execute(
            text(
                "SELECT COALESCE(SUM(`amount`), 0) AS total, COUNT(*) AS cnt "
                "FROM `growth_event_points` WHERE `eventId` = :eid"
            ),
            {"eid": int(event_id)},
        )
    ).first()
    points_total = int(points_row._mapping["total"] or 0) if points_row is not None else 0
    points_count = int(points_row._mapping["cnt"] or 0) if points_row is not None else 0

    coverage = compute_coverage(auto_eligible_count, registration_count)
    threshold_minutes = _threshold_from_settings(settings) if settings else None
    return {
        "eventId": int(event_id),
        "lifecycle": lifecycle,
        "settledAt": settings.get("settledAt") if settings else None,
        "registrationCount": registration_count,
        "participantCount": participant_count,
        "pilotCount": pilot_count,
        "controllerCount": controller_count,
        "attendanceCount": attendance_count,
        "eligibleCount": eligible_count,
        "autoEligibleCount": auto_eligible_count,
        "autoCount": auto_count,
        "manualCount": manual_count,
        "ineligibleCount": ineligible_count,
        "autoCoverage": coverage,
        "autoCoveragePct": round(coverage * 100.0, 2),
        "pointsTotal": points_total,
        "pointsCount": points_count,
        "attendancePoints": attendance_points,
        "totalMinutes": total_minutes,
        "thresholdMinutes": threshold_minutes,
        "windowMinutes": _window_minutes_from_settings(settings),
        "pointsReward": int(settings.get("pointsReward") or 0) if settings else 0,
        "autoSettle": bool(settings.get("autoSettle")) if settings else False,
    }


async def prefill_for_user(
    db: AsyncSession, event_id: int, cid: str
) -> dict[str, Any] | None:
    """POST /events/{id}/prefill：用户最新 FlightPlan 优先，否则 Event 字段。"""
    event = await ev.get_event(db, int(event_id))
    if event is None:
        return None
    row = (
        await db.execute(
            text(
                "SELECT `id`, `depIcao`, `arrIcao`, `route`, `aircraft`, `flightType`, "
                "`cruiseAlt`, `cruiseSpeed`, `alternate`, `remarks`, `flightTime`, "
                "`endurance`, `shareId`, `filedAt`, `status` FROM `FlightPlan` "
                "WHERE `userId` = :cid ORDER BY `id` DESC LIMIT 1"
            ),
            {"cid": str(cid)},
        )
    ).first()
    plan = _mapping(row) if row is not None else None
    return build_prefill(plan, event)


__all__ = [
    "LIFECYCLE_STATES",
    "LIFECYCLE_FILTER_VALUES",
    "LIFECYCLE_ORDER",
    "ALLOWED_TRANSITIONS",
    "APPEAL_STATUSES",
    "EventOpsError",
    "DDL",
    "ensure_schema",
    "utcnow",
    "can_transition",
    "next_states",
    "normalize_lifecycle_filter",
    "attendance_threshold",
    "normalize_points_reward",
    "normalize_attendance_minutes",
    "compute_coverage",
    "build_attendance_key",
    "build_appeal_key",
    "split_qualifications",
    "match_seat",
    "seat_requirement_errors",
    "build_occupancy",
    "appeal_deadline",
    "appeal_window_state",
    "build_deeplink",
    "build_prefill",
    "list_templates",
    "get_template",
    "create_template",
    "update_template",
    "delete_template",
    "get_settings",
    "list_settings_map",
    "list_seats",
    "list_events",
    "get_event_detail",
    "configure_event",
    "set_lifecycle",
    "join_event",
    "cancel_join",
    "get_my_event_state",
    "auto_settle_event",
    "auto_settle_due_events",
    "correct_attendance",
    "create_appeal",
    "list_my_appeals",
    "list_admin_appeals",
    "resolve_appeal",
    "get_event_stats",
    "prefill_for_user",
]
