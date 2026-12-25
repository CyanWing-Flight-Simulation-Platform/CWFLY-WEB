"""风控与越权收尾 round-2（task-19）：F-05 / F-07 / F-08 / F-09 / F-10 / F-03 收窄。

纯单测：不连接数据库/网络（外部调用全部用假对象或 monkeypatch）。
"""
from __future__ import annotations

import asyncio
import json
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI, Response
from fastapi.responses import FileResponse
from fastapi.testclient import TestClient
from starlette.datastructures import Headers

from app.db.session import get_db
from app.deps import AuthFailure, CurrentUser, get_current_user, get_verified_user
from app.middleware import rate_limit as rl
from app.middleware.rate_limit import Limit, RateLimitExceeded, RateLimitMiddleware
from app.routers import admin_oauth, captcha, security, tickets, verify
from app.services import (
    device_ban,
    device_fp,
    rate_limit_store,
    tickets_service as ts,
    token_state,
)
from app.services.device_ban import is_device_banned
from app.services.token import (
    sign_pow_token,
    sign_token,
    verify_pow_token,
    verify_token,
)
from app.utils.client import get_user_id


# --------------------------------------------------------------------------- #
# 测试夹具 / 假对象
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
        *,
        headers: dict[str, str] | None = None,
        query: dict[str, str] | None = None,
        cookies: dict[str, str] | None = None,
        client: tuple[str, int] | None = ("1.2.3.4", 12345),
        state: Any = None,
    ):
        self._body = body if body is not None else {}
        self.headers = Headers(headers or {})
        self.query_params = dict(query or {})
        self.cookies = dict(cookies or {})
        self.state = state if state is not None else SimpleNamespace()
        self.client = (
            SimpleNamespace(host=client[0], port=client[1]) if client is not None else None
        )

    async def json(self) -> dict[str, Any]:
        return self._body


class _AsyncCtx:
    def __init__(self, value: Any):
        self.value = value

    async def __aenter__(self) -> Any:
        return self.value

    async def __aexit__(self, *exc: Any) -> bool:
        return False


def _b(resp: Any) -> dict[str, Any]:
    return json.loads(resp.body)


# --------------------------------------------------------------------------- #
# F-05 PoW：IP 绑定 / 使用次数 / challenge+verify 共享限流
# --------------------------------------------------------------------------- #
def test_f05_pow_ip_hash_binding(monkeypatch: Any) -> None:
    calls: list[str] = []

    async def fake_incr(key: str, window: int) -> tuple[int, int]:
        calls.append(key)
        return 1, window

    monkeypatch.setattr(rate_limit_store, "increment", fake_incr)
    iph = captcha.pow_ip_hash("1.2.3.4")
    token = sign_pow_token("sid-ip", 600, ip_hash=iph)
    assert verify_pow_token(token)["iph"] == iph

    same = _FakeRequest(headers={"x-pow-token": token}, client=("1.2.3.4", 1))
    payload = asyncio.run(captcha.require_pow_token(same))
    assert payload["typ"] == "pow" and payload["sid"] == "sid-ip"
    assert calls == ["pow-token-use:sid-ip"]

    other = _FakeRequest(headers={"x-pow-token": token}, client=("5.6.7.8", 1))
    with pytest.raises(AuthFailure) as ei:
        asyncio.run(captcha.require_pow_token(other))
    assert ei.value.status_code == 403


def test_f05_pow_legacy_token_without_ip_allowed(monkeypatch: Any) -> None:
    async def fake_incr(key: str, window: int) -> tuple[int, int]:
        return 1, window

    monkeypatch.setattr(rate_limit_store, "increment", fake_incr)
    legacy = sign_pow_token("sid-legacy", 600)
    req = _FakeRequest(headers={"x-pow-token": legacy}, client=("9.9.9.9", 1))
    payload = asyncio.run(captcha.require_pow_token(req))
    assert payload["sid"] == "sid-legacy"


def test_f05_pow_token_use_cap(monkeypatch: Any) -> None:
    async def fake_incr(key: str, window: int) -> tuple[int, int]:
        assert key.startswith("pow-token-use:")
        return captcha.POW_TOKEN_MAX_USES + 1, 100

    monkeypatch.setattr(rate_limit_store, "increment", fake_incr)
    token = sign_pow_token("sid-cap", 600, ip_hash=captcha.pow_ip_hash("1.2.3.4"))
    req = _FakeRequest(headers={"x-pow-token": token}, client=("1.2.3.4", 1))
    with pytest.raises(AuthFailure) as ei:
        asyncio.run(captcha.require_pow_token(req))
    assert ei.value.status_code == 403
    assert captcha.POW_TOKEN_MAX_USES >= 30


def test_f05_captcha_shared_limiters(monkeypatch: Any) -> None:
    calls: list[tuple[str, int]] = []

    async def fake_incr(key: str, window: int) -> tuple[int, int]:
        calls.append((key, window))
        return 31, 30

    monkeypatch.setattr(rate_limit_store, "increment", fake_incr)
    req = _FakeRequest(client=("1.2.3.4", 1))
    with pytest.raises(RateLimitExceeded):
        asyncio.run(captcha.pow_challenge_limiter(req, Response()))
    assert calls[-1] == ("pow-challenge:1.2.3.4", 60)

    async def fake_incr_verify(key: str, window: int) -> tuple[int, int]:
        calls.append((key, window))
        return 61, 30

    monkeypatch.setattr(rate_limit_store, "increment", fake_incr_verify)
    with pytest.raises(RateLimitExceeded):
        asyncio.run(captcha.pow_verify_limiter(req, Response()))
    assert calls[-1] == ("pow-verify:1.2.3.4", 60)


def test_f05_pow_difficulty_kept_at_4() -> None:
    # 实测（本机 Node v24）：d4 平均 134ms / 最大 234ms；d5 平均 3601ms / 最大 5587ms。
    # 移动端可能慢 3-8 倍，d5 有逼近前端 20s SOLVE_TIMEOUT 的风险 → 保留 4。
    assert captcha.DEFAULT_DIFFICULTY == 4


# --------------------------------------------------------------------------- #
# F-07 /verify/send：邮箱存在与否使用同一冷却/响应语义
# --------------------------------------------------------------------------- #
def test_f07_verify_send_uniform_cooldown_for_existing_and_missing(monkeypatch: Any) -> None:
    verify._email_cooldowns.clear()
    counts: dict[str, int] = {}

    async def fake_incr(key: str, window: int) -> tuple[int, int]:
        assert window == 60
        counts[key] = counts.get(key, 0) + 1
        return counts[key], max(61 - counts[key], 1)

    monkeypatch.setattr(rate_limit_store, "increment", fake_incr)

    existing = {"exists@example.com": object()}

    async def fake_find(db: Any, email: str) -> Any:
        return existing.get(email)

    stored: list[str] = []

    async def fake_store(email: str, code: str, purpose: str) -> None:
        stored.append(email)

    async def fake_send(email: str, code: str, purpose: str) -> None:
        return None

    monkeypatch.setattr(verify.users, "find_user_by_email", fake_find)
    monkeypatch.setattr(verify, "store_code", fake_store)
    monkeypatch.setattr(verify, "send_verify_code", fake_send)
    monkeypatch.setattr(verify, "fire_and_forget_thread", lambda job: None)
    monkeypatch.setattr(verify.settings, "SMTP_HOST", "smtp.test", raising=False)
    monkeypatch.setattr(verify.settings, "SMTP_FROM_EMAIL", "noreply@test", raising=False)

    def call(email: str, purpose: str) -> Any:
        req = _FakeRequest(body={"email": email, "purpose": purpose})
        return asyncio.run(verify.send_code(req, Response(), _FakeDB()))

    existing_first = call("exists@example.com", "login")
    missing_first = call("missing@example.com", "login")
    assert existing_first.status_code == 200
    assert missing_first.status_code == 200
    assert _b(existing_first) == _b(missing_first)
    assert stored == ["exists@example.com"]  # 不存在的邮箱不发信、不落验证码

    existing_second = call("exists@example.com", "login")
    missing_second = call("missing@example.com", "login")
    assert existing_second.status_code == 429
    assert missing_second.status_code == 429
    eb, mb = _b(existing_second), _b(missing_second)
    assert eb["cooldown"] > 0 and mb["cooldown"] > 0
    # 两种邮箱的冷却都已写入共享 RateLimit（hash key），不依赖进程内 dict
    assert len(counts) == 2
    assert all(k.startswith("verify-send-email:") for k in counts)
    assert all(v == 2 for v in counts.values())


# --------------------------------------------------------------------------- #
# F-08 全局限流：共享存储 / 兜底 / 清理
# --------------------------------------------------------------------------- #
def _reset_buckets() -> None:
    rl._buckets.clear()
    rl._bucket_windows.clear()
    rl._last_sweep = 0.0


def test_f08_global_middleware_uses_shared_store(monkeypatch: Any) -> None:
    _reset_buckets()
    state: dict[str, int] = {}
    calls: list[tuple[str, int]] = []

    async def fake_incr(key: str, window: int) -> tuple[int, int]:
        calls.append((key, window))
        state[key] = state.get(key, 0) + 1
        return state[key], 60

    monkeypatch.setattr(rl.rate_limit_store, "increment", fake_incr)
    app = FastAPI()

    @app.get("/api/ping")
    async def ping() -> dict[str, bool]:
        return {"ok": True}

    app.add_middleware(RateLimitMiddleware, limit=Limit("test-global", 60, 3, "限流"))
    client = TestClient(app)
    assert [client.get("/api/ping").status_code for _ in range(3)] == [200, 200, 200]
    assert client.get("/api/ping").status_code == 429
    assert calls and calls[0] == ("test-global:testclient", 60)
    assert all(c == ("test-global:testclient", 60) for c in calls)


def test_f08_global_middleware_falls_back_to_memory(monkeypatch: Any) -> None:
    _reset_buckets()

    async def failing_incr(key: str, window: int) -> tuple[int, int]:
        return 0, window  # rate_limit_store 的 fail-open 返回值

    monkeypatch.setattr(rl.rate_limit_store, "increment", failing_incr)
    app = FastAPI()

    @app.get("/api/ping")
    async def ping() -> dict[str, bool]:
        return {"ok": True}

    app.add_middleware(RateLimitMiddleware, limit=Limit("test-fallback", 60, 2, "限流"))
    client = TestClient(app)
    assert [client.get("/api/ping").status_code for _ in range(2)] == [200, 200]
    assert client.get("/api/ping").status_code == 429
    assert ("test-fallback", "testclient") in rl._buckets


def test_f08_sweep_buckets_expired_and_capacity(monkeypatch: Any) -> None:
    import time

    _reset_buckets()
    now = time.monotonic()
    rl._buckets[("s", "stale")] = deque([now - 120])
    rl._bucket_windows[("s", "stale")] = 60
    rl._buckets[("s", "fresh")] = deque([now - 10])
    rl._bucket_windows[("s", "fresh")] = 60
    removed = rl._sweep_buckets(now, force=True)
    assert removed == 1
    assert ("s", "stale") not in rl._buckets
    assert ("s", "fresh") in rl._buckets

    _reset_buckets()
    monkeypatch.setattr(rl, "MAX_MEMORY_BUCKETS", 2)
    for i in range(4):
        rl._buckets[("cap", str(i))] = deque([now + i])
        rl._bucket_windows[("cap", str(i))] = 60
    rl._sweep_buckets(now + 10, force=True)
    assert len(rl._buckets) == 2
    assert ("cap", "0") not in rl._buckets and ("cap", "1") not in rl._buckets


def test_f08_rate_limit_cleanup_expired(monkeypatch: Any) -> None:
    class CleanDB:
        def __init__(self) -> None:
            self.sql: list[str] = []
            self.commits = 0

        async def execute(self, stmt: Any, params: Any = None) -> _Result:
            self.sql.append(str(stmt))
            return _Result(rowcount=5)

        async def commit(self) -> None:
            self.commits += 1

    db = CleanDB()
    import app.db.session as db_session

    monkeypatch.setattr(db_session, "SessionLocal", lambda: _AsyncCtx(db))
    removed = asyncio.run(rate_limit_store.cleanup_expired(123))
    assert removed == 5
    assert any(
        "DELETE FROM `RateLimit`" in s and "LIMIT 123" in s for s in db.sql
    )
    assert db.commits == 1
    assert rl.GLOBAL_API.max_requests == 300 and rl.GLOBAL_API.window_seconds == 60


# --------------------------------------------------------------------------- #
# F-09 工单附件对象级授权 / 绑定 / 旧数据回填
# --------------------------------------------------------------------------- #
def _ticket_file(tmp_path: Path, monkeypatch: Any) -> str:
    name = "a" * 32 + ".png"
    (tmp_path / name).write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 16)
    monkeypatch.setattr(tickets, "TICKET_UPLOAD_DIR", tmp_path)
    return name


class _TicketAuthDB:
    def __init__(
        self,
        *,
        record: dict[str, Any] | None = None,
        ticket_owner: str | None = None,
        legacy_owners: list[str] | None = None,
    ):
        self.record = record
        self.ticket_owner = ticket_owner
        self.legacy_owners = legacy_owners or []

    async def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> _Result:
        sql = str(stmt)
        if "FROM `TicketAttachment`" in sql:
            return _Result([_Row(self.record)] if self.record else [])
        if "FROM `Ticket` WHERE `attachment` =" in sql:
            return _Result([_Row({"userId": u}) for u in self.legacy_owners])
        if "SELECT `userId` FROM `Ticket` WHERE `id` =" in sql:
            if self.ticket_owner is not None:
                return _Result([_Row({"userId": self.ticket_owner})])
            return _Result()
        return _Result()


def test_f09_download_auth_matrix(tmp_path: Path, monkeypatch: Any) -> None:
    name = _ticket_file(tmp_path, monkeypatch)
    record_owned = {"filename": name, "uploaderCid": "1001", "ticketId": 5}
    record_unbound = {"filename": name, "uploaderCid": "1001", "ticketId": None}

    def run(db: Any, user: CurrentUser) -> Any:
        return asyncio.run(
            tickets.download_ticket_attachment(name, db=db, current=user)
        )

    # 上传者允许
    r = run(_TicketAuthDB(record=record_owned), CurrentUser(cid="1001", rating=0))
    assert isinstance(r, FileResponse) and r.status_code == 200
    # 所属工单所有者允许
    r = run(
        _TicketAuthDB(record=record_owned, ticket_owner="1002"),
        CurrentUser(cid="1002", rating=0),
    )
    assert isinstance(r, FileResponse)
    # 无关登录用户拒绝
    r = run(
        _TicketAuthDB(record=record_owned, ticket_owner="1002"),
        CurrentUser(cid="1003", rating=0),
    )
    assert r.status_code == 403
    # ticket 权限管理员允许（无需为工单所有者）
    r = run(
        _TicketAuthDB(record=record_owned, ticket_owner="1002"),
        CurrentUser(cid="1004", rating=8, permissions="ticket"),
    )
    assert isinstance(r, FileResponse)
    # rating>=11 自动全权限（管理员）
    r = run(
        _TicketAuthDB(record=record_owned, ticket_owner="1002"),
        CurrentUser(cid="1005", rating=11, permissions=""),
    )
    assert isinstance(r, FileResponse)
    # 未绑定附件：非上传者拒绝；上传者允许
    assert run(_TicketAuthDB(record=record_unbound), CurrentUser(cid="1003", rating=0)).status_code == 403
    assert isinstance(
        run(_TicketAuthDB(record=record_unbound), CurrentUser(cid="1001", rating=0)),
        FileResponse,
    )
    # 旧数据：无 TicketAttachment 记录，按 Ticket.attachment 反查所有者
    legacy_db = _TicketAuthDB(legacy_owners=["1002"])
    assert isinstance(
        run(legacy_db, CurrentUser(cid="1002", rating=0)), FileResponse
    )
    assert run(legacy_db, CurrentUser(cid="1003", rating=0)).status_code == 403
    # 无任何归属记录 → fail-closed
    assert run(_TicketAuthDB(), CurrentUser(cid="1002", rating=0)).status_code == 403


def test_f09_create_ticket_requires_owned_unbound_attachment(monkeypatch: Any) -> None:
    name = "c" * 32 + ".pdf"
    url = f"/api/tickets/attachment/{name}"

    def patch(record: dict[str, Any] | None, bind_ok: bool = True) -> dict[str, list[Any]]:
        captured: dict[str, list[Any]] = {"bind": [], "delete": []}

        async def fake_get(db: Any, filename: str) -> Any:
            return record

        async def fake_create(db: Any, cid: Any, title: Any, category: Any, priority: Any, content: Any, attachment: Any) -> Any:
            return {"id": 42, "title": title, "attachment": attachment}

        async def fake_bind(db: Any, filename: str, ticket_id: int, uploader_cid: str) -> bool:
            captured["bind"].append((filename, ticket_id, uploader_cid))
            return bind_ok

        async def fake_delete(db: Any, ticket_id: int) -> None:
            captured["delete"].append(ticket_id)

        monkeypatch.setattr(tickets.ts, "get_attachment", fake_get)
        monkeypatch.setattr(tickets.ts, "create_ticket", fake_create)
        monkeypatch.setattr(tickets.ts, "bind_attachment", fake_bind)
        monkeypatch.setattr(tickets.ts, "delete_ticket", fake_delete)
        return captured

    def call(user: CurrentUser) -> Any:
        req = _FakeRequest(
            {"title": "t", "content": "c", "attachment": url}
        )
        return asyncio.run(tickets.create_ticket(req, db=object(), current=user))

    user = CurrentUser(cid="1001", rating=0)
    # 无上传记录 → 400，未建单
    patch(None)
    assert call(user).status_code == 400
    # 他人上传 → 403
    patch({"filename": name, "uploaderCid": "2000", "ticketId": None})
    assert call(user).status_code == 403
    # 已绑定其它工单 → 400
    patch({"filename": name, "uploaderCid": "1001", "ticketId": 7})
    assert call(user).status_code == 400
    # 本人未绑定附件 + 绑定成功 → 200，记录绑定 (filename, 42, cid)
    captured = patch({"filename": name, "uploaderCid": "1001", "ticketId": None})
    r = call(user)
    assert r.status_code == 200
    assert captured["bind"] == [(name, 42, "1001")]
    assert captured["delete"] == []
    # 并发抢绑失败 → 删除刚建工单并 400
    captured = patch({"filename": name, "uploaderCid": "1001", "ticketId": None}, bind_ok=False)
    assert call(user).status_code == 400
    assert captured["delete"] == [42]


def test_f09_upload_records_uploader(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(tickets, "TICKET_UPLOAD_DIR", tmp_path)
    recorded: list[dict[str, Any]] = []

    async def fake_record(db: Any, **kwargs: Any) -> None:
        recorded.append(kwargs)

    monkeypatch.setattr(tickets.ts, "record_attachment", fake_record)

    class _Upload:
        filename = "my photo.png"

        def __init__(self, data: bytes):
            self._data = data

        async def read(self, n: int = -1) -> bytes:
            return self._data

    data = b"\x89PNG\r\n\x1a\n" + b"0" * 16
    res = asyncio.run(
        tickets.upload_ticket_attachment(
            file=_Upload(data), current=CurrentUser(cid="1001", rating=0), db=object()
        )
    )
    assert res.status_code == 200
    body = _b(res)
    url = body["data"]["url"]
    filename = url.rsplit("/", 1)[-1]
    assert len(filename) == 36 and filename.endswith(".png")
    assert (tmp_path / filename).is_file()
    assert recorded == [
        {
            "filename": filename,
            "uploader_cid": "1001",
            "original_name": "my photo.png",
            "size_bytes": len(data),
        }
    ]
    assert body["data"]["name"] == "my photo.png"


def test_f09_schema_backfills_legacy_ticket_attachment(monkeypatch: Any) -> None:
    legacy_name = "b" * 32 + ".png"

    class MigrationConn:
        def __init__(self) -> None:
            self.sql: list[str] = []
            self.params: list[dict[str, Any]] = []

        async def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> _Result:
            sql = str(stmt)
            self.sql.append(sql)
            self.params.append(dict(params or {}))
            if "information_schema.COLUMNS" in sql:
                return _Result([_Row({"COLUMN_NAME": "attachment"})])
            if "SELECT `id`, `userId`, `attachment` FROM `Ticket`" in sql:
                return _Result(
                    [
                        _Row(
                            {
                                "id": 7,
                                "userId": "1001",
                                "attachment": f"/api/tickets/attachment/{legacy_name}",
                            }
                        )
                    ]
                )
            if "INSERT IGNORE INTO `TicketAttachment`" in sql:
                return _Result(rowcount=1)
            return _Result()

    conn = MigrationConn()
    monkeypatch.setattr(ts, "engine", SimpleNamespace(begin=lambda: _AsyncCtx(conn)))
    asyncio.run(ts.ensure_schema())
    assert any("CREATE TABLE IF NOT EXISTS `TicketAttachment`" in s for s in conn.sql)
    inserts = [p for sql, p in zip(conn.sql, conn.params) if "INSERT IGNORE INTO `TicketAttachment`" in sql]
    assert inserts == [{"f": legacy_name, "u": "1001", "t": 7}]


def test_f09_attachment_filename_parsing() -> None:
    good = "d" * 32 + ".docx"
    assert ts.attachment_filename(f"/api/tickets/attachment/{good}") == good
    assert ts.attachment_filename("/api/tickets/attachment/../secret.png") is None
    assert ts.attachment_filename(f"https://evil/{good}") is None
    assert ts.attachment_filename("") is None


# --------------------------------------------------------------------------- #
# F-10 审计归属：只用受验 Cookie/Bearer，忽略 _uid
# --------------------------------------------------------------------------- #
def test_f10_get_user_id_ignores_uid_query() -> None:
    req = _FakeRequest(query={"_uid": "9999"}, state=SimpleNamespace())
    assert get_user_id(req) == ""
    req.state.user = {"cid": "1001"}
    assert get_user_id(req) == "1001"


def test_f10_pixel_uses_verified_session_not_uid(monkeypatch: Any) -> None:
    token_state.reset_state_for_tests()
    captured: list[dict[str, Any]] = []
    monkeypatch.setattr(
        security.security_events, "record_event_bg", lambda data, **k: captured.append(dict(data))
    )
    token = sign_token(
        {"cid": "1001", "username": "u", "rating": 0, "permissions": "", "fsdLevel": 0}
    )

    # 带有效 Cookie 会话 + 伪造 _uid：归属必须取会话里的 1001
    req = _FakeRequest(
        query={"_uid": "9999", "_ref": "/dashboard"},
        cookies={"cw_access": token},
        headers={"user-agent": "UA"},
        client=("1.2.3.4", 123),
        state=SimpleNamespace(),
    )
    r = asyncio.run(security.pixel_gif(req, Response()))
    assert r.status_code == 200
    assert captured[-1]["userId"] == "1001"

    # 只有 Bearer 也接受
    req_b = _FakeRequest(
        query={"_uid": "9999"},
        headers={"authorization": f"Bearer {token}"},
        client=("1.2.3.4", 123),
        state=SimpleNamespace(),
    )
    asyncio.run(security.pixel_gif(req_b, Response()))
    assert captured[-1]["userId"] == "1001"

    # 无效会话 + 伪造 _uid → 不归属任何人
    req_bad = _FakeRequest(
        query={"_uid": "9999"},
        cookies={"cw_access": "not-a-token"},
        client=("1.2.3.4", 123),
        state=SimpleNamespace(),
    )
    asyncio.run(security.pixel_gif(req_bad, Response()))
    assert captured[-1]["userId"] == ""
    token_state.reset_state_for_tests()


# --------------------------------------------------------------------------- #
# F-03 收窄 NAT 误伤：带指纹的登录不再用 ip: 标记拦；collect_user_ips 限量
# --------------------------------------------------------------------------- #
class _BanDB:
    def __init__(self, banned: set[str]):
        self.banned = banned
        self.queries: list[list[str]] = []

    async def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> _Result:
        sql = str(stmt)
        p = params or {}
        if "DeviceBan" in sql and " IN (" in sql:
            keys = [str(v) for v in p.values()]
            self.queries.append(keys)
            return _Result([_Row({"id": 1})] if any(k in self.banned for k in keys) else [])
        if "registerFp" in sql:
            return _Result([_Row({"fp": "reg_fp"})])
        if "`deviceFp`" in sql and "LoginLog" in sql:
            return _Result([_Row({"fp": "fp_from_login"})])
        if "`deviceFp`" in sql and "SecurityEvent" in sql:
            return _Result([])
        return _Result()


def test_f03_ip_marker_only_for_empty_fp_or_register(monkeypatch: Any) -> None:
    db = _BanDB({"ip:1.2.3.4"})
    monkeypatch.setattr(device_ban, "SessionLocal", lambda: _AsyncCtx(db))
    # 带指纹的普通登录：不拿 ip: 标记去牵连同出口的其它账号
    assert asyncio.run(is_device_banned("other-account-fp", ip="1.2.3.4")) is False
    # 空指纹：ip: 标记兜底仍生效
    assert asyncio.run(is_device_banned("", ip="1.2.3.4")) is True
    # 注册：无账号历史可查 → 显式始终启用 IP 兜底
    assert (
        asyncio.run(
            is_device_banned("other-account-fp", ip="1.2.3.4", ip_fallback_always=True)
        )
        is True
    )


def test_f03_collect_user_ips_limited_to_register_plus_recent_three(monkeypatch: Any) -> None:
    class IpDB:
        async def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> _Result:
            sql = str(stmt)
            if "registerIp" in sql:
                return _Result([_Row({"registerIp": "10.0.0.1"})])
            if "`ip` FROM `LoginLog`" in sql:
                assert "LIMIT 30" in sql
                return _Result(
                    [
                        _Row({"ip": "10.0.0.2"}),
                        _Row({"ip": "10.0.0.2"}),
                        _Row({"ip": "10.0.0.3"}),
                        _Row({"ip": "10.0.0.4"}),
                        _Row({"ip": "10.0.0.5"}),
                        _Row({"ip": "10.0.0.1"}),
                    ]
                )
            return _Result()

    monkeypatch.setattr(device_fp, "SessionLocal", lambda: _AsyncCtx(IpDB()))
    ips = asyncio.run(device_fp.collect_user_ips("1001"))
    assert ips == ["10.0.0.1", "10.0.0.2", "10.0.0.3", "10.0.0.4"]
    assert device_fp.RECENT_LOGIN_IP_LIMIT == 3
