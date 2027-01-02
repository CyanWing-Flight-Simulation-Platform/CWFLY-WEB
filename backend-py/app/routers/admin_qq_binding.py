"""管理端 QQ 绑定接口：列表与管理员解绑。"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.deps import CurrentUser, require_admin_access
from app.services import qq_binding as svc
from app.utils.json_compat import JSJSONResponse

log = logging.getLogger("cwfly.admin.qq_binding")
router = APIRouter(prefix="/admin/qq/bindings", tags=["admin-qq-binding"])


def _error(exc: svc.QQBindError) -> JSJSONResponse:
    body: dict[str, Any] = {
        "detail": exc.code,
        "message": exc.message,
        "code": exc.code.upper(),
    }
    if exc.extra:
        body.update(exc.extra)
    return JSJSONResponse(body, status_code=exc.status_code)


@router.get("")
async def list_bindings(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    keyword: str = Query("", max_length=64),
    db: AsyncSession = Depends(get_db),
    _admin: CurrentUser = Depends(require_admin_access),
) -> JSJSONResponse:
    try:
        data = await svc.list_bindings(db, page=page, size=size, keyword=keyword)
        return JSJSONResponse(data, status_code=200)
    except Exception as exc:  # noqa: BLE001
        log.exception("[admin_qq_binding] list failed: %s", exc)
        return JSJSONResponse(
            {"detail": "system_error", "message": "系统繁忙，请稍后再试", "code": "SYSTEM_ERROR"},
            status_code=500,
        )


@router.delete("/{user_id}")
async def unbind_user(
    user_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: CurrentUser = Depends(require_admin_access),
) -> JSJSONResponse:
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        body = {}
    if not isinstance(body, dict):
        body = {}
    try:
        data = await svc.admin_unbind(
            db,
            admin_cid=admin.cid,
            user_id=user_id,
            reason=str(body.get("reason") or ""),
            ip=request.client.host if request.client else None,
        )
        return JSJSONResponse(data, status_code=200)
    except svc.QQBindError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.exception("[admin_qq_binding] unbind failed: %s", exc)
        try:
            await db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return JSJSONResponse(
            {"detail": "system_error", "message": "系统繁忙，请稍后再试", "code": "SYSTEM_ERROR"},
            status_code=500,
        )
