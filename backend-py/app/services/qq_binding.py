"""QQ 账户绑定：验证码、绑定事务、审计、状态与管理端操作。

设计要点（对应 CWFLY-PLN-QQB-1.0 第 3 章）：
- 验证码只保存 SHA-256(pepper + code)，明文只在发码响应中出现一次；
- 发码、校验、绑定、解绑全部只以 MySQL 为准，不依赖进程内状态；
- 验证码使用、绑定关系写入、User.qq 镜像在同一事务中提交；
- 任何接口都不返回完整 QQ；审计 detail 不写验证码与完整 QQ。
"""
from __future__ import annotations

import datetime as dt
import hashlib
import re
import secrets
import unicodedata
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 8
CST = dt.timezone(dt.timedelta(hours=8))

_QQ_RE = re.compile(r"^\d{5,12}$")
_GROUP_RE = re.compile(r"^\d{5,15}$")

_SCHEMA_DDL = (
    """
    CREATE TABLE IF NOT EXISTS qq_bind_codes (
      id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
      user_id INT NOT NULL,
      code_hash CHAR(64) NOT NULL,
      status ENUM('active','used','expired','revoked') NOT NULL DEFAULT 'active',
      attempts TINYINT UNSIGNED NOT NULL DEFAULT 0,
      max_attempts TINYINT UNSIGNED NOT NULL DEFAULT 5,
      expires_at DATETIME(3) NOT NULL,
      used_at DATETIME(3) NULL,
      used_qq VARCHAR(12) NULL,
      created_ip VARCHAR(45) NULL,
      created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
      PRIMARY KEY (id),
      UNIQUE KEY uk_code_hash (code_hash),
      KEY idx_user_status (user_id, status),
      KEY idx_expires (expires_at)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
      COMMENT='QQ 绑定一次性验证码（只存哈希）'
    """,
    """
    CREATE TABLE IF NOT EXISTS qq_bindings (
      id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
      user_id INT NOT NULL,
      qq VARCHAR(12) NOT NULL,
      bind_code_id BIGINT UNSIGNED NULL,
      bound_group_id VARCHAR(20) NULL,
      method ENUM('code','admin') NOT NULL DEFAULT 'code',
      bound_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
      PRIMARY KEY (id),
      UNIQUE KEY uk_user (user_id),
      UNIQUE KEY uk_qq (qq),
      KEY idx_bound_at (bound_at),
      KEY idx_bind_code (bind_code_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
      COMMENT='账户与 QQ 一对一绑定'
    """,
    """
    CREATE TABLE IF NOT EXISTS qq_bind_audit (
      id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
      user_id INT NULL,
      qq VARCHAR(12) NULL,
      action VARCHAR(32) NOT NULL,
      result VARCHAR(32) NOT NULL,
      actor_type ENUM('user','bot','admin','system') NOT NULL DEFAULT 'system',
      actor_id VARCHAR(64) NULL,
      group_id VARCHAR(20) NULL,
      ip VARCHAR(45) NULL,
      detail VARCHAR(255) NULL,
      created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
      PRIMARY KEY (id),
      KEY idx_user_time (user_id, created_at),
      KEY idx_qq_time (qq, created_at),
      KEY idx_action_time (action, created_at)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
      COMMENT='QQ 绑定审计日志'
    """,
)


class QQBindError(Exception):
    """业务错误：携带 HTTP 状态码、机器码与用户可读消息。"""

    def __init__(self, code: str, status_code: int, message: str, **extra: Any) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.message = message
        self.extra = extra


# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------


def allowed_group_ids() -> set[str]:
    raw = str(getattr(settings, "QQ_BIND_ALLOWED_GROUP_IDS", "") or "")
    return {item.strip() for item in raw.split(",") if item.strip()}


def first_allowed_group() -> str:
    raw = str(getattr(settings, "QQ_BIND_ALLOWED_GROUP_IDS", "") or "")
    for item in raw.split(","):
        if item.strip():
            return item.strip()
    return ""


def pepper() -> str:
    value = str(getattr(settings, "QQ_BIND_PEPPER", "") or "")
    return value or str(settings.JWT_SECRET or "")


def normalize_code(raw: Any) -> str | None:
    if raw is None:
        return None
    value = unicodedata.normalize("NFKC", str(raw))
    value = re.sub(r"[\s\-_]+", "", value).upper()
    if len(value) != CODE_LENGTH:
        return None
    if any(ch not in CODE_ALPHABET for ch in value):
        return None
    return value


def generate_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def compute_code_hash(code: str) -> str:
    normalized = normalize_code(code)
    if normalized is None:
        raise ValueError("invalid bind code")
    return hashlib.sha256((pepper() + normalized).encode("utf-8")).hexdigest()


def mask_qq(qq: Any) -> str | None:
    value = str(qq or "").strip()
    if not value:
        return None
    if len(value) <= 5:
        return value[0] + "***" + value[-1] if len(value) > 1 else "***"
    return f"{value[:3]}***{value[-2:]}"


def qq_avatar_url(qq: Any) -> str:
    value = str(qq or "").strip()
    if not value:
        return ""
    return f"https://q1.qlogo.cn/g?b=qq&nk={value}&s=100"


def format_iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if not isinstance(value, dt.datetime):
        return str(value)
    if value.tzinfo is None:
        value = value.replace(tzinfo=CST)
    else:
        value = value.astimezone(CST)
    return value.isoformat(timespec="seconds")


def _row_dict(row: Any) -> dict[str, Any] | None:
    if row is None:
        return None
    mapping = getattr(row, "_mapping", None)
    if mapping is not None:
        return dict(mapping)
    if isinstance(row, dict):
        return dict(row)
    return None


async def _db_now(db: AsyncSession) -> dt.datetime:
    """以数据库时间为准，避免多 worker/时区漂移。"""
    try:
        row = (await db.execute(text("SELECT NOW(3) AS `now`"))).first()
        data = _row_dict(row)
        if data and isinstance(data.get("now"), dt.datetime):
            value = data["now"]
            return value.replace(tzinfo=CST) if value.tzinfo is None else value.astimezone(CST)
    except Exception:
        pass
    return dt.datetime.now(CST)


async def _audit(
    db: AsyncSession,
    *,
    user_id: int | None,
    qq: str | None,
    action: str,
    result: str,
    actor_type: str,
    actor_id: Any = None,
    group_id: Any = None,
    ip: str | None = None,
    detail: str | None = None,
) -> None:
    await db.execute(
        text(
            "INSERT INTO qq_bind_audit "
            "(user_id, qq, action, result, actor_type, actor_id, group_id, ip, detail) "
            "VALUES (:user_id, :qq, :action, :result, :actor_type, :actor_id, :group_id, :ip, :detail)"
        ),
        {
            "user_id": user_id,
            "qq": qq,
            "action": action,
            "result": result,
            "actor_type": actor_type,
            "actor_id": str(actor_id)[:64] if actor_id is not None else None,
            "group_id": str(group_id)[:20] if group_id is not None else None,
            "ip": (str(ip)[:45] if ip else None),
            "detail": (str(detail)[:255] if detail else None),
        },
    )


async def _bump_attempts(db: AsyncSession, code_id: int, attempts: int, *, expire: bool = False) -> int:
    new_attempts = int(attempts or 0) + 1
    max_attempts = int(getattr(settings, "QQ_BIND_CODE_MAX_ATTEMPTS", 5) or 5)
    if expire:
        await db.execute(
            text(
                "UPDATE qq_bind_codes SET attempts = :attempts, status = 'expired' WHERE id = :id"
            ),
            {"attempts": new_attempts, "id": code_id},
        )
    else:
        await db.execute(
            text(
                "UPDATE qq_bind_codes SET attempts = :attempts, "
                "status = CASE WHEN :attempts >= max_attempts THEN 'revoked' ELSE status END "
                "WHERE id = :id"
            ),
            {"attempts": new_attempts, "id": code_id},
        )
    return new_attempts


# ---------------------------------------------------------------------------
# 建表
# ---------------------------------------------------------------------------


async def ensure_schema(db: AsyncSession | None = None) -> None:
    """幂等建表；应用启动时调用，也可由迁移脚本调用。"""
    own_session = db is None
    if own_session:
        from app.db.session import SessionLocal

        db = SessionLocal()
    try:
        for ddl in _SCHEMA_DDL:
            await db.execute(text(ddl))
        if own_session:
            await db.commit()
    finally:
        if own_session:
            await db.close()


# ---------------------------------------------------------------------------
# 用户侧：发码、状态
# ---------------------------------------------------------------------------


async def issue_code(db: AsyncSession, cid: str, ip: str | None = None) -> dict[str, Any]:
    if not bool(getattr(settings, "QQ_BIND_ENABLED", False)):
        raise QQBindError("disabled", 503, "QQ 绑定功能暂未开放")

    user_row = (
        await db.execute(
            text(
                "SELECT u.id, u.cid, u.username, u.qq, b.qq AS bound_qq "
                "FROM `User` u LEFT JOIN qq_bindings b ON b.user_id = u.id "
                "WHERE u.cid = :cid LIMIT 1"
            ),
            {"cid": cid},
        )
    ).first()
    user = _row_dict(user_row)
    if not user:
        raise QQBindError("user_not_found", 404, "用户不存在")
    if user.get("bound_qq"):
        raise QQBindError("already_bound", 409, "当前账户已绑定 QQ")

    now = await _db_now(db)
    uid = int(user["id"])

    last_row = (
        await db.execute(
            text(
                "SELECT created_at FROM qq_bind_codes WHERE user_id = :uid "
                "ORDER BY id DESC LIMIT 1"
            ),
            {"uid": uid},
        )
    ).first()
    last = _row_dict(last_row)
    cooldown = int(getattr(settings, "QQ_BIND_CODE_COOLDOWN_SECONDS", 60) or 60)
    if last and last.get("created_at"):
        created = last["created_at"]
        if getattr(created, "tzinfo", None) is None:
            created = created.replace(tzinfo=CST)
        elapsed = (now - created).total_seconds()
        if elapsed < cooldown:
            retry = max(1, int(cooldown - elapsed + 0.999))
            raise QQBindError(
                "rate_limited",
                429,
                "验证码发送过于频繁，请稍后再试",
                retryAfterSeconds=retry,
            )

    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    count_row = (
        await db.execute(
            text(
                "SELECT COUNT(*) AS c FROM qq_bind_codes "
                "WHERE user_id = :uid AND created_at >= :day_start"
            ),
            {"uid": uid, "day_start": day_start.replace(tzinfo=None)},
        )
    ).first()
    count_data = _row_dict(count_row) or {}
    daily_limit = int(getattr(settings, "QQ_BIND_CODE_DAILY_LIMIT", 10) or 10)
    if int(count_data.get("c") or 0) >= daily_limit:
        raise QQBindError("rate_limited", 429, "今日验证码次数已用完，请明天再试")

    ttl = int(getattr(settings, "QQ_BIND_CODE_TTL_SECONDS", 600) or 600)
    max_attempts = int(getattr(settings, "QQ_BIND_CODE_MAX_ATTEMPTS", 5) or 5)
    expires_at = now + dt.timedelta(seconds=ttl)

    # 旧码立即作废：旧链接/旧截图不再可用
    await db.execute(
        text("UPDATE qq_bind_codes SET status = 'revoked' WHERE user_id = :uid AND status = 'active'"),
        {"uid": uid},
    )

    code = ""
    for _ in range(3):
        code = generate_code()
        code_hash = compute_code_hash(code)
        try:
            await db.execute(
                text(
                    "INSERT INTO qq_bind_codes "
                    "(user_id, code_hash, status, attempts, max_attempts, expires_at, created_ip) "
                    "VALUES (:uid, :code_hash, 'active', 0, :max_attempts, :expires_at, :ip)"
                ),
                {
                    "uid": uid,
                    "code_hash": code_hash,
                    "max_attempts": max_attempts,
                    "expires_at": expires_at.replace(tzinfo=None),
                    "ip": (ip[:45] if ip else None),
                },
            )
            break
        except IntegrityError:
            await db.rollback()
            continue
    else:  # pragma: no cover - 2^40 空间碰撞三次几乎不可能
        raise QQBindError("system_error", 500, "验证码生成失败，请稍后再试")

    await _audit(
        db,
        user_id=uid,
        qq=None,
        action="code_issued",
        result="ok",
        actor_type="user",
        actor_id=cid,
        ip=ip,
        detail=f"ttl={ttl}",
    )
    await db.commit()

    return {
        "code": code,
        "expiresAt": format_iso(expires_at),
        "ttlSeconds": ttl,
        "groupId": first_allowed_group(),
    }


async def get_status(db: AsyncSession, cid: str) -> dict[str, Any]:
    user_row = (
        await db.execute(
            text(
                "SELECT u.id, u.qq, u.qqBindRequired, b.qq AS bound_qq, b.bound_at, b.bound_group_id "
                "FROM `User` u LEFT JOIN qq_bindings b ON b.user_id = u.id "
                "WHERE u.cid = :cid LIMIT 1"
            ),
            {"cid": cid},
        )
    ).first()
    user = _row_dict(user_row)
    if not user:
        raise QQBindError("user_not_found", 404, "用户不存在")

    now = await _db_now(db)
    bound_qq = str(user.get("bound_qq") or "").strip()
    legacy_qq = str(user.get("qq") or "").strip()
    uid = int(user["id"])

    active_row = (
        await db.execute(
            text(
                "SELECT expires_at FROM qq_bind_codes "
                "WHERE user_id = :uid AND status = 'active' AND expires_at > :now "
                "AND attempts < max_attempts ORDER BY id DESC LIMIT 1"
            ),
            {"uid": uid, "now": now.replace(tzinfo=None)},
        )
    ).first()
    active = _row_dict(active_row)

    enabled = bool(getattr(settings, "QQ_BIND_ENABLED", False))
    require_new = bool(getattr(settings, "QQ_BIND_REQUIRE_NEW_USERS", False))
    qq_bind_required = bool(user.get("qqBindRequired") or 0)
    return {
        "bound": bool(bound_qq),
        "qqMasked": mask_qq(bound_qq) if bound_qq else None,
        "boundAt": format_iso(user.get("bound_at")) if bound_qq else None,
        "boundGroupId": user.get("bound_group_id") if bound_qq else None,
        "legacyQqMasked": mask_qq(legacy_qq) if (not bound_qq and legacy_qq) else None,
        "codeActive": bool(active),
        "codeExpiresAt": format_iso(active.get("expires_at")) if active else None,
        "enforce": bool(enabled and (require_new and qq_bind_required or bool(getattr(settings, "QQ_BIND_ENFORCE", False)))),
        "qqBindRequired": qq_bind_required,
    }


# ---------------------------------------------------------------------------
# 机器人内部接口：核销并绑定
# ---------------------------------------------------------------------------


async def _fail_bind(
    db: AsyncSession,
    *,
    code_row: dict[str, Any] | None,
    user_id: int | None,
    qq: str | None,
    result: str,
    group_id: Any,
    message_id: Any,
    ip: str | None,
    detail: str | None = None,
    action: str = "bind_failed",
) -> dict[str, Any]:
    await _audit(
        db,
        user_id=user_id,
        qq=qq,
        action=action,
        result=result,
        actor_type="bot",
        actor_id=message_id,
        group_id=group_id,
        ip=ip,
        detail=detail or result,
    )
    await db.commit()
    return {"result": result}


async def bind_code(
    db: AsyncSession,
    *,
    qq: Any,
    code: Any,
    group_id: Any,
    message_id: Any = None,
    ip: str | None = None,
) -> dict[str, Any]:
    if not bool(getattr(settings, "QQ_BIND_ENABLED", False)):
        return {"result": "disabled"}

    gid = str(group_id or "").strip()
    if not gid or gid not in allowed_group_ids():
        return {"result": "group_not_allowed"}

    qq_value = str(qq or "").strip()
    if not _QQ_RE.fullmatch(qq_value):
        await _audit(
            db,
            user_id=None,
            qq=(qq_value[:12] if qq_value else None),
            action="bind_failed",
            result="invalid_params",
            actor_type="bot",
            actor_id=message_id,
            group_id=gid,
            ip=ip,
            detail="invalid_params",
        )
        await db.commit()
        return {"result": "invalid_params"}

    normalized = normalize_code(code)
    now = await _db_now(db)

    # 防爆破：同一 QQ 3 次/分钟，同一群 10 次/分钟（只统计实际校验过的绑定请求）
    if normalized is not None:
        cutoff = (now - dt.timedelta(minutes=1)).replace(tzinfo=None)
        qq_count_row = (
            await db.execute(
                text(
                    "SELECT COUNT(*) AS c FROM qq_bind_audit "
                    "WHERE qq = :qq AND action IN ('bind_failed','bind_success') AND created_at >= :cutoff"
                ),
                {"qq": qq_value, "cutoff": cutoff},
            )
        ).first()
        group_count_row = (
            await db.execute(
                text(
                    "SELECT COUNT(*) AS c FROM qq_bind_audit "
                    "WHERE group_id = :gid AND action IN ('bind_failed','bind_success') AND created_at >= :cutoff"
                ),
                {"gid": gid, "cutoff": cutoff},
            )
        ).first()
        qq_count = int((_row_dict(qq_count_row) or {}).get("c") or 0)
        group_count = int((_row_dict(group_count_row) or {}).get("c") or 0)
        if qq_count >= int(getattr(settings, "QQ_BIND_QQ_RATE_PER_MIN", 3) or 3) or group_count >= int(
            getattr(settings, "QQ_BIND_GROUP_RATE_PER_MIN", 10) or 10
        ):
            await db.execute(
                text(
                    "INSERT INTO qq_bind_audit "
                    "(user_id, qq, action, result, actor_type, actor_id, group_id, ip, detail) "
                    "VALUES (NULL, :qq, 'bind_rate_limited', 'rate_limited', 'bot', :aid, :gid, :ip, 'rate_limited')"
                ),
                {
                    "qq": qq_value,
                    "aid": str(message_id)[:64] if message_id is not None else None,
                    "gid": gid,
                    "ip": (ip[:45] if ip else None),
                },
            )
            await db.commit()
            return {"result": "rate_limited"}

    if normalized is None:
        return await _fail_bind(
            db,
            code_row=None,
            user_id=None,
            qq=qq_value,
            result="code_invalid",
            group_id=gid,
            message_id=message_id,
            ip=ip,
            detail="bad_format",
        )

    code_hash = compute_code_hash(normalized)
    row = (
        await db.execute(
            text(
                "SELECT id, user_id, status, attempts, max_attempts, expires_at, used_qq "
                "FROM qq_bind_codes WHERE code_hash = :h LIMIT 1 FOR UPDATE"
            ),
            {"h": code_hash},
        )
    ).first()
    code_row = _row_dict(row)
    if code_row is None:
        return await _fail_bind(
            db,
            code_row=None,
            user_id=None,
            qq=qq_value,
            result="code_invalid",
            group_id=gid,
            message_id=message_id,
            ip=ip,
            detail="not_found",
        )

    code_id = int(code_row["id"])
    code_owner = int(code_row["user_id"])
    status = str(code_row.get("status") or "")
    attempts = int(code_row.get("attempts") or 0)
    max_attempts = int(code_row.get("max_attempts") or 5)
    expires_at = code_row.get("expires_at")
    if getattr(expires_at, "tzinfo", None) is None:
        expires_at = expires_at.replace(tzinfo=CST)

    # 过期：落 expired 并累计尝试次数
    if status == "expired" or (status == "active" and expires_at <= now):
        if status == "active":
            await _bump_attempts(db, code_id, attempts, expire=True)
        return await _fail_bind(
            db,
            code_row=code_row,
            user_id=code_owner,
            qq=qq_value,
            result="code_expired",
            group_id=gid,
            message_id=message_id,
            ip=ip,
            detail="expired",
        )

    if status == "used":
        used_qq = str(code_row.get("used_qq") or "")
        if used_qq == qq_value:
            b_row = (
                await db.execute(
                    text("SELECT user_id, qq, bound_at FROM qq_bindings WHERE qq = :qq LIMIT 1"),
                    {"qq": qq_value},
                )
            ).first()
            b = _row_dict(b_row)
            if b and int(b["user_id"]) == code_owner:
                user_row = (
                    await db.execute(
                        text("SELECT cid, username FROM `User` WHERE id = :uid LIMIT 1"),
                        {"uid": code_owner},
                    )
                ).first()
                user = _row_dict(user_row) or {}
                await _audit(
                    db,
                    user_id=code_owner,
                    qq=qq_value,
                    action="bind_success",
                    result="already_bound_same",
                    actor_type="bot",
                    actor_id=message_id,
                    group_id=gid,
                    ip=ip,
                    detail="idempotent_replay",
                )
                await db.commit()
                return {
                    "result": "already_bound_same",
                    "cid": user.get("cid"),
                    "username": user.get("username"),
                    "qqMasked": mask_qq(qq_value),
                    "boundAt": format_iso(b.get("bound_at")) if b.get("bound_at") else None,
                }
        return await _fail_bind(
            db,
            code_row=code_row,
            user_id=code_owner,
            qq=qq_value,
            result="code_invalid",
            group_id=gid,
            message_id=message_id,
            ip=ip,
            detail="used",
        )

    if status == "revoked":
        result = "code_attempts_exceeded" if attempts >= max_attempts else "code_invalid"
        return await _fail_bind(
            db,
            code_row=code_row,
            user_id=code_owner,
            qq=qq_value,
            result=result,
            group_id=gid,
            message_id=message_id,
            ip=ip,
            detail="revoked",
        )

    if status != "active":
        return await _fail_bind(
            db,
            code_row=code_row,
            user_id=code_owner,
            qq=qq_value,
            result="code_invalid",
            group_id=gid,
            message_id=message_id,
            ip=ip,
            detail="status",
        )

    if attempts >= max_attempts:
        await db.execute(text("UPDATE qq_bind_codes SET status = 'revoked' WHERE id = :id"), {"id": code_id})
        return await _fail_bind(
            db,
            code_row=code_row,
            user_id=code_owner,
            qq=qq_value,
            result="code_attempts_exceeded",
            group_id=gid,
            message_id=message_id,
            ip=ip,
            detail="max_attempts",
        )

    # 锁定账户与 QQ 绑定关系（先 user 后 qq）
    user_row = (
        await db.execute(
            text("SELECT id, cid, username FROM `User` WHERE id = :uid LIMIT 1"),
            {"uid": code_owner},
        )
    ).first()
    user = _row_dict(user_row)
    if not user:
        await _bump_attempts(db, code_id, attempts)
        return await _fail_bind(
            db,
            code_row=code_row,
            user_id=code_owner,
            qq=qq_value,
            result="code_invalid",
            group_id=gid,
            message_id=message_id,
            ip=ip,
            detail="user_missing",
        )

    user_bind_row = (
        await db.execute(
            text("SELECT user_id, qq, bound_at FROM qq_bindings WHERE user_id = :uid LIMIT 1 FOR UPDATE"),
            {"uid": code_owner},
        )
    ).first()
    user_bind = _row_dict(user_bind_row)
    if user_bind:
        if str(user_bind.get("qq") or "") == qq_value:
            await _audit(
                db,
                user_id=code_owner,
                qq=qq_value,
                action="bind_success",
                result="already_bound_same",
                actor_type="bot",
                actor_id=message_id,
                group_id=gid,
                ip=ip,
                detail="same_binding", 
            )
            await db.commit()
            return {
                "result": "already_bound_same",
                "cid": user.get("cid"),
                "username": user.get("username"),
                "qqMasked": mask_qq(qq_value),
                "boundAt": format_iso(user_bind.get("bound_at")),
            }
        await _bump_attempts(db, code_id, attempts)
        return await _fail_bind(
            db,
            code_row=code_row,
            user_id=code_owner,
            qq=qq_value,
            result="user_already_bound_other",
            group_id=gid,
            message_id=message_id,
            ip=ip,
            detail="user_bound",
        )

    qq_bind_row = (
        await db.execute(
            text("SELECT user_id, qq FROM qq_bindings WHERE qq = :qq LIMIT 1 FOR UPDATE"),
            {"qq": qq_value},
        )
    ).first()
    qq_bind = _row_dict(qq_bind_row)
    if qq_bind:
        await _bump_attempts(db, code_id, attempts)
        return await _fail_bind(
            db,
            code_row=code_row,
            user_id=code_owner,
            qq=qq_value,
            result="qq_taken",
            group_id=gid,
            message_id=message_id,
            ip=ip,
            detail="qq_bound",
        )

    # 条件核销：只有仍 active、TTL 内、尝试次数未超限才成功
    consumed = await db.execute(
        text(
            "UPDATE qq_bind_codes SET status = 'used', used_at = :now, used_qq = :qq "
            "WHERE id = :id AND status = 'active' AND attempts < max_attempts AND expires_at > :now"
        ),
        {"now": now.replace(tzinfo=None), "qq": qq_value, "id": code_id},
    )
    if int(getattr(consumed, "rowcount", 0) or 0) != 1:
        await db.rollback()
        return await _fail_bind(
            db,
            code_row=None,
            user_id=code_owner,
            qq=qq_value,
            result="code_invalid",
            group_id=gid,
            message_id=message_id,
            ip=ip,
            detail="consume_failed",
        )

    avatar_url = qq_avatar_url(qq_value)
    try:
        await db.execute(
            text(
                "INSERT INTO qq_bindings (user_id, qq, bind_code_id, bound_group_id, method) "
                "VALUES (:uid, :qq, :code_id, :gid, 'code')"
            ),
            {"uid": code_owner, "qq": qq_value, "code_id": code_id, "gid": gid},
        )
        await db.execute(
            text(
                "UPDATE `User` SET qq = :qq, "
                "avatar = CASE WHEN avatar LIKE '/uploads/avatars/%' THEN avatar ELSE :avatar END "
                "WHERE id = :uid"
            ),
            {"qq": qq_value, "avatar": avatar_url, "uid": code_owner},
        )
        await _audit(
            db,
            user_id=code_owner,
            qq=qq_value,
            action="bind_success",
            result="bound",
            actor_type="bot",
            actor_id=message_id,
            group_id=gid,
            ip=ip,
            detail="bound",
        )
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        message = str(getattr(exc, "orig", exc)).lower()
        result = "qq_taken" if "uk_qq" in message else "user_already_bound_other"
        return await _fail_bind(
            db,
            code_row=None,
            user_id=code_owner,
            qq=qq_value,
            result=result,
            group_id=gid,
            message_id=message_id,
            ip=ip,
            detail="unique_conflict",
        )

    bound_row = (
        await db.execute(
            text("SELECT bound_at FROM qq_bindings WHERE user_id = :uid LIMIT 1"),
            {"uid": code_owner},
        )
    ).first()
    bound = _row_dict(bound_row) or {}
    return {
        "result": "bound",
        "cid": user.get("cid"),
        "username": user.get("username"),
        "qqMasked": mask_qq(qq_value),
        "boundAt": format_iso(bound.get("bound_at") or now),
    }


# ---------------------------------------------------------------------------
# 管理端：列表、解绑
# ---------------------------------------------------------------------------


async def list_bindings(
    db: AsyncSession, *, page: int = 1, size: int = 20, keyword: str | None = None
) -> dict[str, Any]:
    page = max(1, int(page or 1))
    size = min(100, max(1, int(size or 20)))
    offset = (page - 1) * size

    where_sql = ""
    params: dict[str, Any] = {}
    kw = (keyword or "").strip()
    if kw:
        where_sql = "WHERE (u.cid LIKE :kw OR u.username LIKE :kw OR b.qq = :exact)"
        params = {"kw": f"%{kw[:64]}%", "exact": kw[:20]}

    base = "FROM qq_bindings b JOIN `User` u ON u.id = b.user_id "
    total_row = (
        await db.execute(text("SELECT COUNT(*) AS c " + base + where_sql), params)
    ).first()
    total = int((_row_dict(total_row) or {}).get("c") or 0)

    rows = (
        await db.execute(
            text(
                "SELECT b.user_id, u.cid, u.username, b.qq, b.bound_at, b.bound_group_id, b.method "
                + base
                + where_sql
                + f" ORDER BY b.bound_at DESC, b.id DESC LIMIT {size} OFFSET {offset}"
            ),
            params,
        )
    ).all()
    items = []
    for row in rows:
        data = _row_dict(row) or {}
        items.append(
            {
                "user_id": int(data.get("user_id") or 0),
                "cid": data.get("cid"),
                "username": data.get("username"),
                "qqMasked": mask_qq(data.get("qq")),
                "boundAt": format_iso(data.get("bound_at")),
                "boundGroupId": data.get("bound_group_id"),
                "method": data.get("method"),
            }
        )

    legacy_row = (
        await db.execute(
            text(
                "SELECT COUNT(*) AS total, COUNT(DISTINCT qq) AS distinct_qq "
                "FROM `User` WHERE qq IS NOT NULL AND qq <> ''"
            )
        )
    ).first()
    legacy = _row_dict(legacy_row) or {}
    dup_row = (
        await db.execute(
            text(
                "SELECT COUNT(*) AS dup_values, COALESCE(SUM(n), 0) AS dup_accounts FROM ("
                "  SELECT qq, COUNT(*) AS n FROM `User` "
                "  WHERE qq IS NOT NULL AND qq <> '' GROUP BY qq HAVING COUNT(*) > 1"
                ") t"
            )
        )
    ).first()
    dup = _row_dict(dup_row) or {}

    return {
        "items": items,
        "total": total,
        "page": page,
        "size": size,
        "legacyStats": {
            "total": int(legacy.get("total") or 0),
            "distinct": int(legacy.get("distinct_qq") or 0),
            "duplicateValues": int(dup.get("dup_values") or 0),
            "duplicateAccounts": int(dup.get("dup_accounts") or 0),
        },
    }


async def admin_unbind(
    db: AsyncSession,
    *,
    admin_cid: str,
    user_id: int,
    reason: str,
    ip: str | None = None,
) -> dict[str, Any]:
    reason_text = " ".join(str(reason or "").split())
    if len(reason_text) < 2 or len(reason_text) > 200:
        raise QQBindError("reason_required", 400, "请填写 2–200 字的解绑原因")

    row = (
        await db.execute(
            text(
                "SELECT b.user_id, b.qq, u.cid FROM qq_bindings b "
                "JOIN `User` u ON u.id = b.user_id WHERE b.user_id = :uid LIMIT 1"
            ),
            {"uid": int(user_id)},
        )
    ).first()
    binding = _row_dict(row)
    if not binding:
        raise QQBindError("not_bound", 404, "该用户未绑定 QQ")

    await db.execute(
        text("DELETE FROM qq_bindings WHERE user_id = :uid"), {"uid": int(user_id)}
    )
    await db.execute(
        text(
            "UPDATE `User` SET qq = '', "
            "avatar = CASE WHEN avatar LIKE '/uploads/avatars/%' THEN avatar ELSE '' END "
            "WHERE id = :uid"
        ),
        {"uid": int(user_id)},
    )
    # 验证码也一并作废，避免管理员解绑后旧码仍可用
    await db.execute(
        text("UPDATE qq_bind_codes SET status = 'revoked' WHERE user_id = :uid AND status = 'active'"),
        {"uid": int(user_id)},
    )
    await _audit(
        db,
        user_id=int(user_id),
        qq=str(binding.get("qq") or "") or None,
        action="admin_unbind",
        result="ok",
        actor_type="admin",
        actor_id=admin_cid,
        ip=ip,
        detail=reason_text,
    )
    await db.commit()
    return {"ok": True}


async def cleanup_expired_codes(db: AsyncSession, *, older_than_days: int = 7) -> int:
    cutoff = (await _db_now(db)) - dt.timedelta(days=max(1, int(older_than_days)))
    res = await db.execute(
        text(
            "DELETE FROM qq_bind_codes WHERE status IN ('used','expired','revoked') "
            "AND created_at < :cutoff"
        ),
        {"cutoff": cutoff.replace(tzinfo=None)},
    )
    await db.commit()
    return int(getattr(res, "rowcount", 0) or 0)


__all__ = [
    "CODE_ALPHABET",
    "QQBindError",
    "allowed_group_ids",
    "first_allowed_group",
    "normalize_code",
    "generate_code",
    "compute_code_hash",
    "mask_qq",
    "format_iso",
    "ensure_schema",
    "issue_code",
    "get_status",
    "bind_code",
    "list_bindings",
    "admin_unbind",
    "cleanup_expired_codes",
]
