"""QQ 绑定核心逻辑单元测试（不连接数据库、不访问网络）。"""
from __future__ import annotations

import asyncio
import datetime as dt
from typing import Any

import pytest
from sqlalchemy.exc import IntegrityError

from app.config import settings
from app.core import binding_gate
from app.services import qq_binding as svc
from app.services.qq_binding import QQBindError

CST = dt.timezone(dt.timedelta(hours=8))


class _Row:
    def __init__(self, mapping: dict[str, Any]):
        self._mapping = mapping


class _Result:
    def __init__(self, rows: list[Any] | None = None, rowcount: int = 0):
        self._rows = list(rows or [])
        self.rowcount = rowcount

    def first(self) -> Any:
        return self._rows[0] if self._rows else None

    def all(self) -> list[Any]:
        return list(self._rows)


class FakeDB:
    """按 SQL 文本分派的极简内存库，覆盖 qq_binding 服务用到的语句。"""

    def __init__(self) -> None:
        self.now = dt.datetime(2027, 1, 1, 12, 0, 0)  # 数据库本地时间（无时区）
        self.users: dict[int, dict[str, Any]] = {
            1: {
                "id": 1,
                "cid": "1001",
                "username": "alice",
                "qq": "",
                "qqBindRequired": 0,
                "avatar": "",
                "rating": 0,
                "permissions": "",
                "createdAt": self.now,
            },
            2: {
                "id": 2,
                "cid": "1002",
                "username": "bob",
                "qq": "",
                "qqBindRequired": 0,
                "avatar": "",
                "rating": 0,
                "permissions": "",
                "createdAt": self.now,
            },
        }
        self.codes: list[dict[str, Any]] = []
        self.bindings: list[dict[str, Any]] = []
        self.audits: list[dict[str, Any]] = []
        self._next_code_id = 1
        self._next_bind_code_id = 1
        self.commits = 0
        self.rollbacks = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1

    async def close(self) -> None:
        return None

    def _user_by_id(self, uid: Any) -> dict[str, Any] | None:
        return self.users.get(int(uid))

    def _user_by_cid(self, cid: Any) -> dict[str, Any] | None:
        for user in self.users.values():
            if str(user["cid"]) == str(cid):
                return user
        return None

    def _binding_for(self, *, uid: Any = None, qq: Any = None) -> dict[str, Any] | None:
        for binding in self.bindings:
            if uid is not None and int(binding["user_id"]) == int(uid):
                return binding
            if qq is not None and str(binding["qq"]) == str(qq):
                return binding
        return None

    async def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> _Result:
        sql = " ".join(str(stmt).split())
        p = params or {}

        if sql == "SELECT NOW(3) AS `now`":
            return _Result([_Row({"now": self.now})])

        # 用户 + 绑定联合查询（issue_code / get_status）
        if "FROM `User` u LEFT JOIN qq_bindings b ON b.user_id = u.id" in sql and "WHERE u.cid = :cid" in sql:
            user = self._user_by_cid(p.get("cid"))
            if not user:
                return _Result()
            row = dict(user)
            binding = self._binding_for(uid=user["id"])
            row["bound_qq"] = binding["qq"] if binding else None
            row["bound_at"] = binding["bound_at"] if binding else None
            row["bound_group_id"] = (binding or {}).get("bound_group_id")
            return _Result([_Row(row)])

        # 最近一次发码
        if sql.startswith("SELECT created_at FROM qq_bind_codes WHERE user_id = :uid"):
            rows = [c for c in self.codes if int(c["user_id"]) == int(p["uid"])]
            rows.sort(key=lambda c: c["id"], reverse=True)
            return _Result([_Row({"created_at": rows[0]["created_at"]})] if rows else [])

        # 当日发码次数
        if sql.startswith("SELECT COUNT(*) AS c FROM qq_bind_codes WHERE user_id = :uid"):
            day_start = p["day_start"]
            count = sum(
                1
                for c in self.codes
                if int(c["user_id"]) == int(p["uid"]) and c["created_at"] >= day_start
            )
            return _Result([_Row({"c": count})])

        # 作废旧码
        if sql.startswith("UPDATE qq_bind_codes SET status = 'revoked' WHERE user_id = :uid"):
            n = 0
            for c in self.codes:
                if int(c["user_id"]) == int(p["uid"]) and c["status"] == "active":
                    c["status"] = "revoked"
                    n += 1
            return _Result(rowcount=n)

        # 插入验证码
        if sql.startswith("INSERT INTO qq_bind_codes"):
            self.codes.append(
                {
                    "id": self._next_code_id,
                    "user_id": int(p["uid"]),
                    "code_hash": p["code_hash"],
                    "status": "active",
                    "attempts": 0,
                    "max_attempts": int(p["max_attempts"]),
                    "expires_at": p["expires_at"],
                    "used_at": None,
                    "used_qq": None,
                    "created_at": self.now,
                    "created_ip": p.get("ip"),
                }
            )
            self._next_code_id += 1
            return _Result(rowcount=1)

        # 审计写入
        if sql.startswith("INSERT INTO qq_bind_audit"):
            action = p.get("action")
            result = p.get("result")
            if action is None and "'bind_rate_limited'" in sql:
                action = "bind_rate_limited"
                result = "rate_limited"
            self.audits.append(
                {
                    "user_id": p.get("user_id"),
                    "qq": p.get("qq"),
                    "action": action,
                    "result": result,
                    "actor_type": p.get("actor_type"),
                    "actor_id": p.get("actor_id") if "actor_id" in p else p.get("aid"),
                    "group_id": p.get("group_id") if "group_id" in p else p.get("gid"),
                    "ip": p.get("ip"),
                    "detail": p.get("detail"),
                    "created_at": self.now,
                }
            )
            return _Result(rowcount=1)

        # 活跃验证码
        if sql.startswith("SELECT expires_at FROM qq_bind_codes WHERE user_id = :uid AND status = 'active'"):
            rows = [
                c
                for c in self.codes
                if int(c["user_id"]) == int(p["uid"])
                and c["status"] == "active"
                and c["expires_at"] > p["now"]
                and int(c["attempts"]) < int(c["max_attempts"])
            ]
            rows.sort(key=lambda c: c["id"], reverse=True)
            return _Result([_Row({"expires_at": rows[0]["expires_at"]})] if rows else [])

        # 频率限制统计
        if sql.startswith("SELECT COUNT(*) AS c FROM qq_bind_audit WHERE qq = :qq"):
            count = sum(
                1
                for a in self.audits
                if str(a.get("qq")) == str(p["qq"])
                and a.get("action") in ("bind_failed", "bind_success")
                and a["created_at"] >= p["cutoff"]
            )
            return _Result([_Row({"c": count})])

        if sql.startswith("SELECT COUNT(*) AS c FROM qq_bind_audit WHERE group_id = :gid"):
            count = sum(
                1
                for a in self.audits
                if str(a.get("group_id")) == str(p["gid"])
                and a.get("action") in ("bind_failed", "bind_success")
                and a["created_at"] >= p["cutoff"]
            )
            return _Result([_Row({"c": count})])

        # 按 hash 查验证码（FOR UPDATE）
        if sql.startswith("SELECT id, user_id, status, attempts, max_attempts, expires_at, used_qq FROM qq_bind_codes WHERE code_hash"):
            for c in self.codes:
                if c["code_hash"] == p["h"]:
                    return _Result([_Row(dict(c))])
            return _Result()

        # 按 qq / user_id 查绑定
        if sql.startswith("SELECT user_id, qq, bound_at FROM qq_bindings WHERE qq = :qq"):
            binding = self._binding_for(qq=p["qq"])
            return _Result([_Row(dict(binding))] if binding else [])

        if sql.startswith("SELECT user_id, qq FROM qq_bindings WHERE qq = :qq"):
            binding = self._binding_for(qq=p["qq"])
            return _Result([_Row(dict(binding))] if binding else [])

        if sql.startswith("SELECT user_id, qq, bound_at FROM qq_bindings WHERE user_id = :uid"):
            binding = self._binding_for(uid=p["uid"])
            return _Result([_Row(dict(binding))] if binding else [])

        # 用户查询
        if sql.startswith("SELECT cid, username FROM `User` WHERE id = :uid"):
            user = self._user_by_id(p["uid"])
            return _Result([_Row({"cid": user["cid"], "username": user["username"]})] if user else [])

        if sql.startswith("SELECT id, cid, username FROM `User` WHERE id = :uid"):
            user = self._user_by_id(p["uid"])
            return _Result([_Row(user)] if user else [])

        if sql == "UPDATE qq_bind_codes SET status = 'revoked' WHERE id = :id":
            for c in self.codes:
                if c["id"] == p["id"]:
                    c["status"] = "revoked"
                    return _Result(rowcount=1)
            return _Result()

        # 累计失败次数
        if sql.startswith("UPDATE qq_bind_codes SET attempts = :attempts, status = 'expired'"):
            for c in self.codes:
                if c["id"] == p["id"]:
                    c["attempts"] = p["attempts"]
                    c["status"] = "expired"
                    return _Result(rowcount=1)
            return _Result()

        if sql.startswith("UPDATE qq_bind_codes SET attempts = :attempts, status = CASE"):
            for c in self.codes:
                if c["id"] == p["id"]:
                    c["attempts"] = p["attempts"]
                    if p["attempts"] >= c["max_attempts"]:
                        c["status"] = "revoked"
                    return _Result(rowcount=1)
            return _Result()

        # 条件核销
        if sql.startswith("UPDATE qq_bind_codes SET status = 'used'"):
            for c in self.codes:
                if (
                    c["id"] == p["id"]
                    and c["status"] == "active"
                    and c["attempts"] < c["max_attempts"]
                    and c["expires_at"] > p["now"]
                ):
                    c["status"] = "used"
                    c["used_at"] = p["now"]
                    c["used_qq"] = p["qq"]
                    return _Result(rowcount=1)
            return _Result(rowcount=0)

        # 新增绑定（执行唯一约束）
        if sql.startswith("INSERT INTO qq_bindings"):
            if any(int(b["user_id"]) == int(p["uid"]) for b in self.bindings):
                raise IntegrityError("INSERT", {}, Exception("Duplicate entry for key 'uk_user'"))
            if any(str(b["qq"]) == str(p["qq"]) for b in self.bindings):
                raise IntegrityError("INSERT", {}, Exception("Duplicate entry for key 'uk_qq'"))
            self.bindings.append(
                {
                    "id": self._next_bind_code_id,
                    "user_id": int(p["uid"]),
                    "qq": str(p["qq"]),
                    "bind_code_id": p["code_id"],
                    "bound_group_id": p["gid"],
                    "method": "code",
                    "bound_at": self.now,
                }
            )
            self._next_bind_code_id += 1
            return _Result(rowcount=1)

        # 更新 User.qq 镜像与头像
        if sql.startswith("UPDATE `User` SET qq = :qq"):
            user = self._user_by_id(p["uid"])
            if user:
                user["qq"] = p["qq"]
                if not str(user.get("avatar") or "").startswith("/uploads/avatars/"):
                    user["avatar"] = p["avatar"]
            return _Result(rowcount=1)

        if sql.startswith("SELECT bound_at FROM qq_bindings WHERE user_id = :uid"):
            binding = self._binding_for(uid=p["uid"])
            return _Result([_Row({"bound_at": binding["bound_at"]})] if binding else [])

        # 管理端
        if sql.startswith("SELECT b.user_id, b.qq, u.cid FROM qq_bindings b JOIN `User` u"):
            binding = self._binding_for(uid=p["uid"])
            user = self._user_by_id(p["uid"])
            if binding and user:
                return _Result([_Row({"user_id": binding["user_id"], "qq": binding["qq"], "cid": user["cid"]})])
            return _Result()

        if sql.startswith("DELETE FROM qq_bindings WHERE user_id = :uid"):
            before = len(self.bindings)
            self.bindings = [b for b in self.bindings if int(b["user_id"]) != int(p["uid"])]
            return _Result(rowcount=before - len(self.bindings))

        if sql.startswith("UPDATE `User` SET qq = ''"):
            user = self._user_by_id(p["uid"])
            if user:
                user["qq"] = ""
                if not str(user.get("avatar") or "").startswith("/uploads/avatars/"):
                    user["avatar"] = ""
            return _Result(rowcount=1)

        raise AssertionError(f"FakeDB 未实现 SQL: {sql}")


def _enable(monkeypatch: Any, **kwargs: Any) -> None:
    defaults = {
        "QQ_BIND_ENABLED": True,
        "QQ_BIND_ENFORCE": True,
        "QQ_BIND_REQUIRE_NEW_USERS": False,
        "QQ_BIND_CODE_TTL_SECONDS": 600,
        "QQ_BIND_CODE_COOLDOWN_SECONDS": 60,
        "QQ_BIND_CODE_MAX_ATTEMPTS": 5,
        "QQ_BIND_CODE_DAILY_LIMIT": 10,
        "QQ_BIND_QQ_RATE_PER_MIN": 3,
        "QQ_BIND_GROUP_RATE_PER_MIN": 10,
        "QQ_BIND_ALLOWED_GROUP_IDS": "868785291",
        "QQ_BIND_PEPPER": "unit-test-pepper",
    }
    defaults.update(kwargs)
    for key, value in defaults.items():
        monkeypatch.setattr(settings, key, value, raising=False)


def test_helpers_and_mask() -> None:
    assert svc.normalize_code(" k7m4-q2xw ") == "K7M4Q2XW"
    assert svc.normalize_code("K7M4Q2X") is None
    assert svc.normalize_code("K7M4Q2X0") is None  # 0 不在字符集
    assert svc.mask_qq("12345645") == "123***45"
    assert svc.mask_qq("") is None
    assert svc.format_iso(dt.datetime(2027, 1, 1, 12, 0, 0)) == "2027-01-01T12:00:00+08:00"
    assert svc.first_allowed_group() == "868785291"


def test_code_issue_only_stores_hash(monkeypatch: Any) -> None:
    _enable(monkeypatch)
    db = FakeDB()
    result = asyncio.run(svc.issue_code(db, "1001", ip="1.2.3.4"))
    assert len(result["code"]) == 8
    assert result["groupId"] == "868785291"
    assert result["ttlSeconds"] == 600
    assert db.codes and db.codes[0]["code_hash"] != result["code"]
    assert len(db.codes[0]["code_hash"]) == 64
    assert any(a["action"] == "code_issued" for a in db.audits)
    status = asyncio.run(svc.get_status(db, "1001"))
    assert status["bound"] is False
    assert status["codeActive"] is True


def test_issue_cooldown_and_already_bound(monkeypatch: Any) -> None:
    _enable(monkeypatch)
    db = FakeDB()
    asyncio.run(svc.issue_code(db, "1001"))
    with pytest.raises(QQBindError) as exc:
        asyncio.run(svc.issue_code(db, "1001"))
    assert exc.value.code == "rate_limited" and exc.value.status_code == 429

    db2 = FakeDB()
    db2.bindings.append({"user_id": 1, "qq": "12345645", "bound_at": db.now})
    with pytest.raises(QQBindError) as exc2:
        asyncio.run(svc.issue_code(db2, "1001"))
    assert exc2.value.code == "already_bound"


def test_bind_success_idempotent_and_status(monkeypatch: Any) -> None:
    _enable(monkeypatch)
    db = FakeDB()
    issued = asyncio.run(svc.issue_code(db, "1001"))
    result = asyncio.run(
        svc.bind_code(db, qq="12345645", code=issued["code"], group_id="868785291", message_id="m1")
    )
    assert result["result"] == "bound"
    assert result["cid"] == "1001" and result["qqMasked"] == "123***45"
    assert db.users[1]["qq"] == "12345645"
    assert db.users[1]["avatar"].startswith("https://q1.qlogo.cn/")
    assert len(db.bindings) == 1 and db.bindings[0]["qq"] == "12345645"
    assert db.codes[0]["status"] == "used" and db.codes[0]["used_qq"] == "12345645"

    # 同一验证码、同一 QQ 重复发送：幂等成功，不重复写绑定
    replay = asyncio.run(
        svc.bind_code(db, qq="12345645", code=issued["code"], group_id="868785291", message_id="m2")
    )
    assert replay["result"] == "already_bound_same"
    assert len(db.bindings) == 1

    status = asyncio.run(svc.get_status(db, "1001"))
    assert status["bound"] is True
    assert status["qqMasked"] == "123***45"
    assert status["boundGroupId"] == "868785291"


def test_bind_invalid_expired_and_attempts(monkeypatch: Any) -> None:
    _enable(monkeypatch)
    db = FakeDB()
    issued = asyncio.run(svc.issue_code(db, "1001"))
    bad = asyncio.run(
        svc.bind_code(db, qq="12345645", code="ZZZZZZZZ", group_id="868785291", message_id="m1")
    )
    assert bad["result"] == "code_invalid"

    code = db.codes[0]
    code["expires_at"] = db.now - dt.timedelta(seconds=1)
    expired = asyncio.run(
        svc.bind_code(db, qq="12345645", code=issued["code"], group_id="868785291", message_id="m2")
    )
    assert expired["result"] == "code_expired"
    assert code["status"] == "expired"

    # 达到上限的活跃码
    db2 = FakeDB()
    issued2 = asyncio.run(svc.issue_code(db2, "1001"))
    db2.codes[0]["attempts"] = 5
    limited = asyncio.run(
        svc.bind_code(db2, qq="12345645", code=issued2["code"], group_id="868785291", message_id="m3")
    )
    assert limited["result"] == "code_attempts_exceeded"
    assert db2.codes[0]["status"] == "revoked"


def test_bind_qq_taken_and_group_whitelist(monkeypatch: Any) -> None:
    _enable(monkeypatch)
    db = FakeDB()
    db.bindings.append({"user_id": 2, "qq": "12345645", "bound_at": db.now})
    issued = asyncio.run(svc.issue_code(db, "1001"))
    taken = asyncio.run(
        svc.bind_code(db, qq="12345645", code=issued["code"], group_id="868785291", message_id="m1")
    )
    assert taken["result"] == "qq_taken"
    assert len(db.bindings) == 1

    denied = asyncio.run(
        svc.bind_code(db, qq="12345645", code=issued["code"], group_id="999999", message_id="m2")
    )
    assert denied["result"] == "group_not_allowed"


def test_bind_rate_limit(monkeypatch: Any) -> None:
    _enable(monkeypatch)
    db = FakeDB()
    issued = asyncio.run(svc.issue_code(db, "1001"))
    for i in range(3):
        db.audits.append(
            {
                "user_id": None,
                "qq": "12345645",
                "action": "bind_failed",
                "result": "code_invalid",
                "group_id": "868785291",
                "created_at": db.now,
            }
        )
    out = asyncio.run(
        svc.bind_code(db, qq="12345645", code=issued["code"], group_id="868785291", message_id="m1")
    )
    assert out["result"] == "rate_limited"
    assert db.codes[0]["status"] == "active"
    assert any(a["action"] == "bind_rate_limited" for a in db.audits)


def test_admin_unbind_clears_binding_avatar_and_code(monkeypatch: Any) -> None:
    _enable(monkeypatch)
    db = FakeDB()
    issued = asyncio.run(svc.issue_code(db, "1001"))
    asyncio.run(svc.bind_code(db, qq="12345645", code=issued["code"], group_id="868785291"))
    # 模拟绑定后残留一个 active 码，管理端解绑时必须一并作废
    db.codes[0]["status"] = "active"
    result = asyncio.run(
        svc.admin_unbind(db, admin_cid="9001", user_id=1, reason="  用户申诉  ", ip="1.2.3.4")
    )
    assert result == {"ok": True}
    assert db.bindings == []
    assert db.users[1]["qq"] == "" and db.users[1]["avatar"] == ""
    assert all(c["status"] != "active" for c in db.codes if c["user_id"] == 1)
    audit = [a for a in db.audits if a["action"] == "admin_unbind"]
    assert audit and audit[-1]["detail"] == "用户申诉"

    with pytest.raises(QQBindError) as exc:
        asyncio.run(svc.admin_unbind(db, admin_cid="9001", user_id=1, reason=" "))
    assert exc.value.code == "reason_required"


def test_gate_helpers() -> None:
    assert binding_gate._normalize_path("/api//profile/") == "/api/profile"
    assert binding_gate._is_whitelisted("GET", "/api/profile") is True
    assert binding_gate._is_whitelisted("HEAD", "/api/profile") is True
    assert binding_gate._is_whitelisted("PUT", "/api/profile/info") is False
    assert binding_gate._is_whitelisted("GET", "/api/qq/bind/status") is True
    assert binding_gate._is_whitelisted("GET", "/api/admin/users") is False
    assert binding_gate._has_valid_admin_access(8, "user") is True
    assert binding_gate._has_valid_admin_access(8, "") is False
    assert binding_gate._has_valid_admin_access(7, "user") is False


def test_create_user_and_payload_carry_qq_bind_required() -> None:
    """新用户标记必须随创建写入、随登录/me 的 user 对象返回。"""
    from app.routers.auth import user_payload
    from app.services import users as users_svc

    assert "qqBindRequired" in users_svc._CRED_SQL
    assert "qqBindRequired" in users_svc._PUBLIC_COLS

    class _DB:
        def __init__(self) -> None:
            self.calls: list[tuple[str, dict[str, Any]]] = []
            self.committed = False

        async def execute(self, stmt: Any, params: dict[str, Any]) -> None:
            self.calls.append((str(stmt), dict(params)))

        async def commit(self) -> None:
            self.committed = True

    async def _run(flag: int | None) -> tuple[dict[str, Any], _DB]:
        db = _DB()
        data: dict[str, Any] = {"cid": "1234", "username": "newbie", "password": "x"}
        if flag is not None:
            data["qqBindRequired"] = flag
        created = await users_svc.create_user(db, data)
        return created, db

    created1, db1 = asyncio.run(_run(1))
    assert created1["qqBindRequired"] == 1
    sql1, params1 = db1.calls[0]
    assert "qqBindRequired" in sql1 and params1["qqBindRequired"] == 1
    assert db1.committed is True

    created0, db0 = asyncio.run(_run(None))
    assert created0["qqBindRequired"] == 0
    assert db0.calls[0][1]["qqBindRequired"] == 0

    base = {
        "cid": "1234", "username": "newbie", "rating": 0, "permissions": "",
        "fsdLevel": 0, "createdAt": dt.datetime(2027, 1, 2), "two_factor_enabled": 0,
    }
    assert user_payload({**base, "qqBindRequired": 1})["qqBindRequired"] is True
    assert user_payload(base)["qqBindRequired"] is False



def test_new_user_flag_status_and_gate_matrix(monkeypatch: Any) -> None:
    """新用户标记在关闭全局强制时单独生效；老用户与管理员/已绑定不受影响。"""
    _enable(monkeypatch, QQ_BIND_ENFORCE=False, QQ_BIND_REQUIRE_NEW_USERS=True)
    db = FakeDB()
    db.users[1]["qqBindRequired"] = 1

    new_status = asyncio.run(svc.get_status(db, "1001"))
    assert new_status["qqBindRequired"] is True
    assert new_status["enforce"] is True
    old_status = asyncio.run(svc.get_status(db, "1002"))
    assert old_status["qqBindRequired"] is False
    assert old_status["enforce"] is False

    assert binding_gate._should_block(
        enabled=True, enforce=False, require_new=True, qq_bind_required=True,
        has_binding=False, admin=False,
    ) is True
    assert binding_gate._should_block(
        enabled=True, enforce=False, require_new=True, qq_bind_required=False,
        has_binding=False, admin=False,
    ) is False
    assert binding_gate._should_block(
        enabled=True, enforce=True, require_new=False, qq_bind_required=False,
        has_binding=False, admin=False,
    ) is True
    assert binding_gate._should_block(
        enabled=True, enforce=True, require_new=True, qq_bind_required=True,
        has_binding=True, admin=False,
    ) is False
    assert binding_gate._should_block(
        enabled=True, enforce=True, require_new=True, qq_bind_required=True,
        has_binding=False, admin=True,
    ) is False
    assert binding_gate._should_block(
        enabled=False, enforce=True, require_new=True, qq_bind_required=True,
        has_binding=False, admin=False,
    ) is False
