# -*- coding: utf-8 -*-
"""管理员用户列表 QQ 状态与删除清理测试。"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
from types import SimpleNamespace
from typing import Any

import pytest

from app.routers import admin as admin_router


class _Row:
    def __init__(self, data: dict[str, Any]) -> None:
        self._mapping = data


class _Result:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = [_Row(r) for r in rows]

    def all(self) -> list[_Row]:
        return self._rows

    def first(self) -> _Row | None:
        return self._rows[0] if self._rows else None


class _FakeDB:
    def __init__(self, user_rows: list[dict[str, Any]], log_rows: list[dict[str, Any]] | None = None) -> None:
        self.user_rows = user_rows
        self.log_rows = log_rows or []
        self.calls: list[tuple[str, dict[str, Any] | None]] = []
        self.commits = 0

    async def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> _Result:
        sql = str(stmt)
        self.calls.append((sql, params))
        if "FROM `User` u LEFT JOIN `qq_bindings`" in sql:
            status = (params or {}).get("qqStatus")
            rows = self.user_rows
            if status == "pending":
                rows = [r for r in rows if r.get("qqBindRequired") and not r.get("qq_bound")]
            return _Result(rows)
        if "FROM `LoginLog`" in sql:
            return _Result(self.log_rows)
        if "SELECT `id` FROM `User` WHERE `cid` = :cid" in sql:
            return _Result([{"id": 48}])
        return _Result([])

    async def commit(self) -> None:
        self.commits += 1


def _user_row(**overrides: Any) -> dict[str, Any]:
    row = {
        "id": 48, "cid": "4310", "username": "new_user", "rating": 0,
        "permissions": "", "fsdLevel": 0,
        "createdAt": dt.datetime(2027, 1, 3, 1, 0, 0),
        "registerIp": "203.0.113.10",
        "legacy_qq": "", "qqBindRequired": 1,
        "bound_qq": None, "bound_at": None, "bound_group_id": None,
        "method": None, "qq_bound": 0,
    }
    row.update(overrides)
    return row


def test_admin_users_returns_qq_status_and_masks() -> None:
    rows = [
        _user_row(
            id=47, cid="4320", username="bound_user",
            legacy_qq="12345678", qqBindRequired=0,
            bound_qq="50312317", qq_bound=1,
            bound_at=dt.datetime(2027, 1, 3, 1, 0, 0),
            bound_group_id="868785291", method="code",
        ),
        _user_row(id=48, cid="4310", username="new_user"),
        _user_row(id=49, cid="4330", username="legacy_user", qqBindRequired=0, legacy_qq="12345678"),
    ]
    db = _FakeDB(rows)
    resp = asyncio.run(
        admin_router.list_users(qqStatus="all", current=None, _perm=None, db=db)  # type: ignore[arg-type]
    )
    body = json.loads(resp.body)
    assert body["success"] is True
    data = body["data"]
    assert [x["cid"] for x in data] == ["4320", "4310", "4330"]

    bound = data[0]
    assert bound["qqBound"] is True
    assert bound["qqMasked"] == "503***17"
    assert bound["qqBoundAt"] == "2027-01-03T01:00:00+08:00"
    assert bound["qqBoundGroupId"] == "868785291"
    assert bound["qqBindMethod"] == "code"
    assert bound["legacyQqMasked"] is None
    assert bound["qqBindRequired"] is False
    assert "bound_qq" not in bound and "legacy_qq" not in bound and "qq" not in bound

    pending = data[1]
    assert pending["qqBound"] is False
    assert pending["qqMasked"] is None and pending["qqBoundAt"] is None
    assert pending["qqBoundGroupId"] is None and pending["qqBindMethod"] is None
    assert pending["qqBindRequired"] is True

    legacy = data[2]
    assert legacy["qqBound"] is False
    assert legacy["legacyQqMasked"] == "123***78"
    assert legacy["qqMasked"] is None

    users_sql, params = db.calls[0]
    assert "LEFT JOIN `qq_bindings`" in users_sql
    assert params == {"qqStatus": "all"}
    # 仅两次查询：用户 + 登录日志，不存在按用户循环查询绑定表的 N+1。
    assert len(db.calls) == 2


def test_admin_users_pending_filter_passes_parameter() -> None:
    db = _FakeDB([_user_row()])
    resp = asyncio.run(
        admin_router.list_users(qqStatus="pending", current=None, _perm=None, db=db)  # type: ignore[arg-type]
    )
    body = json.loads(resp.body)
    assert len(body["data"]) == 1
    assert db.calls[0][1] == {"qqStatus": "pending"}
    assert "u.`qqBindRequired` = 1" in db.calls[0][0]


def test_delete_user_cleans_binding_tables_in_same_transaction(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _FakeDB([])
    bumped: list[str] = []

    class _Request:
        async def json(self) -> dict[str, Any]:
            return {"banDevice": False}

    async def _fake_audit(*args: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(admin_router.token_state, "bump_token_epoch", lambda cid: bumped.append(cid))
    monkeypatch.setattr(admin_router, "_write_audit", _fake_audit)
    me = SimpleNamespace(rating=12, cid="1")
    resp = asyncio.run(
        admin_router.delete_user(  # type: ignore[arg-type]
            "4310", _Request(), current=me, _perm=None, _rating=None, db=db
        )
    )
    assert json.loads(resp.body)["success"] is True
    sqls = [s for s, _ in db.calls]
    assert any("DELETE FROM `qq_bindings` WHERE `user_id` = :uid" in s for s in sqls)
    assert any("DELETE FROM `qq_bind_codes` WHERE `user_id` = :uid" in s for s in sqls)
    assert any("DELETE FROM `User` WHERE `cid` = :cid" in s for s in sqls)
    assert sqls.index(next(s for s in sqls if "qq_bindings` WHERE `user_id`" in s)) < sqls.index(
        next(s for s in sqls if "DELETE FROM `User`" in s)
    )
    assert db.commits == 1
    assert bumped == ["4310"]
