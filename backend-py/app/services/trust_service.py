"""公共信任层服务（CWFLY-ADOPT-001 G 模块）。

内容：
- 制度文档版本（draft / published / archived；同 slug 发布新版本时旧 published 归档）；
- 更新日志（changelog）、系统状态（单例行）与状态事件；
- 公开名录（只输出 displayName / qualifications / roleLabel，绝不输出 cid/realname/email/qq/坐标）；
- 申诉：提交（同 cid 24h ≤3）、我的申诉、管理员处理（governance.review）。

约定：
- 表统一 `growth_` 前缀，`ensure_schema` 幂等；ensure 只写入默认 operational 状态，不 seed 制度正文。
- 长度/枚举/限流/限流等待/状态校验/名录脱敏投影为纯函数（不依赖 DB），便于单测。
- 时间存 UTC naive `DATETIME(3)`，输出 ISO 字符串；所有 SQL 参数化。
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

log = logging.getLogger("cwfly.trust")

# ---------------------------------------------------------------------------
# 规则常量
# ---------------------------------------------------------------------------
SYSTEM_LEVELS = ("operational", "degraded", "maintenance")
INCIDENT_STATUSES = ("investigating", "identified", "monitoring", "resolved")
INCIDENT_LEVELS = ("info", "minor", "major", "critical", "maintenance", "degraded", "operational")
APPEAL_STATUSES = ("pending", "accepted", "rejected")
APPEAL_DECISIONS = ("accepted", "rejected")
DOC_STATUSES = ("draft", "published", "archived")

APPEAL_WINDOW_SEC = 86400
APPEALS_PER_DAY = 3
APPEAL_REASON_MIN_LEN = 10
APPEAL_REASON_MAX_LEN = 2000
APPEAL_TARGET_MAX_LEN = 200
APPEAL_CATEGORY_MAX_LEN = 32
APPEAL_RESOLUTION_MAX_LEN = 2000

MAX_TITLE_LEN = 191
MAX_CATEGORY_LEN = 64
MAX_VERSION_LEN = 32
MAX_SLUG_LEN = 64
MAX_SUMMARY_LEN = 500
MAX_CHANGELOG_BODY_LEN = 20000
MAX_DOC_BODY_LEN = 200000
MAX_DOC_CHANGELOG_LEN = 5000
MAX_INCIDENT_BODY_LEN = 10000
MAX_COMPONENTS_JSON_LEN = 20000

ROSTER_LIMIT_DEFAULT = 200
ROSTER_LIMIT_MAX = 500

# 仅作为前端筛选项/中文标签参考；校验不强制必须命中（category 允许自由文本）。
APPEAL_CATEGORIES: dict[str, str] = {
    "qualification": "资格与权限",
    "event": "活动与积分",
    "session": "会话与时长",
    "enforcement": "封禁与处罚",
    "other": "其他",
}

# 公开名录 roleLabel 的推导优先级（高 → 低）。
ROLE_LABEL_PRIORITY: tuple[tuple[str, str], ...] = (
    ("atc.examiner", "考官"),
    ("atc.instructor", "教员"),
    ("atc.mentor", "带教"),
    ("atc.seat.CTR", "区域管制员"),
    ("atc.seat.APP", "进近管制员"),
    ("atc.seat.TWR", "塔台管制员"),
    ("atc.seat.DEL", "放行管制员"),
    ("atc.seat.GND", "地面管制员"),
    ("atc.trainee", "ATC 学员"),
    ("event.controller", "活动管制员"),
    ("pilot.basic", "飞行员"),
)
ROLE_LABEL_FALLBACK = "成员"

# ensure 时写入的默认系统状态（不捏造制度正文；不 seed 任何 policy doc / changelog / incident）。
DEFAULT_SYSTEM_STATUS: dict[str, Any] = {
    "level": "operational",
    "summary": "服务运行正常",
    "components": [],
}

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$")


# ---------------------------------------------------------------------------
# 业务异常
# ---------------------------------------------------------------------------
class TrustError(Exception):
    status_code = 400
    code = "TRUST_ERROR"

    def __init__(self, message: str, *, code: Optional[str] = None, extra: Optional[dict[str, Any]] = None):
        super().__init__(message)
        self.message = str(message)
        if code:
            self.code = code
        self.extra: dict[str, Any] = dict(extra or {})


class ValidationError(TrustError):
    status_code = 400
    code = "INVALID_INPUT"


class ForbiddenError(TrustError):
    status_code = 403
    code = "FORBIDDEN"


class NotFoundError(TrustError):
    status_code = 404
    code = "NOT_FOUND"


class ConflictError(TrustError):
    status_code = 409
    code = "CONFLICT"


class RateLimitedError(TrustError):
    status_code = 429
    code = "RATE_LIMITED"


# ---------------------------------------------------------------------------
# 时间 / JSON 工具
# ---------------------------------------------------------------------------
def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


def _as_naive_utc(value: Any) -> Optional[dt.datetime]:
    if isinstance(value, dt.datetime):
        if value.tzinfo is not None:
            return value.astimezone(dt.timezone.utc).replace(tzinfo=None)
        return value
    if isinstance(value, dt.date):
        return dt.datetime(value.year, value.month, value.day)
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


def _to_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def _mapping(row: Any) -> dict[str, Any]:
    if row is None:
        return {}
    if isinstance(row, dict):
        return row
    m = getattr(row, "_mapping", None)
    return dict(m) if m is not None else dict(row)


# ---------------------------------------------------------------------------
# 纯规则：入参校验
# ---------------------------------------------------------------------------
def validate_slug(value: Any) -> str:
    slug = str(value or "").strip().lower()
    if not slug:
        raise ValidationError("请填写文档标识（slug）")
    if len(slug) > MAX_SLUG_LEN or not _SLUG_RE.fullmatch(slug):
        raise ValidationError("slug 只能包含小写字母、数字、点、下划线和连字符（1–64 位）")
    return slug


def validate_version(value: Any) -> str:
    version = str(value or "").strip()
    if not version:
        raise ValidationError("请填写版本号")
    if len(version) > MAX_VERSION_LEN or not _VERSION_RE.fullmatch(version):
        raise ValidationError("版本号只能包含字母、数字、点、下划线和连字符（1–32 位）")
    return version


def validate_doc_payload(payload: Any) -> dict[str, Any]:
    """校验管理端新建/发布制度文档入参。"""
    if not isinstance(payload, dict):
        raise ValidationError("请求体格式不正确")
    slug = validate_slug(payload.get("slug"))
    title = str(payload.get("title") or "").strip()
    if not title:
        raise ValidationError("请填写文档标题")
    if len(title) > MAX_TITLE_LEN:
        raise ValidationError(f"文档标题过长（最多 {MAX_TITLE_LEN} 字）")
    category = str(payload.get("category") or "").strip()
    if not category:
        raise ValidationError("请填写文档分类")
    if len(category) > MAX_CATEGORY_LEN:
        raise ValidationError(f"文档分类过长（最多 {MAX_CATEGORY_LEN} 字）")
    version = validate_version(payload.get("version"))
    effective_raw = payload.get("effectiveAt")
    effective_at: Optional[dt.datetime] = None
    if effective_raw not in (None, ""):
        effective_at = _as_naive_utc(effective_raw)
        if effective_at is None:
            raise ValidationError("effectiveAt 时间格式不正确")
    content_md = payload.get("contentMd")
    if content_md is None:
        content_md = ""
    if not isinstance(content_md, str):
        raise ValidationError("制度正文必须为文本")
    if len(content_md) > MAX_DOC_BODY_LEN:
        raise ValidationError(f"制度正文过长（最多 {MAX_DOC_BODY_LEN} 字）")
    changelog = payload.get("changelog")
    if changelog is None:
        changelog = ""
    if not isinstance(changelog, str):
        raise ValidationError("变更说明必须为文本")
    changelog = changelog.strip()
    if len(changelog) > MAX_DOC_CHANGELOG_LEN:
        raise ValidationError(f"变更说明过长（最多 {MAX_DOC_CHANGELOG_LEN} 字）")
    publish = _to_bool(payload.get("publish"))
    if publish and not content_md.strip():
        raise ValidationError("发布制度文档前请填写正文")
    return {
        "slug": slug,
        "title": title,
        "category": category,
        "version": version,
        "effectiveAt": effective_at,
        "contentMd": content_md,
        "changelog": changelog,
        "publish": publish,
    }


def validate_changelog_payload(payload: Any) -> dict[str, str]:
    if not isinstance(payload, dict):
        raise ValidationError("请求体格式不正确")
    version = validate_version(payload.get("version"))
    title = str(payload.get("title") or "").strip()
    if not title:
        raise ValidationError("请填写更新日志标题")
    if len(title) > MAX_TITLE_LEN:
        raise ValidationError(f"更新日志标题过长（最多 {MAX_TITLE_LEN} 字）")
    body = payload.get("body")
    if body is None:
        body = ""
    if not isinstance(body, str):
        raise ValidationError("更新日志正文必须为文本")
    body = body.strip()
    if not body:
        raise ValidationError("请填写更新日志正文")
    if len(body) > MAX_CHANGELOG_BODY_LEN:
        raise ValidationError(f"更新日志正文过长（最多 {MAX_CHANGELOG_BODY_LEN} 字）")
    return {"version": version, "title": title, "body": body}


def normalize_components(value: Any) -> Any:
    """系统状态组件 JSON 归一化：仅接受数组或对象，并限制大小。"""
    if value is None:
        return None
    if not isinstance(value, (list, dict)):
        raise ValidationError("components 需为数组或对象")
    try:
        dumped = json.dumps(value, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError):
        raise ValidationError("components 无法序列化为 JSON")
    if len(dumped) > MAX_COMPONENTS_JSON_LEN:
        raise ValidationError(f"components 过大（最多 {MAX_COMPONENTS_JSON_LEN} 字符）")
    return value


def validate_status_payload(payload: Any, current_components: Any = None) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValidationError("请求体格式不正确")
    level = str(payload.get("level") or "").strip().lower()
    if level not in SYSTEM_LEVELS:
        raise ValidationError("系统状态级别不合法（operational / degraded / maintenance）")
    summary_raw = payload.get("summary", "")
    if summary_raw is None:
        summary_raw = ""
    if not isinstance(summary_raw, str):
        raise ValidationError("状态摘要必须为文本")
    summary = summary_raw.strip()
    if len(summary) > MAX_SUMMARY_LEN:
        raise ValidationError(f"状态摘要过长（最多 {MAX_SUMMARY_LEN} 字）")
    components = normalize_components(payload.get("components"))
    if components is None:
        components = current_components if current_components is not None else []
    return {"level": level, "summary": summary, "components": components}


def validate_incident_create(payload: Any, now: Optional[dt.datetime] = None) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValidationError("请求体格式不正确")
    title = str(payload.get("title") or "").strip()
    if not title:
        raise ValidationError("请填写事件标题")
    if len(title) > MAX_TITLE_LEN:
        raise ValidationError(f"事件标题过长（最多 {MAX_TITLE_LEN} 字）")
    body = payload.get("body")
    if body is None:
        body = ""
    if not isinstance(body, str):
        raise ValidationError("事件说明必须为文本")
    body = body.strip()
    if not body:
        raise ValidationError("请填写事件说明")
    if len(body) > MAX_INCIDENT_BODY_LEN:
        raise ValidationError(f"事件说明过长（最多 {MAX_INCIDENT_BODY_LEN} 字）")
    level = str(payload.get("level") or "minor").strip().lower()
    if level not in INCIDENT_LEVELS:
        raise ValidationError("事件级别不合法")
    status = str(payload.get("status") or "investigating").strip().lower()
    if status not in INCIDENT_STATUSES:
        raise ValidationError("事件状态不合法（investigating / identified / monitoring / resolved）")
    started_raw = payload.get("startedAt")
    if started_raw in (None, ""):
        started_at = now or utcnow()
    else:
        started_at = _as_naive_utc(started_raw)
        if started_at is None:
            raise ValidationError("startedAt 时间格式不正确")
    return {"title": title, "body": body, "level": level, "status": status, "startedAt": started_at}


def validate_incident_resolve(payload: Any) -> dict[str, str]:
    if payload is None:
        payload = {}
    if not isinstance(payload, dict):
        raise ValidationError("请求体格式不正确")
    body = payload.get("body")
    if body is None:
        body = ""
    if not isinstance(body, str):
        raise ValidationError("处理说明必须为文本")
    body = body.strip()
    if len(body) > MAX_INCIDENT_BODY_LEN:
        raise ValidationError(f"处理说明过长（最多 {MAX_INCIDENT_BODY_LEN} 字）")
    return {"body": body}


def validate_appeal_payload(payload: Any) -> dict[str, str]:
    if not isinstance(payload, dict):
        raise ValidationError("请求体格式不正确")
    category = str(payload.get("category") or "").strip()
    if not category:
        raise ValidationError("请选择申诉类别")
    if len(category) > APPEAL_CATEGORY_MAX_LEN:
        raise ValidationError(f"申诉类别过长（最多 {APPEAL_CATEGORY_MAX_LEN} 字）")
    if any(ord(ch) < 32 for ch in category):
        raise ValidationError("申诉类别包含非法字符")
    target = str(payload.get("target") or "").strip()
    if not target:
        raise ValidationError("请填写申诉对象")
    if len(target) > APPEAL_TARGET_MAX_LEN:
        raise ValidationError(f"申诉对象过长（最多 {APPEAL_TARGET_MAX_LEN} 字）")
    reason = payload.get("reason")
    if reason is None:
        reason = ""
    if not isinstance(reason, str):
        raise ValidationError("申诉理由必须为文本")
    reason = reason.strip()
    if len(reason) < APPEAL_REASON_MIN_LEN or len(reason) > APPEAL_REASON_MAX_LEN:
        raise ValidationError(f"申诉理由需为 {APPEAL_REASON_MIN_LEN}–{APPEAL_REASON_MAX_LEN} 字")
    return {"category": category, "target": target, "reason": reason}


def validate_appeal_decision(payload: Any) -> dict[str, str]:
    if not isinstance(payload, dict):
        raise ValidationError("请求体格式不正确")
    decision = str(payload.get("decision") or "").strip().lower()
    if decision not in APPEAL_DECISIONS:
        raise ValidationError("处理结论必须为 accepted 或 rejected")
    resolution_raw = payload.get("resolution")
    if resolution_raw is None:
        resolution_raw = ""
    if not isinstance(resolution_raw, str):
        raise ValidationError("处理说明必须为文本")
    resolution = resolution_raw.strip()
    if not resolution:
        raise ValidationError("请填写处理说明")
    if len(resolution) > APPEAL_RESOLUTION_MAX_LEN:
        raise ValidationError(f"处理说明过长（最多 {APPEAL_RESOLUTION_MAX_LEN} 字）")
    return {"decision": decision, "resolution": resolution}


def validate_appeal_status_filter(value: Any) -> str:
    """申诉列表 status 过滤：''/'all' → 全部；否则必须为合法状态。"""
    status = str(value or "").strip().lower()
    if status in ("", "all"):
        return ""
    if status not in APPEAL_STATUSES:
        raise ValidationError("申诉状态筛选不合法（pending / accepted / rejected）")
    return status


def validate_doc_status_filter(value: Any) -> str:
    status = str(value or "").strip().lower()
    if status in ("", "all"):
        return ""
    if status not in DOC_STATUSES:
        raise ValidationError("文档状态筛选不合法（draft / published / archived）")
    return status


# ---------------------------------------------------------------------------
# 纯规则：状态迁移与申诉限流
# ---------------------------------------------------------------------------
def can_resolve_appeal(status: Any) -> bool:
    """只有 pending 申诉可被接受/拒绝；已处理不可重复处理。"""
    return str(status or "").strip().lower() == "pending"


def can_resolve_incident(status: Any) -> bool:
    """未恢复的事件才可 resolve；已 resolved 返回 False。"""
    value = str(status or "").strip().lower()
    return value in INCIDENT_STATUSES and value != "resolved"


def is_self_appeal(appeal_cid: Any, reviewer_cid: Any) -> bool:
    """同一 cid 的申诉不得由本人处理（回避）。"""
    a = str(appeal_cid or "").strip()
    b = str(reviewer_cid or "").strip()
    return bool(a) and a == b


def _recent_times(created_times: Iterable[Any], now: Any, window_seconds: int) -> list[dt.datetime]:
    current = _as_naive_utc(now)
    if current is None:
        return []
    window = max(1, int(window_seconds))
    recent: list[dt.datetime] = []
    for raw in created_times or []:
        created = _as_naive_utc(raw)
        if created is None:
            continue
        delta = (current - created).total_seconds()
        if 0 <= delta < window:
            recent.append(created)
    recent.sort()
    return recent


def count_recent_appeals(
    created_times: Iterable[Any], now: Any, window_seconds: int = APPEAL_WINDOW_SEC
) -> int:
    """统计 [now-24h, now] 内申诉次数。"""
    return len(_recent_times(created_times, now, window_seconds))


def appeal_rate_limited(
    created_times: Iterable[Any],
    now: Any,
    limit: int = APPEALS_PER_DAY,
    window_seconds: int = APPEAL_WINDOW_SEC,
) -> bool:
    return count_recent_appeals(created_times, now, window_seconds) >= int(limit)


def appeal_retry_after_seconds(
    created_times: Iterable[Any],
    now: Any,
    limit: int = APPEALS_PER_DAY,
    window_seconds: int = APPEAL_WINDOW_SEC,
) -> int:
    """限流时距可再次提交的秒数；未限流返回 0。"""
    current = _as_naive_utc(now)
    if current is None:
        return 0
    recent = _recent_times(created_times, current, window_seconds)
    if len(recent) < int(limit):
        return 0
    idx = len(recent) - int(limit)
    unblock_at = recent[idx] + dt.timedelta(seconds=int(window_seconds))
    wait = math.ceil((unblock_at - current).total_seconds())
    return max(1, int(wait))


# ---------------------------------------------------------------------------
# 纯规则：公开投影（脱敏）
# ---------------------------------------------------------------------------
def role_label(qualifications: Any) -> str:
    """按资格推导公开角色标签（最高优先：考官 > 教员 > 带教 > 席位 > ...）。"""
    names: set[str] = set()
    for q in qualifications or []:
        if isinstance(q, str):
            names.add(q)
        elif isinstance(q, dict):
            names.add(str(q.get("qualification") or ""))
        else:
            names.add(str(getattr(q, "qualification", "") or ""))
    for key, label in ROLE_LABEL_PRIORITY:
        if key in names:
            return label
    return ROLE_LABEL_FALLBACK


def project_roster(rows: Iterable[Any], limit: int = ROSTER_LIMIT_DEFAULT) -> list[dict[str, Any]]:
    """把资格行投影为公开名录：仅 displayName / qualifications / roleLabel。

    输入行可含 cid、realname、email、qq、坐标等任意字段，全部丢弃，绝不进入输出。
    同一用户多资格合并；按首次出现顺序输出；limit clamp 到 1..500。
    """
    try:
        lim = int(limit)
    except (TypeError, ValueError):
        lim = ROSTER_LIMIT_DEFAULT
    lim = max(1, min(lim, ROSTER_LIMIT_MAX))

    groups: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for row in rows or []:
        m = _mapping(row)
        cid = str(m.get("cid") or "").strip()
        qualification = str(m.get("qualification") or "").strip()
        if not cid or not qualification:
            continue
        username = str(m.get("username") or "").strip()
        callsign = str(m.get("callsign") or "").strip()
        name = username or callsign or "未命名成员"
        if cid not in groups:
            groups[cid] = {"displayName": name, "qualifications": [], "seen": set()}
            order.append(cid)
        group = groups[cid]
        if group["displayName"] == "未命名成员" and name != "未命名成员":
            group["displayName"] = name
        scope = str(m.get("scope") or "").strip()
        key = (qualification, scope)
        if key not in group["seen"]:
            group["seen"].add(key)
            group["qualifications"].append({"qualification": qualification, "scope": scope})

    out: list[dict[str, Any]] = []
    for cid in order:
        group = groups[cid]
        out.append(
            {
                "displayName": group["displayName"],
                "qualifications": group["qualifications"],
                "roleLabel": role_label(group["qualifications"]),
            }
        )
        if len(out) >= lim:
            break
    return out


def excerpt_markdown(md: Any, limit: int = 120) -> str:
    """从 Markdown 正文提取纯文本摘要（列表接口不返回全文）。"""
    text_value = str(md or "")
    try:
        limit_int = max(10, int(limit))
    except (TypeError, ValueError):
        limit_int = 120
    # 去掉代码块 / 图片 / 链接 URL / 标记符号
    text_value = re.sub(r"```.*?```", " ", text_value, flags=re.DOTALL)
    text_value = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text_value)
    text_value = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text_value)
    text_value = re.sub(r"`{1,3}", "", text_value)
    text_value = re.sub(r"^\s{0,3}#{1,6}\s*", "", text_value, flags=re.MULTILINE)
    text_value = re.sub(r"^\s{0,3}>\s?", "", text_value, flags=re.MULTILINE)
    text_value = re.sub(r"^\s*[-*+]\s+", "", text_value, flags=re.MULTILINE)
    text_value = re.sub(r"[*_~|]", "", text_value)
    text_value = re.sub(r"\s+", " ", text_value).strip()
    if len(text_value) > limit_int:
        text_value = text_value[:limit_int].rstrip() + "…"
    return text_value


def doc_public_summary(row: Any) -> dict[str, Any]:
    """公开文档列表摘要：不含 contentMd 全文。"""
    m = _mapping(row)
    return {
        "id": int(m.get("id") or 0),
        "slug": str(m.get("slug") or ""),
        "title": str(m.get("title") or ""),
        "category": str(m.get("category") or ""),
        "version": str(m.get("version") or ""),
        "effectiveAt": to_iso(m.get("effectiveAt")),
        "publishedAt": to_iso(m.get("publishedAt")),
        "updatedAt": to_iso(m.get("updatedAt")),
        "changelog": str(m.get("changelog") or ""),
        "excerpt": excerpt_markdown(m.get("contentMd") or ""),
    }


def doc_public_detail(row: Any) -> dict[str, Any]:
    m = _mapping(row)
    return {
        "id": int(m.get("id") or 0),
        "slug": str(m.get("slug") or ""),
        "title": str(m.get("title") or ""),
        "category": str(m.get("category") or ""),
        "version": str(m.get("version") or ""),
        "status": str(m.get("status") or ""),
        "effectiveAt": to_iso(m.get("effectiveAt")),
        "contentMd": str(m.get("contentMd") or ""),
        "changelog": str(m.get("changelog") or ""),
        "publishedAt": to_iso(m.get("publishedAt")),
        "updatedAt": to_iso(m.get("updatedAt")),
    }


def doc_admin_view(row: Any) -> dict[str, Any]:
    data = doc_public_detail(row)
    m = _mapping(row)
    data["updatedBy"] = str(m.get("updatedBy") or "")
    data["createdAt"] = to_iso(m.get("createdAt"))
    return data


def incident_view(row: Any) -> dict[str, Any]:
    m = _mapping(row)
    return {
        "id": int(m.get("id") or 0),
        "title": str(m.get("title") or ""),
        "level": str(m.get("level") or ""),
        "status": str(m.get("status") or ""),
        "body": str(m.get("body") or ""),
        "startedAt": to_iso(m.get("startedAt")),
        "resolvedAt": to_iso(m.get("resolvedAt")),
        "createdAt": to_iso(m.get("createdAt")),
    }


def appeal_view(row: Any, *, admin: bool = False) -> dict[str, Any]:
    m = _mapping(row)
    data: dict[str, Any] = {
        "id": int(m.get("id") or 0),
        "category": str(m.get("category") or ""),
        "target": str(m.get("target") or ""),
        "reason": str(m.get("reason") or ""),
        "status": str(m.get("status") or "pending"),
        "resolution": str(m.get("resolution") or ""),
        "reviewedBy": str(m.get("reviewedBy") or ""),
        "createdAt": to_iso(m.get("createdAt")),
        "reviewedAt": to_iso(m.get("reviewedAt")),
    }
    if admin:
        data["cid"] = str(m.get("cid") or "")
        data["username"] = str(m.get("username") or "")
    return data


# ---------------------------------------------------------------------------
# DDL 与 seed
# ---------------------------------------------------------------------------
SCHEMA_STATEMENTS: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS `growth_policy_docs` ("
    "`id` BIGINT NOT NULL AUTO_INCREMENT,"
    "`slug` VARCHAR(64) NOT NULL,"
    "`title` VARCHAR(191) NOT NULL,"
    "`category` VARCHAR(64) NOT NULL DEFAULT '',"
    "`version` VARCHAR(32) NOT NULL,"
    "`status` VARCHAR(16) NOT NULL DEFAULT 'draft',"
    "`effectiveAt` DATETIME(3) NULL,"
    "`contentMd` LONGTEXT NOT NULL,"
    "`changelog` TEXT NULL,"
    "`updatedBy` VARCHAR(24) NOT NULL DEFAULT '',"
    "`publishedAt` DATETIME(3) NULL,"
    "`createdAt` DATETIME(3) NOT NULL,"
    "`updatedAt` DATETIME(3) NOT NULL,"
    "PRIMARY KEY (`id`),"
    "UNIQUE KEY `uq_growth_policy_docs_slug_version` (`slug`,`version`),"
    "KEY `idx_growth_policy_docs_slug_status` (`slug`,`status`),"
    "KEY `idx_growth_policy_docs_status_category` (`status`,`category`)"
    ") DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci",
    "CREATE TABLE IF NOT EXISTS `growth_changelog` ("
    "`id` BIGINT NOT NULL AUTO_INCREMENT,"
    "`version` VARCHAR(32) NOT NULL,"
    "`title` VARCHAR(191) NOT NULL,"
    "`body` LONGTEXT NOT NULL,"
    "`publishedAt` DATETIME(3) NOT NULL,"
    "`publishedBy` VARCHAR(24) NOT NULL DEFAULT '',"
    "`createdAt` DATETIME(3) NOT NULL,"
    "PRIMARY KEY (`id`),"
    "KEY `idx_growth_changelog_published` (`publishedAt`)"
    ") DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci",
    "CREATE TABLE IF NOT EXISTS `growth_system_status` ("
    "`id` TINYINT NOT NULL DEFAULT 1,"
    "`level` VARCHAR(16) NOT NULL DEFAULT 'operational',"
    "`summary` VARCHAR(512) NOT NULL DEFAULT '',"
    "`componentsJson` LONGTEXT NOT NULL,"
    "`updatedBy` VARCHAR(24) NOT NULL DEFAULT '',"
    "`updatedAt` DATETIME(3) NOT NULL,"
    "PRIMARY KEY (`id`)"
    ") DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci",
    "CREATE TABLE IF NOT EXISTS `growth_status_incidents` ("
    "`id` BIGINT NOT NULL AUTO_INCREMENT,"
    "`title` VARCHAR(191) NOT NULL,"
    "`level` VARCHAR(16) NOT NULL DEFAULT 'minor',"
    "`status` VARCHAR(16) NOT NULL DEFAULT 'investigating',"
    "`body` LONGTEXT NOT NULL,"
    "`startedAt` DATETIME(3) NOT NULL,"
    "`resolvedAt` DATETIME(3) NULL,"
    "`createdBy` VARCHAR(24) NOT NULL DEFAULT '',"
    "`createdAt` DATETIME(3) NOT NULL,"
    "PRIMARY KEY (`id`),"
    "KEY `idx_growth_status_incidents_started` (`startedAt`),"
    "KEY `idx_growth_status_incidents_status` (`status`)"
    ") DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci",
    "CREATE TABLE IF NOT EXISTS `growth_appeals` ("
    "`id` BIGINT NOT NULL AUTO_INCREMENT,"
    "`cid` VARCHAR(24) NOT NULL,"
    "`category` VARCHAR(32) NOT NULL,"
    "`target` VARCHAR(255) NOT NULL,"
    "`reason` TEXT NOT NULL,"
    "`status` VARCHAR(16) NOT NULL DEFAULT 'pending',"
    "`resolution` TEXT NULL,"
    "`reviewedBy` VARCHAR(24) NULL,"
    "`createdAt` DATETIME(3) NOT NULL,"
    "`reviewedAt` DATETIME(3) NULL,"
    "PRIMARY KEY (`id`),"
    "KEY `idx_growth_appeals_cid_created` (`cid`,`createdAt`),"
    "KEY `idx_growth_appeals_status_created` (`status`,`createdAt`)"
    ") DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci",
)

SCHEMA_TABLES: tuple[str, ...] = (
    "growth_policy_docs",
    "growth_changelog",
    "growth_system_status",
    "growth_status_incidents",
    "growth_appeals",
)

# 默认系统状态 seed：只写 growth_system_status id=1；绝不 seed 制度正文/日志/事件。
STATUS_SEED_SQL = (
    "INSERT INTO `growth_system_status` (id, level, summary, `componentsJson`, `updatedBy`, `updatedAt`) "
    "VALUES (1, 'operational', :summary, '[]', 'system', :now) "
    "ON DUPLICATE KEY UPDATE id = id"
)

_schema_ready = False
_qual_ready = False


def reset_schema_cache() -> None:
    """测试/重连辅助：清除进程内建表缓存（不改数据库）。"""
    global _schema_ready, _qual_ready
    _schema_ready = False
    _qual_ready = False


def _own_session() -> AsyncSession:
    from app.db.session import SessionLocal

    return SessionLocal()


async def ensure_schema(db: Optional[AsyncSession] = None) -> None:
    """幂等建表 + 写入默认 operational 状态（不 seed 任何制度正文）。"""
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
        await db.execute(text(STATUS_SEED_SQL), {"summary": DEFAULT_SYSTEM_STATUS["summary"], "now": utcnow()})
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    _schema_ready = True


async def _ensure_qualifications(db: AsyncSession) -> None:
    """保证 growth_qualifications 已存在（由 access_engine 拥有）；仅首次执行。"""
    global _qual_ready
    if _qual_ready:
        return
    from app.services import access_engine

    await access_engine.ensure_schema(db)
    _qual_ready = True


# ---------------------------------------------------------------------------
# 公开读取：制度文档 / 更新日志 / 状态 / 名录
# ---------------------------------------------------------------------------
async def list_public_docs(db: AsyncSession, category: str = "", limit: int = 100) -> list[dict[str, Any]]:
    await ensure_schema(db)
    try:
        lim = max(1, min(int(limit), 200))
    except (TypeError, ValueError):
        lim = 100
    cat = str(category or "").strip()
    sql = (
        "SELECT d.id, d.slug, d.title, d.category, d.version, d.`effectiveAt`, d.`contentMd`, "
        "d.changelog, d.`publishedAt`, d.`updatedAt` "
        "FROM `growth_policy_docs` d "
        "JOIN (SELECT slug, MAX(id) AS maxId FROM `growth_policy_docs` "
        "      WHERE status = 'published' GROUP BY slug) t ON t.maxId = d.id "
        "WHERE d.status = 'published'"
    )
    params: dict[str, Any] = {"lim": lim}
    if cat:
        sql += " AND d.category = :cat"
        params["cat"] = cat
    sql += " ORDER BY COALESCE(d.`effectiveAt`, d.`publishedAt`, d.`updatedAt`) DESC, d.id DESC LIMIT :lim"
    rows = (await db.execute(text(sql), params)).all()
    return [doc_public_summary(r) for r in rows]


async def get_public_doc(db: AsyncSession, slug: str, version: str = "") -> Optional[dict[str, Any]]:
    await ensure_schema(db)
    clean_slug = str(slug or "").strip().lower()
    if not clean_slug:
        return None
    sql = (
        "SELECT id, slug, title, category, version, status, `effectiveAt`, `contentMd`, changelog, "
        "`publishedAt`, `updatedAt` FROM `growth_policy_docs` WHERE slug = :slug AND status = 'published'"
    )
    params: dict[str, Any] = {"slug": clean_slug}
    if str(version or "").strip():
        sql += " AND version = :version"
        params["version"] = str(version).strip()
    sql += " ORDER BY `publishedAt` DESC, id DESC LIMIT 1"
    row = (await db.execute(text(sql), params)).first()
    return doc_public_detail(row) if row else None


async def list_public_changelog(db: AsyncSession, limit: int = 20) -> list[dict[str, Any]]:
    await ensure_schema(db)
    try:
        lim = max(1, min(int(limit), 100))
    except (TypeError, ValueError):
        lim = 20
    rows = (
        await db.execute(
            text(
                "SELECT id, `version`, title, body, `publishedAt` FROM `growth_changelog` "
                "ORDER BY `publishedAt` DESC, id DESC LIMIT :lim"
            ),
            {"lim": lim},
        )
    ).all()
    out: list[dict[str, Any]] = []
    for r in rows:
        m = r._mapping
        out.append(
            {
                "id": int(m.get("id") or 0),
                "version": str(m.get("version") or ""),
                "title": str(m.get("title") or ""),
                "body": str(m.get("body") or ""),
                "publishedAt": to_iso(m.get("publishedAt")),
            }
        )
    return out


async def _load_status_row(db: AsyncSession) -> Optional[dict[str, Any]]:
    row = (
        await db.execute(
            text(
                "SELECT id, level, summary, `componentsJson`, `updatedBy`, `updatedAt` "
                "FROM `growth_system_status` WHERE id = 1 LIMIT 1"
            )
        )
    ).first()
    if row is None:
        return None
    m = row._mapping
    try:
        components = json.loads(m.get("componentsJson") or "[]")
    except (ValueError, TypeError):
        components = []
    if not isinstance(components, (list, dict)):
        components = []
    return {
        "id": 1,
        "level": str(m.get("level") or "operational"),
        "summary": str(m.get("summary") or ""),
        "components": components,
        "updatedBy": str(m.get("updatedBy") or ""),
        "updatedAt": m.get("updatedAt"),
    }


async def get_public_status(db: AsyncSession) -> dict[str, Any]:
    await ensure_schema(db)
    status_row = await _load_status_row(db)
    if status_row is None:
        status_row = {
            "level": DEFAULT_SYSTEM_STATUS["level"],
            "summary": DEFAULT_SYSTEM_STATUS["summary"],
            "components": list(DEFAULT_SYSTEM_STATUS["components"]),
            "updatedAt": None,
        }
    incident_rows = (
        await db.execute(
            text(
                "SELECT id, title, level, status, body, `startedAt`, `resolvedAt`, `createdAt` "
                "FROM `growth_status_incidents` ORDER BY `startedAt` DESC, id DESC LIMIT 20"
            )
        )
    ).all()
    return {
        "level": status_row["level"],
        "summary": status_row["summary"],
        "components": status_row["components"],
        "updatedAt": to_iso(status_row.get("updatedAt")),
        "incidents": [incident_view(r) for r in incident_rows],
    }


async def get_public_roster(db: AsyncSession, limit: int = ROSTER_LIMIT_DEFAULT) -> list[dict[str, Any]]:
    await ensure_schema(db)
    await _ensure_qualifications(db)
    try:
        lim = max(1, min(int(limit), ROSTER_LIMIT_MAX))
    except (TypeError, ValueError):
        lim = ROSTER_LIMIT_DEFAULT
    now = utcnow()
    rows = (
        await db.execute(
            text(
                "SELECT q.cid, q.qualification, q.scope, u.username "
                "FROM `growth_qualifications` q JOIN `User` u ON u.cid = q.cid "
                "WHERE q.status = 'active' AND (q.`expiresAt` IS NULL OR q.`expiresAt` > :now) "
                "ORDER BY u.username ASC, q.qualification ASC, q.scope ASC LIMIT 5000"
            ),
            {"now": now},
        )
    ).all()
    return project_roster(rows, limit=lim)


# ---------------------------------------------------------------------------
# 管理端：制度文档 / 更新日志 / 系统状态 / 事件
# ---------------------------------------------------------------------------
async def admin_list_docs(
    db: AsyncSession, status: str = "", slug: str = "", limit: int = 50
) -> list[dict[str, Any]]:
    status_filter = validate_doc_status_filter(status)
    await ensure_schema(db)
    try:
        lim = max(1, min(int(limit), 200))
    except (TypeError, ValueError):
        lim = 50
    sql = (
        "SELECT id, slug, title, category, version, status, `effectiveAt`, `contentMd`, changelog, "
        "`updatedBy`, `publishedAt`, `createdAt`, `updatedAt` FROM `growth_policy_docs` WHERE 1 = 1"
    )
    params: dict[str, Any] = {"lim": lim}
    if status_filter:
        sql += " AND status = :status"
        params["status"] = status_filter
    slug_filter = str(slug or "").strip().lower()
    if slug_filter:
        sql += " AND slug = :slug"
        params["slug"] = slug_filter
    sql += " ORDER BY `updatedAt` DESC, id DESC LIMIT :lim"
    rows = (await db.execute(text(sql), params)).all()
    return [doc_admin_view(r) for r in rows]


async def _get_admin_doc(db: AsyncSession, doc_id: int) -> Optional[dict[str, Any]]:
    row = (
        await db.execute(
            text(
                "SELECT id, slug, title, category, version, status, `effectiveAt`, `contentMd`, changelog, "
                "`updatedBy`, `publishedAt`, `createdAt`, `updatedAt` FROM `growth_policy_docs` WHERE id = :id LIMIT 1"
            ),
            {"id": int(doc_id)},
        )
    ).first()
    return doc_admin_view(row) if row else None


async def admin_create_doc(db: AsyncSession, payload: Any, operator: str) -> dict[str, Any]:
    data = validate_doc_payload(payload)
    await ensure_schema(db)
    existing = (
        await db.execute(
            text("SELECT id FROM `growth_policy_docs` WHERE slug = :slug AND `version` = :v LIMIT 1"),
            {"slug": data["slug"], "v": data["version"]},
        )
    ).first()
    if existing is not None:
        raise ConflictError("该文档版本已存在", code="DOC_VERSION_EXISTS")
    now = utcnow()
    publish = bool(data["publish"])
    effective_at = data["effectiveAt"] or (now if publish else None)
    try:
        if publish:
            # 同 slug 旧 published 归档（版本化：只保留一个最新 published）
            await db.execute(
                text(
                    "UPDATE `growth_policy_docs` SET status = 'archived', `updatedAt` = :now "
                    "WHERE slug = :slug AND status = 'published'"
                ),
                {"now": now, "slug": data["slug"]},
            )
        result = await db.execute(
            text(
                "INSERT INTO `growth_policy_docs` "
                "(slug, title, category, `version`, status, `effectiveAt`, `contentMd`, changelog, "
                "`updatedBy`, `publishedAt`, `createdAt`, `updatedAt`) "
                "VALUES (:slug, :title, :category, :version, :status, :effectiveAt, :contentMd, :changelog, "
                ":by, :publishedAt, :now, :now)"
            ),
            {
                "slug": data["slug"],
                "title": data["title"],
                "category": data["category"],
                "version": data["version"],
                "status": "published" if publish else "draft",
                "effectiveAt": effective_at,
                "contentMd": data["contentMd"],
                "changelog": data["changelog"],
                "by": str(operator or "")[:24],
                "publishedAt": now if publish else None,
                "now": now,
            },
        )
        doc_id = int(result.lastrowid or 0)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise ConflictError("该文档版本已存在", code="DOC_VERSION_EXISTS")
    except Exception:
        await db.rollback()
        raise
    try:
        from app.services.audit_log import write as audit_write

        await audit_write(
            db,
            "发布制度文档" if publish else "保存制度文档草稿",
            f"{data['slug']}@{data['version']} title={data['title']}",
            operator,
            category="content",
            target_type="policy_doc",
            target_id=str(doc_id),
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("[trust] 审计写入失败: %s", exc)
    doc = await _get_admin_doc(db, doc_id)
    return doc or {}


async def admin_create_changelog(db: AsyncSession, payload: Any, operator: str) -> dict[str, Any]:
    data = validate_changelog_payload(payload)
    await ensure_schema(db)
    now = utcnow()
    try:
        result = await db.execute(
            text(
                "INSERT INTO `growth_changelog` (`version`, title, body, `publishedAt`, `publishedBy`, `createdAt`) "
                "VALUES (:version, :title, :body, :now, :by, :now)"
            ),
            {
                "version": data["version"],
                "title": data["title"],
                "body": data["body"],
                "now": now,
                "by": str(operator or "")[:24],
            },
        )
        changelog_id = int(result.lastrowid or 0)
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    try:
        from app.services.audit_log import write as audit_write

        await audit_write(
            db,
            "发布更新日志",
            f"{data['version']} {data['title']}",
            operator,
            category="content",
            target_type="changelog",
            target_id=str(changelog_id),
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("[trust] 审计写入失败: %s", exc)
    return {
        "id": changelog_id,
        "version": data["version"],
        "title": data["title"],
        "body": data["body"],
        "publishedAt": to_iso(now),
        "publishedBy": str(operator or ""),
        "createdAt": to_iso(now),
    }


async def admin_update_status(db: AsyncSession, payload: Any, operator: str) -> dict[str, Any]:
    # 先做纯校验（level/summary/components 类型），避免非法入参触发 DB 访问。
    data = validate_status_payload(payload, [])
    await ensure_schema(db)
    if not isinstance(payload, dict) or payload.get("components") is None:
        current = await _load_status_row(db)
        if current is not None:
            data["components"] = current["components"]
    now = utcnow()
    try:
        await db.execute(
            text(
                "INSERT INTO `growth_system_status` (id, level, summary, `componentsJson`, `updatedBy`, `updatedAt`) "
                "VALUES (1, :level, :summary, :components, :by, :now) "
                "ON DUPLICATE KEY UPDATE level = VALUES(level), summary = VALUES(summary), "
                "`componentsJson` = VALUES(`componentsJson`), `updatedBy` = VALUES(`updatedBy`), "
                "`updatedAt` = VALUES(`updatedAt`)"
            ),
            {
                "level": data["level"],
                "summary": data["summary"],
                "components": json.dumps(data["components"], ensure_ascii=False),
                "by": str(operator or "")[:24],
                "now": now,
            },
        )
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    try:
        from app.services.audit_log import write as audit_write

        await audit_write(
            db,
            "更新系统状态",
            f"level={data['level']} summary={data['summary']}",
            operator,
            category="system",
            target_type="system_status",
            target_id="1",
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("[trust] 审计写入失败: %s", exc)
    return {
        "level": data["level"],
        "summary": data["summary"],
        "components": data["components"],
        "updatedAt": to_iso(now),
    }


async def _get_incident(db: AsyncSession, incident_id: int) -> Optional[dict[str, Any]]:
    row = (
        await db.execute(
            text(
                "SELECT id, title, level, status, body, `startedAt`, `resolvedAt`, `createdAt` "
                "FROM `growth_status_incidents` WHERE id = :id LIMIT 1"
            ),
            {"id": int(incident_id)},
        )
    ).first()
    return incident_view(row) if row else None


async def admin_create_incident(db: AsyncSession, payload: Any, operator: str) -> dict[str, Any]:
    now = utcnow()
    data = validate_incident_create(payload, now=now)
    await ensure_schema(db)
    resolved_at = now if data["status"] == "resolved" else None
    try:
        result = await db.execute(
            text(
                "INSERT INTO `growth_status_incidents` "
                "(title, level, status, body, `startedAt`, `resolvedAt`, `createdBy`, `createdAt`) "
                "VALUES (:title, :level, :status, :body, :startedAt, :resolvedAt, :by, :now)"
            ),
            {
                "title": data["title"],
                "level": data["level"],
                "status": data["status"],
                "body": data["body"],
                "startedAt": data["startedAt"],
                "resolvedAt": resolved_at,
                "by": str(operator or "")[:24],
                "now": now,
            },
        )
        incident_id = int(result.lastrowid or 0)
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    try:
        from app.services.audit_log import write as audit_write

        await audit_write(
            db,
            "创建系统状态事件",
            f"id={incident_id} title={data['title']} level={data['level']}",
            operator,
            category="system",
            target_type="status_incident",
            target_id=str(incident_id),
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("[trust] 审计写入失败: %s", exc)
    return await _get_incident(db, incident_id) or {}


async def admin_resolve_incident(
    db: AsyncSession, incident_id: int, payload: Any, operator: str
) -> dict[str, Any]:
    note = validate_incident_resolve(payload)
    await ensure_schema(db)
    row = (
        await db.execute(
            text(
                "SELECT id, title, level, status, body, `startedAt`, `resolvedAt`, `createdAt` "
                "FROM `growth_status_incidents` WHERE id = :id LIMIT 1"
            ),
            {"id": int(incident_id)},
        )
    ).first()
    if row is None:
        raise NotFoundError("状态事件不存在", code="INCIDENT_NOT_FOUND")
    current = incident_view(row)
    if not can_resolve_incident(current["status"]):
        raise ConflictError("该状态事件已恢复，不能重复操作", code="INCIDENT_ALREADY_RESOLVED")
    now = utcnow()
    body = current["body"]
    if note["body"]:
        body = f"{body}\n\n{note['body']}" if body else note["body"]
    try:
        await db.execute(
            text(
                "UPDATE `growth_status_incidents` SET status = 'resolved', `resolvedAt` = :now, body = :body "
                "WHERE id = :id AND status <> 'resolved'"
            ),
            {"now": now, "body": body, "id": int(incident_id)},
        )
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    try:
        from app.services.audit_log import write as audit_write

        await audit_write(
            db,
            "恢复系统状态事件",
            f"id={incident_id} title={current['title']}",
            operator,
            category="system",
            target_type="status_incident",
            target_id=str(incident_id),
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("[trust] 审计写入失败: %s", exc)
    return await _get_incident(db, incident_id) or {}


# ---------------------------------------------------------------------------
# 申诉：提交 / 我的 / 管理端列表与处理
# ---------------------------------------------------------------------------
async def create_appeal(db: AsyncSession, cid: str, payload: Any) -> dict[str, Any]:
    data = validate_appeal_payload(payload)
    await ensure_schema(db)
    now = utcnow()
    cutoff = now - dt.timedelta(seconds=APPEAL_WINDOW_SEC)
    rows = (
        await db.execute(
            text(
                "SELECT `createdAt` FROM `growth_appeals` WHERE cid = :cid AND `createdAt` > :cutoff "
                "ORDER BY `createdAt` ASC"
            ),
            {"cid": str(cid), "cutoff": cutoff},
        )
    ).all()
    created_times = [r._mapping.get("createdAt") for r in rows if r._mapping.get("createdAt") is not None]
    if appeal_rate_limited(created_times, now):
        wait = appeal_retry_after_seconds(created_times, now)
        raise RateLimitedError(
            f"24 小时内最多提交 {APPEALS_PER_DAY} 次申诉，请在 {max(1, wait)} 秒后再试",
            code="APPEAL_RATE_LIMITED",
            extra={"retryAfterSec": max(1, wait), "limitPerDay": APPEALS_PER_DAY},
        )
    try:
        result = await db.execute(
            text(
                "INSERT INTO `growth_appeals` (cid, category, target, reason, status, `createdAt`) "
                "VALUES (:cid, :category, :target, :reason, 'pending', :now)"
            ),
            {
                "cid": str(cid),
                "category": data["category"],
                "target": data["target"],
                "reason": data["reason"],
                "now": now,
            },
        )
        appeal_id = int(result.lastrowid or 0)
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    try:
        from app.services.audit_log import write as audit_write

        await audit_write(
            db,
            "提交信任申诉",
            f"appeal={appeal_id} category={data['category']} target={data['target']}",
            str(cid),
            category="content",
            target_type="trust_appeal",
            target_id=str(appeal_id),
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("[trust] 审计写入失败: %s", exc)
    return {
        "id": appeal_id,
        "category": data["category"],
        "target": data["target"],
        "reason": data["reason"],
        "status": "pending",
        "resolution": "",
        "reviewedBy": "",
        "createdAt": to_iso(now),
        "reviewedAt": None,
    }


async def list_my_appeals(db: AsyncSession, cid: str, limit: int = 50) -> list[dict[str, Any]]:
    await ensure_schema(db)
    try:
        lim = max(1, min(int(limit), 100))
    except (TypeError, ValueError):
        lim = 50
    rows = (
        await db.execute(
            text(
                "SELECT id, cid, category, target, reason, status, resolution, `reviewedBy`, "
                "`createdAt`, `reviewedAt` FROM `growth_appeals` WHERE cid = :cid "
                "ORDER BY id DESC LIMIT :lim"
            ),
            {"cid": str(cid), "lim": lim},
        )
    ).all()
    return [appeal_view(r, admin=False) for r in rows]


async def admin_list_appeals(db: AsyncSession, status: str = "", limit: int = 50) -> list[dict[str, Any]]:
    status_filter = validate_appeal_status_filter(status)
    await ensure_schema(db)
    try:
        lim = max(1, min(int(limit), 200))
    except (TypeError, ValueError):
        lim = 50
    sql = (
        "SELECT a.id, a.cid, a.category, a.target, a.reason, a.status, a.resolution, a.`reviewedBy`, "
        "a.`createdAt`, a.`reviewedAt`, u.username "
        "FROM `growth_appeals` a LEFT JOIN `User` u ON u.cid = a.cid WHERE 1 = 1"
    )
    params: dict[str, Any] = {"lim": lim}
    if status_filter:
        sql += " AND a.status = :status"
        params["status"] = status_filter
    sql += " ORDER BY a.id DESC LIMIT :lim"
    rows = (await db.execute(text(sql), params)).all()
    return [appeal_view(r, admin=True) for r in rows]


async def resolve_appeal(db: AsyncSession, appeal_id: int, payload: Any, operator: str) -> dict[str, Any]:
    decision = validate_appeal_decision(payload)
    await ensure_schema(db)
    row = (
        await db.execute(
            text(
                "SELECT a.id, a.cid, a.category, a.target, a.reason, a.status, a.resolution, a.`reviewedBy`, "
                "a.`createdAt`, a.`reviewedAt`, u.username "
                "FROM `growth_appeals` a LEFT JOIN `User` u ON u.cid = a.cid WHERE a.id = :id LIMIT 1"
            ),
            {"id": int(appeal_id)},
        )
    ).first()
    if row is None:
        raise NotFoundError("申诉记录不存在", code="APPEAL_NOT_FOUND")
    m = row._mapping
    if not can_resolve_appeal(m.get("status")):
        raise ConflictError("该申诉已处理，不能重复处理", code="APPEAL_ALREADY_RESOLVED")
    if is_self_appeal(m.get("cid"), operator):
        raise ForbiddenError("不能处理自己提交的申诉", code="APPEAL_SELF_REVIEW")
    now = utcnow()
    try:
        result = await db.execute(
            text(
                "UPDATE `growth_appeals` SET status = :decision, resolution = :resolution, "
                "`reviewedBy` = :by, `reviewedAt` = :now WHERE id = :id AND status = 'pending'"
            ),
            {
                "decision": decision["decision"],
                "resolution": decision["resolution"],
                "by": str(operator or "")[:24],
                "now": now,
                "id": int(appeal_id),
            },
        )
        if int(result.rowcount or 0) == 0:
            await db.rollback()
            raise ConflictError("该申诉已处理，不能重复处理", code="APPEAL_ALREADY_RESOLVED")
        await db.commit()
    except TrustError:
        raise
    except Exception:
        await db.rollback()
        raise
    try:
        from app.services.audit_log import write as audit_write

        await audit_write(
            db,
            "处理信任申诉",
            f"appeal={appeal_id} decision={decision['decision']} resolution={decision['resolution']}",
            operator,
            category="admin",
            target_type="trust_appeal",
            target_id=str(appeal_id),
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("[trust] 审计写入失败: %s", exc)
    updated = (
        await db.execute(
            text(
                "SELECT a.id, a.cid, a.category, a.target, a.reason, a.status, a.resolution, a.`reviewedBy`, "
                "a.`createdAt`, a.`reviewedAt`, u.username "
                "FROM `growth_appeals` a LEFT JOIN `User` u ON u.cid = a.cid WHERE a.id = :id LIMIT 1"
            ),
            {"id": int(appeal_id)},
        )
    ).first()
    return appeal_view(updated, admin=True) if updated is not None else {}


__all__ = [
    "APPEALS_PER_DAY",
    "APPEAL_CATEGORIES",
    "APPEAL_DECISIONS",
    "APPEAL_STATUSES",
    "APPEAL_WINDOW_SEC",
    "DEFAULT_SYSTEM_STATUS",
    "INCIDENT_LEVELS",
    "INCIDENT_STATUSES",
    "SCHEMA_STATEMENTS",
    "SCHEMA_TABLES",
    "STATUS_SEED_SQL",
    "SYSTEM_LEVELS",
    "ConflictError",
    "ForbiddenError",
    "NotFoundError",
    "RateLimitedError",
    "TrustError",
    "ValidationError",
    "admin_create_changelog",
    "admin_create_doc",
    "admin_create_incident",
    "admin_list_appeals",
    "admin_list_docs",
    "admin_resolve_incident",
    "admin_update_status",
    "appeal_rate_limited",
    "appeal_retry_after_seconds",
    "appeal_view",
    "can_resolve_appeal",
    "can_resolve_incident",
    "count_recent_appeals",
    "create_appeal",
    "doc_public_detail",
    "doc_public_summary",
    "ensure_schema",
    "excerpt_markdown",
    "get_public_doc",
    "get_public_roster",
    "get_public_status",
    "incident_view",
    "is_self_appeal",
    "list_my_appeals",
    "list_public_changelog",
    "list_public_docs",
    "project_roster",
    "resolve_appeal",
    "role_label",
    "validate_appeal_decision",
    "validate_appeal_payload",
    "validate_changelog_payload",
    "validate_doc_payload",
    "validate_incident_create",
    "validate_incident_resolve",
    "validate_slug",
    "validate_status_payload",
    "validate_version",
]
