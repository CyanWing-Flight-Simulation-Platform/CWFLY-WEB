"""风控与越权修复回归（task-17 / risk-authz-review-20261226）。

覆盖：F-01 OAuth 内置客户端与 platform_token、F-02 rating/fsdLevel 严格校验、
F-03 设备封禁空指纹/账号兜底、F-04 删除用户 bump epoch + 敏感旧 claims 分支、
F-05 2FA 锁定/挑战失败上限、F-06 在线消息授权与频控、F-07 个人中心邮箱验证限流。

纯单测：不连接数据库/网络（外部调用全部用假对象或 monkeypatch）。
"""
from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.db.session import get_db
from app.deps import CurrentUser, get_current_user, get_verified_user
from app.middleware.rate_limit import RateLimitExceeded
from app.routers import admin, admin_oauth, auth, events, online, profile, training
from app.services import (
    device_ban,
    device_fp,
    rate_limit_store,
    token_state,
    two_factor as twofa,
)
from app.services.device_ban import is_device_banned
from app.services.oauth2 import (
    get_client as get_oauth_client,
    is_builtin_client_id,
    may_issue_platform_token,
)
from app.services.token import TokenError, sign_token, verify_token


# --------------------------------------------------------------------------- #
# 测试夹具
# --------------------------------------------------------------------------- #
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


class _FakeDB:
    def __init__(self, results: list[_Result] | None = None):
        self._results = list(results or [])
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.commits = 0

    async def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> _Result:
        self.calls.append((str(stmt), dict(params or {})))
        if self._results:
            return self._results.pop(0)
        return _Result()

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        pass


class _FakeRequest:
    def __init__(
        self,
        body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        client: tuple[str, int] | None = ("1.2.3.4", 12345),
    ):
        self._body = body if body is not None else {}
        self.headers = {k.lower(): v for k, v in (headers or {}).items()}
        self.cookies: dict[str, str] = {}
        self.query_params: dict[str, str] = {}
        self.state = type("State", (), {})()
        if client is not None:
            self.client = type("Client", (), {"host": client[0], "port": client[1]})()
        else:
            self.client = None

    async def json(self) -> dict[str, Any]:
        return self._body


class _AsyncCtx:
    def __init__(self, db: Any):
        self.db = db

    async def __aenter__(self) -> Any:
        return self.db

    async def __aexit__(self, *exc: Any) -> bool:
        return False


def _superadmin() -> CurrentUser:
    return CurrentUser(cid="9000", rating=12, permissions="user")


def _subadmin() -> CurrentUser:
    return CurrentUser(cid="8000", rating=11, permissions="user")


def _app(
    router: Any,
    *,
    current: CurrentUser | None = None,
    verified: CurrentUser | None = None,
) -> FastAPI:
    app = FastAPI()
    app.include_router(router, prefix="/api")

    async def fake_db():
        yield object()

    app.dependency_overrides[get_db] = fake_db
    if current is not None:
        app.dependency_overrides[get_current_user] = lambda: current
    if verified is not None:
        app.dependency_overrides[get_verified_user] = lambda: verified
    return app


def _body(resp: Any) -> dict[str, Any]:
    return json.loads(resp.body)


# --------------------------------------------------------------------------- #
# F-01 OAuth：内置客户端只读 + platform_token 只发给内置 first-party 客户端
# --------------------------------------------------------------------------- #
def test_f01_platform_token_only_for_builtin_first_party() -> None:
    builtin = {
        "id": "cwfly_link_desktop",
        "isPublic": True,
        "enabled": True,
        "firstParty": True,
    }
    assert may_issue_platform_token(builtin) is True
    # 任意 DB 客户端即使把自己标成 firstParty / isPublic，也不能换平台 JWT
    assert may_issue_platform_token({**builtin, "id": "cwf_attacker"}) is False
    assert may_issue_platform_token({**builtin, "isPublic": False}) is False
    assert may_issue_platform_token({**builtin, "enabled": False}) is False
    assert may_issue_platform_token(None) is False
    assert is_builtin_client_id("cwfly_link_desktop") is True
    assert is_builtin_client_id("cwf_attacker") is False


def test_f01_db_firstparty_flag_cannot_self_promote() -> None:
    class DB:
        def __init__(self, row: dict[str, Any]):
            self.row = row

        async def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> _Result:
            return _Result([_Row(self.row)])

    evil = {
        "client_id": "evil",
        "name": "evil",
        "homepage": "https://evil.example",
        "redirect_uris": "https://evil.example/cb",
        "scopes": "profile openid",
        "enabled": 1,
        "isPublic": 1,
        "firstParty": 1,
    }
    got = asyncio.run(get_oauth_client(DB(evil), "evil"))
    assert got is not None
    assert got["firstParty"] is False
    assert may_issue_platform_token(got) is False

    builtin = {**evil, "client_id": "cwfly_link_desktop"}
    got2 = asyncio.run(get_oauth_client(DB(builtin), "cwfly_link_desktop"))
    assert got2 is not None
    assert got2["firstParty"] is True
    assert may_issue_platform_token(got2) is True


def test_f01_admin_oauth_rejects_builtin_update_rotate_delete() -> None:
    class BoomDB:
        async def execute(self, *args: Any, **kwargs: Any) -> Any:
            raise AssertionError("builtin client rejection must happen before DB access")

        async def commit(self) -> None:
            raise AssertionError("builtin client rejection must happen before commit")

    me = _superadmin()

    async def run() -> list[Any]:
        return [
            await admin_oauth.update_client(
                "cwfly_link_desktop",
                _FakeRequest({"name": "hijack"}),
                _admin=me,
                _perm=me,
                db=BoomDB(),
            ),
            await admin_oauth.rotate_secret(
                "cwfly_link_desktop", _admin=me, _perm=me, db=BoomDB()
            ),
            await admin_oauth.delete_client(
                "cwfly_link_desktop", _admin=me, _perm=me, db=BoomDB()
            ),
        ]

    for response in asyncio.run(run()):
        assert response.status_code == 400
        assert "内置客户端" in _body(response)["message"]


# --------------------------------------------------------------------------- #
# F-02 rating / fsdLevel 严格整数校验
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("bad", [10.9, 10.0, "10", True, False, 10, -1, 13, None])
def test_f02_rating_rejects_non_int_or_disallowed(bad: Any) -> None:
    with pytest.raises(ValueError):
        admin._validate_rating_value(bad)


@pytest.mark.parametrize("good", [0, 8, 9, 11, 12])
def test_f02_rating_allows_role_values(good: int) -> None:
    assert admin._validate_rating_value(good) == good


@pytest.mark.parametrize("bad", [1.0, True, "3", 13, -1, None])
def test_f02_fsd_level_rejects_non_int_or_out_of_range(bad: Any) -> None:
    with pytest.raises(ValueError):
        admin._validate_fsd_level_value(bad)


def test_f02_fsd_level_accepts_0_to_12() -> None:
    for value in range(0, 13):
        assert admin._validate_fsd_level_value(value) == value


def test_f02_update_user_rejects_float_rating_before_any_write(monkeypatch: Any) -> None:
    old = _Row({"cid": "1001", "username": "u", "rating": 0, "fsdLevel": 0, "email": ""})
    db = _FakeDB([_Result([old])])

    async def noop(*args: Any, **kwargs: Any) -> None:
        pass

    monkeypatch.setattr(admin, "_write_audit", noop)
    res = asyncio.run(
        admin.update_user(
            cid="1001",
            request=_FakeRequest({"rating": 10.9}),
            current=_subadmin(),
            _perm=_subadmin(),
            _rating=_subadmin(),
            db=db,
        )
    )
    assert res.status_code == 400
    assert not any(sql.lstrip().upper().startswith("UPDATE") for sql, _ in db.calls)


def test_f02_update_user_blocks_non_superadmin_promotion(monkeypatch: Any) -> None:
    old = _Row({"cid": "1001", "username": "u", "rating": 0, "fsdLevel": 0, "email": ""})
    db = _FakeDB([_Result([old])])

    async def noop(*args: Any, **kwargs: Any) -> None:
        pass

    monkeypatch.setattr(admin, "_write_audit", noop)
    res = asyncio.run(
        admin.update_user(
            cid="1001",
            request=_FakeRequest({"rating": 11}),
            current=_subadmin(),
            _perm=_subadmin(),
            _rating=_subadmin(),
            db=db,
        )
    )
    assert res.status_code == 403
    assert not any(sql.lstrip().upper().startswith("UPDATE") for sql, _ in db.calls)


def test_f02_update_user_writes_normalized_int(monkeypatch: Any) -> None:
    old = _Row({"cid": "1001", "username": "u", "rating": 0, "fsdLevel": 0, "email": ""})
    new = _Row({"cid": "1001", "username": "u", "rating": 9, "fsdLevel": 2, "email": ""})
    # 顺序：旧行 SELECT → UPDATE → 新行 SELECT
    db = _FakeDB([_Result([old]), _Result(), _Result([new])])

    async def noop(*args: Any, **kwargs: Any) -> None:
        pass

    monkeypatch.setattr(admin, "_write_audit", noop)
    token_state.reset_state_for_tests()
    res = asyncio.run(
        admin.update_user(
            cid="1001",
            request=_FakeRequest({"rating": 9, "fsdLevel": 2}),
            current=_subadmin(),
            _perm=_subadmin(),
            _rating=_subadmin(),
            db=db,
        )
    )
    assert res.status_code == 200
    updates = [params for sql, params in db.calls if sql.lstrip().upper().startswith("UPDATE")]
    assert updates, "expected UPDATE User"
    assert updates[0]["rating"] == 9 and isinstance(updates[0]["rating"], int)
    assert updates[0]["fsdLevel"] == 2 and isinstance(updates[0]["fsdLevel"], int)
    token_state.reset_state_for_tests()


# --------------------------------------------------------------------------- #
# F-04 删除用户 bump epoch + 敏感旧 claims 分支改查库
# --------------------------------------------------------------------------- #
def test_f04_delete_user_bumps_token_epoch(monkeypatch: Any) -> None:
    token_state.reset_state_for_tests()
    cid = "1001"
    old_token = sign_token(
        {"cid": cid, "username": "u", "rating": 0, "permissions": "", "fsdLevel": 0}
    )
    assert verify_token(old_token)["cid"] == cid

    async def noop(*args: Any, **kwargs: Any) -> None:
        pass

    monkeypatch.setattr(admin, "_write_audit", noop)
    db = _FakeDB([_Result([_Row({"id": 1})]), _Result()])
    res = asyncio.run(
        admin.delete_user(
            cid=cid,
            request=_FakeRequest({}),
            current=_superadmin(),
            _perm=_superadmin(),
            _rating=_superadmin(),
            db=db,
        )
    )
    assert res.status_code == 200
    assert token_state.token_epoch(cid) is not None
    with pytest.raises(TokenError):
        verify_token(old_token)
    token_state.reset_state_for_tests()


def test_f04_approve_deletion_request_bumps_token_epoch(monkeypatch: Any) -> None:
    token_state.reset_state_for_tests()
    target_cid = "1002"
    approval = {
        "id": 7,
        "cid": target_cid,
        "username": "u",
        "action": "delete",
        "ips": "",
        "reason": "",
        "status": "pending",
    }
    # 顺序：审批行 → 用户存在 → DELETE → UPDATE 审批
    db = _FakeDB(
        [
            _Result([_Row(approval)]),
            _Result([_Row({"id": 1})]),
            _Result(),
            _Result(),
        ]
    )

    async def noop(*args: Any, **kwargs: Any) -> None:
        pass

    monkeypatch.setattr(admin, "_write_audit", noop)
    res = asyncio.run(
        admin.approve_deletion_request(req_id=7, current=_superadmin(), db=db)
    )
    assert res.status_code == 200
    assert token_state.token_epoch(target_cid) is not None
    token_state.reset_state_for_tests()


def test_f04_training_exam_answers_use_verified_claims(monkeypatch: Any) -> None:
    async def fake_get_exam(db: Any, exam_id: int) -> dict[str, Any]:
        return {
            "id": exam_id,
            "title": "t",
            "questions": [{"q": "1", "correctIndex": 2, "analysis": "a"}],
        }

    monkeypatch.setattr(training.ts, "get_exam", fake_get_exam)
    # 旧 token 声称 rating=11（过期声明），查库真实 rating=0 → 不应返回答案
    stale = CurrentUser(cid="1000", rating=11, permissions="")
    verified = CurrentUser(cid="1000", rating=0, permissions="")
    client = TestClient(_app(training.router, current=stale, verified=verified))
    r0 = client.get("/api/training/exams/1?includeAnswers=1")
    assert r0.status_code == 200
    assert "correctIndex" not in r0.text

    # 查库确认管理员（rating=11）才返回答案
    admin_client = TestClient(
        _app(
            training.router,
            current=CurrentUser(cid="1000", rating=11, permissions=""),
            verified=CurrentUser(cid="1000", rating=11, permissions=""),
        )
    )
    r1 = admin_client.get("/api/training/exams/1?includeAnswers=1")
    assert r1.status_code == 200
    assert "correctIndex" in r1.text


def test_f04_events_cancel_registration_uses_verified_claims(monkeypatch: Any) -> None:
    async def fake_get_registration(db: Any, reg_id: int) -> dict[str, Any]:
        return {"id": reg_id, "userId": "9999", "status": "registered"}

    async def fake_set_status(db: Any, reg_id: int, status: Any) -> None:
        pass

    monkeypatch.setattr(events.ev, "get_registration", fake_get_registration)
    monkeypatch.setattr(events.ev, "set_registration_status", fake_set_status)
    # 旧 claims 声称 rating=9，但查库为 rating=0 → 不能取消他人报名
    client = TestClient(
        _app(
            events.router,
            current=CurrentUser(cid="1000", rating=9, permissions="event"),
            verified=CurrentUser(cid="1000", rating=0, permissions=""),
        )
    )
    res = client.delete("/api/events/registrations/1")
    assert res.status_code == 403


# --------------------------------------------------------------------------- #
# F-03 设备封禁：空指纹不再直接放行；账号/IP 兜底
# --------------------------------------------------------------------------- #
class _BanDB:
    def __init__(self, banned_keys: set[str]):
        self.banned = banned_keys
        self.key_queries: list[list[str]] = []

    async def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> _Result:
        sql = str(stmt)
        p = params or {}
        if "DeviceBan" in sql and " IN (" in sql:
            keys = [str(v) for v in p.values()]
            self.key_queries.append(keys)
            return _Result([_Row({"id": 1})] if any(k in self.banned for k in keys) else [])
        if "registerFp" in sql:
            return _Result([_Row({"fp": "reg_fp"})])
        if "`deviceFp`" in sql and "LoginLog" in sql:
            return _Result([_Row({"fp": "fp_from_login"})])
        if "`deviceFp`" in sql and "SecurityEvent" in sql:
            return _Result([])
        return _Result()


def test_f03_empty_fp_still_checks_ip_marker(monkeypatch: Any) -> None:
    db = _BanDB({"ip:1.2.3.4"})
    monkeypatch.setattr(device_ban, "SessionLocal", lambda: _AsyncCtx(db))
    assert asyncio.run(is_device_banned("", ip="1.2.3.4")) is True
    assert db.key_queries and "ip:1.2.3.4" in db.key_queries[0]


def test_f03_changed_fp_not_blocked_by_stale_history_fp(monkeypatch: Any) -> None:
    """task-22：历史指纹命中 DeviceBan 不再连坐当前 fp/cid（旧逻辑曾误伤 5966/1234）。"""
    db = _BanDB({"fp_from_login"})  # 仅账号历史登录指纹命中旧 DeviceBan
    monkeypatch.setattr(device_ban, "SessionLocal", lambda: _AsyncCtx(db))
    assert asyncio.run(is_device_banned("brand-new-fp", ip="9.9.9.9", cid="1001")) is False
    # 对照：历史设备未被封禁时同样放行；当前 fp 真正命中时才拦
    db2 = _BanDB(set())
    monkeypatch.setattr(device_ban, "SessionLocal", lambda: _AsyncCtx(db2))
    assert asyncio.run(is_device_banned("brand-new-fp", ip="9.9.9.9", cid="1001")) is False
    db3 = _BanDB({"brand-new-fp"})
    monkeypatch.setattr(device_ban, "SessionLocal", lambda: _AsyncCtx(db3))
    assert asyncio.run(is_device_banned("brand-new-fp", ip="9.9.9.9", cid="1001")) is True


def test_f03_ban_user_devices_adds_cid_and_ip_markers(monkeypatch: Any) -> None:
    inserted: list[str] = []

    class FpDB:
        async def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> _Result:
            sql = str(stmt)
            p = params or {}
            if sql.startswith("INSERT INTO `DeviceBan`"):
                inserted.append(str(p.get("fp")))
                return _Result(rowcount=1)
            if "registerFp" in sql:
                return _Result([_Row({"registerFp": "fpA"})])
            if "registerIp" in sql:
                return _Result([_Row({"registerIp": "1.2.3.4"})])
            if "`deviceFp`" in sql and "LoginLog" in sql:
                return _Result([_Row({"deviceFp": "fpA"})])
            if "`deviceFp`" in sql and "SecurityEvent" in sql:
                return _Result([])
            if "`ip` FROM `LoginLog`" in sql:
                return _Result([_Row({"ip": "5.6.7.8"})])
            return _Result()

        async def commit(self) -> None:
            pass

    shared = FpDB()
    monkeypatch.setattr(device_fp, "SessionLocal", lambda: _AsyncCtx(shared))
    returned = asyncio.run(device_fp.ban_user_devices("1001", "test", "9000"))
    assert returned == ["fpA"]
    assert set(inserted) >= {"fpA", "cid:1001", "ip:1.2.3.4", "ip:5.6.7.8"}


def test_f03_login_without_fp_still_calls_ban_check(monkeypatch: Any) -> None:
    async def fake_ensure_schema() -> None:
        pass

    monkeypatch.setattr(auth.twofa, "ensure_schema", fake_ensure_schema)
    calls: list[tuple[Any, Any, Any]] = []

    async def fake_banned(fp: Any, *, ip: Any = None, cid: Any = None) -> bool:
        calls.append((fp, ip, cid))
        return True

    async def fake_log(*args: Any, **kwargs: Any) -> None:
        pass

    async def fake_audit(*args: Any, **kwargs: Any) -> None:
        pass

    monkeypatch.setattr(auth, "is_device_banned", fake_banned)
    monkeypatch.setattr(auth.users, "insert_login_log", fake_log)
    monkeypatch.setattr(auth.audit_log, "write", fake_audit)
    req = _FakeRequest({"cid": "1001", "password": "whatever"}, headers={})
    res = asyncio.run(auth.login(req, db=_FakeDB()))
    assert res.status_code == 403
    assert calls and calls[0][0] == "" and calls[0][1] == "1.2.3.4"


# --------------------------------------------------------------------------- #
# F-05 2FA 校验：账号锁定 + 每个挑战最多 5 次
# --------------------------------------------------------------------------- #
def test_f05_2fa_verify_checks_account_lock(monkeypatch: Any) -> None:
    token = twofa.create_challenge_token("1001")
    user = {
        "cid": "1001",
        "rating": 12,
        "two_factor_enabled": 1,
        "two_factor_secret": None,
    }

    async def fake_find(db: Any, cid: str) -> dict[str, Any]:
        return user

    async def fake_banned(*args: Any, **kwargs: Any) -> bool:
        return False

    lock_calls: list[tuple[str, Any, int]] = []

    async def fake_lock(db: Any, cid: str, ip: Any = None, rating: int = 0) -> str | None:
        lock_calls.append((cid, ip, rating))
        return "登录失败次数过多"

    monkeypatch.setattr(auth.users, "find_user_with_credentials", fake_find)
    monkeypatch.setattr(auth, "is_device_banned", fake_banned)
    monkeypatch.setattr(auth, "check_login_lock", fake_lock)
    req = _FakeRequest({"challengeToken": token, "code": "000000"})
    res = asyncio.run(auth.two_factor_login_verify(req, db=_FakeDB()))
    assert res.status_code == 429
    # 2FA 路由对管理员也强制执行 (cid, ip) 锁定：rating 传 0
    assert lock_calls == [("1001", "1.2.3.4", 0)]


def test_f05_2fa_challenge_attempt_cap(monkeypatch: Any) -> None:
    token_state.reset_state_for_tests()
    token = twofa.create_challenge_token("1001")
    decoded = twofa.verify_challenge_token(token)
    user = {
        "cid": "1001",
        "rating": 12,
        "two_factor_enabled": 1,
        "two_factor_secret": None,
    }

    async def fake_find(db: Any, cid: str) -> dict[str, Any]:
        return user

    async def fake_banned(*args: Any, **kwargs: Any) -> bool:
        return False

    async def fake_lock(db: Any, cid: str, ip: Any = None, rating: int = 0) -> None:
        return None

    async def fake_increment(key: str, window: int) -> tuple[int, int]:
        if key.startswith("2fa-challenge-fail:"):
            return 6, 100
        return 1, window

    monkeypatch.setattr(auth.users, "find_user_with_credentials", fake_find)
    monkeypatch.setattr(auth, "is_device_banned", fake_banned)
    monkeypatch.setattr(auth, "check_login_lock", fake_lock)
    monkeypatch.setattr(rate_limit_store, "increment", fake_increment)
    req = _FakeRequest({"challengeToken": token, "code": "000000"})
    res = asyncio.run(auth.two_factor_login_verify(req, db=_FakeDB()))
    assert res.status_code == 429
    assert token_state.is_jti_blacklisted(decoded["jti"]) is True
    token_state.reset_state_for_tests()


# --------------------------------------------------------------------------- #
# F-06 /api/online/message 授权收窄 + 频控
# --------------------------------------------------------------------------- #
def _online_client(monkeypatch: Any, verified: CurrentUser, own: set[str] | None = None) -> TestClient:
    async def fake_own(db: Any, cid: str) -> set[str]:
        return set(own or set())

    async def fake_say(callsign: str, text: str) -> None:
        return None

    async def fake_increment(key: str, window: int) -> tuple[int, int]:
        return 1, 60

    monkeypatch.setattr(online, "_own_callsigns", fake_own)
    monkeypatch.setattr(online.fsd_console, "say", fake_say)
    monkeypatch.setattr(rate_limit_store, "increment", fake_increment)
    app = _app(online.router, current=verified, verified=verified)
    return TestClient(app)


def test_f06_online_message_denies_unrelated_admin_without_permission(monkeypatch: Any) -> None:
    # 生产存在 rating=9、仅 event 权限的账号：不能给任意呼号发消息
    client = _online_client(monkeypatch, CurrentUser(cid="1000", rating=9, permissions="event"))
    res = client.post("/api/online/message", json={"callsign": "B-1234", "text": "hi"})
    assert res.status_code == 403


def test_f06_online_message_allows_own_callsign_and_online_permission(monkeypatch: Any) -> None:
    own_client = _online_client(
        monkeypatch, CurrentUser(cid="1000", rating=0, permissions=""), own={"B-1234"}
    )
    assert own_client.post("/api/online/message", json={"callsign": "B-1234", "text": "hi"}).status_code == 200

    perm_client = _online_client(
        monkeypatch, CurrentUser(cid="1000", rating=9, permissions="online")
    )
    assert perm_client.post("/api/online/message", json={"callsign": "B-5678", "text": "hi"}).status_code == 200


def test_f06_online_message_rate_limited(monkeypatch: Any) -> None:
    async def fake_own(db: Any, cid: str) -> set[str]:
        return {"B-1234"}

    async def fake_say(callsign: str, text: str) -> None:
        return None

    async def fake_increment(key: str, window: int) -> tuple[int, int]:
        return 21, 30

    monkeypatch.setattr(online, "_own_callsigns", fake_own)
    monkeypatch.setattr(online.fsd_console, "say", fake_say)
    monkeypatch.setattr(rate_limit_store, "increment", fake_increment)
    client = TestClient(
        _app(online.router, verified=CurrentUser(cid="1000", rating=0, permissions=""))
    )
    res = client.post("/api/online/message", json={"callsign": "B-1234", "text": "hi"})
    assert res.status_code == 429


# --------------------------------------------------------------------------- #
# F-07 个人中心邮箱验证：目标邮箱冷却 + 验证码尝试上限
# --------------------------------------------------------------------------- #
def test_f07_profile_send_verify_email_cooldown(monkeypatch: Any) -> None:
    async def fake_profile(db: Any, cid: str) -> dict[str, Any]:
        return {"cid": cid}

    async def fake_increment(key: str, window: int) -> tuple[int, int]:
        if key.startswith("profile-send-verify-email:"):
            return 2, 30
        return 1, window

    monkeypatch.setattr(profile.ps, "get_profile", fake_profile)
    monkeypatch.setattr(rate_limit_store, "increment", fake_increment)
    req = _FakeRequest({"email": "victim@example.com"})
    res = asyncio.run(
        profile.send_verify(req, db=_FakeDB(), current=CurrentUser(cid="1001", rating=0))
    )
    assert res.status_code == 429


def test_f07_profile_verify_email_attempt_cap(monkeypatch: Any) -> None:
    async def fake_reset_row(db: Any, cid: str) -> dict[str, Any]:
        return {"resetCode": "a@b.c|123456", "resetCodeExpires": None}

    async def fake_increment(key: str, window: int) -> tuple[int, int]:
        if key.startswith("profile-verify-attempt:"):
            return 6, 500
        return 1, window

    monkeypatch.setattr(profile.ps, "get_reset_row", fake_reset_row)
    monkeypatch.setattr(rate_limit_store, "increment", fake_increment)
    req = _FakeRequest({"email": "a@b.c", "code": "123456"})
    res = asyncio.run(
        profile.verify_email(req, db=_FakeDB(), current=CurrentUser(cid="1001", rating=0))
    )
    assert res.status_code == 429


def test_f07_verify_code_fp_limiter_ip_floor(monkeypatch: Any) -> None:
    from app.routers import verify as verify_router

    async def fake_increment(key: str, window: int) -> tuple[int, int]:
        if key.startswith("verify-code-fp-ip:"):
            return 31, 3600
        return 1, window

    monkeypatch.setattr(rate_limit_store, "increment", fake_increment)
    req = _FakeRequest({}, headers={"x-device-fp": "brand-new-fp"})
    resp = type("Resp", (), {"headers": {}})()
    with pytest.raises(RateLimitExceeded):
        asyncio.run(verify_router.code_fp_limiter(req, resp))
