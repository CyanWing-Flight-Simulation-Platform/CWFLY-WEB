"""`/api/academy` 路由：ATC 培养学院 MVP + R3 Go/No-Go 硬门禁（CWFLY-ADOPT-001 E 模块）。

公开：
  GET  /academy/status                                 R3 门禁状态（reasons + 数量，无敏感信息）
登录：
  GET  /academy/me                                     我的申请 / 预约 / 资格提示
  POST /academy/apply                                  提交申请（gate 开放时）
  POST /academy/applications/{id}/withdraw             撤回自己的申请
  POST /academy/applications/{id}/theory/start         开始理论考试（下发题干，不含答案）
  POST /academy/applications/{id}/theory/submit        提交理论答案（服务端判分）
  POST /academy/applications/{id}/bookings             预约模拟机培训 / 考核
  GET  /academy/bookings/my                            我的预约
  POST /academy/bookings/{id}/cancel                   取消预约（本人或管理员）
管理 [atc.academy.manage]：
  GET  /academy/admin/gate                             门禁详情（含教员/考官 cid）
  PUT  /academy/admin/config                           学院配置
  GET/POST /academy/admin/theory/questions            理论题列表 / 新增
  PUT/DELETE /academy/admin/theory/questions/{id}      理论题改 / 删
  POST /academy/admin/theory/questions/import          批量导入理论题
  GET  /academy/admin/applications                     申请列表（?status=&limit=&offset=）
  GET  /academy/admin/applications/{id}                申请详情（含预约 / 审批 / 复核记录）
  POST /academy/admin/applications/{id}/interview      面试安排 / 结果
  POST /academy/admin/bookings/{id}/complete           确认培训 / 考核结果
  POST /academy/admin/applications/{id}/internship     登记实习
放行 [atc.release]：
  POST /academy/admin/applications/{id}/release/approve 双人复核签批（满 2 人授予席位资格）

约定：返回 `{"success": true, "data": ...}` 或 `{"success": false, "message": ...}`。
gate 未开时，学员侧申请 / 理论 / 预约写操作返回 403
`{"success": false, "code": "ACADEMY_NOT_OPEN", "message": "ATC 学院尚未开放", "reasons": [...]}`。
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.deps import CurrentUser, get_current_user, get_verified_user
from app.services import academy_service as ac
from app.services.access_engine import has_capability, require_capability
from app.utils.json_compat import JSJSONResponse

log = logging.getLogger("cwfly.academy")

router = APIRouter(prefix="/academy", tags=["academy"])

ADMIN_CAPABILITY = "atc.academy.manage"
RELEASE_CAPABILITY = "atc.release"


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


def _error(exc: ac.AcademyError) -> JSJSONResponse:
    body: dict[str, Any] = {"success": False, "message": exc.message}
    if exc.code:
        body["code"] = exc.code
    if exc.extra:
        body.update(exc.extra)
    return JSJSONResponse(body, status_code=exc.status_code)


async def _json_body(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        return {}
    return body if isinstance(body, dict) else {}


# ===========================================================================
# 公开 / 学员侧
# ===========================================================================
@router.get("/status")
async def academy_status(db: AsyncSession = Depends(get_db)) -> JSJSONResponse:
    """公开 R3 门禁状态（reasons + 教员/考官/题库数量，不含 cid 等敏感信息）。"""
    try:
        gate = await ac.gate_status(db)
        return _ok(ac.public_gate_status(gate))
    except Exception as exc:  # noqa: BLE001
        log.error("[academy.status] %s", exc)
        return _fail(500, "查询失败")


@router.get("/me")
async def academy_me(
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(get_current_user),
) -> JSJSONResponse:
    """我的申请 / 预约 / 资格提示 / 公开门禁状态。"""
    try:
        return _ok(await ac.get_me(db, current.cid))
    except ac.AcademyError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[academy.me] %s", exc)
        return _fail(500, "查询失败")


@router.post("/apply")
async def academy_apply(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(get_verified_user),
) -> JSJSONResponse:
    body = await _json_body(request)
    try:
        app = await ac.apply(db, current.cid, body)
        return _ok(app, message="申请已提交，请等待管理员安排面试")
    except ac.AcademyError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[academy.apply] %s", exc)
        return _fail(500, "申请提交失败")


@router.post("/applications/{application_id}/withdraw")
async def academy_withdraw(
    application_id: int,
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(get_verified_user),
) -> JSJSONResponse:
    try:
        app = await ac.withdraw(db, application_id, current.cid)
        return _ok({"application": app}, message="申请已撤回")
    except ac.AcademyError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[academy.withdraw] %s", exc)
        return _fail(500, "撤回失败")


@router.post("/applications/{application_id}/theory/start")
async def academy_theory_start(
    application_id: int,
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(get_verified_user),
) -> JSJSONResponse:
    try:
        return _ok(await ac.start_theory(db, application_id, current.cid))
    except ac.AcademyError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[academy.theory.start] %s", exc)
        return _fail(500, "开始考试失败")


@router.post("/applications/{application_id}/theory/submit")
async def academy_theory_submit(
    application_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(get_verified_user),
) -> JSJSONResponse:
    body = await _json_body(request)
    try:
        data = await ac.submit_theory(db, application_id, current.cid, body)
        return _ok(data, message="理论考试已通过" if data.get("passed") else "理论考试已提交")
    except ac.AcademyError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[academy.theory.submit] %s", exc)
        return _fail(500, "提交失败")


@router.post("/applications/{application_id}/bookings")
async def academy_booking_create(
    application_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(get_verified_user),
) -> JSJSONResponse:
    body = await _json_body(request)
    try:
        data = await ac.create_booking(db, application_id, current.cid, body)
        return _ok(data, message="预约已提交")
    except ac.AcademyError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[academy.booking.create] %s", exc)
        return _fail(500, "预约失败")


@router.get("/bookings/my")
async def academy_my_bookings(
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(get_current_user),
) -> JSJSONResponse:
    try:
        return _ok({"bookings": await ac.list_my_bookings(db, current.cid)})
    except Exception as exc:  # noqa: BLE001
        log.error("[academy.bookings.my] %s", exc)
        return _fail(500, "查询失败")


@router.post("/bookings/{booking_id}/cancel")
async def academy_booking_cancel(
    booking_id: int,
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(get_verified_user),
) -> JSJSONResponse:
    is_admin = has_capability(current, ADMIN_CAPABILITY)
    try:
        booking = await ac.cancel_booking(db, booking_id, current.cid, is_admin=is_admin)
        return _ok({"booking": booking}, message="预约已取消")
    except ac.AcademyError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[academy.booking.cancel] %s", exc)
        return _fail(500, "取消失败")


# ===========================================================================
# 管理端（atc.academy.manage）
# ===========================================================================
@router.get("/admin/gate")
async def academy_admin_gate(
    db: AsyncSession = Depends(get_db),
    admin: CurrentUser = Depends(require_capability(ADMIN_CAPABILITY)),
) -> JSJSONResponse:
    try:
        return _ok(await ac.gate_status(db))
    except Exception as exc:  # noqa: BLE001
        log.error("[academy.admin.gate] %s", exc)
        return _fail(500, "查询失败")


@router.put("/admin/config")
async def academy_admin_config(
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: CurrentUser = Depends(require_capability(ADMIN_CAPABILITY)),
) -> JSJSONResponse:
    body = await _json_body(request)
    try:
        gate = await ac.update_settings(db, body, admin.cid)
        return _ok(gate, message="学院配置已更新")
    except ac.AcademyError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[academy.admin.config] %s", exc)
        return _fail(500, "保存失败")


@router.get("/admin/theory/questions")
async def academy_admin_questions(
    db: AsyncSession = Depends(get_db),
    admin: CurrentUser = Depends(require_capability(ADMIN_CAPABILITY)),
) -> JSJSONResponse:
    try:
        questions = await ac.list_questions_admin(db)
        return _ok({"questions": questions, "total": len(questions)})
    except Exception as exc:  # noqa: BLE001
        log.error("[academy.admin.questions] %s", exc)
        return _fail(500, "查询失败")


@router.post("/admin/theory/questions")
async def academy_admin_question_create(
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: CurrentUser = Depends(require_capability(ADMIN_CAPABILITY)),
) -> JSJSONResponse:
    body = await _json_body(request)
    try:
        question = await ac.create_question(db, body, admin.cid)
        return _ok(question, message="理论题已创建")
    except ac.AcademyError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[academy.admin.question.create] %s", exc)
        return _fail(500, "保存失败")


@router.post("/admin/theory/questions/import")
async def academy_admin_questions_import(
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: CurrentUser = Depends(require_capability(ADMIN_CAPABILITY)),
) -> JSJSONResponse:
    body = await _json_body(request)
    try:
        data = await ac.import_questions(db, body, admin.cid)
        return _ok(data, message=f"已导入 {data.get('imported', 0)} 道理论题")
    except ac.AcademyError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[academy.admin.questions.import] %s", exc)
        return _fail(500, "导入失败")


@router.put("/admin/theory/questions/{question_id}")
async def academy_admin_question_update(
    question_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: CurrentUser = Depends(require_capability(ADMIN_CAPABILITY)),
) -> JSJSONResponse:
    body = await _json_body(request)
    try:
        question = await ac.update_question(db, question_id, body, admin.cid)
        return _ok(question, message="理论题已更新")
    except ac.AcademyError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[academy.admin.question.update] %s", exc)
        return _fail(500, "保存失败")


@router.delete("/admin/theory/questions/{question_id}")
async def academy_admin_question_delete(
    question_id: int,
    db: AsyncSession = Depends(get_db),
    admin: CurrentUser = Depends(require_capability(ADMIN_CAPABILITY)),
) -> JSJSONResponse:
    try:
        data = await ac.delete_question(db, question_id, admin.cid)
        return _ok(data, message="理论题已删除")
    except ac.AcademyError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[academy.admin.question.delete] %s", exc)
        return _fail(500, "删除失败")


@router.get("/admin/applications")
async def academy_admin_applications(
    status: str = "",
    limit: int = 50,
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
    admin: CurrentUser = Depends(require_capability(ADMIN_CAPABILITY)),
) -> JSJSONResponse:
    try:
        return _ok(await ac.list_applications_admin(db, status=status, limit=limit, offset=offset))
    except ac.AcademyError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[academy.admin.applications] %s", exc)
        return _fail(500, "查询失败")


@router.get("/admin/applications/{application_id}")
async def academy_admin_application_detail(
    application_id: int,
    db: AsyncSession = Depends(get_db),
    admin: CurrentUser = Depends(require_capability(ADMIN_CAPABILITY)),
) -> JSJSONResponse:
    try:
        return _ok(await ac.get_application_detail(db, application_id))
    except ac.AcademyError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[academy.admin.application.detail] %s", exc)
        return _fail(500, "查询失败")


@router.post("/admin/applications/{application_id}/interview")
async def academy_admin_interview(
    application_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: CurrentUser = Depends(require_capability(ADMIN_CAPABILITY)),
) -> JSJSONResponse:
    body = await _json_body(request)
    try:
        app = await ac.interview(db, application_id, body, admin.cid)
        return _ok({"application": app}, message="面试结果已记录")
    except ac.AcademyError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[academy.admin.interview] %s", exc)
        return _fail(500, "操作失败")


@router.post("/admin/bookings/{booking_id}/complete")
async def academy_admin_booking_complete(
    booking_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(get_verified_user),
) -> JSJSONResponse:
    """确认培训 / 考核结果。reviewer 需为指定教员/考官或 atc.academy.manage 管理员；
    exam 还要求 booking.examinerCid 当前仍持有效 atc.examiner（见 service 纯规则）。"""
    is_manager = has_capability(current, ADMIN_CAPABILITY)
    # 不做粗粒度 capability 预检：指定教员/考官（当前持有效资格）或 atc.academy.manage
    # 管理员均可确认；具体 reviewer 身份与资格由 service 的 can_complete_booking 纯规则校验。
    body = await _json_body(request)
    try:
        data = await ac.complete_booking(
            db, booking_id, body, current.cid, is_manager=is_manager
        )
        return _ok(data, message="预约结果已确认")
    except ac.AcademyError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[academy.admin.booking.complete] %s", exc)
        return _fail(500, "操作失败")


@router.post("/admin/applications/{application_id}/internship")
async def academy_admin_internship(
    application_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: CurrentUser = Depends(require_capability(ADMIN_CAPABILITY)),
) -> JSJSONResponse:
    body = await _json_body(request)
    try:
        app = await ac.record_internship(db, application_id, body, admin.cid)
        return _ok({"application": app}, message="实习记录已保存")
    except ac.AcademyError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[academy.admin.internship] %s", exc)
        return _fail(500, "操作失败")


@router.post("/admin/applications/{application_id}/release/approve")
async def academy_admin_release_approve(
    application_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    reviewer: CurrentUser = Depends(require_capability(RELEASE_CAPABILITY)),
) -> JSJSONResponse:
    """放行双人复核签批（atc.release）。审批人还必须是当前有效的 atc.examiner /
    atc.instructor，且不是申请人或已签批人（service 内校验）。"""
    body = await _json_body(request)
    try:
        data = await ac.approve_release(db, application_id, reviewer.cid, body)
        message = "已放行并授予席位资格" if data.get("released") else (
            f"已签批（{data.get('approvals', 0)}/{data.get('required', 2)}），等待另一位审核人"
        )
        return _ok(data, message=message)
    except ac.AcademyError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[academy.admin.release] %s", exc)
        return _fail(500, "放行审批失败")


__all__ = ["router"]
