"""限流（等价 express-rate-limit；依赖式限流与全局限流均优先走 rate_limit_store 共享存储）。

与 Node 完全一致的关键规则（src/routes/security.js / server.js）：
- 全局 /api：每 IP 每分钟 300 次（与 `GLOBAL_API` 常量一致；历史注释误写 60，**不降为 60**：
  前端 Dashboard/地图/管理页一次加载就会发起多路 API 请求，降为 60 会误伤正常使用；
  外层 Nginx 另有 api_limit 30r/s 兜底）
- 登录 /auth/login、/auth/login-verify：每 IP 10 分钟 10 次
- 注册 /auth/register：每 IP 每小时 2 次
- 敏感接口：每 IP 每小时 5 次
- 追踪像素：每 IP 每分钟 120 次

存储（F-08）：
- `RateLimitMiddleware` 与 `rate_limiter(...)` 依赖都调用 `rate_limit_store.increment`
  （MySQL `RateLimit` 表，多 worker 一致）；DB 故障时回退本进程的 `_buckets` 滑动窗口并打日志。
- `_buckets` 增加定期清理（每分钟最多一次扫描）+ 容量上限，避免长期增长。
- `rate_limit_store.increment` 每 256 次自增顺带清理一批过期行（`cleanup_expired`）。

响应：429 + `{"success": false, "message": "请求过于频繁，请稍后再试"}`
响应头：`RateLimit-Limit` / `RateLimit-Remaining` / `RateLimit-Reset`（对齐 standardHeaders: true）
"""
from __future__ import annotations

import math
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable, Deque

from fastapi import Request, Response
from starlette.responses import JSONResponse

from app.services import rate_limit_store
from app.utils.client import get_client_ip

FREQUENT_MESSAGE = "请求过于频繁，请稍后再试"
LOGIN_FREQUENT_MESSAGE = "请求过于频繁"
LOGIN_LOCKED_MESSAGE = "登录尝试过于频繁，请 10 分钟后再试"
REGISTER_MESSAGE = "注册过于频繁，请稍后再试"
SENSITIVE_MESSAGE = "敏感操作过于频繁，请稍后再试"
VERIFY_MESSAGE = "验证码请求过于频繁，请稍后再试"
CODE_FP_MESSAGE = "验证码发送过于频繁，请稍后再试"

# key: (scope, ip) -> 时间戳队列（单调时钟）
_buckets: dict[tuple[str, str], Deque[float]] = {}
# key -> 该桶的窗口秒数（用于精确判断过期；24h 是最大窗口）
_bucket_windows: dict[tuple[str, str], int] = {}
MAX_MEMORY_BUCKETS = 20000
_SWEEP_INTERVAL_SECONDS = 60.0
_last_sweep = 0.0


@dataclass(frozen=True)
class Limit:
    scope: str
    window_seconds: int
    max_requests: int
    message: str = FREQUENT_MESSAGE


def _consume(limit: Limit, ip: str) -> tuple[bool, int, int]:
    """返回 (allowed, remaining, reset_seconds)。"""
    now = time.monotonic()
    _sweep_buckets(now)
    key = (limit.scope, ip)
    _bucket_windows[key] = limit.window_seconds
    q = _buckets.setdefault(key, deque())
    cutoff = now - limit.window_seconds
    while q and q[0] <= cutoff:
        q.popleft()
    if len(q) >= limit.max_requests:
        reset = int(math.ceil(q[0] + limit.window_seconds - now)) if q else limit.window_seconds
        return False, 0, max(reset, 1)
    q.append(now)
    return True, max(limit.max_requests - len(q), 0), limit.window_seconds


def _sweep_buckets(now: float, *, force: bool = False) -> int:
    """清理过期/超量的内存限流桶（F-08：防止 `_buckets` 无界增长）。返回删除数量。"""
    global _last_sweep
    if not force and now - _last_sweep < _SWEEP_INTERVAL_SECONDS:
        return 0
    _last_sweep = now
    removed = 0
    for key in list(_buckets):
        q = _buckets.get(key)
        window = int(_bucket_windows.get(key, 60))
        if not q or q[-1] <= now - window - 1.0:
            _buckets.pop(key, None)
            _bucket_windows.pop(key, None)
            removed += 1
    if len(_buckets) > MAX_MEMORY_BUCKETS:
        ordered = sorted(
            _buckets, key=lambda k: (_buckets[k][-1] if _buckets[k] else 0.0)
        )
        drop = len(_buckets) - MAX_MEMORY_BUCKETS
        for key in ordered[:drop]:
            _buckets.pop(key, None)
            _bucket_windows.pop(key, None)
            removed += 1
    return removed


def rate_limiter(limit: Limit) -> Callable[[Request, Response], Response | None]:
    """返回可用于 `Depends(...)` 的限流依赖。"""

    async def _dep(request: Request, response: Response) -> None:
        ip = get_client_ip(request) or "unknown"
        # 优先用 MySQL 共享 store（多实例一致）；DB 故障时 fail-open，再退内存计数
        try:
            from app.services import rate_limit_store

            hits, left = await rate_limit_store.increment(f"{limit.scope}:{ip}", limit.window_seconds)
        except Exception:  # noqa: BLE001
            hits, left = 0, limit.window_seconds
        if hits == 0:  # fail-open 或 store 不可用 → 走内存兜底
            allowed, remaining, reset = _consume(limit, ip)
        else:
            allowed = hits <= limit.max_requests
            remaining = max(limit.max_requests - hits, 0)
            reset = max(left, 1)
        request.state.rate_limit_headers = {
            "RateLimit-Limit": str(limit.max_requests),
            "RateLimit-Remaining": str(remaining),
            "RateLimit-Reset": str(reset),
        }
        response.headers["RateLimit-Limit"] = str(limit.max_requests)
        response.headers["RateLimit-Remaining"] = str(remaining)
        response.headers["RateLimit-Reset"] = str(reset)
        if not allowed:
            raise RateLimitExceeded(limit.message, limit.max_requests, reset)

    return _dep


class RateLimitExceeded(Exception):
    def __init__(self, message: str, limit: int, reset: int):
        self.message = message
        self.limit = limit
        self.reset = reset
        super().__init__(message)


class RateLimitMiddleware:
    """全局 /api 限流（ASGI 中间件，放到路由之前才生效）。

    F-08：优先走 `rate_limit_store`（MySQL 共享，多 worker 一致）；`increment` 返回 0
    （DB 故障/未配置）时回退进程内 `_consume`，并保留原有 429 响应格式。
    """

    def __init__(self, app, limit: Limit):  # type: ignore[no-untyped-def]
        self.app = app
        self.limit = limit

    async def __call__(self, scope, receive, send):  # type: ignore[no-untyped-def]
        path = scope.get("path", "")
        if scope["type"] != "http" or not path.startswith("/api"):
            await self.app(scope, receive, send)
            return
        # 地图瓦片由 /api/mapbox 代理自身做「月度配额 + 缓存」控制，
        # 不走全局 300 次/分钟的 IP 限流（否则一次 3D 地图加载就会被限流）。
        if path.startswith("/api/mapbox/"):
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        ip = get_client_ip(request) or "unknown"
        hits = 0
        left = 0
        try:
            hits, left = await rate_limit_store.increment(
                f"{self.limit.scope}:{ip}", self.limit.window_seconds
            )
        except Exception:  # noqa: BLE001 - 兜底：存储异常时走内存限流
            hits = 0
        if hits == 0:
            allowed, remaining, reset = _consume(self.limit, ip)
        else:
            allowed = hits <= self.limit.max_requests
            remaining = max(self.limit.max_requests - hits, 0)
            reset = max(int(left), 1)
        if not allowed:
            response = JSONResponse(
                {"success": False, "message": self.limit.message},
                status_code=429,
                headers={
                    "RateLimit-Limit": str(self.limit.max_requests),
                    "RateLimit-Remaining": "0",
                    "RateLimit-Reset": str(reset),
                },
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


# ---- 预置规则（数值与 Node 完全一致）----
GLOBAL_API = Limit("global-api", 60, 300)
LOGIN = Limit("auth-login", 10 * 60, 10, LOGIN_LOCKED_MESSAGE)
REGISTER = Limit("auth-register", 60 * 60, 2, REGISTER_MESSAGE)
SENSITIVE = Limit("auth-sensitive", 60 * 60, 5, SENSITIVE_MESSAGE)
PIXEL = Limit("security-pixel", 60, 120, LOGIN_FREQUENT_MESSAGE)
NETWORK_INFO = Limit("security-network", 60, 60, LOGIN_FREQUENT_MESSAGE)
VERIFY = Limit("verify-send", 15 * 60, 5, VERIFY_MESSAGE)
CODE_FP = Limit("verify-code-fp", 24 * 60 * 60, 10, CODE_FP_MESSAGE)

global_api_limiter = rate_limiter(GLOBAL_API)
login_limiter = rate_limiter(LOGIN)
register_limiter = rate_limiter(REGISTER)
sensitive_limiter = rate_limiter(SENSITIVE)
verify_limiter = rate_limiter(VERIFY)
code_fp_limiter = rate_limiter(CODE_FP)

__all__ = [
    "Limit",
    "GLOBAL_API",
    "LOGIN",
    "REGISTER",
    "SENSITIVE",
    "PIXEL",
    "NETWORK_INFO",
    "RateLimitExceeded",
    "RateLimitMiddleware",
    "global_api_limiter",
    "login_limiter",
    "register_limiter",
    "sensitive_limiter",
    "verify_limiter",
    "code_fp_limiter",
    "VERIFY",
    "CODE_FP",
]
