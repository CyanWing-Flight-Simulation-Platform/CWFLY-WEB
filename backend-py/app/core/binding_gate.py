"""强制 QQ 绑定门禁（对应计划 3.11）。

规则：
- 仅当 QQ_BIND_ENABLED 开启，且（新用户标记开关命中或 QQ_BIND_ENFORCE 开启）时生效；
- 只拦截 `/api` 请求（静态资源、内部接口不拦截）；
- 公开接口、登录注册/验证码、绑定流程、读取基础资料走白名单；
- 管理员豁免（rating >= 8 且有任意细分权限）；
- 未绑定且非管理员 → 403 {"detail":"bind_required","code":"BIND_REQUIRED"}。
"""
from __future__ import annotations

import logging
import re
from typing import Iterable

from sqlalchemy import text
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.config import settings
from app.utils.security import has_any_permission
from app.utils.session_cookie import access_token_from_request

log = logging.getLogger("cwfly.binding_gate")

# (method, path) 白名单；GET 同时匹配 HEAD
_PUBLIC_ROUTES: set[tuple[str, str]] = {
    # 认证：登录前 / 登录过程 / 会话维护
    ("GET", "/api/auth/check-admin"),
    ("GET", "/api/auth/check-cid"),
    ("POST", "/api/auth/register"),
    ("POST", "/api/auth/login"),
    ("POST", "/api/auth/login-verify"),
    ("POST", "/api/auth/2fa/login-verify"),
    ("POST", "/api/auth/passkey/login/options"),
    ("POST", "/api/auth/passkey/login/verify"),
    ("POST", "/api/auth/forgot-password"),
    ("POST", "/api/auth/reset-password"),
    ("POST", "/api/auth/refresh"),
    ("POST", "/api/auth/logout"),
    ("GET", "/api/auth/me"),
    # 人机验证 / 邮箱验证码
    ("GET", "/api/captcha/challenge"),
    ("POST", "/api/captcha/verify"),
    ("GET", "/api/captcha/status"),
    ("POST", "/api/verify/send"),
    ("POST", "/api/verify/check"),
    # QQ 绑定自身
    ("POST", "/api/qq/bind/code"),
    ("GET", "/api/qq/bind/status"),
    # 基础资料读取
    ("GET", "/api/profile"),
    ("GET", "/api/profile/bg-image"),
    # 公开数据
    ("GET", "/api/public/v1"),
    ("GET", "/api/public/v1/events"),
    ("GET", "/api/public/v1/leaderboard"),
    ("GET", "/api/public/v1/roster"),
    ("GET", "/api/public/v1/policies"),
    ("GET", "/api/public/v1/changelog"),
    ("GET", "/api/public/v1/status"),
    ("GET", "/api/public/v1/releases"),
}
_PUBLIC_PREFIXES: tuple[tuple[str, str], ...] = (
    ("GET", "/api/public/v1/policies/"),
)

_BIND_REQUIRED_BODY = {"detail": "bind_required", "code": "BIND_REQUIRED"}


def _normalize_path(path: str) -> str:
    normalized = re.sub(r"/{2,}", "/", path or "/")
    if len(normalized) > 1 and normalized.endswith("/"):
        normalized = normalized.rstrip("/")
    return normalized


def _is_whitelisted(method: str, path: str) -> bool:
    m = "GET" if method == "HEAD" else method.upper()
    if (m, path) in _PUBLIC_ROUTES:
        return True
    return any(m == pm and path.startswith(pp) for pm, pp in _PUBLIC_PREFIXES)


def _has_valid_admin_access(rating: int, permissions: str) -> bool:
    return int(rating or 0) >= 8 and has_any_permission(
        {"rating": rating, "permissions": permissions}
    )


def _should_block(
    *,
    enabled: bool,
    enforce: bool,
    require_new: bool,
    qq_bind_required: bool,
    has_binding: bool,
    admin: bool,
) -> bool:
    """核心判定：新用户标记命中或全局强制开启时，拦截未绑定且非管理员。"""
    required = bool(enabled and require_new and qq_bind_required)
    forced = bool(enabled and enforce)
    if not (required or forced):
        return False
    if has_binding or admin:
        return False
    return True


class BindingGateMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):  # type: ignore[no-untyped-def]
        enabled = bool(getattr(settings, "QQ_BIND_ENABLED", False))
        enforce = bool(getattr(settings, "QQ_BIND_ENFORCE", False))
        require_new = bool(getattr(settings, "QQ_BIND_REQUIRE_NEW_USERS", False))
        if not enabled or not (enforce or require_new):
            return await call_next(request)

        method = request.method.upper()
        if method == "OPTIONS":
            return await call_next(request)

        path = _normalize_path(request.url.path)
        if not path.startswith("/api/"):
            return await call_next(request)
        if path.startswith("/api/internal/"):
            return await call_next(request)
        if _is_whitelisted(method, path):
            return await call_next(request)

        token = access_token_from_request(request)
        if not token:
            header = request.headers.get("authorization") or ""
            if header.startswith("Bearer "):
                token = header[len("Bearer ") :].strip()
        if not token:
            return await call_next(request)

        # 只解析、不续签：无效/过期 token 交给具体接口按原逻辑返回 401
        try:
            from app.services.token import verify_token

            claims = verify_token(token)
        except Exception:  # noqa: BLE001
            return await call_next(request)

        cid = str(claims.get("cid") or "").strip()
        if not cid:
            return await call_next(request)

        try:
            from app.db.session import SessionLocal

            async with SessionLocal() as db:
                row = (
                    await db.execute(
                        text(
                            "SELECT u.rating, u.permissions, u.qqBindRequired, b.qq AS bound_qq "
                            "FROM `User` u LEFT JOIN qq_bindings b ON b.user_id = u.id "
                            "WHERE u.cid = :cid LIMIT 1"
                        ),
                        {"cid": cid},
                    )
                ).first()
            data = dict(row._mapping) if row is not None else None
        except Exception as exc:  # noqa: BLE001 - 无法确认绑定状态时不放行业务接口
            log.error("[BindingGate] 查询绑定状态失败: %s", exc)
            return JSONResponse(
                {"detail": "binding gate unavailable", "code": "BIND_GATE_UNAVAILABLE"},
                status_code=503,
            )

        if not data:
            # 用户不存在，交给原鉴权逻辑处理
            return await call_next(request)
        if not _should_block(
            enabled=enabled,
            enforce=enforce,
            require_new=require_new,
            qq_bind_required=bool(data.get("qqBindRequired") or 0),
            has_binding=bool(data.get("bound_qq")),
            admin=_has_valid_admin_access(
                int(data.get("rating") or 0), str(data.get("permissions") or "")
            ),
        ):
            return await call_next(request)

        return JSONResponse(_BIND_REQUIRED_BODY, status_code=403)


__all__ = [
    "BindingGateMiddleware",
    "_normalize_path",
    "_is_whitelisted",
    "_should_block",
]
