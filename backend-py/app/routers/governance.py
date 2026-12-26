"""I 模块路由：/api/governance 轻量治理与双人复核。

- POST   /api/governance/requests                     [auth + admin.access] 创建请求
- GET    /api/governance/requests?status=&mine=1      [auth] 列表（非 reviewer 仅自己）
- GET    /api/governance/requests/{id}                [auth] 详情（申请人或 reviewer）
- POST   /api/governance/requests/{id}/approve        [governance.review] 批准
- POST   /api/governance/requests/{id}/reject         [governance.review] 拒绝
- POST   /api/governance/conflicts                    [auth] 声明回避关系
- GET    /api/governance/conflicts?requestId=         [governance.review] 回避声明列表

响应形状（与前端对齐）：
- 列表：data = {requests: [...], count, total, limit, offset}
- 详情 / 创建 / 批准 / 拒绝：data = {request: {...}, ...}（批准另含 executed、status）
- 回避声明：创建 data = {conflict: {...}}；列表 data = {conflicts: [...], items: [...], count}
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.deps import CurrentUser, get_verified_user
from app.services import governance_service as gsvc
from app.services.access_engine import has_capability, require_capability
from app.utils.json_compat import JSJSONResponse

log = logging.getLogger("cwfly.governance")
router = APIRouter(prefix="/governance", tags=["governance"])


def _ok(data: Any = None, message: str | None = None) -> JSJSONResponse:
    body: dict[str, Any] = {"success": True}
    if data is not None:
        body["data"] = data
    if message is not None:
        body["message"] = message
    return JSJSONResponse(body)


def _fail(status_code: int, message: str, *, code: str = "") -> JSJSONResponse:
    body: dict[str, Any] = {"success": False, "message": message}
    if code:
        body["code"] = code
    return JSJSONResponse(body, status_code=status_code)


def _governance_error(exc: gsvc.GovernanceError) -> JSJSONResponse:
    return _fail(exc.status_code, exc.message, code=exc.code)


async def _json_body(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        return {}
    return body if isinstance(body, dict) else {}


def _truthy(value: Any) -> bool:
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


@router.post("/requests")
async def create_governance_request(
    request: Request,
    current: CurrentUser = Depends(require_capability("admin.access")),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    """创建治理请求：需已登录且具备 admin.access capability；requiredApprovals 固定从 2 起。"""
    body = await _json_body(request)
    try:
        created = await gsvc.create_request(db, current.cid, body)
    except gsvc.GovernanceError as exc:
        return _governance_error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[governance] 创建请求失败: %s", type(exc).__name__)
        return _fail(500, "创建失败")
    return _ok({"request": created, "id": created["id"]}, message="已提交，等待双人复核")


@router.get("/requests")
async def list_governance_requests(
    status: str = "",
    mine: str = "0",
    limit: int = 50,
    offset: int = 0,
    current: CurrentUser = Depends(get_verified_user),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    can_review = has_capability(current, "governance.review")
    try:
        data = await gsvc.list_requests(
            db,
            current_cid=current.cid,
            can_review=can_review,
            status=status,
            mine=_truthy(mine),
            limit=limit,
            offset=offset,
        )
    except gsvc.GovernanceError as exc:
        return _governance_error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[governance] 列表查询失败: %s", type(exc).__name__)
        return _fail(500, "查询失败")
    return _ok(data)


@router.get("/requests/{request_id}")
async def get_governance_request(
    request_id: int,
    current: CurrentUser = Depends(get_verified_user),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    can_review = has_capability(current, "governance.review")
    try:
        request = await gsvc.get_request_for_user(db, request_id, current.cid, can_review)
    except gsvc.GovernanceError as exc:
        return _governance_error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[governance] 详情查询失败: %s", type(exc).__name__)
        return _fail(500, "查询失败")
    if request is None:
        return _fail(404, "治理请求不存在", code="NOT_FOUND")
    return _ok({"request": request})


@router.post("/requests/{request_id}/approve")
async def approve_governance_request(
    request_id: int,
    request: Request,
    current: CurrentUser = Depends(require_capability("governance.review")),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    """批准：不能是申请人、不能批准涉及本人、同一人一次、回避声明生效、达到 2 人执行。"""
    body = await _json_body(request)
    note = body.get("note")
    if note is not None and not isinstance(note, str):
        return _fail(400, "note 必须是字符串", code="VALIDATION_ERROR")
    try:
        updated = await gsvc.approve_request(db, request_id, current.cid, note or "")
    except gsvc.GovernanceError as exc:
        return _governance_error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[governance] 批准失败: %s", type(exc).__name__)
        return _fail(500, "操作失败")
    executed = updated.get("status") == "executed"
    message = ""
    if updated.get("status") == "failed":
        message = "审批已记录，但执行失败；详情见请求结果（不会泄露内部堆栈）"
    return _ok(
        {"request": updated, "executed": executed, "status": updated.get("status")},
        message=message or None,
    )


@router.post("/requests/{request_id}/reject")
async def reject_governance_request(
    request_id: int,
    request: Request,
    current: CurrentUser = Depends(require_capability("governance.review")),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    body = await _json_body(request)
    note = body.get("note")
    if note is not None and not isinstance(note, str):
        return _fail(400, "note 必须是字符串", code="VALIDATION_ERROR")
    try:
        updated = await gsvc.reject_request(db, request_id, current.cid, note or "")
    except gsvc.GovernanceError as exc:
        return _governance_error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[governance] 拒绝失败: %s", type(exc).__name__)
        return _fail(500, "操作失败")
    return _ok({"request": updated, "status": updated.get("status")}, message="已拒绝")


@router.post("/conflicts")
async def declare_governance_conflict(
    request: Request,
    current: CurrentUser = Depends(get_verified_user),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    """声明回避关系（reviewer=当前用户，subject=被操作对象）；requestId 可省略表示全局。"""
    body = await _json_body(request)
    try:
        conflict = await gsvc.create_conflict(db, current.cid, body)
    except gsvc.GovernanceError as exc:
        return _governance_error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[governance] 创建回避声明失败: %s", type(exc).__name__)
        return _fail(500, "操作失败")
    return _ok({"conflict": conflict}, message="已记录回避声明")


@router.get("/conflicts")
async def list_governance_conflicts(
    requestId: str = "",
    limit: int = 200,
    current: CurrentUser = Depends(require_capability("governance.review")),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    request_id: int | None = None
    raw = str(requestId or "").strip()
    if raw:
        try:
            request_id = int(raw)
        except ValueError:
            return _fail(400, "requestId 不正确", code="VALIDATION_ERROR")
        if request_id <= 0:
            return _fail(400, "requestId 不正确", code="VALIDATION_ERROR")
    try:
        items = await gsvc.list_conflicts(db, request_id=request_id, limit=limit)
    except Exception as exc:  # noqa: BLE001
        log.error("[governance] 回避声明列表失败: %s", type(exc).__name__)
        return _fail(500, "查询失败")
    return _ok({"conflicts": items, "items": items, "count": len(items)})


__all__ = ["router"]
