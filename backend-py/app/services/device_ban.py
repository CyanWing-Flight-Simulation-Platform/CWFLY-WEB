"""设备封禁查询（F-03 加固，对齐 Node src/services/deviceBan.js 的行为语义）。

- 直接查 DeviceBan 表（列名：fp / reason / bannedBy / bannedAt）。
- 查询异常一律放行（fail-open），与 Node 版「缓存未命中不阻塞」一致。
- 安全（F-03）：空指纹不再直接视为「未封禁」。仅按本次请求的显式封禁键判断：
  * 当前设备指纹 fp：管理员手动封禁单个指纹时，持有该指纹的请求仍会被拦；
  * ``cid:<cid>``：账号级封禁标记（ban_user_devices 写入）→ 省略/更换指纹仍按账号拦截；
  * ``ip:<ip>``：主要来源 IP 标记（ban_user_devices 写入）→ 仅空指纹/注册场景兜底。
- 语义（task-22 紧急修正）：**不再追溯账号历史设备指纹**（原 `_linked_fps` 兜底已移除）。
  旧/共享/发生过碰撞的历史指纹命中 DeviceBan，不应连坐当前设备与账号——曾导致
  CID 5966、1234 被 2026-08-21 的旧封禁记录误伤而无法登录。手动封禁单个指纹的语义为
  「当前指纹命中仍封；更换指纹后不追溯」；「删除用户并封禁设备」由 ``cid:``/``ip:``
  标记覆盖。
"""
from __future__ import annotations

from typing import Any, Optional

from sqlalchemy import text

from app.db.session import SessionLocal

CID_BAN_PREFIX = "cid:"
IP_BAN_PREFIX = "ip:"


def ban_marker(kind: str, value: Any) -> str:
    """构造封禁标记键（cid:... / ip:...）；空值返回空串。"""
    text_value = str(value or "").strip()
    if not text_value:
        return ""
    return f"{kind}:{text_value}"


async def _any_banned_key(db: Any, keys: list[str]) -> bool:
    """DeviceBan 中是否存在任一匹配键（精确匹配 fp 列）。"""
    clean = list(dict.fromkeys(k for k in (str(x or "").strip() for x in keys) if k))
    if not clean:
        return False
    placeholders = ", ".join(f":k{index}" for index in range(len(clean)))
    params = {f"k{index}": value for index, value in enumerate(clean)}
    row = (
        await db.execute(
            text(f"SELECT id FROM `DeviceBan` WHERE fp IN ({placeholders}) LIMIT 1"),
            params,
        )
    ).first()
    return row is not None


async def is_device_banned(
    device_fp: Optional[str],
    *,
    ip: Optional[str] = None,
    cid: Optional[str] = None,
    ip_fallback_always: bool = False,
) -> bool:
    """判断当前请求是否命中显式设备/账号/IP 封禁键。

    仅查询本次请求可确定的显式键：当前指纹 ``device_fp``、``cid:<cid>``、
    以及 ``ip:<ip>``（仅 ``device_fp`` 为空或 ``ip_fallback_always=True`` 时）。
    **不查询** User.registerFp / LoginLog / SecurityEvent 中的历史设备指纹
    （task-22：历史指纹可能属于旧设备或发生碰撞，不能作为当前封禁依据）。

    - ``device_fp`` 为空时**不会直接放行**：仍会查询 ``cid:`` 标记，并用 ``ip:`` 标记兜底；
    - ``cid`` 已知时查询账号级 ``cid:`` 标记（ban_user_devices 写入）→ 更换指纹仍拦截；
    - 带指纹的普通登录不用 ``ip:`` 标记拦（避免 NAT 连坐）；注册场景传
      ``ip_fallback_always=True``（此时无账号可查，IP 仍是必要兜底）。
    """
    fp = str(device_fp or "").strip()
    cid_text = str(cid or "").strip()
    ip_text = str(ip or "").strip()
    keys: list[str] = []
    if fp:
        keys.append(fp)
    if cid_text:
        keys.append(CID_BAN_PREFIX + cid_text)
    if ip_text and (ip_fallback_always or not fp):
        keys.append(IP_BAN_PREFIX + ip_text)
    if not keys:
        return False
    try:
        async with SessionLocal() as db:
            return await _any_banned_key(db, keys)
    except Exception:  # noqa: BLE001 - 与既有行为一致：查询异常不阻塞登录
        return False


__all__ = [
    "CID_BAN_PREFIX",
    "IP_BAN_PREFIX",
    "ban_marker",
    "is_device_banned",
]
