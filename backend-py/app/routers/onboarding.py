"""首连与规则入门路由（CWFLY-ADOPT-001 A 模块）。

前缀：`/api/onboarding`
- `GET  /status` [auth]                    我的入门状态
- `POST /attempts/start` [auth]            开始一次作答（1h ≤3 次）
- `POST /attempts/{id}/submit` [auth]      提交并判分（一次性）
- `POST /admin/versions` [onboarding.manage]         发布新题库版本
- `GET  /admin/overview` [onboarding.manage]         版本/通过率/最近作答/豁免
- `POST /admin/exemptions` [onboarding.manage]       管理员豁免（审计）
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.deps import CurrentUser, get_current_user
from app.services import onboarding_service as ob
from app.services.access_engine import require_capability
from app.utils.json_compat import JSJSONResponse

log = logging.getLogger("cwfly.onboarding")

router = APIRouter(prefix="/onboarding", tags=["onboarding"])


def _ok(data: Any = None, **extra: Any) -> JSJSONResponse:
    body: dict[str, Any] = {"success": True}
    if data is not None:
        body["data"] = data
    body.update(extra)
    return JSJSONResponse(body)


def _fail(status_code: int, message: str, **extra: Any) -> JSJSONResponse:
    body: dict[str, Any] = {"success": False, "message": message}
    body.update(extra)
    return JSJSONResponse(body, status_code=status_code)


async def _json_body(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        return {}
    return body if isinstance(body, dict) else {}


def _error_response(exc: ob.OnboardingError) -> JSJSONResponse:
    extra: dict[str, Any] = {}
    if exc.code:
        extra["code"] = exc.code
    extra.update(exc.extra or {})
    return _fail(exc.status_code, exc.message, **extra)


def _parse_attempt_id(value: Any) -> int | None:
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


# ============================ 作答者 ============================
@router.get("/status")
async def onboarding_status(
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(get_current_user),
) -> JSJSONResponse:
    try:
        return _ok(await ob.get_status(db, current.cid))
    except ob.OnboardingError as exc:
        return _error_response(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[onboarding] status failed: %s", exc)
        return _fail(500, "操作失败")


@router.post("/attempts/start")
async def onboarding_start_attempt(
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(get_current_user),
) -> JSJSONResponse:
    try:
        return _ok(await ob.start_attempt(db, current.cid))
    except ob.OnboardingError as exc:
        return _error_response(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[onboarding] start attempt failed: %s", exc)
        return _fail(500, "操作失败")


@router.post("/attempts/{attempt_id}/submit")
async def onboarding_submit_attempt(
    attempt_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(get_current_user),
) -> JSJSONResponse:
    parsed = _parse_attempt_id(attempt_id)
    if parsed is None:
        return _fail(400, "作答编号不正确", code="INVALID_ATTEMPT_ID")
    body = await _json_body(request)
    if "answers" not in body:
        return _fail(400, "请提交答案", code="INVALID_ANSWERS")
    try:
        return _ok(await ob.submit_attempt(db, current.cid, parsed, body.get("answers")))
    except ob.OnboardingError as exc:
        return _error_response(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[onboarding] submit attempt failed: %s", exc)
        return _fail(500, "操作失败")


# ============================ 管理端 ============================
@router.post("/admin/versions")
async def onboarding_create_version(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(require_capability("onboarding.manage")),
) -> JSJSONResponse:
    body = await _json_body(request)
    try:
        data = await ob.create_version(db, body, current.cid)
        return _ok(data, message="题库版本已发布")
    except ob.OnboardingError as exc:
        return _error_response(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[onboarding] create version failed: %s", exc)
        return _fail(500, "操作失败")


@router.get("/admin/overview")
async def onboarding_admin_overview(
    limit: int = 20,
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(require_capability("onboarding.manage")),
) -> JSJSONResponse:
    try:
        return _ok(await ob.admin_overview(db, limit=limit, operator=current.cid))
    except ob.OnboardingError as exc:
        return _error_response(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[onboarding] admin overview failed: %s", exc)
        return _fail(500, "操作失败")


@router.post("/admin/exemptions")
async def onboarding_grant_exemption(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(require_capability("onboarding.manage")),
) -> JSJSONResponse:
    body = await _json_body(request)
    try:
        data = await ob.grant_exemption(db, body, current.cid)
        return _ok(data, message="已授予豁免")
    except ob.OnboardingError as exc:
        return _error_response(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[onboarding] grant exemption failed: %s", exc)
        return _fail(500, "操作失败")


__all__ = ["router"]
