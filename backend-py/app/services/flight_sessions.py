"""C 模块：自动会话时长与履历（growth_flight_sessions / growth_user_stats_daily）。

数据来源：
- ``POST /api/sessions/ingest``：CWLink2 / FSD 网关服务端推送（source='gateway'）；
- ``sync_from_flightlog``：读取 ``FlightLog`` 新增可空列 ``sessionId, role, seat``
  （source='flightlog'，由 scheduler 每 60s 与管理员手动触发）。

规则：
- 只统计 ``valid=1`` 且 ``durationSeconds >= 300``（5 分钟）的会话；
- 同一 ``cid+role`` 的重叠会话在 recompute 时标 ``anomalyFlags`` 含 ``overlap``，
  但 ``valid`` 不改；活动到场按合并后的区间去重计分钟；
- 日聚合按 ``connectedAt`` 的 UTC 日期归属（datetimes 存 UTC naive）；
- leaderboard 严格只输出 ``rank/displayName/callsign/role/minutes/flights``，
  不返回 cid、真实姓名、邮箱、坐标等任何敏感字段。

本模块的纯规则函数（overlap_minutes / is_valid_session / compute_daily /
merged_overlap_minutes / detect_overlap_indices / period_start 等）不访问 DB，
便于离线单测。
"""
from __future__ import annotations

import datetime as dt
import hmac
import logging
import re
from typing import Any, Iterable, Mapping, Sequence

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

log = logging.getLogger("cwfly.flight_sessions")

VALID_ROLES = ("pilot", "controller")
MIN_VALID_SECONDS = 300
PERIODS = ("week", "month", "all")
LEADERBOARD_ROLES = ("pilot", "controller", "all")
MAX_INGEST_BATCH = 500
MANUAL_INVALID = "manual_invalid"
MANUAL_VALID = "manual_valid"
OVERLAP_FLAG = "overlap"
INGEST_LOGIN_SOURCES = ("gateway", "flightlog", "manual")

# 旧 FlightLog 没有 role 字段；旧履历兜底按呼号后缀拆分（与 profile._online_hours 一致）。
_CONTROLLER_CALLSIGN_RE = re.compile(
    r"_(DEL|GND|TWR|APP|CTR|FSS|OBS|AP|TW|CT|AT|OB)$",
    re.IGNORECASE,
)

DDL: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS `growth_flight_sessions` (
      `id` BIGINT NOT NULL AUTO_INCREMENT,
      `sessionId` VARCHAR(128) NOT NULL,
      `cid` VARCHAR(191) NOT NULL,
      `callsign` VARCHAR(64) NOT NULL DEFAULT '',
      `role` VARCHAR(16) NOT NULL DEFAULT 'pilot',
      `seat` VARCHAR(32) NOT NULL DEFAULT '',
      `facility` VARCHAR(64) NOT NULL DEFAULT '',
      `gatewayId` VARCHAR(64) NOT NULL DEFAULT '',
      `connectedAt` DATETIME(3) NOT NULL,
      `disconnectedAt` DATETIME(3) NULL,
      `durationSeconds` INT NOT NULL DEFAULT 0,
      `source` VARCHAR(32) NOT NULL DEFAULT 'gateway',
      `valid` TINYINT(1) NOT NULL DEFAULT 0,
      `invalidReason` VARCHAR(255) NOT NULL DEFAULT '',
      `anomalyFlags` VARCHAR(255) NOT NULL DEFAULT '',
      `createdAt` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
      `updatedAt` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
      PRIMARY KEY (`id`),
      UNIQUE KEY `growth_flight_sessions_session_uq` (`sessionId`),
      KEY `growth_flight_sessions_cid_connected` (`cid`, `connectedAt`),
      KEY `growth_flight_sessions_role_idx` (`role`, `valid`),
      KEY `growth_flight_sessions_connected_idx` (`connectedAt`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS `growth_user_stats_daily` (
      `cid` VARCHAR(191) NOT NULL,
      `statDate` DATE NOT NULL,
      `pilotMinutes` INT NOT NULL DEFAULT 0,
      `controllerMinutes` INT NOT NULL DEFAULT 0,
      `flights` INT NOT NULL DEFAULT 0,
      `updatedAt` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
      PRIMARY KEY (`cid`, `statDate`),
      KEY `growth_user_stats_daily_date_idx` (`statDate`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
)

# FlightLog 新增可空列（Lead/FSD 负责写入；本模块在 ensure_schema 里幂等补列）。
_FLIGHTLOG_ADDED_COLUMNS: tuple[tuple[str, str], ...] = (
    ("sessionId", "VARCHAR(64) NULL"),
    ("role", "VARCHAR(16) NULL"),
    ("seat", "VARCHAR(32) NULL"),
)

_SESSION_COLS = (
    "id, sessionId, cid, callsign, role, seat, facility, gatewayId, "
    "connectedAt, disconnectedAt, durationSeconds, source, valid, "
    "invalidReason, anomalyFlags, createdAt, updatedAt"
)


class SessionError(Exception):
    """业务校验错误（router 转成 4xx JSON）。"""

    def __init__(self, message: str, status_code: int = 400) -> None:
        self.message = message
        self.status_code = status_code
        super().__init__(message)


# =====================================================================
# 纯规则函数（不访问 DB）
# =====================================================================
def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


def to_naive_utc(value: Any) -> dt.datetime | None:
    """解析 datetime / ISO 字符串为 UTC naive datetime；无效返回 None。"""
    if value is None or value == "":
        return None
    if isinstance(value, dt.datetime):
        if value.tzinfo is not None:
            return value.astimezone(dt.timezone.utc).replace(tzinfo=None)
        return value
    if isinstance(value, dt.date):
        return dt.datetime(value.year, value.month, value.day)
    if isinstance(value, (int, float)):
        # 允许 epoch 秒（> 1e11 视为毫秒）
        try:
            stamp = float(value)
            if stamp > 1e11:
                stamp /= 1000.0
            return dt.datetime.fromtimestamp(stamp, tz=dt.timezone.utc).replace(tzinfo=None)
        except (OverflowError, OSError, ValueError):
            return None
    raw = str(value).strip()
    if not raw:
        return None
    candidate = raw
    if candidate.endswith(("Z", "z")):
        candidate = candidate[:-1] + "+00:00"
    try:
        parsed = dt.datetime.fromisoformat(candidate)
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(dt.timezone.utc).replace(tzinfo=None)
    return parsed


def _date_key(value: Any) -> dt.date | None:
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return to_naive_utc(value).date()  # type: ignore[union-attr]
    if isinstance(value, dt.date):
        return value
    raw = str(value).strip()
    if not raw:
        return None
    try:
        return dt.date.fromisoformat(raw[:10])
    except ValueError:
        return None


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def session_minutes(duration_seconds: Any) -> int:
    """秒 → 整分钟（向下取整，负数按 0）。"""
    try:
        seconds = int(float(duration_seconds or 0))
    except (TypeError, ValueError):
        seconds = 0
    if seconds <= 0:
        return 0
    return seconds // 60


def overlap_minutes(
    connectedAt: Any,
    disconnectedAt: Any,
    windowStart: Any,
    windowEnd: Any,
) -> int:
    """单个会话与活动时间窗的重叠分钟数（向下取整）。

    - 任一时间缺失/无效、窗口非法、未断开（disconnectedAt=None）→ 0；
    - 窗口完全包含、部分重叠、仅接触边界（无正时长）都按区间交集计算。
    """
    conn = to_naive_utc(connectedAt)
    end = to_naive_utc(disconnectedAt)
    w_start = to_naive_utc(windowStart)
    w_end = to_naive_utc(windowEnd)
    if conn is None or end is None or w_start is None or w_end is None:
        return 0
    if w_end <= w_start or end <= conn:
        return 0
    start = max(conn, w_start)
    stop = min(end, w_end)
    if stop <= start:
        return 0
    return int((stop - start).total_seconds() // 60)


def is_valid_session(
    role: Any, cid: Any, callsign: Any, durationSeconds: Any
) -> tuple[bool, list[str]]:
    """有效会话判定：role 合法、cid/callsign 非空、时长 >= 300 秒。

    返回 ``(valid, flags)``；flags 为原因代码列表（空列表 = 无异常）。
    """
    flags: list[str] = []
    role_norm = str(role or "").strip().lower()
    if role_norm not in VALID_ROLES:
        flags.append("invalid_role")
    if not str(cid or "").strip():
        flags.append("missing_cid")
    if not str(callsign or "").strip():
        flags.append("missing_callsign")
    try:
        seconds = int(float(durationSeconds or 0))
    except (TypeError, ValueError):
        seconds = 0
    if seconds < MIN_VALID_SECONDS:
        flags.append("too_short")
    return (len(flags) == 0, flags)


def merge_intervals(
    intervals: Iterable[Sequence[Any]],
) -> list[tuple[dt.datetime, dt.datetime]]:
    """合并重叠/首尾相接的时间区间（输入可为 datetime 或 ISO 字符串）。"""
    clean: list[tuple[dt.datetime, dt.datetime]] = []
    for item in intervals:
        try:
            raw_start, raw_end = item[0], item[1]
        except (TypeError, IndexError, KeyError):
            continue
        start = to_naive_utc(raw_start)
        end = to_naive_utc(raw_end)
        if start is None or end is None or end <= start:
            continue
        clean.append((start, end))
    clean.sort()
    merged: list[tuple[dt.datetime, dt.datetime]] = []
    for start, end in clean:
        if merged and start <= merged[-1][1]:
            if end > merged[-1][1]:
                merged[-1] = (merged[-1][0], end)
        else:
            merged.append((start, end))
    return merged


def merged_overlap_minutes(
    intervals: Iterable[Sequence[Any]],
    windowStart: Any,
    windowEnd: Any,
) -> int:
    """同一 cid+role 的多个会话区间合并后，与活动窗口重叠的总分钟数（向下取整）。

    这避免同一用户开多个重叠会话时重复计分钟（活动到场去重合并）。
    """
    w_start = to_naive_utc(windowStart)
    w_end = to_naive_utc(windowEnd)
    if w_start is None or w_end is None or w_end <= w_start:
        return 0
    total_seconds = 0.0
    for start, end in merge_intervals(intervals):
        lo = max(start, w_start)
        hi = min(end, w_end)
        if hi > lo:
            total_seconds += (hi - lo).total_seconds()
    if total_seconds <= 0:
        return 0
    return int(total_seconds // 60)


def detect_overlap_indices(sessions: Sequence[Mapping[str, Any]]) -> set[int]:
    """返回互相重叠（同一 cid+role 列表内）的会话下标集合；首尾相接不算重叠。"""
    spans: list[tuple[int, dt.datetime, dt.datetime]] = []
    for index, item in enumerate(sessions):
        start = to_naive_utc(item.get("connectedAt"))
        end = to_naive_utc(item.get("disconnectedAt"))
        if start is None or end is None or end <= start:
            continue
        spans.append((index, start, end))
    flagged: set[int] = set()
    for i in range(len(spans)):
        index_a, start_a, end_a = spans[i]
        for j in range(i + 1, len(spans)):
            index_b, start_b, end_b = spans[j]
            if start_a < end_b and start_b < end_a:
                flagged.add(index_a)
                flagged.add(index_b)
    return flagged


def _row_duration_seconds(row: Mapping[str, Any]) -> int:
    raw = row.get("durationSeconds")
    if raw is not None:
        try:
            return max(0, int(raw))
        except (TypeError, ValueError):
            return 0
    start = to_naive_utc(row.get("connectedAt"))
    end = to_naive_utc(row.get("disconnectedAt"))
    if start is None or end is None or end <= start:
        return 0
    return int((end - start).total_seconds())


def compute_daily(
    rows: Iterable[Mapping[str, Any]],
    cid: str | None = None,
    date: Any = None,
) -> dict[str, int]:
    """按会话行计算日聚合（纯函数，供单测与口径核对）。

    rows 每项：``{cid, role, connectedAt, disconnectedAt, durationSeconds, valid}``。
    仅统计 valid 为真且时长 >= 300 秒的会话；``flights`` = 有效 pilot 会话数。
    ``cid`` / ``date`` 提供时按 cid 精确匹配、按 connectedAt 的 UTC 日期过滤。
    """
    target_cid = str(cid) if cid is not None else None
    target_date = _date_key(date) if date is not None else None
    pilot_minutes = 0
    controller_minutes = 0
    flights = 0
    for row in rows:
        if target_cid is not None and str(row.get("cid") or "") != target_cid:
            continue
        if not _truthy(row.get("valid", 1)):
            continue
        role = str(row.get("role") or "").strip().lower()
        if role not in VALID_ROLES:
            continue
        seconds = _row_duration_seconds(row)
        if seconds < MIN_VALID_SECONDS:
            continue
        when = _date_key(row.get("connectedAt"))
        if target_date is not None and when != target_date:
            continue
        minutes = seconds // 60
        if role == "pilot":
            pilot_minutes += minutes
            flights += 1
        else:
            controller_minutes += minutes
    return {
        "pilotMinutes": pilot_minutes,
        "controllerMinutes": controller_minutes,
        "flights": flights,
    }


def period_start(period: Any, today: Any = None) -> dt.date | None:
    """排行榜周期起始日（UTC 自然周从周一开始 / 自然月从 1 号开始）。"""
    key = str(period or "all").strip().lower()
    if today is None:
        current = dt.datetime.now(dt.timezone.utc).date()
    elif isinstance(today, dt.datetime):
        current = to_naive_utc(today).date()  # type: ignore[union-attr]
    elif isinstance(today, dt.date):
        current = today
    else:
        parsed = _date_key(today)
        if parsed is None:
            raise SessionError("日期格式无效")
        current = parsed
    if key == "week":
        return current - dt.timedelta(days=current.weekday())
    if key == "month":
        return current.replace(day=1)
    if key == "all":
        return None
    raise SessionError("period 仅支持 week / month / all")


def normalize_leaderboard_args(
    period: Any = "week", role: Any = "all", limit: Any = 20
) -> tuple[str, str, int]:
    """校验并归一化排行榜参数；limit clamp 到 1..100。"""
    period_key = str(period if period not in (None, "") else "week").strip().lower()
    if period_key not in PERIODS:
        raise SessionError("period 仅支持 week / month / all")
    role_key = str(role if role not in (None, "") else "all").strip().lower()
    if role_key not in LEADERBOARD_ROLES:
        raise SessionError("role 仅支持 pilot / controller / all")
    try:
        count = int(limit)
    except (TypeError, ValueError):
        count = 20
    count = max(1, min(count, 100))
    return period_key, role_key, count


def verify_ingest_token(
    expected: Any,
    x_gateway_token: Any = None,
    authorization: Any = None,
) -> tuple[bool, int, str]:
    """校验网关令牌，返回 ``(ok, status_code, message)``。

    - 服务端未配置 SESSION_INGEST_TOKEN（空）→ 503（接入关闭）；
    - 支持 ``X-Gateway-Token`` 或 ``Authorization: Bearer <token>``；
    - 常量时间比较，错误消息不泄漏期望值。
    """
    wanted = str(expected or "").strip()
    if not wanted:
        return (False, 503, "会话接入未配置")
    provided = str(x_gateway_token or "").strip()
    if not provided:
        auth = str(authorization or "").strip()
        if auth.lower().startswith("bearer "):
            provided = auth[7:].strip()
    if not provided:
        return (False, 401, "缺少网关令牌")
    try:
        ok = hmac.compare_digest(provided.encode("utf-8"), wanted.encode("utf-8"))
    except Exception:  # noqa: BLE001
        ok = False
    if not ok:
        return (False, 401, "网关令牌无效")
    return (True, 200, "")


def _flag_tokens(raw: Any) -> list[str]:
    return [token.strip() for token in str(raw or "").split(",") if token.strip()]


def _pick(raw: Mapping[str, Any], *names: str) -> Any:
    for name in names:
        if name in raw and raw.get(name) is not None:
            return raw.get(name)
    return None


def normalize_ingest_event(raw: Mapping[str, Any], source: str = "gateway") -> dict[str, Any]:
    """校验/归一化单条网关事件；不合格抛 SessionError(400)。"""
    if not isinstance(raw, Mapping):
        raise SessionError("事件必须为对象")
    session_raw = _pick(raw, "sessionId", "session_id")
    cid_raw = _pick(raw, "cid")
    callsign_raw = _pick(raw, "callsign")
    role_raw = _pick(raw, "role")
    connected_raw = _pick(raw, "connectedAt", "connected_at")
    disconnected_raw = _pick(raw, "disconnectedAt", "disconnected_at")

    session_id = str(session_raw).strip() if session_raw is not None else ""
    cid = str(cid_raw).strip() if cid_raw is not None else ""
    callsign = str(callsign_raw).strip() if callsign_raw is not None else ""
    role = str(role_raw).strip().lower() if role_raw is not None else ""

    if not session_id:
        raise SessionError("缺少必填字段：sessionId")
    if not cid:
        raise SessionError("缺少必填字段：cid")
    if not callsign:
        raise SessionError("缺少必填字段：callsign")
    if not role:
        raise SessionError("缺少必填字段：role")
    if role not in VALID_ROLES:
        raise SessionError("role 必须为 pilot 或 controller")
    if connected_raw in (None, ""):
        raise SessionError("缺少必填字段：connectedAt")
    if len(session_id) > 128:
        raise SessionError("sessionId 长度不能超过 128")
    if len(cid) > 191:
        raise SessionError("cid 长度不能超过 191")

    connected_at = to_naive_utc(connected_raw)
    if connected_at is None:
        raise SessionError("connectedAt 时间格式无效")
    disconnected_at: dt.datetime | None = None
    if disconnected_raw not in (None, ""):
        disconnected_at = to_naive_utc(disconnected_raw)
        if disconnected_at is None:
            raise SessionError("disconnectedAt 时间格式无效")
        if disconnected_at < connected_at:
            raise SessionError("disconnectedAt 不能早于 connectedAt")

    duration_seconds = (
        int((disconnected_at - connected_at).total_seconds())
        if disconnected_at is not None
        else 0
    )
    valid, flags = is_valid_session(role, cid, callsign, duration_seconds)
    flag_text = ",".join(flags)
    return {
        "sessionId": session_id,
        "cid": cid,
        "callsign": callsign[:64],
        "role": role,
        "seat": str(_pick(raw, "seat") or "").strip()[:32],
        "facility": str(_pick(raw, "facility") or "").strip()[:64],
        "gatewayId": str(_pick(raw, "gatewayId", "gateway_id") or "").strip()[:64],
        "connectedAt": connected_at,
        "disconnectedAt": disconnected_at,
        "durationSeconds": max(0, duration_seconds),
        "source": str(source or "gateway")[:32],
        "valid": 1 if valid else 0,
        "invalidReason": flag_text[:255],
        "anomalyFlags": flag_text[:255],
    }


# =====================================================================
# Schema
# =====================================================================
async def _ensure_flightlog_columns(db: AsyncSession) -> None:
    table = (
        await db.execute(
            text(
                "SELECT COUNT(*) AS c FROM information_schema.tables "
                "WHERE table_schema = DATABASE() AND table_name = 'FlightLog'"
            )
        )
    ).first()
    if table is None or int(table._mapping.get("c") or 0) == 0:
        return
    rows = (
        await db.execute(
            text(
                "SELECT COLUMN_NAME AS name FROM information_schema.columns "
                "WHERE table_schema = DATABASE() AND table_name = 'FlightLog' "
                "AND COLUMN_NAME IN ('sessionId', 'role', 'seat')"
            )
        )
    ).all()
    existing = {str(r._mapping.get("name") or "").lower() for r in rows}
    for name, definition in _FLIGHTLOG_ADDED_COLUMNS:
        if name.lower() in existing:
            continue
        # 列名/定义来自本模块常量白名单，不拼接外部输入。
        await db.execute(
            text(f"ALTER TABLE `FlightLog` ADD COLUMN `{name}` {definition}")
        )


async def ensure_schema(db: AsyncSession | None = None) -> None:
    """幂等建表 + 给 FlightLog 补可空列（先查 information_schema 再 ALTER）。"""
    if db is None:
        from app.db.session import SessionLocal

        async with SessionLocal() as own_db:
            await ensure_schema(own_db)
        return
    for ddl in DDL:
        await db.execute(text(ddl))
    await _ensure_flightlog_columns(db)
    await db.commit()


# =====================================================================
# 行格式化
# =====================================================================
def _mapping(row: Any) -> dict[str, Any]:
    if row is None:
        return {}
    if hasattr(row, "_mapping"):
        return dict(row._mapping)
    return dict(row)


def _my_session_dict(row: Any) -> dict[str, Any]:
    m = _mapping(row)
    return {
        "id": int(m.get("id") or 0),
        "sessionId": m.get("sessionId") or "",
        "role": m.get("role") or "",
        "seat": m.get("seat") or "",
        "callsign": m.get("callsign") or "",
        "facility": m.get("facility") or "",
        "connectedAt": m.get("connectedAt"),
        "disconnectedAt": m.get("disconnectedAt"),
        "durationSeconds": int(m.get("durationSeconds") or 0),
        "durationMinutes": session_minutes(m.get("durationSeconds")),
        "valid": _truthy(m.get("valid")),
        "invalidReason": m.get("invalidReason") or "",
        "anomalyFlags": _flag_tokens(m.get("anomalyFlags")),
        "source": m.get("source") or "",
    }


def _admin_session_dict(row: Any) -> dict[str, Any]:
    m = _mapping(row)
    item = _my_session_dict(m)
    item.update(
        {
            "cid": m.get("cid") or "",
            "username": m.get("username") or "",
            "gatewayId": m.get("gatewayId") or "",
            "createdAt": m.get("createdAt"),
            "updatedAt": m.get("updatedAt"),
        }
    )
    return item


# =====================================================================
# 写入：upsert / ingest / FlightLog sync
# =====================================================================
_UPSERT_SQL = """
INSERT INTO `growth_flight_sessions`
  (`sessionId`, `cid`, `callsign`, `role`, `seat`, `facility`, `gatewayId`,
   `connectedAt`, `disconnectedAt`, `durationSeconds`, `source`, `valid`,
   `invalidReason`, `anomalyFlags`, `createdAt`, `updatedAt`)
VALUES
  (:sessionId, :cid, :callsign, :role, :seat, :facility, :gatewayId,
   :connectedAt, :disconnectedAt, :durationSeconds, :source, :valid,
   :invalidReason, :anomalyFlags, NOW(3), NOW(3))
ON DUPLICATE KEY UPDATE
  `cid` = VALUES(`cid`),
  `callsign` = VALUES(`callsign`),
  `role` = VALUES(`role`),
  `seat` = VALUES(`seat`),
  `facility` = VALUES(`facility`),
  `gatewayId` = VALUES(`gatewayId`),
  `connectedAt` = VALUES(`connectedAt`),
  `disconnectedAt` = VALUES(`disconnectedAt`),
  `durationSeconds` = VALUES(`durationSeconds`),
  `source` = VALUES(`source`),
  `valid` = IF(`invalidReason` LIKE 'manual:%' OR FIND_IN_SET('manual_valid', `anomalyFlags`) > 0,
               `valid`, VALUES(`valid`)),
  `invalidReason` = IF(`invalidReason` LIKE 'manual:%' OR FIND_IN_SET('manual_valid', `anomalyFlags`) > 0,
                       `invalidReason`, VALUES(`invalidReason`)),
  `anomalyFlags` = IF(`invalidReason` LIKE 'manual:%' OR FIND_IN_SET('manual_valid', `anomalyFlags`) > 0,
                      `anomalyFlags`, VALUES(`anomalyFlags`)),
  `updatedAt` = NOW(3)
"""


async def _upsert_session(db: AsyncSession, item: Mapping[str, Any]) -> None:
    params = {
        "sessionId": item["sessionId"],
        "cid": item["cid"],
        "callsign": item.get("callsign") or "",
        "role": item.get("role") or "pilot",
        "seat": item.get("seat") or "",
        "facility": item.get("facility") or "",
        "gatewayId": item.get("gatewayId") or "",
        "connectedAt": item["connectedAt"],
        "disconnectedAt": item.get("disconnectedAt"),
        "durationSeconds": int(item.get("durationSeconds") or 0),
        "source": item.get("source") or "gateway",
        "valid": 1 if int(item.get("valid") or 0) else 0,
        "invalidReason": item.get("invalidReason") or "",
        "anomalyFlags": item.get("anomalyFlags") or "",
    }
    await db.execute(text(_UPSERT_SQL), params)


async def _existing_session_ids(db: AsyncSession, session_ids: Sequence[str]) -> set[str]:
    found: set[str] = set()
    ids = list(dict.fromkeys(session_ids))
    for start in range(0, len(ids), 200):
        chunk = ids[start : start + 200]
        params: dict[str, Any] = {}
        placeholders: list[str] = []
        for index, value in enumerate(chunk):
            key = f"sid{index}"
            placeholders.append(f":{key}")
            params[key] = value
        rows = (
            await db.execute(
                text(
                    "SELECT `sessionId` FROM `growth_flight_sessions` "
                    f"WHERE `sessionId` IN ({', '.join(placeholders)})"
                ),
                params,
            )
        ).all()
        for row in rows:
            found.add(str(row._mapping.get("sessionId") or ""))
    return found


async def ingest_events(
    db: AsyncSession,
    events: Sequence[Mapping[str, Any]],
    source: str = "gateway",
    strict: bool = True,
) -> dict[str, Any]:
    """批量幂等 upsert 会话事件，并重算受影响 cid 的异常/日聚合。

    strict=True 时任意一条不合格 → 整批 400（不写库）；strict=False 跳过坏行
    （供 FlightLog 自动同步容错）。事件按 sessionId upsert，重复推送不产生重复行。
    """
    if not isinstance(events, (list, tuple)):
        raise SessionError("events 必须为数组")
    if len(events) > MAX_INGEST_BATCH:
        raise SessionError(f"单次最多 {MAX_INGEST_BATCH} 条会话事件")
    source = str(source or "gateway")[:32]
    received = len(events)
    normalized: list[dict[str, Any]] = []
    skipped = 0
    for raw in events:
        try:
            item = normalize_ingest_event(raw, source=source)
        except SessionError:
            if strict:
                raise
            skipped += 1
            continue
        normalized.append(item)

    if not normalized:
        return {
            "received": received,
            "inserted": 0,
            "updated": 0,
            "skipped": skipped,
            "valid": 0,
            "invalid": received,
            "cids": [],
        }

    existing = await _existing_session_ids(db, [item["sessionId"] for item in normalized])
    inserted = 0
    updated = 0
    seen: set[str] = set()
    for item in normalized:
        sid = item["sessionId"]
        if sid in existing or sid in seen:
            updated += 1
        else:
            inserted += 1
        seen.add(sid)
        await _upsert_session(db, item)
    await db.commit()

    affected = sorted({item["cid"] for item in normalized})
    try:
        for cid in affected:
            await _recompute_anomalies_for_cid(db, cid)
            await _rebuild_daily(db, cid)
        await db.commit()
    except Exception:
        await db.rollback()
        raise

    valid_count = sum(1 for item in normalized if int(item.get("valid") or 0) == 1)
    return {
        "received": received,
        "inserted": inserted,
        "updated": updated,
        "skipped": skipped,
        "valid": valid_count,
        "invalid": received - valid_count,
        "cids": affected,
    }


async def sync_from_flightlog(db: AsyncSession) -> dict[str, Any]:
    """读取 FlightLog 新增列（sessionId/role/seat）已完成的会话并 upsert。

    只读 ``sessionId`` 非空、``role`` 为 pilot/controller、且 ``offlineAt > createdAt``
    的行（未下线的记录没有结束时间，等下线后再同步）。幂等可重复调用。
    """
    try:
        rows = (
            await db.execute(
                text(
                    "SELECT `id`, `userId`, `callsign`, `sessionId`, `role`, `seat`, "
                    "`createdAt`, `offlineAt` FROM `FlightLog` "
                    "WHERE `sessionId` IS NOT NULL AND `sessionId` <> '' "
                    "AND `role` IS NOT NULL AND TRIM(`role`) <> '' "
                    "AND `offlineAt` IS NOT NULL AND `offlineAt` > `createdAt` "
                    "ORDER BY `id` ASC"
                )
            )
        ).all()
    except Exception as exc:  # noqa: BLE001 - 旧库尚未加列 / 表不存在时不让定时任务崩
        try:
            await db.rollback()
        except Exception:  # noqa: BLE001
            pass
        log.warning("[sessions] 读取 FlightLog 会话列失败: %s", exc)
        return {
            "ok": False,
            "scanned": 0,
            "inserted": 0,
            "updated": 0,
            "skipped": 0,
            "valid": 0,
            "invalid": 0,
            "error": str(exc)[:200],
        }

    events: list[dict[str, Any]] = []
    for row in rows:
        m = row._mapping
        events.append(
            {
                "sessionId": m.get("sessionId"),
                "cid": m.get("userId"),
                "callsign": m.get("callsign") or "",
                "role": m.get("role"),
                "seat": m.get("seat") or "",
                "facility": "",
                "gatewayId": "",
                "connectedAt": m.get("createdAt"),
                "disconnectedAt": m.get("offlineAt"),
            }
        )
    result = await ingest_events(db, events, source="flightlog", strict=False)
    result["ok"] = True
    result["scanned"] = len(rows)
    return result


# =====================================================================
# 异常 / 日聚合重算
# =====================================================================
async def _recompute_anomalies_for_cid(db: AsyncSession, cid: str) -> tuple[int, int]:
    """重算某 cid 下同 role 重叠的会话 anomalyFlags（仅切换 overlap token）。"""
    rows = (
        await db.execute(
            text(
                "SELECT `id`, `role`, `connectedAt`, `disconnectedAt`, `anomalyFlags` "
                "FROM `growth_flight_sessions` WHERE `cid` = :cid"
            ),
            {"cid": str(cid)},
        )
    ).all()
    items = [_mapping(r) for r in rows]
    by_role: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        by_role.setdefault(str(item.get("role") or ""), []).append(item)
    flagged_ids: set[int] = set()
    for group in by_role.values():
        for index in detect_overlap_indices(group):
            try:
                flagged_ids.add(int(group[index].get("id") or 0))
            except (TypeError, ValueError):
                continue
    changed = 0
    for item in items:
        row_id = int(item.get("id") or 0)
        old_raw = str(item.get("anomalyFlags") or "")
        tokens = [t for t in _flag_tokens(old_raw) if t != OVERLAP_FLAG]
        if row_id in flagged_ids:
            tokens.append(OVERLAP_FLAG)
        new_raw = ",".join(tokens)
        if new_raw != old_raw:
            await db.execute(
                text(
                    "UPDATE `growth_flight_sessions` SET `anomalyFlags` = :flags, "
                    "`updatedAt` = NOW(3) WHERE `id` = :id"
                ),
                {"flags": new_raw[:255], "id": row_id},
            )
            changed += 1
    return (len(flagged_ids), changed)


async def recompute_anomalies(
    db: AsyncSession, cid: str | None = None
) -> dict[str, int]:
    """重算重叠异常（全部或单个 cid），返回重叠会话数与变更行数。"""
    if cid is not None:
        flagged, changed = await _recompute_anomalies_for_cid(db, str(cid))
        await db.commit()
        return {"cids": 1, "overlapSessions": flagged, "changed": changed}
    cids = [
        str(r._mapping.get("cid"))
        for r in (
            await db.execute(text("SELECT DISTINCT `cid` FROM `growth_flight_sessions`"))
        ).all()
    ]
    overlap_sessions = 0
    changed = 0
    for one in cids:
        flagged, updates = await _recompute_anomalies_for_cid(db, one)
        overlap_sessions += flagged
        changed += updates
    await db.commit()
    return {"cids": len(cids), "overlapSessions": overlap_sessions, "changed": changed}


async def _rebuild_daily(db: AsyncSession, cid: str | None = None) -> None:
    """重建 growth_user_stats_daily（valid=1 且 durationSeconds>=300）。"""
    base_select = """
        SELECT `cid`, DATE(`connectedAt`) AS `statDate`,
          SUM(CASE WHEN `role` = 'pilot' THEN FLOOR(`durationSeconds` / 60) ELSE 0 END) AS `pilotMinutes`,
          SUM(CASE WHEN `role` = 'controller' THEN FLOOR(`durationSeconds` / 60) ELSE 0 END) AS `controllerMinutes`,
          SUM(CASE WHEN `role` = 'pilot' THEN 1 ELSE 0 END) AS `flights`,
          NOW(3) AS `updatedAt`
        FROM `growth_flight_sessions`
        WHERE `valid` = 1 AND `durationSeconds` >= 300
          AND `role` IN ('pilot', 'controller')
          AND `cid` <> '' AND `callsign` <> ''
    """
    if cid is None:
        await db.execute(text("DELETE FROM `growth_user_stats_daily`"))
        await db.execute(
            text(
                "INSERT INTO `growth_user_stats_daily` "
                "(`cid`, `statDate`, `pilotMinutes`, `controllerMinutes`, `flights`, `updatedAt`) "
                + base_select
                + " GROUP BY `cid`, DATE(`connectedAt`)"
            )
        )
    else:
        await db.execute(
            text("DELETE FROM `growth_user_stats_daily` WHERE `cid` = :cid"),
            {"cid": str(cid)},
        )
        await db.execute(
            text(
                "INSERT INTO `growth_user_stats_daily` "
                "(`cid`, `statDate`, `pilotMinutes`, `controllerMinutes`, `flights`, `updatedAt`) "
                + base_select
                + " AND `cid` = :cid GROUP BY `cid`, DATE(`connectedAt`)"
            ),
            {"cid": str(cid)},
        )


async def recompute_daily(
    db: AsyncSession, cid: str | None = None
) -> dict[str, Any]:
    """重算全部（cid=None）或单个 cid 的日聚合，返回重建后的天数。"""
    await _rebuild_daily(db, cid)
    await db.commit()
    if cid is None:
        row = (
            await db.execute(
                text(
                    "SELECT COUNT(*) AS days, COUNT(DISTINCT `cid`) AS cids "
                    "FROM `growth_user_stats_daily`"
                )
            )
        ).first()
        return {
            "days": int(row._mapping["days"] or 0) if row else 0,
            "cids": int(row._mapping["cids"] or 0) if row else 0,
        }
    row = (
        await db.execute(
            text(
                "SELECT COUNT(*) AS days FROM `growth_user_stats_daily` WHERE `cid` = :cid"
            ),
            {"cid": str(cid)},
        )
    ).first()
    return {"days": int(row._mapping["days"] or 0) if row else 0, "cids": 1}


async def recompute_all(db: AsyncSession) -> dict[str, Any]:
    """POST /sessions/recompute：重算全部异常标记 + 全部日聚合。"""
    anomalies = await recompute_anomalies(db, None)
    daily = await recompute_daily(db, None)
    return {
        "days": daily.get("days", 0),
        "cids": daily.get("cids", 0),
        "overlapSessions": anomalies.get("overlapSessions", 0),
        "anomalyChanged": anomalies.get("changed", 0),
    }


# =====================================================================
# 查询
# =====================================================================
async def _get_session_row(db: AsyncSession, session_id: int) -> dict[str, Any] | None:
    row = (
        await db.execute(
            text(f"SELECT {_SESSION_COLS} FROM `growth_flight_sessions` WHERE `id` = :id LIMIT 1"),
            {"id": int(session_id)},
        )
    ).first()
    return _mapping(row) if row is not None else None


async def invalidate_session(
    db: AsyncSession, session_id: int, reason: str
) -> dict[str, Any] | None:
    """管理员作废会话：valid=0 + invalidReason='manual:<reason>'，并重算日聚合。"""
    current = await _get_session_row(db, session_id)
    if current is None:
        return None
    reason_text = str(reason or "").strip()
    if not reason_text:
        raise SessionError("请填写作废原因")
    if len(reason_text) > 200:
        raise SessionError("作废原因不能超过 200 字")
    tokens = [t for t in _flag_tokens(current.get("anomalyFlags")) if t not in (MANUAL_VALID, MANUAL_INVALID)]
    tokens.append(MANUAL_INVALID)
    await db.execute(
        text(
            "UPDATE `growth_flight_sessions` SET `valid` = 0, `invalidReason` = :ir, "
            "`anomalyFlags` = :flags, `updatedAt` = NOW(3) WHERE `id` = :id"
        ),
        {
            "ir": f"manual:{reason_text}"[:255],
            "flags": ",".join(tokens)[:255],
            "id": int(session_id),
        },
    )
    await db.commit()
    await _rebuild_daily(db, str(current.get("cid") or ""))
    await db.commit()
    fresh = await _get_session_row(db, session_id)
    return _admin_session_dict(fresh) if fresh is not None else None


async def restore_session(db: AsyncSession, session_id: int) -> dict[str, Any] | None:
    """管理员恢复会话：按系统规则重新判定 valid，并清除人工作废标记。"""
    current = await _get_session_row(db, session_id)
    if current is None:
        return None
    valid, flags = is_valid_session(
        current.get("role"), current.get("cid"), current.get("callsign"),
        current.get("durationSeconds"),
    )
    tokens = [t for t in _flag_tokens(current.get("anomalyFlags")) if t not in (MANUAL_VALID, MANUAL_INVALID, OVERLAP_FLAG)]
    if valid:
        tokens.append(MANUAL_VALID)
        invalid_reason = ""
    else:
        for flag in flags:
            if flag not in tokens:
                tokens.append(flag)
        invalid_reason = ",".join(flags)
    await db.execute(
        text(
            "UPDATE `growth_flight_sessions` SET `valid` = :valid, `invalidReason` = :ir, "
            "`anomalyFlags` = :flags, `updatedAt` = NOW(3) WHERE `id` = :id"
        ),
        {
            "valid": 1 if valid else 0,
            "ir": invalid_reason[:255],
            "flags": ",".join(tokens)[:255],
            "id": int(session_id),
        },
    )
    await db.commit()
    cid = str(current.get("cid") or "")
    await _recompute_anomalies_for_cid(db, cid)
    await _rebuild_daily(db, cid)
    await db.commit()
    fresh = await _get_session_row(db, session_id)
    return _admin_session_dict(fresh) if fresh is not None else None


async def list_admin_sessions(
    db: AsyncSession,
    status: str = "all",
    limit: int = 50,
    cid: str = "",
    offset: int = 0,
) -> dict[str, Any]:
    """管理员会话列表：status=all|valid|invalid|anomaly，limit clamp 1..200。"""
    key = str(status or "all").strip().lower()
    if key not in ("all", "valid", "invalid", "anomaly"):
        raise SessionError("status 仅支持 all / valid / invalid / anomaly")
    try:
        lim = max(1, min(int(limit), 200))
    except (TypeError, ValueError):
        lim = 50
    try:
        off = max(0, int(offset))
    except (TypeError, ValueError):
        off = 0
    clauses: list[str] = []
    params: dict[str, Any] = {"lim": lim, "off": off}
    if key == "valid":
        clauses.append("s.`valid` = 1")
    elif key == "invalid":
        clauses.append("s.`valid` = 0")
    elif key == "anomaly":
        clauses.append(
            "(FIND_IN_SET('overlap', s.`anomalyFlags`) > 0 OR s.`anomalyFlags` LIKE '%manual%')"
        )
    cid_text = str(cid or "").strip()
    if cid_text:
        clauses.append("s.`cid` = :cid")
        params["cid"] = cid_text
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    rows = (
        await db.execute(
            text(
                "SELECT s.`id`, s.`sessionId`, s.`cid`, s.`callsign`, s.`role`, s.`seat`, "
                "s.`facility`, s.`gatewayId`, s.`connectedAt`, s.`disconnectedAt`, "
                "s.`durationSeconds`, s.`source`, s.`valid`, s.`invalidReason`, "
                "s.`anomalyFlags`, s.`createdAt`, s.`updatedAt`, u.`username` AS `username` "
                "FROM `growth_flight_sessions` s LEFT JOIN `User` u ON u.`cid` = s.`cid` "
                f"{where} ORDER BY s.`connectedAt` DESC, s.`id` DESC LIMIT :lim OFFSET :off"
            ),
            params,
        )
    ).all()
    items = [_admin_session_dict(r) for r in rows]
    return {"items": items, "count": len(items), "status": key, "limit": lim, "offset": off}


async def _legacy_totals(db: AsyncSession, cid: str) -> dict[str, Any]:
    """旧履历累计（与新版会话 totals 分开返回，不混入新会话统计）。

    优先读取 User.totalPilotTime / totalAtcTime（如库中已存在这两列）；
    基线库没有这两列时，退回既有 profile._online_hours 的 FlightLog 口径：
    ``offlineAt > createdAt`` 的在线秒数按呼号后缀区分管制/飞行，换算为分钟。
    """
    cols: set[str] = set()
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
        cols = {str(r._mapping.get("name") or "") for r in rows}
    except Exception:  # noqa: BLE001
        cols = set()
    if {"totalPilotTime", "totalAtcTime"} <= cols:
        try:
            row = (
                await db.execute(
                    text(
                        "SELECT `totalPilotTime`, `totalAtcTime` FROM `User` "
                        "WHERE `cid` = :cid LIMIT 1"
                    ),
                    {"cid": str(cid)},
                )
            ).first()
            if row is not None:
                m = row._mapping
                pilot_minutes = int(round(float(m.get("totalPilotTime") or 0)))
                atc_minutes = int(round(float(m.get("totalAtcTime") or 0)))
                return {
                    "pilotMinutes": pilot_minutes,
                    "atcMinutes": atc_minutes,
                    "totalMinutes": pilot_minutes + atc_minutes,
                    "source": "user_columns",
                }
        except Exception:  # noqa: BLE001
            pass
    # 兜底：旧 FlightLog 在线时长（与 profile 旧口径一致）。
    flight_seconds = 0.0
    controller_seconds = 0.0
    try:
        rows = (
            await db.execute(
                text(
                    "SELECT `callsign`, `createdAt`, `offlineAt` FROM `FlightLog` "
                    "WHERE `userId` = :cid AND `offlineAt` IS NOT NULL AND `offlineAt` > `createdAt`"
                ),
                {"cid": str(cid)},
            )
        ).all()
        for row in rows:
            m = row._mapping
            created = to_naive_utc(m.get("createdAt"))
            offline = to_naive_utc(m.get("offlineAt"))
            if created is None or offline is None:
                continue
            seconds = (offline - created).total_seconds()
            if seconds <= 0:
                continue
            callsign = str(m.get("callsign") or "").strip().upper()
            if _CONTROLLER_CALLSIGN_RE.search(callsign):
                controller_seconds += seconds
            else:
                flight_seconds += seconds
    except Exception:  # noqa: BLE001 - 旧库/缺列时返回 0，不伪造
        flight_seconds = 0.0
        controller_seconds = 0.0
    pilot_minutes = int(flight_seconds // 60)
    atc_minutes = int(controller_seconds // 60)
    return {
        "pilotMinutes": pilot_minutes,
        "atcMinutes": atc_minutes,
        "totalMinutes": pilot_minutes + atc_minutes,
        "source": "flightlog",
    }


async def get_my_sessions(db: AsyncSession, cid: str, limit: int = 100) -> dict[str, Any]:
    """GET /sessions/me：个人会话明细 + 新统计 totals + 旧累计 legacy（分开展示）。"""
    try:
        lim = max(1, min(int(limit), 200))
    except (TypeError, ValueError):
        lim = 100
    rows = (
        await db.execute(
            text(
                f"SELECT {_SESSION_COLS} FROM `growth_flight_sessions` "
                "WHERE `cid` = :cid ORDER BY `connectedAt` DESC, `id` DESC LIMIT :lim"
            ),
            {"cid": str(cid), "lim": lim},
        )
    ).all()
    sessions = [_my_session_dict(r) for r in rows]
    totals_row = (
        await db.execute(
            text(
                "SELECT COALESCE(SUM(`pilotMinutes`), 0) AS pm, "
                "COALESCE(SUM(`controllerMinutes`), 0) AS cm, "
                "COALESCE(SUM(`flights`), 0) AS fl "
                "FROM `growth_user_stats_daily` WHERE `cid` = :cid"
            ),
            {"cid": str(cid)},
        )
    ).first()
    totals = {
        "pilotMinutes": int(totals_row._mapping["pm"] or 0) if totals_row else 0,
        "controllerMinutes": int(totals_row._mapping["cm"] or 0) if totals_row else 0,
        "flights": int(totals_row._mapping["fl"] or 0) if totals_row else 0,
    }
    legacy = await _legacy_totals(db, str(cid))
    return {"sessions": sessions, "totals": totals, "legacy": legacy}


async def leaderboard(
    db: AsyncSession,
    period: str = "week",
    role: str = "all",
    limit: int = 20,
) -> list[dict[str, Any]]:
    """公开排行榜：仅返回 rank/displayName/callsign/role/minutes/flights。

    不查询、不返回 cid、真实姓名、邮箱、坐标；displayName 取 User.username
    （公开显示名），缺失时回退呼号，绝不回退 cid。
    """
    period_key, role_key, lim = normalize_leaderboard_args(period, role, limit)
    start = period_start(period_key)
    if role_key == "pilot":
        minutes_expr = "SUM(d.`pilotMinutes`)"
        flights_expr = "SUM(d.`flights`)"
        where_filter = "d.`pilotMinutes` > 0"
        cs_role_sql = " AND s.`role` = 'pilot'"
    elif role_key == "controller":
        minutes_expr = "SUM(d.`controllerMinutes`)"
        flights_expr = "0"
        where_filter = "d.`controllerMinutes` > 0"
        cs_role_sql = " AND s.`role` = 'controller'"
    else:
        minutes_expr = "SUM(d.`pilotMinutes` + d.`controllerMinutes`)"
        flights_expr = "SUM(d.`flights`)"
        where_filter = "(d.`pilotMinutes` + d.`controllerMinutes`) > 0"
        cs_role_sql = ""
    callsign_expr = (
        "(SELECT s.`callsign` FROM `growth_flight_sessions` s "
        "WHERE s.`cid` = d.`cid` AND s.`valid` = 1" + cs_role_sql + " "
        "ORDER BY s.`id` DESC LIMIT 1)"
    )
    params: dict[str, Any] = {"lim": lim}
    sql = (
        "SELECT d.`cid` AS `cid`, COALESCE(MAX(u.`username`), '') AS `displayName`, "
        f"{minutes_expr} AS `minutes`, {flights_expr} AS `flights`, "
        f"{callsign_expr} AS `callsign` "
        "FROM `growth_user_stats_daily` d LEFT JOIN `User` u ON u.`cid` = d.`cid` "
        f"WHERE {where_filter}"
    )
    if start is not None:
        sql += " AND d.`statDate` >= :start"
        params["start"] = start
    sql += (
        " GROUP BY d.`cid` HAVING `minutes` > 0 "
        "ORDER BY `minutes` DESC, `flights` DESC, d.`cid` ASC LIMIT :lim"
    )
    rows = (await db.execute(text(sql), params)).all()
    out: list[dict[str, Any]] = []
    for index, row in enumerate(rows):
        m = row._mapping
        callsign = str(m.get("callsign") or "")
        display_name = str(m.get("displayName") or "").strip()
        if not display_name:
            display_name = callsign or "飞行员"
        out.append(
            {
                "rank": index + 1,
                "displayName": display_name,
                "callsign": callsign,
                "role": role_key,
                "minutes": int(m.get("minutes") or 0),
                "flights": int(m.get("flights") or 0),
            }
        )
    return out


async def summary(db: AsyncSession) -> dict[str, Any]:
    """公开概览：活跃会话、有效会话总数、今日 pilot/controller 分钟、近 24h 分钟。"""
    now = utcnow()
    today = now.date()
    cutoff = now - dt.timedelta(hours=24)
    today_row = (
        await db.execute(
            text(
                "SELECT COALESCE(SUM(`pilotMinutes`), 0) AS pm, "
                "COALESCE(SUM(`controllerMinutes`), 0) AS cm, "
                "COALESCE(SUM(`flights`), 0) AS fl "
                "FROM `growth_user_stats_daily` WHERE `statDate` = :today"
            ),
            {"today": today},
        )
    ).first()
    today_pm = int(today_row._mapping["pm"] or 0) if today_row else 0
    today_cm = int(today_row._mapping["cm"] or 0) if today_row else 0
    today_fl = int(today_row._mapping["fl"] or 0) if today_row else 0
    counts = (
        await db.execute(
            text(
                "SELECT COUNT(*) AS total, "
                "COALESCE(SUM(CASE WHEN `valid` = 1 THEN 1 ELSE 0 END), 0) AS valid_count, "
                "COALESCE(SUM(CASE WHEN `disconnectedAt` IS NULL AND `connectedAt` >= :cutoff "
                "THEN 1 ELSE 0 END), 0) AS active_count, "
                "COALESCE(SUM(CASE WHEN `valid` = 1 AND `connectedAt` >= :cutoff "
                "THEN `durationSeconds` ELSE 0 END), 0) AS recent_seconds "
                "FROM `growth_flight_sessions`"
            ),
            {"cutoff": cutoff},
        )
    ).first()
    cm = counts._mapping if counts is not None else {}
    return {
        "activeSessions": int(cm.get("active_count") or 0),
        "totalSessions": int(cm.get("total") or 0),
        "validSessions": int(cm.get("valid_count") or 0),
        "totalMinutes24h": int((int(cm.get("recent_seconds") or 0)) // 60),
        "todayPilotMinutes": today_pm,
        "todayControllerMinutes": today_cm,
        "todayFlights": today_fl,
        "today": {
            "pilotMinutes": today_pm,
            "controllerMinutes": today_cm,
            "flights": today_fl,
        },
    }


__all__ = [
    "VALID_ROLES",
    "MIN_VALID_SECONDS",
    "MAX_INGEST_BATCH",
    "SessionError",
    "DDL",
    "ensure_schema",
    "utcnow",
    "to_naive_utc",
    "session_minutes",
    "overlap_minutes",
    "is_valid_session",
    "merge_intervals",
    "merged_overlap_minutes",
    "detect_overlap_indices",
    "compute_daily",
    "period_start",
    "normalize_leaderboard_args",
    "verify_ingest_token",
    "normalize_ingest_event",
    "ingest_events",
    "sync_from_flightlog",
    "recompute_anomalies",
    "recompute_daily",
    "recompute_all",
    "invalidate_session",
    "restore_session",
    "list_admin_sessions",
    "get_my_sessions",
    "leaderboard",
    "summary",
]
