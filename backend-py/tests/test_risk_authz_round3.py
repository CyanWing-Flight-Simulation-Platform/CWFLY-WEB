"""风控收尾 round-3（task-21）：F-07 运维错误统一、F-08 RateLimit 周期清理、voice 包导入。

纯单测：不连接数据库/网络（外部调用全部用假对象或 monkeypatch）。
"""
from __future__ import annotations

import asyncio
import json
import logging
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import Response
from starlette.datastructures import Headers

from app.jobs import scheduler
from app.routers import captcha, verify
from app.services import rate_limit_store
from app.services.token import sign_pow_token, verify_pow_token


# --------------------------------------------------------------------------- #
# 测试夹具 / 假对象
# --------------------------------------------------------------------------- #
class _NoRowResult:
    def first(self) -> Any:
        return None

    def all(self) -> list[Any]:
        return []


class _FakeDB:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def execute(self, stmt: Any, params: Any = None) -> _NoRowResult:
        self.calls.append(str(stmt))
        return _NoRowResult()


class _FakeRequest:
    def __init__(self, body: dict[str, Any] | None = None):
        self._body = body if body is not None else {}
        self.headers = Headers({})
        self.query_params: dict[str, str] = {}
        self.cookies: dict[str, str] = {}
        self.state = SimpleNamespace()
        self.client = SimpleNamespace(host="1.2.3.4", port=12345)

    async def json(self) -> dict[str, Any]:
        return self._body


def _b(resp: Any) -> dict[str, Any]:
    return json.loads(resp.body)


def _shared_counter() -> tuple[dict[str, int], Any]:
    counts: dict[str, int] = {}

    async def fake_incr(key: str, window: int) -> tuple[int, int]:
        counts[key] = counts.get(key, 0) + 1
        return counts[key], max(window - counts[key] + 1, 1)

    return counts, fake_incr


# --------------------------------------------------------------------------- #
# F-07 /verify/send：运维错误路径对外响应与「邮箱不存在」的 200 一致
# --------------------------------------------------------------------------- #
def test_f07_verify_send_smtp_unconfigured_is_uniform_200(monkeypatch: Any, caplog: Any) -> None:
    verify._email_cooldowns.clear()
    _, fake_incr = _shared_counter()
    monkeypatch.setattr(rate_limit_store, "increment", fake_incr)

    async def fake_find(db: Any, email: str) -> Any:
        return object() if email == "exists@example.com" else None

    stored: list[str] = []

    async def fake_store(email: str, code: str, purpose: str) -> None:
        stored.append(email)

    monkeypatch.setattr(verify.users, "find_user_by_email", fake_find)
    monkeypatch.setattr(verify, "store_code", fake_store)
    monkeypatch.setattr(verify.settings, "SMTP_HOST", "", raising=False)
    monkeypatch.setattr(verify.settings, "SMTP_FROM_EMAIL", "", raising=False)

    def call(email: str, purpose: str) -> Any:
        return asyncio.run(
            verify.send_code(_FakeRequest({"email": email, "purpose": purpose}), Response(), _FakeDB())
        )

    caplog.set_level(logging.ERROR, logger="cwfly.verify")
    existing = call("exists@example.com", "login")  # should_send=True → SMTP 未配置
    missing = call("missing@example.com", "login")  # should_send=False → 直接 200
    assert existing.status_code == 200
    assert missing.status_code == 200
    assert _b(existing) == _b(missing) == {
        "success": True,
        "message": "验证码已发送",
        "cooldown": 60,
    }
    assert stored == []  # SMTP 未配置时不落验证码、不发信
    assert any("SMTP 未配置" in rec.getMessage() for rec in caplog.records)

    # 冷却仍然生效且两种邮箱一致（第二次均为 429，带剩余秒）
    existing2 = call("exists@example.com", "login")
    missing2 = call("missing@example.com", "login")
    assert existing2.status_code == 429 and missing2.status_code == 429
    assert _b(existing2)["cooldown"] > 0 and _b(missing2)["cooldown"] > 0


def test_f07_verify_send_store_failure_is_uniform_200(monkeypatch: Any, caplog: Any) -> None:
    verify._email_cooldowns.clear()
    _, fake_incr = _shared_counter()
    monkeypatch.setattr(rate_limit_store, "increment", fake_incr)

    async def fake_find(db: Any, email: str) -> Any:
        return object() if email == "exists2@example.com" else None

    stored: list[str] = []

    async def failing_store(email: str, code: str, purpose: str) -> None:
        stored.append(email)
        raise verify.VerificationUnavailable("db down")

    monkeypatch.setattr(verify.users, "find_user_by_email", fake_find)
    monkeypatch.setattr(verify, "store_code", failing_store)
    monkeypatch.setattr(verify.settings, "SMTP_HOST", "smtp.test", raising=False)
    monkeypatch.setattr(verify.settings, "SMTP_FROM_EMAIL", "noreply@test", raising=False)

    def call(email: str, purpose: str) -> Any:
        return asyncio.run(
            verify.send_code(_FakeRequest({"email": email, "purpose": purpose}), Response(), _FakeDB())
        )

    caplog.set_level(logging.ERROR, logger="cwfly.verify")
    existing = call("exists2@example.com", "login")
    missing = call("missing2@example.com", "login")
    assert existing.status_code == 200 and missing.status_code == 200
    assert _b(existing) == _b(missing) == {
        "success": True,
        "message": "验证码已发送",
        "cooldown": 60,
    }
    assert stored == ["exists2@example.com"]  # 仅应发信邮箱尝试写库
    assert any("验证码存储不可用" in rec.getMessage() for rec in caplog.records)


def test_f07_verify_send_unexpected_error_is_uniform_200(monkeypatch: Any, caplog: Any) -> None:
    verify._email_cooldowns.clear()
    _, fake_incr = _shared_counter()
    monkeypatch.setattr(rate_limit_store, "increment", fake_incr)

    async def boom_find(db: Any, email: str) -> Any:
        raise RuntimeError("db boom")

    monkeypatch.setattr(verify.users, "find_user_by_email", boom_find)
    monkeypatch.setattr(verify.settings, "SMTP_HOST", "smtp.test", raising=False)
    monkeypatch.setattr(verify.settings, "SMTP_FROM_EMAIL", "noreply@test", raising=False)

    caplog.set_level(logging.ERROR, logger="cwfly.verify")
    resp = asyncio.run(
        verify.send_code(
            _FakeRequest({"email": "any@example.com", "purpose": "login"}), Response(), _FakeDB()
        )
    )
    assert resp.status_code == 200
    assert _b(resp) == {"success": True, "message": "验证码已发送", "cooldown": 60}
    assert any("验证码发送接口错误" in rec.getMessage() for rec in caplog.records)


# --------------------------------------------------------------------------- #
# F-08：RateLimit 过期行周期清理任务（worker scheduler）
# --------------------------------------------------------------------------- #
def test_f08_cleanup_rate_limits_batched(monkeypatch: Any) -> None:
    calls: list[int] = []
    results = iter([2000, 2000, 500])

    async def fake_cleanup(batch: int = 2000) -> int:
        calls.append(batch)
        return next(results)

    monkeypatch.setattr(rate_limit_store, "cleanup_expired", fake_cleanup)
    total = asyncio.run(scheduler.cleanup_rate_limits(batch=2000, max_batches=5))
    assert total == 4500
    assert calls == [2000, 2000, 2000]


def test_f08_cleanup_rate_limits_caps_batches(monkeypatch: Any) -> None:
    calls: list[int] = []

    async def fake_cleanup(batch: int = 2000) -> int:
        calls.append(batch)
        return batch  # 每批都满 → 触达上限

    monkeypatch.setattr(rate_limit_store, "cleanup_expired", fake_cleanup)
    total = asyncio.run(scheduler.cleanup_rate_limits(batch=2000, max_batches=3))
    assert total == 6000
    assert calls == [2000, 2000, 2000]


def test_f08_rate_limit_cleanup_loop_runs_then_sleeps_interval(monkeypatch: Any) -> None:
    cleaned: list[str] = []
    sleeps: list[float] = []

    async def fake_cleanup(batch: int = 2000) -> int:
        cleaned.append("cleanup")
        return 0

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        raise asyncio.CancelledError

    monkeypatch.setattr(rate_limit_store, "cleanup_expired", fake_cleanup)
    monkeypatch.setattr(scheduler.asyncio, "sleep", fake_sleep)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(scheduler._rate_limit_cleanup_loop())
    assert cleaned == ["cleanup"]
    assert sleeps == [scheduler.RATE_LIMIT_CLEANUP_INTERVAL]
    assert scheduler.RATE_LIMIT_CLEANUP_INTERVAL == 300.0


def test_f08_start_jobs_registers_rate_limit_cleanup_task(monkeypatch: Any) -> None:
    created: list[str] = []

    class _FakeTask:
        def __init__(self, name: str):
            self._name = name

        def get_name(self) -> str:
            return self._name

        def done(self) -> bool:
            return False

        def cancelled(self) -> bool:
            return False

    class _FakeLoop:
        def create_task(self, coro: Any, name: str | None = None) -> _FakeTask:
            created.append(str(name))
            coro.close()  # 不真正运行后台循环
            return _FakeTask(str(name))

    old_started = scheduler._started
    old_tasks = scheduler._tasks
    scheduler._started = False
    scheduler._tasks = []
    monkeypatch.setattr(scheduler.asyncio, "get_running_loop", lambda: _FakeLoop())
    try:
        scheduler.start_jobs()
        assert "cwfly.jobs.rate_limit_cleanup" in created
        assert scheduler._started is True
        assert any(t.get_name() == "cwfly.jobs.rate_limit_cleanup" for t in scheduler._tasks)
    finally:
        scheduler._started = old_started
        scheduler._tasks = old_tasks


# --------------------------------------------------------------------------- #
# app.voice：包可导入、路由已注册、import 阶段不绑定 UDP 端口
# --------------------------------------------------------------------------- #
def test_voice_router_imports_and_registers_routes() -> None:
    import app.voice.relay as relay_mod
    from app.routers import voice as voice_router

    assert hasattr(relay_mod, "VoiceRelay")
    paths = {getattr(route, "path", "") for route in voice_router.router.routes}
    assert "/voice/channels" in paths
    assert "/voice/token" in paths
    assert "/voice/ws" in paths
    # import 只定义路由，不启动 UDP 中继（首次 WS 连接时才 _ensure_relay）
    assert voice_router._relay is None
    resp = asyncio.run(voice_router.voice_channels())
    assert resp.status_code == 200
    body = json.loads(resp.body)
    assert body["success"] is True and body["data"]


# --------------------------------------------------------------------------- #
# F-05：动作绑定评估结论（accepted residual）——token 仍为 flow-agnostic
# --------------------------------------------------------------------------- #
def test_f05_pow_token_remains_flow_agnostic_accepted_residual() -> None:
    token = sign_pow_token("sid-round3", 600, ip_hash="iphash")
    payload = verify_pow_token(token)
    assert payload["sid"] == "sid-round3"
    assert payload["iph"] == "iphash"
    # 现网前端全站单 token 复用于 login→2FA、verify/send→register 等流程，
    # 不改前端无法安全做动作绑定；token 上不存在任何动作声明（accepted residual）。
    assert not ({"act", "action", "purpose", "endpoint", "route"} & set(payload))
    assert captcha.POW_TOKEN_MAX_USES == 60
