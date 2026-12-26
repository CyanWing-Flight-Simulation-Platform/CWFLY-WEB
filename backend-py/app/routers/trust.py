"""公共信任层路由（CWFLY-ADOPT-001 G 模块）。

前缀：`/api/trust`
公开（无需登录）：
- `GET  /docs?category=`            已发布制度文档摘要（每 slug 最新 published；不含全文）
- `GET  /docs/{slug}?version=`      单篇已发布制度文档全文
- `GET  /changelog`                 更新日志
- `GET  /status`                    系统状态 + 最近 20 条事件
- `GET  /roster`                    公开名录（仅 displayName / qualifications / roleLabel）
登录：
- `POST /appeals`                   提交申诉（10–2000 字；24h ≤3 次）
- `GET  /appeals/me`                我的申诉
- `POST /appeals/{id}/resolve` [governance.review]  处理申诉
管理：
- `GET/POST /admin/docs` [docs.publish]
- `POST /admin/changelog` [docs.publish]
- `PUT  /admin/status` [docs.publish]
- `POST /admin/incidents` [docs.publish]
- `POST /admin/incidents/{id}/resolve` [docs.publish]
- `GET  /admin/appeals` [governance.review]
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.deps import CurrentUser, get_current_user
from app.services import trust_service as ts
from app.services.access_engine import require_capability
from app.utils.json_compat import JSJSONResponse

log = logging.getLogger("cwfly.trust")

router = APIRouter(prefix="/trust", tags=["trust"])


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


def _error_response(exc: ts.TrustError) -> JSJSONResponse:
    extra: dict[str, Any] = {}
    if exc.code:
        extra["code"] = exc.code
    extra.update(exc.extra or {})
    return _fail(exc.status_code, exc.message, **extra)


def _parse_positive_id(value: Any) -> int | None:
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


# ============================ 公开读取 ============================
@router.get("/docs")
async def trust_docs(
    category: str = "",
    limit: int = 100,
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    try:
        return _ok(await ts.list_public_docs(db, category=category, limit=limit))
    except ts.TrustError as exc:
        return _error_response(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[trust] list docs failed: %s", exc)
        return _fail(500, "操作失败")


@router.get("/docs/{slug}")
async def trust_doc_detail(
    slug: str,
    version: str = "",
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    try:
        doc = await ts.get_public_doc(db, slug, version=version)
        if doc is None:
            return _fail(404, "文档不存在或尚未发布", code="DOC_NOT_FOUND")
        return _ok(doc)
    except ts.TrustError as exc:
        return _error_response(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[trust] get doc failed: %s", exc)
        return _fail(500, "操作失败")


@router.get("/changelog")
async def trust_changelog(
    limit: int = 20,
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    try:
        return _ok(await ts.list_public_changelog(db, limit=limit))
    except ts.TrustError as exc:
        return _error_response(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[trust] list changelog failed: %s", exc)
        return _fail(500, "操作失败")


@router.get("/status")
async def trust_status(db: AsyncSession = Depends(get_db)) -> JSJSONResponse:
    try:
        return _ok(await ts.get_public_status(db))
    except ts.TrustError as exc:
        return _error_response(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[trust] get status failed: %s", exc)
        return _fail(500, "操作失败")


@router.get("/roster")
async def trust_roster(
    limit: int = ts.ROSTER_LIMIT_DEFAULT,
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    try:
        return _ok(await ts.get_public_roster(db, limit=limit))
    except ts.TrustError as exc:
        return _error_response(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[trust] get roster failed: %s", exc)
        return _fail(500, "操作失败")


# ============================ 申诉（登录） ============================
@router.post("/appeals")
async def trust_create_appeal(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(get_current_user),
) -> JSJSONResponse:
    body = await _json_body(request)
    try:
        data = await ts.create_appeal(db, current.cid, body)
        return _ok(data, message="申诉已提交，等待处理")
    except ts.TrustError as exc:
        return _error_response(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[trust] create appeal failed: %s", exc)
        return _fail(500, "操作失败")


@router.get("/appeals/me")
async def trust_my_appeals(
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(get_current_user),
) -> JSJSONResponse:
    try:
        return _ok(await ts.list_my_appeals(db, current.cid, limit=limit))
    except ts.TrustError as exc:
        return _error_response(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[trust] list my appeals failed: %s", exc)
        return _fail(500, "操作失败")


@router.post("/appeals/{appeal_id}/resolve")
async def trust_resolve_appeal(
    appeal_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(require_capability("governance.review")),
) -> JSJSONResponse:
    parsed = _parse_positive_id(appeal_id)
    if parsed is None:
        return _fail(400, "申诉编号不正确", code="INVALID_APPEAL_ID")
    body = await _json_body(request)
    try:
        data = await ts.resolve_appeal(db, parsed, body, current.cid)
        return _ok(data, message="申诉已处理")
    except ts.TrustError as exc:
        return _error_response(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[trust] resolve appeal failed: %s", exc)
        return _fail(500, "操作失败")


# ============================ 管理端：制度文档 / 日志 / 状态 / 事件 ============================
@router.get("/admin/docs")
async def trust_admin_docs(
    status: str = "",
    slug: str = "",
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(require_capability("docs.publish")),
) -> JSJSONResponse:
    try:
        return _ok(await ts.admin_list_docs(db, status=status, slug=slug, limit=limit))
    except ts.TrustError as exc:
        return _error_response(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[trust] admin list docs failed: %s", exc)
        return _fail(500, "操作失败")


@router.post("/admin/docs")
async def trust_admin_create_doc(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(require_capability("docs.publish")),
) -> JSJSONResponse:
    body = await _json_body(request)
    try:
        data = await ts.admin_create_doc(db, body, current.cid)
        return _ok(data, message="制度文档已发布" if data.get("status") == "published" else "制度文档草稿已保存")
    except ts.TrustError as exc:
        return _error_response(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[trust] admin create doc failed: %s", exc)
        return _fail(500, "操作失败")


@router.post("/admin/changelog")
async def trust_admin_create_changelog(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(require_capability("docs.publish")),
) -> JSJSONResponse:
    body = await _json_body(request)
    try:
        data = await ts.admin_create_changelog(db, body, current.cid)
        return _ok(data, message="更新日志已发布")
    except ts.TrustError as exc:
        return _error_response(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[trust] admin create changelog failed: %s", exc)
        return _fail(500, "操作失败")


@router.put("/admin/status")
async def trust_admin_update_status(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(require_capability("docs.publish")),
) -> JSJSONResponse:
    body = await _json_body(request)
    try:
        data = await ts.admin_update_status(db, body, current.cid)
        return _ok(data, message="系统状态已更新")
    except ts.TrustError as exc:
        return _error_response(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[trust] admin update status failed: %s", exc)
        return _fail(500, "操作失败")


@router.post("/admin/incidents")
async def trust_admin_create_incident(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(require_capability("docs.publish")),
) -> JSJSONResponse:
    body = await _json_body(request)
    try:
        data = await ts.admin_create_incident(db, body, current.cid)
        return _ok(data, message="状态事件已创建")
    except ts.TrustError as exc:
        return _error_response(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[trust] admin create incident failed: %s", exc)
        return _fail(500, "操作失败")


@router.post("/admin/incidents/{incident_id}/resolve")
async def trust_admin_resolve_incident(
    incident_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(require_capability("docs.publish")),
) -> JSJSONResponse:
    parsed = _parse_positive_id(incident_id)
    if parsed is None:
        return _fail(400, "事件编号不正确", code="INVALID_INCIDENT_ID")
    body = await _json_body(request)
    try:
        data = await ts.admin_resolve_incident(db, parsed, body, current.cid)
        return _ok(data, message="状态事件已恢复")
    except ts.TrustError as exc:
        return _error_response(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[trust] admin resolve incident failed: %s", exc)
        return _fail(500, "操作失败")


@router.get("/admin/appeals")
async def trust_admin_appeals(
    status: str = "",
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(require_capability("governance.review")),
) -> JSJSONResponse:
    try:
        return _ok(await ts.admin_list_appeals(db, status=status, limit=limit))
    except ts.TrustError as exc:
        return _error_response(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[trust] admin list appeals failed: %s", exc)
        return _fail(500, "操作失败")


__all__ = ["router"]
