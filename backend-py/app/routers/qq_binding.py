"""QQ 绑定相关接口。

- POST /api/qq/bind/code          当前登录用户获取一次性绑定验证码
- GET  /api/qq/bind/status        当前登录用户绑定状态
- POST /api/internal/qq/bind      机器人内部接口（X-API-Key，本机调用）
"""
from __future__ import annotations

import logging
import secrets
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.session import get_db
from app.deps import CurrentUser, get_current_user
from app.services import qq_binding as svc
from app.utils.json_compat import JSJSONResponse

log = logging.getLogger("cwfly.qq_binding")
router = APIRouter(tags=["qq-binding"])


def _client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()[:45] or None
    if request.client:
        return request.client.host[:45] or None
    return None


def _error(exc: svc.QQBindError) -> JSJSONResponse:
    body: dict[str, Any] = {
        "detail": exc.code,
        "message": exc.message,
        "code": exc.code.upper(),
    }
    if exc.extra:
        body.update(exc.extra)
    return JSJSONResponse(body, status_code=exc.status_code)


@router.post("/qq/bind/code")
async def create_bind_code(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(get_current_user),
) -> JSJSONResponse:
    try:
        data = await svc.issue_code(db, current.cid, ip=_client_ip(request))
        return JSJSONResponse(data, status_code=200)
    except svc.QQBindError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.exception("[qq_binding] issue code failed: %s", exc)
        return JSJSONResponse(
            {"detail": "system_error", "message": "系统繁忙，请稍后再试", "code": "SYSTEM_ERROR"},
            status_code=500,
        )


@router.get("/qq/bind/status")
async def get_bind_status(
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(get_current_user),
) -> JSJSONResponse:
    try:
        data = await svc.get_status(db, current.cid)
        return JSJSONResponse(data, status_code=200)
    except svc.QQBindError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.exception("[qq_binding] get status failed: %s", exc)
        return JSJSONResponse(
            {"detail": "system_error", "message": "系统繁忙，请稍后再试", "code": "SYSTEM_ERROR"},
            status_code=500,
        )


def _authorize_internal(request: Request) -> bool:
    expected = str(getattr(settings, "QQ_BIND_API_KEY", "") or "").strip()
    if not expected:
        return False
    provided = (request.headers.get("x-api-key") or "").strip()
    if not provided:
        auth = (request.headers.get("authorization") or "").strip()
        if auth.lower().startswith("bearer "):
            provided = auth[7:].strip()
    return bool(provided) and secrets.compare_digest(provided, expected)


@router.post("/internal/qq/bind")
async def internal_bind(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    expected = str(getattr(settings, "QQ_BIND_API_KEY", "") or "").strip()
    if not expected:
        return JSJSONResponse(
            {"detail": "QQ_BIND_API_KEY not configured"}, status_code=503
        )
    if not _authorize_internal(request):
        return JSJSONResponse({"detail": "invalid api key"}, status_code=401)

    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        return JSJSONResponse({"detail": "invalid json"}, status_code=400)
    if not isinstance(body, dict):
        return JSJSONResponse({"detail": "invalid body"}, status_code=400)

    try:
        data = await svc.bind_code(
            db,
            qq=body.get("qq"),
            code=body.get("code"),
            group_id=body.get("groupId"),
            message_id=body.get("messageId"),
            ip=request.client.host if request.client else None,
        )
        return JSJSONResponse(data, status_code=200)
    except Exception as exc:  # noqa: BLE001
        log.exception("[qq_binding] bind failed: %s", exc)
        try:
            await db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return JSJSONResponse({"detail": "system_error"}, status_code=500)
