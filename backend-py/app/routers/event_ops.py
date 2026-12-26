"""活动 2.0：模板 / 生命周期 / 席位资格 / 自动到场 / 积分 / 申诉 / 计划预填。

prefix=/api/event-ops。旧 /api/events 保持兼容；本路由器是增强工作流。
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.deps import CurrentUser, get_verified_user
from app.services import event_ops_service as eo
from app.services.access_engine import require_capability
from app.services.audit_log import write as audit_write
from app.utils.json_compat import JSJSONResponse

log = logging.getLogger("cwfly.event_ops")
router = APIRouter(prefix="/event-ops", tags=["event-ops"])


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


def _error(exc: eo.EventOpsError) -> JSJSONResponse:
    extra: dict[str, Any] = {}
    if getattr(exc, "code", None):
        extra["code"] = exc.code
    return _fail(int(exc.status_code or 400), exc.message, **extra)


def _as_int(raw: Any) -> int | None:
    try:
        return int(str(raw))
    except (TypeError, ValueError):
        return None


# ==================== 模板 ====================
@router.get("/templates")
async def list_templates(db: AsyncSession = Depends(get_db)) -> JSJSONResponse:
    try:
        items = await eo.list_templates(db, active_only=True)
        return _ok({"templates": items, "items": items, "count": len(items)})
    except Exception as exc:  # noqa: BLE001
        log.error("[event_ops.templates.list] %s", exc)
        return _fail(500, "查询模板失败")


@router.post("/templates")
async def create_template(
    request: Request,
    current: CurrentUser = Depends(require_capability("event.manage")),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    body = await _json_body(request)
    try:
        item = await eo.create_template(db, body, created_by=current.cid)
    except eo.EventOpsError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[event_ops.templates.create] %s", exc)
        return _fail(500, "创建模板失败")
    await audit_write(db, "event_template_create", f"创建活动模板：{item.get('name')}", current.cid,
                      target_type="event_template", target_id=str(item.get("id") or ""))
    await db.commit()
    return _ok(item, message="模板已创建")


@router.put("/templates/{template_id}")
async def update_template(
    template_id: int,
    request: Request,
    current: CurrentUser = Depends(require_capability("event.manage")),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    body = await _json_body(request)
    try:
        item = await eo.update_template(db, template_id, body)
    except eo.EventOpsError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[event_ops.templates.update] %s", exc)
        return _fail(500, "保存模板失败")
    if item is None:
        return _fail(404, "模板不存在")
    await audit_write(db, "event_template_update", f"更新活动模板 #{template_id}", current.cid,
                      target_type="event_template", target_id=str(template_id))
    await db.commit()
    return _ok(item, message="模板已保存")


@router.delete("/templates/{template_id}")
async def delete_template(
    template_id: int,
    current: CurrentUser = Depends(require_capability("event.manage")),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    try:
        ok = await eo.delete_template(db, template_id)
    except Exception as exc:  # noqa: BLE001
        log.error("[event_ops.templates.delete] %s", exc)
        return _fail(500, "删除模板失败")
    if not ok:
        return _fail(404, "模板不存在")
    await audit_write(db, "event_template_delete", f"删除活动模板 #{template_id}", current.cid,
                      target_type="event_template", target_id=str(template_id))
    await db.commit()
    return _ok({"deleted": True, "id": template_id}, message="模板已删除")


# ==================== 活动 ====================
@router.get("/events")
async def list_events(lifecycle: str = "", db: AsyncSession = Depends(get_db)) -> JSJSONResponse:
    try:
        items = await eo.list_events(db, lifecycle=lifecycle.strip() or None)
        return _ok({"events": items, "items": items, "count": len(items)})
    except eo.EventOpsError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[event_ops.events.list] %s", exc)
        return _fail(500, "查询活动失败")


@router.get("/events/{event_id}")
async def get_event(event_id: int, db: AsyncSession = Depends(get_db)) -> JSJSONResponse:
    try:
        item = await eo.get_event_detail(db, event_id)
    except Exception as exc:  # noqa: BLE001
        log.error("[event_ops.events.detail] %s", exc)
        return _fail(500, "查询活动失败")
    if item is None:
        return _fail(404, "活动不存在")
    return _ok(item)


@router.post("/events/{event_id}/configure")
async def configure_event(
    event_id: int,
    request: Request,
    current: CurrentUser = Depends(require_capability("event.manage")),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    body = await _json_body(request)
    try:
        item = await eo.configure_event(db, event_id, body)
    except eo.EventOpsError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[event_ops.events.configure] %s", exc)
        return _fail(500, "保存活动配置失败")
    await audit_write(db, "event_configure", f"更新活动 #{event_id} 的 2.0 规则/席位", current.cid,
                      target_type="event", target_id=str(event_id))
    await db.commit()
    return _ok(item, message="活动配置已保存")


@router.post("/events/{event_id}/status")
async def set_event_status(
    event_id: int,
    request: Request,
    current: CurrentUser = Depends(require_capability("event.manage")),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    body = await _json_body(request)
    target = body.get("target") or body.get("status") or body.get("lifecycle")
    try:
        result = await eo.set_lifecycle(db, event_id, target)
    except eo.EventOpsError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[event_ops.events.status] %s", exc)
        return _fail(500, "更新活动状态失败")
    await audit_write(db, "event_lifecycle", f"活动 #{event_id} 状态：{result.get('from')} → {result.get('to')}", current.cid,
                      target_type="event", target_id=str(event_id))
    await db.commit()
    return _ok(result, message="活动状态已更新")


@router.get("/events/{event_id}/me")
async def my_event_state(
    event_id: int,
    current: CurrentUser = Depends(get_verified_user),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    try:
        return _ok(await eo.get_my_event_state(db, event_id, current.cid))
    except eo.EventOpsError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[event_ops.events.me] %s", exc)
        return _fail(500, "查询报名状态失败")


@router.post("/events/{event_id}/join")
async def join_event(
    event_id: int,
    request: Request,
    current: CurrentUser = Depends(get_verified_user),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    body = await _json_body(request)
    try:
        result = await eo.join_event(db, event_id, current, body)
    except eo.EventOpsError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[event_ops.events.join] %s", exc)
        return _fail(500, "报名失败")
    await audit_write(db, "event_join_v2", f"报名活动 #{event_id}（{body.get('type') or 'pilot'}）", current.cid,
                      target_type="event", target_id=str(event_id))
    await db.commit()
    return _ok(result, message="报名成功")


@router.delete("/events/{event_id}/join")
async def leave_event(
    event_id: int,
    current: CurrentUser = Depends(get_verified_user),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    try:
        result = await eo.cancel_join(db, event_id, current.cid)
    except eo.EventOpsError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[event_ops.events.leave] %s", exc)
        return _fail(500, "取消报名失败")
    await audit_write(db, "event_leave_v2", f"取消活动 #{event_id} 报名", current.cid,
                      target_type="event", target_id=str(event_id))
    await db.commit()
    return _ok(result, message="已取消报名")


@router.post("/events/{event_id}/settle")
async def settle_event(
    event_id: int,
    current: CurrentUser = Depends(require_capability("event.settle")),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    try:
        result = await eo.auto_settle_event(db, event_id, operator=current.cid)
    except eo.EventOpsError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[event_ops.events.settle] %s", exc)
        return _fail(500, "活动结算失败")
    await audit_write(db, "event_settle", f"结算活动 #{event_id}：到场 {result.get('eligibleCount')}，自动 {result.get('autoEligibleCount')}，积分 {result.get('awardedPoints')}", current.cid,
                      target_type="event", target_id=str(event_id))
    await db.commit()
    return _ok(result, message="活动已结算")


@router.get("/events/{event_id}/stats")
async def event_stats(
    event_id: int,
    current: CurrentUser = Depends(require_capability("event.manage")),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    try:
        return _ok(await eo.get_event_stats(db, event_id))
    except eo.EventOpsError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[event_ops.events.stats] %s", exc)
        return _fail(500, "查询活动统计失败")


@router.post("/events/{event_id}/attendance/{cid}/correct")
async def correct_attendance(
    event_id: int,
    cid: str,
    request: Request,
    current: CurrentUser = Depends(require_capability("event.settle")),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    body = await _json_body(request)
    try:
        result = await eo.correct_attendance(db, event_id, cid, body.get("minutes"), body.get("reason"), operator=current.cid)
    except eo.EventOpsError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[event_ops.attendance.correct] %s", exc)
        return _fail(500, "人工更正失败")
    await audit_write(db, "event_attendance_correct", f"活动 #{event_id} 用户 {cid} 到场更正：{body.get('minutes')} 分钟；{body.get('reason')}", current.cid,
                      target_type="event", target_id=str(event_id))
    await db.commit()
    return _ok(result, message="已人工更正（不计入自动到场）")


# ==================== 申诉 ====================
@router.post("/events/{event_id}/appeals")
async def create_appeal(
    event_id: int,
    request: Request,
    current: CurrentUser = Depends(get_verified_user),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    body = await _json_body(request)
    try:
        result = await eo.create_appeal(db, event_id, current.cid, body.get("reason"))
    except eo.EventOpsError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[event_ops.appeal.create] %s", exc)
        return _fail(500, "提交申诉失败")
    await audit_write(db, "event_appeal_create", f"活动 #{event_id} 到场/积分申诉", current.cid,
                      target_type="event_appeal", target_id=str(result.get("id") or ""))
    await db.commit()
    return _ok(result, message="申诉已提交")


@router.get("/appeals/my")
async def my_appeals(
    current: CurrentUser = Depends(get_verified_user),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    try:
        items = await eo.list_my_appeals(db, current.cid)
        return _ok({"appeals": items, "items": items, "count": len(items)})
    except Exception as exc:  # noqa: BLE001
        log.error("[event_ops.appeals.my] %s", exc)
        return _fail(500, "查询我的申诉失败")


@router.get("/admin/appeals")
async def admin_appeals(
    status: str = "",
    limit: int = 200,
    current: CurrentUser = Depends(require_capability("event.settle")),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    try:
        items = await eo.list_admin_appeals(db, status=status, limit=limit)
        return _ok({"appeals": items, "items": items, "count": len(items)})
    except eo.EventOpsError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[event_ops.appeals.admin] %s", exc)
        return _fail(500, "查询申诉失败")


@router.post("/appeals/{appeal_id}/resolve")
async def resolve_appeal(
    appeal_id: int,
    request: Request,
    current: CurrentUser = Depends(require_capability("event.settle")),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    body = await _json_body(request)
    try:
        result = await eo.resolve_appeal(
            db, appeal_id, body.get("decision"), body.get("resolution"),
            body.get("bonusPoints") or body.get("bonus_points") or 0,
            operator=current.cid,
        )
    except eo.EventOpsError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[event_ops.appeals.resolve] %s", exc)
        return _fail(500, "处理申诉失败")
    await audit_write(db, "event_appeal_resolve", f"处理活动申诉 #{appeal_id}：{body.get('decision')}；{body.get('resolution')}", current.cid,
                      target_type="event_appeal", target_id=str(appeal_id))
    await db.commit()
    return _ok(result, message="申诉已处理")


# ==================== 飞行计划联动 ====================
@router.post("/events/{event_id}/prefill")
async def prefill_event(
    event_id: int,
    current: CurrentUser = Depends(get_verified_user),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    try:
        result = await eo.prefill_for_user(db, event_id, current.cid)
    except Exception as exc:  # noqa: BLE001
        log.error("[event_ops.prefill] %s", exc)
        return _fail(500, "生成飞行计划预填失败")
    if result is None:
        return _fail(404, "活动不存在")
    return _ok(result)


__all__ = ["router"]
