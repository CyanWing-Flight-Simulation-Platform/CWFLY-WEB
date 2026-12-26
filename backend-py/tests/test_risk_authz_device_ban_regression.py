"""task-22 紧急回归：F-03 历史设备指纹兜底误伤（CID 5966 / 1234）与显式封禁键。"""
from __future__ import annotations

import asyncio
from typing import Any

from app.services import device_ban
from app.services.device_ban import is_device_banned


class _Row:
    def __init__(self, mapping: dict[str, Any]):
        self._mapping = mapping


class _Result:
    def __init__(self, rows: list[Any] | None = None):
        self._rows = list(rows or [])

    def first(self) -> Any:
        return self._rows[0] if self._rows else None

    def all(self) -> list[Any]:
        return list(self._rows)


class _Ctx:
    def __init__(self, db: Any):
        self.db = db

    async def __aenter__(self) -> Any:
        return self.db

    async def __aexit__(self, *exc: Any) -> bool:
        return False


class _BanDB:
    """只应查询 DeviceBan；若仍走历史兜底，历史查询会返回“被封”的旧指纹（旧代码因此误伤）。"""

    def __init__(self, banned: set[str]):
        self.banned = set(banned)
        self.sql: list[str] = []
        self.key_queries: list[list[str]] = []

    async def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> _Result:
        sql = str(stmt)
        p = params or {}
        self.sql.append(sql)
        if "DeviceBan" in sql and " IN (" in sql:
            keys = [str(v) for v in p.values()]
            self.key_queries.append(keys)
            return _Result([_Row({"id": 1})] if any(k in self.banned for k in keys) else [])
        if "registerFp" in sql:
            return _Result([_Row({"fp": "5e1befa7"})])
        if "`deviceFp`" in sql and "LoginLog" in sql:
            return _Result(
                [
                    _Row({"fp": "5e1befa7"}),
                    _Row({"fp": "2287adf4"}),
                    _Row({"fp": "fp-msfqdqni-u6kc7341pl"}),
                ]
            )
        if "`deviceFp`" in sql and "SecurityEvent" in sql:
            return _Result([_Row({"fp": "5e1befa7"})])
        return _Result()


# 2026-08-21 “删除用户并封禁设备”留下的 3 条旧 DeviceBan 行（不含任何 cid:/ip: 标记）
OLD_BANS = {"2287adf4", "5e1befa7", "fp-msfqdqni-u6kc7341pl"}


def _run(monkeypatch: Any, db: _BanDB, *args: Any, **kwargs: Any) -> bool:
    monkeypatch.setattr(device_ban, "SessionLocal", lambda: _Ctx(db))
    return asyncio.run(is_device_banned(*args, **kwargs))


def test_f03_history_fp_5966_not_blocked(monkeypatch: Any) -> None:
    db = _BanDB(OLD_BANS)
    # 5966 场景：当前指纹 e3037c06 不在 DeviceBan；历史 5e1befa7 命中旧记录
    assert _run(monkeypatch, db, "e3037c06", ip="106.91.86.40", cid="5966") is False
    assert db.key_queries == [["e3037c06", "cid:5966"]]
    assert all("DeviceBan" in s for s in db.sql)
    assert not any(("LoginLog" in s or "SecurityEvent" in s or "registerFp" in s) for s in db.sql)


def test_f03_history_fp_1234_not_blocked(monkeypatch: Any) -> None:
    # 带当前指纹：仅 current fp + cid 标记；历史命中 3 条旧封禁不再参与
    db = _BanDB(OLD_BANS)
    assert _run(monkeypatch, db, "current-fp-1234", ip="106.91.86.41", cid="1234") is False
    assert db.key_queries == [["current-fp-1234", "cid:1234"]]
    assert all("DeviceBan" in s for s in db.sql)
    # 无指纹客户端：仅 cid:1234 + ip:106.91.86.41 显式键；IP 未被标记 → 放行
    db2 = _BanDB(OLD_BANS)
    assert _run(monkeypatch, db2, "", ip="106.91.86.41", cid="1234") is False
    assert db2.key_queries == [["cid:1234", "ip:106.91.86.41"]]
    assert all("DeviceBan" in s for s in db2.sql)


def test_f03_history_fp_without_cid_not_blocked(monkeypatch: Any) -> None:
    # 不带 cid 时也不得因历史指纹误伤（历史指纹完全不参与）
    db = _BanDB(OLD_BANS)
    assert _run(monkeypatch, db, "e3037c06", ip="106.91.86.40") is False
    assert db.key_queries == [["e3037c06"]]


def test_f03_explicit_current_fp_ban_still_blocks(monkeypatch: Any) -> None:
    db = _BanDB({"e3037c06"})
    assert _run(monkeypatch, db, "e3037c06", ip="106.91.86.40", cid="5966") is True
    assert db.key_queries == [["e3037c06", "cid:5966"]]


def test_f03_explicit_cid_marker_still_blocks(monkeypatch: Any) -> None:
    db = _BanDB({"cid:5966"})
    assert _run(monkeypatch, db, "brand-new-fp", ip="9.9.9.9", cid="5966") is True
    # 换成空指纹也仍按 cid 标记拦截
    db2 = _BanDB({"cid:5966"})
    assert _run(monkeypatch, db2, "", ip="9.9.9.9", cid="5966") is True
    assert db2.key_queries == [["cid:5966", "ip:9.9.9.9"]]


def test_f03_empty_fp_ip_marker_still_blocks(monkeypatch: Any) -> None:
    db = _BanDB({"ip:106.91.86.40"})
    assert _run(monkeypatch, db, "", ip="106.91.86.40") is True
    assert db.key_queries == [["ip:106.91.86.40"]]
    # 带指纹的普通登录不按 ip 标记拦（避免 NAT 连坐）
    db2 = _BanDB({"ip:106.91.86.40"})
    assert _run(monkeypatch, db2, "other-fp", ip="106.91.86.40") is False
    # 注册场景即使带指纹也启用 ip 标记兜底
    db3 = _BanDB({"ip:106.91.86.40"})
    assert _run(monkeypatch, db3, "other-fp", ip="106.91.86.40", ip_fallback_always=True) is True


def test_f03_linked_fps_helper_removed() -> None:
    # 根因移除守卫：不得再引入账号历史指纹兜底
    assert not hasattr(device_ban, "_linked_fps")
    assert not hasattr(device_ban, "HISTORY_FP_LIMIT")
