"""H 模块：开放能力（只读公开 API）、客户端版本发布与 OIDC 细 scope 目录。

设计要点：
- 公开接口不需要登录，**只读**，不包含任何个人信息（PII）；
- 每个公开投影函数都使用白名单字段，绝不把数据库行整行透出；
- 其他并行模块（活动 2.0、会话、信任中心）的表可能尚未初始化：
  公开查询统一走 ``_safe_all``，表不存在 / 查询失败时安全降级为空列表；
- 管理端（/open/admin/releases）需要 ``releases.publish`` capability；
- 客户端版本只有 ``published=1`` 才出现在公开接口，未发布版本即使被直接投影也会被拒绝。
"""
from __future__ import annotations

import datetime as dt
import inspect
import logging
import re
from typing import Any, Iterable, Optional
from urllib.parse import urlsplit

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import TextClause

from app.utils.json_compat import js_iso

log = logging.getLogger("cwfly.open")

RELEASE_CHANNELS: tuple[str, ...] = ("stable", "beta")
RELEASE_PLATFORMS: tuple[str, ...] = ("win", "mac", "linux")
PUBLIC_API_VERSION = "v1"
PUBLIC_API_MOUNT = "/api/public/v1"
MAX_RELEASE_LIMIT = 100
MAX_LEADERBOARD_LIMIT = 100
MAX_EVENT_LIMIT = 100
MAX_ROSTER_LIMIT = 500

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_VERSION_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._+-]{0,63}$")
_CID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,24}$")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


class OpenError(Exception):
    """开放能力业务错误（路由层转成 ``{success:false,message}``）。"""

    def __init__(self, message: str, status_code: int = 400, code: str = "OPEN_ERROR") -> None:
        self.message = message
        self.status_code = int(status_code)
        self.code = code
        super().__init__(message)


# --------------------------------------------------------------------------- #
# 小工具
# --------------------------------------------------------------------------- #
def _utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return js_iso(value)
    if isinstance(value, dt.date):
        return value.strftime("%Y-%m-%d")
    return str(value)


def _int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _clamp(value: Any, low: int, high: int, default: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = default
    return max(low, min(high, number))


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    try:
        return int(value) == 1
    except (TypeError, ValueError):
        return False


def _text_field(
    value: Any,
    field: str,
    *,
    max_len: int,
    required: bool = False,
    default: str = "",
) -> str:
    if value is None:
        if required:
            raise OpenError(f"缺少 {field}", 400, "VALIDATION_ERROR")
        return default
    if not isinstance(value, str):
        raise OpenError(f"{field} 必须是字符串", 400, "VALIDATION_ERROR")
    out = value.strip()
    if required and not out:
        raise OpenError(f"缺少 {field}", 400, "VALIDATION_ERROR")
    if len(out) > max_len:
        raise OpenError(f"{field} 长度不能超过 {max_len}", 400, "VALIDATION_ERROR")
    return out


async def _safe_all(
    db: AsyncSession, statement: str | TextClause, params: Optional[dict[str, Any]] = None
) -> list[dict[str, Any]]:
    """只读查询 + 安全降级：表不存在 / 查询失败时返回 []（不发生 runtime error）。"""
    try:
        clause = statement if isinstance(statement, TextClause) else text(statement)
        rows = (await db.execute(clause, params or {})).all()
        return [dict(row._mapping) for row in rows]
    except Exception as exc:  # noqa: BLE001
        log.warning("[open] 公开查询降级为空: %s: %s", type(exc).__name__, str(exc)[:160])
        try:
            await db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return []


async def _safe_first(
    db: AsyncSession, statement: str | TextClause, params: Optional[dict[str, Any]] = None
) -> Optional[dict[str, Any]]:
    rows = await _safe_all(db, statement, params)
    return rows[0] if rows else None


# --------------------------------------------------------------------------- #
# DDL
# --------------------------------------------------------------------------- #
RELEASES_DDL = (
    "CREATE TABLE IF NOT EXISTS `growth_client_releases` ("
    "`id` BIGINT NOT NULL AUTO_INCREMENT,"
    "`channel` VARCHAR(16) NOT NULL DEFAULT 'stable',"
    "`platform` VARCHAR(16) NOT NULL DEFAULT 'win',"
    "`version` VARCHAR(64) NOT NULL,"
    "`url` VARCHAR(1024) NOT NULL,"
    "`sha256` CHAR(64) NOT NULL,"
    "`signature` VARCHAR(512) NOT NULL DEFAULT '',"
    "`notes` TEXT NOT NULL,"
    "`published` TINYINT(1) NOT NULL DEFAULT 0,"
    "`publishedAt` DATETIME(3) NULL,"
    "`createdAt` DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),"
    "`createdBy` VARCHAR(24) NOT NULL DEFAULT '',"
    "PRIMARY KEY (`id`),"
    "UNIQUE KEY `uq_growth_client_release` (`channel`,`platform`,`version`),"
    "KEY `idx_growth_release_public` (`published`,`channel`,`platform`)"
    ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"
)


async def ensure_schema(db: Optional[AsyncSession] = None) -> None:
    """幂等建表；``db is None`` 时自行打开会话（供 main 聚合调用）。"""
    if db is None:
        from app.db.session import SessionLocal

        async with SessionLocal() as own_db:
            await ensure_schema(own_db)
        return
    try:
        await db.execute(text(RELEASES_DDL))
        await db.commit()
    except Exception:
        await db.rollback()
        raise


# --------------------------------------------------------------------------- #
# 客户端版本：校验 / 投影（纯函数）
# --------------------------------------------------------------------------- #
def _validate_https_url(url: str) -> str:
    if not url:
        raise OpenError("缺少 url", 400, "VALIDATION_ERROR")
    if len(url) > 1024:
        raise OpenError("url 长度不能超过 1024", 400, "VALIDATION_ERROR")
    if _CONTROL_RE.search(url) or any(ch.isspace() for ch in url):
        raise OpenError("url 不能包含空白或控制字符", 400, "VALIDATION_ERROR")
    try:
        parts = urlsplit(url)
        _ = parts.port  # 非法端口会抛 ValueError
    except ValueError:
        raise OpenError("url 格式不正确", 400, "VALIDATION_ERROR") from None
    if parts.scheme.lower() != "https":
        raise OpenError("url 必须使用 https://", 400, "VALIDATION_ERROR")
    if not parts.hostname:
        raise OpenError("url 缺少主机名", 400, "VALIDATION_ERROR")
    if parts.username is not None or parts.password is not None:
        raise OpenError("url 不能包含用户名或密码", 400, "VALIDATION_ERROR")
    if not url.lower().startswith("https://"):
        raise OpenError("url 必须使用 https://", 400, "VALIDATION_ERROR")
    return url


def validate_release_payload(data: Any) -> dict[str, Any]:
    """校验并归一化客户端发布元数据（不信任客户端传入的 published 字段）。

    - channel ∈ stable|beta；platform ∈ win|mac|linux；version 为合法版本串；
    - url 必须是合法 https 地址（不允许 userinfo / 控制字符 / 空白）；
    - sha256 必须是 64 位十六进制（大写会被归一化为小写）；
    - signature / notes 可选，超长拒绝。
    """
    if not isinstance(data, dict):
        raise OpenError("请求体格式不正确", 400, "VALIDATION_ERROR")

    channel = _text_field(data.get("channel"), "channel", max_len=16, required=True).lower()
    if channel not in RELEASE_CHANNELS:
        raise OpenError("channel 仅支持 stable / beta", 400, "VALIDATION_ERROR")

    platform = _text_field(data.get("platform"), "platform", max_len=16, required=True).lower()
    if platform not in RELEASE_PLATFORMS:
        raise OpenError("platform 仅支持 win / mac / linux", 400, "VALIDATION_ERROR")

    version = _text_field(data.get("version"), "version", max_len=64, required=True)
    if not _VERSION_RE.match(version):
        raise OpenError(
            "version 只能包含字母、数字、点、下划线、加号和连字符，且以字母或数字开头",
            400,
            "VALIDATION_ERROR",
        )

    url = _validate_https_url(_text_field(data.get("url"), "url", max_len=1024, required=True))

    sha256 = _text_field(data.get("sha256"), "sha256", max_len=128, required=True).lower()
    if not _SHA256_RE.match(sha256):
        raise OpenError("sha256 必须是 64 位十六进制字符串", 400, "VALIDATION_ERROR")

    signature = _text_field(data.get("signature"), "signature", max_len=512)
    notes = _text_field(data.get("notes"), "notes", max_len=4000)
    if _CONTROL_RE.search(signature):
        raise OpenError("signature 包含非法控制字符", 400, "VALIDATION_ERROR")

    return {
        "channel": channel,
        "platform": platform,
        "version": version,
        "url": url,
        "sha256": sha256,
        "signature": signature,
        "notes": notes,
    }


def validate_release_filters(channel: str = "", platform: str = "") -> tuple[str, str]:
    """校验公开列表筛选参数；空串表示不过滤。"""
    c = str(channel or "").strip().lower()
    p = str(platform or "").strip().lower()
    if c and c not in RELEASE_CHANNELS:
        raise OpenError("channel 仅支持 stable / beta", 400, "VALIDATION_ERROR")
    if p and p not in RELEASE_PLATFORMS:
        raise OpenError("platform 仅支持 win / mac / linux", 400, "VALIDATION_ERROR")
    return c, p


def _is_published(row: dict[str, Any]) -> bool:
    if "published" not in row:
        return False
    value = row.get("published")
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return int(value) == 1
    if isinstance(value, (bytes, bytearray)):
        try:
            return _truthy(value.decode("ascii"))
        except Exception:  # noqa: BLE001
            return False
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true")
    return False


def release_public(row: dict[str, Any]) -> dict[str, Any]:
    """公开版本投影：只含发布字段，且未发布的行直接拒绝（双重保险）。"""
    if not _is_published(row):
        raise OpenError("客户端版本不存在", 404, "NOT_FOUND")
    return {
        "id": _int(row.get("id")),
        "channel": str(row.get("channel") or ""),
        "platform": str(row.get("platform") or ""),
        "version": str(row.get("version") or ""),
        "url": str(row.get("url") or ""),
        "sha256": str(row.get("sha256") or ""),
        "signature": str(row.get("signature") or ""),
        "notes": str(row.get("notes") or ""),
        "publishedAt": _iso(row.get("publishedAt")),
        "createdAt": _iso(row.get("createdAt")),
    }


def project_public_releases(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """公开列表投影：再次过滤 published，确保未发布记录不可能被暴露。"""
    out: list[dict[str, Any]] = []
    for row in rows or []:
        if not isinstance(row, dict) or not _is_published(row):
            continue
        out.append(release_public(row))
    return out


def release_admin_view(row: dict[str, Any]) -> dict[str, Any]:
    """管理端投影（仅 releases.publish 权限可见，含发布状态与创建人）。"""
    return {
        "id": _int(row.get("id")),
        "channel": str(row.get("channel") or ""),
        "platform": str(row.get("platform") or ""),
        "version": str(row.get("version") or ""),
        "url": str(row.get("url") or ""),
        "sha256": str(row.get("sha256") or ""),
        "signature": str(row.get("signature") or ""),
        "notes": str(row.get("notes") or ""),
        "published": _is_published(row),
        "publishedAt": _iso(row.get("publishedAt")),
        "createdAt": _iso(row.get("createdAt")),
        "createdBy": str(row.get("createdBy") or ""),
    }


# --------------------------------------------------------------------------- #
# OIDC 细 scope 目录（纯函数）
# --------------------------------------------------------------------------- #
# scope -> 说明。只描述事实：窄 scope 仅做只读语义登记，不新增敏感 claims。
SCOPE_DESCRIPTIONS: dict[str, dict[str, Any]] = {
    "public:read": {
        "description": "读取公开只读数据（活动、榜单、名录、制度、系统状态、客户端版本）。这些接口本身无需登录；本 scope 不附带任何用户资料或写入权限。",
        "readOnly": True,
        "sensitiveClaims": False,
        "registered": True,
        "enforced": False,
    },
    "logbook:read": {
        "description": "用于读取当前用户本人的飞行 / 管制时长与架次统计（只读，不含他人资料）。当前仅完成 scope 目录登记，不授予写入权限，userinfo 不新增字段。",
        "readOnly": True,
        "sensitiveClaims": False,
        "registered": True,
        "enforced": False,
    },
    "flightplans:read": {
        "description": "用于读取当前用户本人的飞行计划（只读）。当前仅完成 scope 目录登记，不授予写入权限，userinfo 不新增字段。",
        "readOnly": True,
        "sensitiveClaims": False,
        "registered": True,
        "enforced": False,
    },
    "profile": {
        "description": "OIDC userinfo 返回基本资料（用户名、昵称、头像、等级等），沿用既有行为。",
        "readOnly": True,
        "sensitiveClaims": False,
        "registered": True,
        "enforced": True,
    },
    "email": {
        "description": "OIDC userinfo 返回账号绑定邮箱（敏感，需用户单独同意）。",
        "readOnly": True,
        "sensitiveClaims": True,
        "registered": True,
        "enforced": True,
    },
    "qq": {
        "description": "OIDC userinfo 返回账号绑定 QQ 号（敏感，需用户单独同意）。",
        "readOnly": True,
        "sensitiveClaims": True,
        "registered": True,
        "enforced": True,
    },
    "openid": {
        "description": "OIDC userinfo 返回稳定的唯一身份标识（用于关联账号）。",
        "readOnly": True,
        "sensitiveClaims": False,
        "registered": True,
        "enforced": True,
    },
}

# 只读窄 scope：仅注册目录，不改变 token 签发/校验/refresh 主流程。
NARROW_READ_SCOPES: tuple[str, ...] = ("public:read", "logbook:read", "flightplans:read")


def scope_catalog() -> list[dict[str, Any]]:
    """OIDC scope 目录：以当前 ``settings.oauth2_scopes`` 为准并附中文说明。"""
    from app.config import settings
    from app.services import oauth2

    labels = getattr(oauth2, "SCOPE_LABELS", {}) or {}
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for scope in list(settings.oauth2_scopes or []):
        key = str(scope or "").strip()
        if not key or key in seen:
            continue
        seen.add(key)
        meta = SCOPE_DESCRIPTIONS.get(key, {})
        out.append(
            {
                "scope": key,
                "label": str(labels.get(key, key)),
                "description": str(meta.get("description") or labels.get(key, key)),
                "readOnly": bool(meta.get("readOnly", True)),
                "sensitiveClaims": bool(meta.get("sensitiveClaims", False)),
                "registered": bool(meta.get("registered", True)),
                "enforced": bool(meta.get("enforced", False)),
            }
        )
    return out


# --------------------------------------------------------------------------- #
# 公开 API 索引（纯函数）
# --------------------------------------------------------------------------- #
PUBLIC_ENDPOINTS: tuple[dict[str, Any], ...] = (
    {"method": "GET", "path": "/public/v1", "description": "公开 API 索引、版本与 OIDC scope 说明"},
    {"method": "GET", "path": "/public/v1/events", "description": "公开活动列表（非草稿；无报名人信息）", "query": ["limit"]},
    {"method": "GET", "path": "/public/v1/leaderboard", "description": "公开飞行 / 管制时长榜单（仅展示名、呼号、时长与架次）", "query": ["period", "role", "limit"]},
    {"method": "GET", "path": "/public/v1/roster", "description": "公开资质名录（displayName / qualifications / roleLabel）", "query": ["limit"]},
    {"method": "GET", "path": "/public/v1/policies", "description": "已发布制度文档列表（不含全文）", "query": ["category"]},
    {"method": "GET", "path": "/public/v1/policies/{slug}", "description": "已发布制度文档详情（可按 version 指定）", "query": ["version"]},
    {"method": "GET", "path": "/public/v1/changelog", "description": "更新日志", "query": ["limit"]},
    {"method": "GET", "path": "/public/v1/status", "description": "系统状态与最近事件", "query": []},
    {"method": "GET", "path": "/public/v1/releases", "description": "已发布客户端版本（未发布不可见）", "query": ["channel", "platform", "limit"]},
)


def public_endpoints() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for item in PUBLIC_ENDPOINTS:
        items.append(
            {
                **item,
                "fullPath": f"{PUBLIC_API_MOUNT}{item['path'][len('/public/v1'):]}",
                "auth": "none",
                "readOnly": True,
            }
        )
    return items


def api_index() -> dict[str, Any]:
    return {
        "name": "CWFLY Public Read-Only API",
        "version": PUBLIC_API_VERSION,
        "readOnly": True,
        "auth": "none",
        "mountPath": PUBLIC_API_MOUNT,
        "generatedAt": js_iso(_utcnow()),
        "endpoints": public_endpoints(),
        "scopes": scope_catalog(),
        "notes": [
            "所有公开接口均为只读、无需登录，且不返回任何个人信息（PII）。",
            "未发布的客户端版本不会出现在任何公开接口中。",
            "public:read / logbook:read / flightplans:read 为只读窄 scope 目录登记：不附带写入权限，也不在 userinfo 中新增敏感字段。",
            "公开接口不承诺未实现的权限；未列出的端点或 scope 不存在。",
        ],
    }


# --------------------------------------------------------------------------- #
# 公开活动投影（纯函数）
# --------------------------------------------------------------------------- #
_EVENT_PUBLIC_KEYS = ("id", "title", "date", "time", "dep", "arr", "route", "status", "lifecycle", "seats", "seatCount")


def public_event_projection(
    event: dict[str, Any],
    lifecycle: str = "legacy",
    seats: int = 0,
    seat_count: int = 0,
) -> dict[str, Any]:
    """单个活动公开字段白名单：不含报名人 / 发布人 / 备注等内部信息。"""
    return {
        "id": _int(event.get("id")),
        "title": str(event.get("title") or ""),
        "date": str(event.get("date") or ""),
        "time": str(event.get("time") or ""),
        "dep": str(event.get("dep") or ""),
        "arr": str(event.get("arr") or ""),
        "route": str(event.get("route") or ""),
        "status": str(event.get("status") or ""),
        "lifecycle": str(lifecycle or "legacy"),
        "seats": max(0, _int(seats)),
        "seatCount": max(0, _int(seat_count)),
    }


def is_public_lifecycle(lifecycle: str, status: str = "") -> bool:
    """草稿不公开；其余（legacy / 已发布 / 报名 / 进行 / 结束 / 取消）公开。"""
    lc = str(lifecycle or "legacy").strip().lower()
    if lc == "draft":
        return False
    if str(status or "").strip() in ("draft", "Draft", "草稿"):
        return False
    return True


def project_events(
    events: Iterable[dict[str, Any]],
    lifecycles: Optional[dict[int, str]] = None,
    seats: Optional[dict[int, dict[str, int]]] = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """公开活动列表：过滤草稿、裁剪字段、按 limit 截断。"""
    lc_map = lifecycles or {}
    seat_map = seats or {}
    max_items = _clamp(limit, 1, MAX_EVENT_LIMIT, 20)
    out: list[dict[str, Any]] = []
    for event in events or []:
        if not isinstance(event, dict):
            continue
        eid = _int(event.get("id"))
        lifecycle = str(lc_map.get(eid) or "legacy")
        if not is_public_lifecycle(lifecycle, str(event.get("status") or "")):
            continue
        meta = seat_map.get(eid) or {}
        out.append(
            public_event_projection(
                event,
                lifecycle=lifecycle,
                seats=_int(meta.get("seats")),
                seat_count=_int(meta.get("seatCount")),
            )
        )
        if len(out) >= max_items:
            break
    return out


# --------------------------------------------------------------------------- #
# 公开榜单投影（纯函数）
# --------------------------------------------------------------------------- #
_LEADERBOARD_ROLES = ("pilot", "controller", "all")


def _public_display_name(row: dict[str, Any]) -> str:
    """仅允许 displayName / username / callsign 作为展示名，绝不使用 realname。"""
    for key in ("displayName", "username", "callsign"):
        value = row.get(key)
        if value is not None:
            text_value = str(value).strip()
            if text_value:
                return text_value
    return ""


def project_leaderboard(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """榜单公开字段白名单：rank, displayName, callsign, role, minutes, flights。

    输入行中即便带有 cid / realname / email / qq / lat / lon 等字段，也绝不会输出。
    """
    out: list[dict[str, Any]] = []
    for index, row in enumerate(rows or [], start=1):
        if not isinstance(row, dict):
            continue
        rank = _int(row.get("rank"), 0) or index
        display_name = _public_display_name(row)
        role = str(row.get("role") or "").strip().lower()
        if role not in _LEADERBOARD_ROLES:
            role = "pilot"
        minutes = _int(row.get("minutes"), 0)
        if minutes <= 0:
            minutes = _int(row.get("seconds"), 0) // 60
        flights = _int(row.get("flights"), 0)
        callsign = str(row.get("callsign") or "").strip()
        out.append(
            {
                "rank": rank,
                "displayName": display_name,
                "callsign": callsign,
                "role": role,
                "minutes": max(0, minutes),
                "flights": max(0, flights),
            }
        )
    return out


def _period_start(period: str, now: Optional[dt.datetime] = None) -> Optional[dt.datetime]:
    """week=本周一 00:00 UTC；month=本月 1 日 00:00 UTC；all=None。"""
    moment = now or _utcnow()
    if period == "week":
        start = moment - dt.timedelta(days=moment.weekday())
        return start.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "month":
        return moment.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return None


# --------------------------------------------------------------------------- #
# 公开名录投影（纯函数）
# --------------------------------------------------------------------------- #
_ROLE_LABELS: tuple[tuple[str, str], ...] = (
    ("atc.examiner", "考官"),
    ("atc.instructor", "教员"),
    ("atc.mentor", "带教"),
    ("atc.seat.", "管制员"),
    ("atc.trainee", "ATC 学员"),
    ("event.controller", "活动管制员"),
    ("pilot.basic", "飞行员"),
)


def role_label_for(qualifications: Iterable[Any]) -> str:
    """把资格列表归纳成展示用角色标签（不含任何身份信息）。"""
    names: list[str] = []
    for item in qualifications or []:
        if isinstance(item, dict):
            value = str(item.get("qualification") or "").strip()
        else:
            value = str(item or "").strip()
        if value:
            names.append(value)
    labels: list[str] = []
    for key, label in _ROLE_LABELS:
        matched = any(n == key or (key.endswith(".") and n.startswith(key)) for n in names)
        if matched and label not in labels:
            labels.append(label)
    return " / ".join(labels) if labels else "成员"


def project_roster(rows: Iterable[dict[str, Any]], limit: int = 200) -> list[dict[str, Any]]:
    """名录公开投影：只输出 displayName / qualifications / roleLabel。

    输入行中的 cid / realname / email / qq / 坐标等全部忽略。
    """
    max_items = _clamp(limit, 1, MAX_ROSTER_LIMIT, 200)
    grouped: dict[str, dict[str, Any]] = {}
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        display = str(row.get("displayName") or row.get("username") or "").strip()
        qualification = str(row.get("qualification") or "").strip()
        if not display or not qualification:
            continue
        # 内部用 cid 分组（绝不输出），避免同名用户被错误合并。
        key = str(row.get("cid") or row.get("userId") or f"name:{display}")
        bucket = grouped.get(key)
        if bucket is None:
            bucket = {"displayName": display, "qualifications": [], "_seen": set()}
            grouped[key] = bucket
        scope = str(row.get("scope") or "").strip()
        pair = (qualification, scope)
        if pair not in bucket["_seen"]:
            bucket["_seen"].add(pair)
            bucket["qualifications"].append({"qualification": qualification, "scope": scope})
    items: list[dict[str, Any]] = []
    for bucket in grouped.values():
        quals = sorted(bucket["qualifications"], key=lambda x: (x["qualification"], x["scope"]))
        items.append(
            {
                "displayName": bucket["displayName"],
                "qualifications": quals,
                "roleLabel": role_label_for(quals),
            }
        )
    items.sort(key=lambda item: (item["displayName"].casefold(), item["displayName"]))
    return items[:max_items]


# --------------------------------------------------------------------------- #
# 制度 / 更新日志 / 系统状态投影（纯函数）
# --------------------------------------------------------------------------- #
def policy_summary(row: dict[str, Any]) -> dict[str, Any]:
    """制度列表摘要：不包含正文 contentMd。"""
    return {
        "id": _int(row.get("id")),
        "slug": str(row.get("slug") or ""),
        "title": str(row.get("title") or ""),
        "category": str(row.get("category") or ""),
        "version": str(row.get("version") or ""),
        "effectiveAt": _iso(row.get("effectiveAt")),
        "changelog": str(row.get("changelog") or ""),
        "publishedAt": _iso(row.get("publishedAt")),
        "updatedAt": _iso(row.get("updatedAt")),
    }


def policy_detail(row: dict[str, Any]) -> dict[str, Any]:
    data = policy_summary(row)
    data["contentMd"] = str(row.get("contentMd") or "")
    return data


def _published_time_key(row: dict[str, Any]) -> tuple[str, int]:
    stamp = row.get("publishedAt") or row.get("createdAt")
    return (str(_iso(stamp) or ""), _int(row.get("id")))


def latest_policies(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """每个 slug 只保留最新一个已发布版本（按 publishedAt/createdAt + id 取最大）。"""
    latest: dict[str, dict[str, Any]] = {}
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        if str(row.get("status") or "").lower() != "published":
            continue
        slug = str(row.get("slug") or "").strip()
        if not slug:
            continue
        current = latest.get(slug)
        if current is None or _published_time_key(row) > _published_time_key(current):
            latest[slug] = row
    items = [policy_summary(row) for row in latest.values()]
    items.sort(
        key=lambda item: (str(item.get("publishedAt") or item.get("updatedAt") or ""), item["id"]),
        reverse=True,
    )
    return items


def changelog_view(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": _int(row.get("id")),
        "version": str(row.get("version") or ""),
        "title": str(row.get("title") or ""),
        "body": str(row.get("body") or ""),
        "publishedAt": _iso(row.get("publishedAt")),
        "createdAt": _iso(row.get("createdAt")),
    }


def parse_components(raw: Any) -> list[dict[str, Any]]:
    """解析 componentsJson：容忍 JSON 字符串 / 列表 / 字典 / 非法值（降级为 []）。"""
    value = raw
    if isinstance(value, (bytes, bytearray)):
        value = value.decode("utf-8", "replace")
    if isinstance(value, str):
        if not value.strip():
            return []
        try:
            import json

            value = json.loads(value)
        except Exception:  # noqa: BLE001
            return []
    if isinstance(value, dict):
        items: list[dict[str, Any]] = []
        for key, item in value.items():
            if isinstance(item, dict):
                entry = {"name": str(key), **item}
            else:
                entry = {"name": str(key), "status": str(item)}
            items.append(entry)
        return items
    if isinstance(value, list):
        items = []
        for item in value:
            if isinstance(item, dict):
                items.append(item)
            elif item is not None:
                items.append({"name": str(item)})
        return items
    return []


def status_view(row: Optional[dict[str, Any]], incidents: Optional[Iterable[dict[str, Any]]] = None) -> dict[str, Any]:
    incident_items: list[dict[str, Any]] = []
    for item in incidents or []:
        if not isinstance(item, dict):
            continue
        incident_items.append(
            {
                "id": _int(item.get("id")),
                "title": str(item.get("title") or ""),
                "level": str(item.get("level") or ""),
                "status": str(item.get("status") or ""),
                "body": str(item.get("body") or ""),
                "startedAt": _iso(item.get("startedAt")),
                "resolvedAt": _iso(item.get("resolvedAt")),
            }
        )
    if not row:
        return {
            "available": False,
            "level": "unknown",
            "summary": "",
            "components": [],
            "incidents": incident_items,
            "updatedAt": None,
        }
    return {
        "available": True,
        "level": str(row.get("level") or "operational"),
        "summary": str(row.get("summary") or ""),
        "components": parse_components(row.get("componentsJson")),
        "incidents": incident_items,
        "updatedAt": _iso(row.get("updatedAt")),
    }


# --------------------------------------------------------------------------- #
# 客户端版本：DB 操作（管理端）
# --------------------------------------------------------------------------- #
_RELEASE_COLS = (
    "id, channel, platform, version, url, sha256, signature, notes, published, "
    "publishedAt, createdAt, createdBy"
)


async def get_release_admin(db: AsyncSession, release_id: int) -> Optional[dict[str, Any]]:
    row = (
        await db.execute(
            text(f"SELECT {_RELEASE_COLS} FROM `growth_client_releases` WHERE id = :id LIMIT 1"),
            {"id": int(release_id)},
        )
    ).first()
    return dict(row._mapping) if row else None


async def list_releases_admin(db: AsyncSession) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                f"SELECT {_RELEASE_COLS} FROM `growth_client_releases` "
                "ORDER BY id DESC LIMIT 500"
            )
        )
    ).all()
    return [release_admin_view(dict(row._mapping)) for row in rows]


async def create_release(db: AsyncSession, data: Any, created_by: str) -> dict[str, Any]:
    """新建客户端版本：始终以未发布状态写入（published=0，由 publish 端点发布）。"""
    clean = validate_release_payload(data)
    now = _utcnow()
    try:
        result = await db.execute(
            text(
                "INSERT INTO `growth_client_releases` "
                "(channel, platform, version, url, sha256, signature, notes, published, "
                " publishedAt, createdAt, createdBy) "
                "VALUES (:channel, :platform, :version, :url, :sha256, :signature, :notes, 0, "
                " NULL, :now, :by)"
            ),
            {**clean, "now": now, "by": str(created_by or "")[:24]},
        )
        await db.commit()
    except Exception as exc:  # noqa: BLE001
        await db.rollback()
        text_value = str(exc).lower()
        if "duplicate" in text_value or "integrity" in type(exc).__name__.lower():
            raise OpenError("该通道 / 平台 / 版本已存在", 409, "DUPLICATE_RELEASE") from None
        raise
    release_id = int(result.lastrowid or 0)
    row = await get_release_admin(db, release_id)
    if row is None:
        raise OpenError("创建客户端版本失败", 500, "CREATE_FAILED")
    return release_admin_view(row)


async def publish_release(db: AsyncSession, release_id: int) -> dict[str, Any]:
    exists = await get_release_admin(db, release_id)
    if exists is None:
        raise OpenError("客户端版本不存在", 404, "NOT_FOUND")
    now = _utcnow()
    await db.execute(
        text(
            "UPDATE `growth_client_releases` SET published = 1, "
            "publishedAt = COALESCE(publishedAt, :now) WHERE id = :id"
        ),
        {"id": int(release_id), "now": now},
    )
    await db.commit()
    row = await get_release_admin(db, release_id)
    if row is None:
        raise OpenError("客户端版本不存在", 404, "NOT_FOUND")
    return release_admin_view(row)


async def unpublish_release(db: AsyncSession, release_id: int) -> dict[str, Any]:
    exists = await get_release_admin(db, release_id)
    if exists is None:
        raise OpenError("客户端版本不存在", 404, "NOT_FOUND")
    await db.execute(
        text(
            "UPDATE `growth_client_releases` SET published = 0, publishedAt = NULL WHERE id = :id"
        ),
        {"id": int(release_id)},
    )
    await db.commit()
    row = await get_release_admin(db, release_id)
    if row is None:
        raise OpenError("客户端版本不存在", 404, "NOT_FOUND")
    return release_admin_view(row)


async def delete_release(db: AsyncSession, release_id: int) -> bool:
    result = await db.execute(
        text("DELETE FROM `growth_client_releases` WHERE id = :id"), {"id": int(release_id)}
    )
    await db.commit()
    if int(result.rowcount or 0) <= 0:
        raise OpenError("客户端版本不存在", 404, "NOT_FOUND")
    return True


async def list_public_releases(
    db: AsyncSession, channel: str = "", platform: str = "", limit: int = 50
) -> list[dict[str, Any]]:
    """公开版本列表：SQL 层强制 published=1，投影层再过滤一次。"""
    c, p = validate_release_filters(channel, platform)
    lim = _clamp(limit, 1, MAX_RELEASE_LIMIT, 50)
    clauses = ["published = 1"]
    params: dict[str, Any] = {"lim": lim}
    if c:
        clauses.append("channel = :channel")
        params["channel"] = c
    if p:
        clauses.append("platform = :platform")
        params["platform"] = p
    rows = await _safe_all(
        db,
        f"SELECT {_RELEASE_COLS} FROM `growth_client_releases` "
        f"WHERE {' AND '.join(clauses)} ORDER BY COALESCE(publishedAt, createdAt) DESC, id DESC "
        "LIMIT :lim",
        params,
    )
    return project_public_releases(rows)


# --------------------------------------------------------------------------- #
# 公开活动 / 榜单 / 名录 / 制度 / 状态：DB 读取
# --------------------------------------------------------------------------- #
async def public_events(db: AsyncSession, limit: int = 20) -> list[dict[str, Any]]:
    lim = _clamp(limit, 1, MAX_EVENT_LIMIT, 20)
    fetch_limit = min(500, max(lim * 3, 60))
    events = await _safe_all(
        db,
        "SELECT id, title, date, time, dep, arr, route, status FROM `Event` "
        "ORDER BY id DESC LIMIT :lim",
        {"lim": fetch_limit},
    )
    if not events:
        return []
    ids = [int(e["id"]) for e in events if e.get("id") is not None]
    lifecycles: dict[int, str] = {}
    seats: dict[int, dict[str, int]] = {}
    if ids:
        settings_rows = await _safe_all(
            db,
            text(
                "SELECT eventId, lifecycle FROM `growth_event_settings` "
                "WHERE eventId IN :ids"
            ).bindparams(bindparam("ids", expanding=True)),
            {"ids": ids},
        )
        for row in settings_rows:
            if row.get("eventId") is None:
                continue
            lifecycles[int(row["eventId"])] = str(row.get("lifecycle") or "legacy")
        seat_rows = await _safe_all(
            db,
            text(
                "SELECT eventId, COUNT(*) AS seatCount, COALESCE(SUM(capacity), 0) AS seats "
                "FROM `growth_event_seats` WHERE eventId IN :ids GROUP BY eventId"
            ).bindparams(bindparam("ids", expanding=True)),
            {"ids": ids},
        )
        for row in seat_rows:
            if row.get("eventId") is None:
                continue
            seats[int(row["eventId"])] = {
                "seats": _int(row.get("seats")),
                "seatCount": _int(row.get("seatCount")),
            }
    return project_events(events, lifecycles=lifecycles, seats=seats, limit=lim)


async def _leaderboard_via_sessions_module(
    db: AsyncSession, period: str, role: str, limit: int
) -> Optional[list[dict[str, Any]]]:
    """优先复用并行模块 flight_sessions.leaderboard；模块 / 函数不存在时返回 None 降级。"""
    try:
        from app.services import flight_sessions as fs  # lazily import
    except Exception as exc:  # noqa: BLE001
        log.info("[open] flight_sessions 模块暂不可用，使用安全降级: %s", type(exc).__name__)
        return None
    fn = None
    for name in ("leaderboard", "get_leaderboard", "public_leaderboard"):
        candidate = getattr(fs, name, None)
        if callable(candidate):
            fn = candidate
            break
    if fn is None:
        return None
    try:
        wanted = {"db": db, "period": period, "role": role, "limit": limit}
        try:
            sig = inspect.signature(fn)
            kwargs = {k: wanted[k] for k in sig.parameters if k in wanted}
        except (TypeError, ValueError):
            kwargs = {}
        if kwargs:
            result = fn(**kwargs)
        else:
            result = fn(db, period, role, limit)
        if inspect.isawaitable(result):
            result = await result
        if isinstance(result, dict):
            for key in ("rows", "items", "leaderboard", "data"):
                value = result.get(key)
                if isinstance(value, list):
                    result = value
                    break
        if isinstance(result, list):
            return result
        return None
    except Exception as exc:  # noqa: BLE001
        log.warning("[open] flight_sessions.leaderboard 调用失败，降级直查: %s", type(exc).__name__)
        try:
            await db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return None


async def _leaderboard_fallback(
    db: AsyncSession, period: str, role: str, limit: int
) -> list[dict[str, Any]]:
    """安全降级：直接聚合 growth_flight_sessions；表不存在返回 []。"""
    since = _period_start(period)
    clauses = ["s.valid = 1", "s.durationSeconds >= 300"]
    params: dict[str, Any] = {"lim": limit}
    if since is not None:
        clauses.append("s.connectedAt >= :since")
        params["since"] = since
    if role in ("pilot", "controller"):
        clauses.append("s.role = :role")
        params["role"] = role
    rows = await _safe_all(
        db,
        "SELECT s.cid AS cid, COALESCE(u.username, '') AS username, "
        "MAX(s.callsign) AS callsign, s.role AS role, "
        "COALESCE(SUM(s.durationSeconds), 0) AS seconds, COUNT(*) AS flights "
        "FROM `growth_flight_sessions` s LEFT JOIN `User` u ON u.cid = s.cid "
        f"WHERE {' AND '.join(clauses)} "
        "GROUP BY s.cid, s.role, u.username "
        "ORDER BY seconds DESC, flights DESC, s.cid ASC LIMIT :lim",
        params,
    )
    public_rows: list[dict[str, Any]] = []
    for row in rows:
        public_rows.append(
            {
                "displayName": row.get("username") or row.get("callsign") or "",
                "callsign": row.get("callsign") or "",
                "role": row.get("role") or "pilot",
                "minutes": int(round(_int(row.get("seconds")) / 60.0)),
                "flights": _int(row.get("flights")),
            }
        )
    return public_rows


async def public_leaderboard(
    db: AsyncSession, period: str = "week", role: str = "all", limit: int = 20
) -> list[dict[str, Any]]:
    p = str(period or "week").strip().lower()
    r = str(role or "all").strip().lower()
    if p not in ("week", "month", "all"):
        raise OpenError("period 仅支持 week / month / all", 400, "VALIDATION_ERROR")
    if r not in _LEADERBOARD_ROLES:
        raise OpenError("role 仅支持 pilot / controller / all", 400, "VALIDATION_ERROR")
    lim = _clamp(limit, 1, MAX_LEADERBOARD_LIMIT, 20)
    rows = await _leaderboard_via_sessions_module(db, p, r, lim)
    if rows is None:
        rows = await _leaderboard_fallback(db, p, r, lim)
    return project_leaderboard(rows)[:lim]


async def public_roster(db: AsyncSession, limit: int = 200) -> list[dict[str, Any]]:
    lim = _clamp(limit, 1, MAX_ROSTER_LIMIT, 200)
    rows = await _safe_all(
        db,
        "SELECT u.cid AS cid, u.username AS username, q.qualification AS qualification, "
        "q.scope AS scope FROM `growth_qualifications` q "
        "JOIN `User` u ON u.cid = q.cid "
        "WHERE q.status = 'active' AND (q.`expiresAt` IS NULL OR q.`expiresAt` > NOW(3)) "
        "ORDER BY u.username ASC, q.qualification ASC, q.scope ASC",
    )
    return project_roster(rows, limit=lim)


async def list_public_policies(db: AsyncSession, category: str = "") -> list[dict[str, Any]]:
    cat = str(category or "").strip()
    if len(cat) > 64:
        raise OpenError("category 参数过长", 400, "VALIDATION_ERROR")
    params: dict[str, Any] = {}
    where = "status = 'published'"
    if cat:
        where += " AND category = :category"
        params["category"] = cat
    rows = await _safe_all(
        db,
        "SELECT id, slug, title, category, version, effectiveAt, changelog, publishedAt, "
        "createdAt, updatedAt, status FROM `growth_policy_docs` "
        f"WHERE {where} ORDER BY COALESCE(publishedAt, createdAt) DESC, id DESC",
        params,
    )
    return latest_policies(rows)


async def get_public_policy(
    db: AsyncSession, slug: str, version: str = ""
) -> Optional[dict[str, Any]]:
    slug_value = str(slug or "").strip()
    if not slug_value or len(slug_value) > 128:
        raise OpenError("slug 不正确", 400, "VALIDATION_ERROR")
    ver = str(version or "").strip()
    if len(ver) > 64:
        raise OpenError("version 参数过长", 400, "VALIDATION_ERROR")
    if ver:
        row = await _safe_first(
            db,
            "SELECT id, slug, title, category, version, effectiveAt, contentMd, changelog, "
            "publishedAt, createdAt, updatedAt, status FROM `growth_policy_docs` "
            "WHERE slug = :slug AND version = :version AND status = 'published' LIMIT 1",
            {"slug": slug_value, "version": ver},
        )
    else:
        row = await _safe_first(
            db,
            "SELECT id, slug, title, category, version, effectiveAt, contentMd, changelog, "
            "publishedAt, createdAt, updatedAt, status FROM `growth_policy_docs` "
            "WHERE slug = :slug AND status = 'published' "
            "ORDER BY COALESCE(publishedAt, createdAt) DESC, id DESC LIMIT 1",
            {"slug": slug_value},
        )
    if not row or str(row.get("status") or "").lower() != "published":
        return None
    return policy_detail(row)


async def public_changelog(db: AsyncSession, limit: int = 20) -> list[dict[str, Any]]:
    lim = _clamp(limit, 1, 100, 20)
    rows = await _safe_all(
        db,
        "SELECT id, version, title, body, publishedAt, createdAt FROM `growth_changelog` "
        "ORDER BY COALESCE(publishedAt, createdAt) DESC, id DESC LIMIT :lim",
        {"lim": lim},
    )
    return [changelog_view(row) for row in rows]


async def public_status(db: AsyncSession) -> dict[str, Any]:
    row = await _safe_first(
        db,
        "SELECT `level`, `summary`, `componentsJson`, `updatedAt` FROM `growth_system_status` "
        "WHERE id = 1 LIMIT 1",
    )
    incident_rows = await _safe_all(
        db,
        "SELECT id, title, level, status, body, startedAt, resolvedAt FROM `growth_status_incidents` "
        "ORDER BY COALESCE(startedAt, createdAt) DESC, id DESC LIMIT 20",
    )
    return status_view(row, incident_rows)


__all__ = [
    "MAX_EVENT_LIMIT",
    "MAX_LEADERBOARD_LIMIT",
    "MAX_RELEASE_LIMIT",
    "MAX_ROSTER_LIMIT",
    "NARROW_READ_SCOPES",
    "OpenError",
    "PUBLIC_ENDPOINTS",
    "RELEASE_CHANNELS",
    "RELEASE_PLATFORMS",
    "RELEASES_DDL",
    "SCOPE_DESCRIPTIONS",
    "api_index",
    "changelog_view",
    "create_release",
    "delete_release",
    "ensure_schema",
    "get_public_policy",
    "get_release_admin",
    "is_public_lifecycle",
    "latest_policies",
    "list_public_policies",
    "list_public_releases",
    "list_releases_admin",
    "parse_components",
    "policy_detail",
    "policy_summary",
    "project_events",
    "project_leaderboard",
    "project_public_releases",
    "project_roster",
    "public_changelog",
    "public_endpoints",
    "public_event_projection",
    "public_events",
    "public_leaderboard",
    "public_roster",
    "public_status",
    "publish_release",
    "release_admin_view",
    "release_public",
    "role_label_for",
    "scope_catalog",
    "status_view",
    "unpublish_release",
    "validate_release_filters",
    "validate_release_payload",
]
