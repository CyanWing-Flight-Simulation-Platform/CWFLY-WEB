"""短期 FSD Token（M1）。

设计目标：
- 客户端永不再把账号密码发给 FSD；平台用 access token 换一个 5 分钟、单用途的
  FSD Token，FSD 服务端通过挑战应答（$SA）验证，token 本身不出客户端。
- 零信任：token 绑定 cid + 服务端重新读取的 fsdLevel；FSD 侧仍会再次校验
  用户不存在/停用/等级越权。
- 短 TTL + 每连接随机挑战：token 5 分钟内可断线重连复用，但每次登录都用新的 $CH 挑战，重放旧应答无效。

表结构由本模块幂等创建（与 RateLimit 同一套模式），FSD 服务端只读同一张表：
    FsdToken(id, cid, tokenHash, level, expiresAt, usedAt, createdAt, ip)
"""
from __future__ import annotations

import hashlib
import logging
import secrets
import time
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

log = logging.getLogger("cwfly.fsd_token")

_ready = False
TOKEN_TTL_SECONDS = 300


async def ensure_table(db: AsyncSession) -> None:
    """幂等建表；失败只告警（签发接口会返回可读错误）。"""
    global _ready
    if _ready:
        return
    await db.execute(
        text(
            "CREATE TABLE IF NOT EXISTS `FsdToken` ("
            "`id` VARCHAR(64) NOT NULL,"
            "`cid` VARCHAR(16) NOT NULL,"
            "`tokenHash` CHAR(64) NOT NULL,"
            "`level` INT NOT NULL DEFAULT 1,"
            "`expiresAt` DATETIME(3) NOT NULL,"
            "`usedAt` DATETIME(3) NULL,"
            "`createdAt` DATETIME(3) NOT NULL,"
            "`ip` VARCHAR(45) NULL,"
            "PRIMARY KEY (`id`),"
            "KEY `idx_fsd_token_cid` (`cid`, `expiresAt`),"
            "KEY `idx_fsd_token_exp` (`expiresAt`)"
            ") DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
        )
    )
    # 顺手清理过期 1 小时以上的行，避免表无限增长
    await db.execute(
        text("DELETE FROM `FsdToken` WHERE `expiresAt` < DATE_SUB(NOW(3), INTERVAL 1 HOUR)")
    )
    await db.commit()
    _ready = True
    log.info("[FsdToken] 表就绪")


async def issue_token(db: AsyncSession, cid: str, level: int, ip: str = "") -> dict[str, Any]:
    """签发一次性 token（明文只返回给客户端一次）。"""
    await ensure_table(db)
    raw = secrets.token_urlsafe(32)
    token_id = secrets.token_hex(16)
    token_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    expires_at = int(time.time()) + TOKEN_TTL_SECONDS
    await db.execute(
        text(
            "INSERT INTO `FsdToken` (`id`, `cid`, `tokenHash`, `level`, `expiresAt`, `createdAt`, `ip`) "
            "VALUES (:id, :cid, :h, :lvl, DATE_ADD(NOW(3), INTERVAL :ttl SECOND), NOW(3), :ip)"
        ),
        {
            "id": token_id,
            "cid": str(cid)[:16],
            "h": token_hash,
            "lvl": int(level),
            "ttl": TOKEN_TTL_SECONDS,
            "ip": (ip or "")[:45] or None,
        },
    )
    await db.commit()
    return {
        "token": raw,
        "token_id": token_id,
        "expires_in": TOKEN_TTL_SECONDS,
        "expires_at": expires_at,
        "level": int(level),
    }
