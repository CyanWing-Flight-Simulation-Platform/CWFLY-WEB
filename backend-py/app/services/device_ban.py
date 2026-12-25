"""设备封禁查询（F-03 加固，对齐 Node src/services/deviceBan.js 的行为语义）。

- 直接查 DeviceBan 表（列名：fp / reason / bannedBy / bannedAt）。
- 查询异常一律放行（fail-open），与 Node 版「缓存未命中不阻塞」一致。
- 安全（F-03）：空指纹不再直接视为「未封禁」。除原始指纹外，还支持：
  * ``cid:<cid>``：账号级封禁标记（ban_user_devices 写入）→ 省略/更换指纹仍按账号拦截；
  * ``ip:<ip>``：主要来源 IP 标记（ban_user_devices 写入）→ 注册/登录的 IP 兜底；
  * 账号历史设备兜底：cid 已知时，若该账号历史上用过的任一设备指纹被直接封禁，
    也判定为封禁（覆盖管理员手工封禁单个指纹的场景）。
"""
from __future__ import annotations

from typing import Any, Optional

from sqlalchemy import text

from app.db.session import SessionLocal

CID_BAN_PREFIX = "cid:"
IP_BAN_PREFIX = "ip:"
HISTORY_FP_LIMIT = 200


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


async def _linked_fps(db: Any, cid: str) -> list[str]:
    """账号历史上关联过的设备指纹（注册 + 最近登录日志 + 最近安全事件）。"""
    fps: list[str] = []
    seen: set[str] = set()

    def _add(value: Any) -> None:
        item = str(value or "").strip()
        if item and item not in seen:
            seen.add(item)
            fps.append(item)

    row = (
        await db.execute(text("SELECT `registerFp` AS fp FROM `User` WHERE `cid` = :cid"), {"cid": cid})
    ).first()
    if row is not None:
        _add(row._mapping.get("fp"))
    for sql in (
        "SELECT `deviceFp` AS fp FROM `LoginLog` WHERE `userId` = :cid "
        f"ORDER BY `id` DESC LIMIT {HISTORY_FP_LIMIT}",
        "SELECT `deviceFp` AS fp FROM `SecurityEvent` WHERE `userId` = :cid "
        f"ORDER BY `id` DESC LIMIT {HISTORY_FP_LIMIT}",
    ):
        try:
            rows = (await db.execute(text(sql), {"cid": cid})).all()
        except Exception:  # noqa: BLE001 - 单表查询失败不影响其它来源
            continue
        for item in rows:
            _add(item._mapping.get("fp"))
    return fps


async def is_device_banned(
    device_fp: Optional[str],
    *,
    ip: Optional[str] = None,
    cid: Optional[str] = None,
    ip_fallback_always: bool = False,
) -> bool:
    """判断设备/账号/IP 是否被封禁。

    - ``device_fp`` 为空时**不会直接放行**：仍会查询 ``ip:``/``cid:`` 标记与账号历史设备；
    - ``cid`` 已知时额外做账号兜底（历史上用过的任一指纹被封禁 → 判封禁），
      因此「省略或更换 X-Device-Fp」不能绕过封禁。
    - F-03 收窄 NAT 误伤：带指纹的普通登录**不再**用 ``ip:`` 标记拦（同出口的其他账号
      不受牵连），改由 ``cid:`` 标记 + 账号历史设备兜底；``ip:`` 只在空指纹时兜底。
      注册场景传 ``ip_fallback_always=True``（此时无账号历史可查，IP 仍是必要兜底）。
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
    if not keys and not cid_text:
        return False
    try:
        async with SessionLocal() as db:
            if keys and await _any_banned_key(db, keys):
                return True
            if cid_text:
                linked = await _linked_fps(db, cid_text)
                if linked and await _any_banned_key(db, linked):
                    return True
            return False
    except Exception:  # noqa: BLE001 - 与既有行为一致：查询异常不阻塞登录
        return False


__all__ = [
    "CID_BAN_PREFIX",
    "IP_BAN_PREFIX",
    "ban_marker",
    "is_device_banned",
]
