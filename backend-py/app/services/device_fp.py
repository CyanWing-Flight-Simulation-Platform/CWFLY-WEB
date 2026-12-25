"""设备指纹封禁（对齐 Node src/services/deviceBan.js）。

证据链来源：
- `User.registerFp`          注册时指纹
- `LoginLog.deviceFp`        每次登录指纹（取最近 200 条）
- `SecurityEvent.deviceFp`   安全事件指纹（取最近 200 条）

注意：`DeviceBan` 表的主列名是 **`fp`**（prisma `DeviceBan.fp`）。
已存在的 `app/services/device_ban.py` 使用的列名是 `deviceFp`，属于另一条调用链，
本文件不修改它，仅服务于 /api/admin 的设备封禁管理接口。

缓存：进程内 Set + 写操作即时刷新（与 Node 的 60s 定时兜底等价，
Python 端在启动/写操作后刷新；未命中缓存时 fail-open）。
"""
from __future__ import annotations

import datetime as dt
import time
from typing import Any, Optional

from sqlalchemy import text

from app.db.session import SessionLocal

_fp_cache: set[str] = set()
_last_refresh = 0


async def refresh_device_bans() -> int:
    """全量刷新设备指纹黑名单缓存（对齐 Node `refreshDeviceBans`）。"""
    global _fp_cache, _last_refresh
    try:
        async with SessionLocal() as db:
            rows = (await db.execute(text("SELECT `fp` FROM `DeviceBan`"))).all()
        _fp_cache = {str(r._mapping["fp"] or "").strip() for r in rows if r._mapping["fp"]}
        _last_refresh = int(time.time() * 1000)
        return len(_fp_cache)
    except Exception:  # noqa: BLE001 - 与 Node 一致：刷新失败保留旧缓存
        return len(_fp_cache)


async def ensure_device_bans_loaded() -> None:
    if _last_refresh == 0:
        await refresh_device_bans()


def is_fp_banned(fp: Optional[str]) -> bool:
    """判断设备指纹是否被封禁（空指纹不拦截，避免误伤无指纹客户端）。"""
    if not fp:
        return False
    return str(fp).strip() in _fp_cache


async def ban_device_fp(fp: Any, reason: str = "", banned_by: str = "system") -> Optional[dict[str, str]]:
    """封禁单个设备指纹（幂等 upsert，对齐 Node `banDeviceFp`）。"""
    value = str(fp or "").strip()
    if not value:
        return None
    async with SessionLocal() as db:
        await db.execute(
            text(
                "INSERT INTO `DeviceBan` (`fp`, `reason`, `bannedBy`, `bannedAt`) "
                "VALUES (:fp, :reason, :by, :at) ON DUPLICATE KEY UPDATE "
                "`reason` = VALUES(`reason`), `bannedBy` = VALUES(`bannedBy`)"
            ),
            {
                "fp": value,
                "reason": reason or "",
                "by": banned_by or "",
                "at": dt.datetime.utcnow(),
            },
        )
        await db.commit()
    _fp_cache.add(value)
    return {"fp": value}


async def collect_user_device_fps(cid: Any) -> list[str]:
    """收集一个用户关联的全部设备指纹（注册 + 登录日志 + 安全事件）。"""
    uid = str(cid or "")
    if not uid:
        return []
    fps: list[str] = []
    seen: set[str] = set()

    def _add(value: Any) -> None:
        item = str(value or "").strip()
        if item and item not in seen:
            seen.add(item)
            fps.append(item)

    async with SessionLocal() as db:
        row = (
            await db.execute(text("SELECT `registerFp` FROM `User` WHERE `cid` = :cid"), {"cid": uid})
        ).first()
        if row is not None:
            _add(row._mapping.get("registerFp"))
        logs = (
            await db.execute(
                text(
                    "SELECT `deviceFp` FROM `LoginLog` WHERE `userId` = :cid "
                    "ORDER BY `id` DESC LIMIT 200"
                ),
                {"cid": uid},
            )
        ).all()
        for item in logs:
            _add(item._mapping.get("deviceFp"))
        events = (
            await db.execute(
                text(
                    "SELECT `deviceFp` FROM `SecurityEvent` WHERE `userId` = :cid "
                    "ORDER BY `id` DESC LIMIT 200"
                ),
                {"cid": uid},
            )
        ).all()
        for item in events:
            _add(item._mapping.get("deviceFp"))
    return fps


RECENT_LOGIN_IP_LIMIT = 3


async def collect_user_ips(cid: Any) -> list[str]:
    """收集一个账号关联的「主要来源 IP」：注册 IP + 最近 3 个不同登录 IP。

    F-03 收窄：以前收集最近 200 条登录日志里的全部不同 IP，可能连带封掉共享 NAT /
    动态出口的无关用户；现在只保留注册 IP + 最近 3 个不同登录 IP（仍覆盖主要来源）。
    """
    uid = str(cid or "").strip()
    if not uid:
        return []
    ips: list[str] = []
    seen: set[str] = set()

    def _add(value: Any) -> None:
        item = str(value or "").strip()
        if item and item not in seen:
            seen.add(item)
            ips.append(item)

    async with SessionLocal() as db:
        row = (
            await db.execute(text("SELECT `registerIp` FROM `User` WHERE `cid` = :cid"), {"cid": uid})
        ).first()
        if row is not None:
            _add(row._mapping.get("registerIp"))
        logs = (
            await db.execute(
                text(
                    "SELECT `ip` FROM `LoginLog` WHERE `userId` = :cid "
                    "ORDER BY `id` DESC LIMIT 30"
                ),
                {"cid": uid},
            )
        ).all()
        login_added = 0
        for item in logs:
            ip = str(item._mapping.get("ip") or "").strip()
            if not ip or ip in seen:
                continue
            _add(ip)
            login_added += 1
            if login_added >= RECENT_LOGIN_IP_LIMIT:
                break
    return ips


async def ban_user_devices(cid: Any, reason: str = "", banned_by: str = "system") -> list[str]:
    """封禁用户全部设备指纹，返回实际封禁的指纹列表。

    安全（F-03）：除设备指纹外，同时写入账号标记 ``cid:<cid>`` 与主要来源 IP 标记
    ``ip:<ip>``（DeviceBan.fp 列），使「省略/更换 X-Device-Fp」无法绕过账号/来源封禁。
    标记不包含在返回值 ``bannedFps`` 中（保持调用方语义：返回的是真实设备指纹）。
    """
    banned: list[str] = []
    for fp in await collect_user_device_fps(cid):
        try:
            await ban_device_fp(fp, reason, banned_by)
            banned.append(fp)
        except Exception:  # noqa: BLE001 - 单条失败不影响其余（对齐 Node）
            continue
    uid = str(cid or "").strip()
    markers: list[str] = [f"cid:{uid}"] if uid else []
    for ip in await collect_user_ips(cid):
        markers.append(f"ip:{ip}")
    for marker in markers:
        try:
            await ban_device_fp(marker, reason, banned_by)
        except Exception:  # noqa: BLE001
            continue
    return banned


def _utcnow():
    return dt.datetime.utcnow()


__all__ = [
    "refresh_device_bans",
    "ensure_device_bans_loaded",
    "is_fp_banned",
    "ban_device_fp",
    "collect_user_device_fps",
    "collect_user_ips",
    "RECENT_LOGIN_IP_LIMIT",
    "ban_user_devices",
]
