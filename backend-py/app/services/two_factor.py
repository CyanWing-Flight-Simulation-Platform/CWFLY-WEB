"""二级密码（TOTP 2FA）的加密存储、二维码与临时登录令牌。

- Secret 使用 Fernet 加密后写入 `User.two_factor_secret`，密钥由 JWT_SECRET 派生；
- `two_factor_enabled` 控制登录是否需要二级验证；
- 登录时只签发 5 分钟有效、typ=2fa 的临时令牌，验证动态码后才换取正式 JWT；
- 动态码允许前后 30 秒窗口（pyotp valid_window=1）。
"""
from __future__ import annotations

import base64
import hashlib
import io
import logging
import secrets
import time
from typing import Any

import jwt as pyjwt
import pyotp
import qrcode
import qrcode.image.svg
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.services.key_rotation import get_signing_key, get_verifying_keys
from app.services.token_state import add_blacklisted_jti, is_jti_blacklisted

log = logging.getLogger("cwfly.two_factor")
router_name = "CWFLY"
CHALLENGE_TYP = "2fa"
CHALLENGE_TTL_SECONDS = 300

_schema_ready = False


def _fernet() -> Fernet:
    digest = hashlib.sha256(
        (settings.JWT_SECRET + "|cwfly-two-factor-v1").encode("utf-8")
    ).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(secret: str) -> str:
    return _fernet().encrypt(secret.encode("utf-8")).decode("ascii")


def decrypt_secret(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return _fernet().decrypt(str(value).encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, UnicodeError):
        log.warning("[2FA] 密钥解密失败，可能是 JWT_SECRET 已轮换")
        return None


def generate_secret() -> str:
    return pyotp.random_base32()


def provisioning_uri(secret: str, cid: str, username: str = "") -> str:
    account = f"{cid}:{username}" if username else str(cid)
    return pyotp.TOTP(secret).provisioning_uri(name=account, issuer_name=router_name)


def qr_data_uri(uri: str) -> str:
    """生成 SVG data URI，前端放进自定义弹窗，不依赖外部二维码服务。"""
    image = qrcode.make(uri, image_factory=qrcode.image.svg.SvgPathImage)
    buf = io.BytesIO()
    image.save(buf)
    encoded = base64.b64encode(buf.getvalue()).decode("ascii")
    return "data:image/svg+xml;base64," + encoded


def verify_totp(secret: str | None, code: Any) -> bool:
    text_code = str(code or "").strip()
    if not secret or len(text_code) != 6 or not text_code.isdigit():
        return False
    # valid_window=1：接受当前 30 秒窗口的前后各一个窗口，抵消网络延迟。
    return bool(pyotp.TOTP(secret).verify(text_code, valid_window=1))


async def ensure_schema() -> None:
    global _schema_ready
    if _schema_ready:
        return
    from app.db.session import SessionLocal

    async with SessionLocal() as db:
        rows = (
            await db.execute(
                text(
                    "SELECT `COLUMN_NAME` AS name FROM information_schema.columns "
                    "WHERE table_schema = DATABASE() AND table_name = 'User'"
                )
            )
        ).all()
        columns = {str(r._mapping.get("name") or "").lower() for r in rows}
        if not columns:
            return
        pending = []
        if "two_factor_secret" not in columns:
            pending.append(
                "ALTER TABLE `User` ADD COLUMN `two_factor_secret` VARCHAR(512) NULL"
            )
        if "two_factor_enabled" not in columns:
            pending.append(
                "ALTER TABLE `User` ADD COLUMN `two_factor_enabled` TINYINT(1) "
                "NOT NULL DEFAULT 0"
            )
        for ddl in pending:
            try:
                await db.execute(text(ddl))
                await db.commit()
            except Exception as exc:  # noqa: BLE001
                await db.rollback()
                # 多 worker 同时迁移时另一个 worker 可能已加列。
                if "Duplicate column name" not in str(exc):
                    raise
    _schema_ready = True


async def get_state(db: AsyncSession, cid: str) -> dict[str, Any] | None:
    await ensure_schema()
    row = (
        await db.execute(
            text(
                "SELECT two_factor_secret, two_factor_enabled FROM `User` "
                "WHERE cid = :cid LIMIT 1"
            ),
            {"cid": cid},
        )
    ).first()
    return dict(row._mapping) if row is not None else None


async def save_pending_secret(db: AsyncSession, cid: str, secret: str) -> None:
    await db.execute(
        text(
            "UPDATE `User` SET two_factor_secret = :secret, "
            "two_factor_enabled = 0 WHERE cid = :cid"
        ),
        {"secret": encrypt_secret(secret), "cid": cid},
    )
    await db.commit()


async def set_enabled(db: AsyncSession, cid: str, enabled: bool) -> None:
    if enabled:
        await db.execute(
            text("UPDATE `User` SET two_factor_enabled = 1 WHERE cid = :cid"),
            {"cid": cid},
        )
    else:
        await db.execute(
            text(
                "UPDATE `User` SET two_factor_enabled = 0, "
                "two_factor_secret = NULL WHERE cid = :cid"
            ),
            {"cid": cid},
        )
    await db.commit()


async def verify_for_user(db: AsyncSession, cid: str, code: Any) -> bool:
    state = await get_state(db, cid)
    if not state or not int(state.get("two_factor_enabled") or 0):
        return True
    return verify_totp(decrypt_secret(state.get("two_factor_secret")), code)


def create_challenge_token(cid: str) -> str:
    now = int(time.time())
    payload = {
        "typ": CHALLENGE_TYP,
        "cid": str(cid),
        "jti": secrets.token_hex(16),
        "iat": now,
        "exp": now + CHALLENGE_TTL_SECONDS,
    }
    return pyjwt.encode(payload, get_signing_key(), algorithm="HS256")


def verify_challenge_token(token: str) -> dict[str, Any]:
    last: Exception | None = None
    for key in get_verifying_keys():
        try:
            decoded = pyjwt.decode(token, key, algorithms=["HS256"])
            break
        except pyjwt.InvalidTokenError as exc:
            last = exc
    else:
        raise ValueError("二级验证已失效，请重新登录") from last

    if str(decoded.get("typ") or "") != CHALLENGE_TYP:
        raise ValueError("二级验证令牌无效")
    cid = str(decoded.get("cid") or "").strip()
    if not cid:
        raise ValueError("二级验证令牌无效")
    jti = str(decoded.get("jti") or "").strip()
    if jti and is_jti_blacklisted(jti):
        raise ValueError("二级验证已失效，请重新登录")
    return decoded


def consume_challenge(decoded: dict[str, Any]) -> None:
    jti = str(decoded.get("jti") or "").strip()
    exp = int(decoded.get("exp") or 0)
    if jti:
        add_blacklisted_jti(jti, max(1, exp - int(time.time())))


__all__ = [
    "ensure_schema",
    "encrypt_secret",
    "decrypt_secret",
    "generate_secret",
    "provisioning_uri",
    "qr_data_uri",
    "verify_totp",
    "get_state",
    "save_pending_secret",
    "set_enabled",
    "verify_for_user",
    "create_challenge_token",
    "verify_challenge_token",
    "consume_challenge",
]
