"""H 模块路由：

公开（只读、无需登录、无 PII）：
    GET  /api/public/v1                        API 索引 / 版本 / OIDC scope 说明
    GET  /api/public/v1/events                 公开活动（非草稿，无报名人信息）
    GET  /api/public/v1/leaderboard            公开榜单（displayName/callsign/role/minutes/flights）
    GET  /api/public/v1/roster                 公开名录（displayName/qualifications/roleLabel）
    GET  /api/public/v1/policies               已发布制度列表（不含全文）
    GET  /api/public/v1/policies/{slug}        已发布制度详情
    GET  /api/public/v1/changelog              更新日志
    GET  /api/public/v1/status                 系统状态
    GET  /api/public/v1/releases               已发布客户端版本（published=1 only）

管理端（[releases.publish]）：
    GET    /api/open/admin/releases
    POST   /api/open/admin/releases
    POST   /api/open/admin/releases/{id}/publish
    POST   /api/open/admin/releases/{id}/unpublish
    DELETE /api/open/admin/releases/{id}
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.deps import CurrentUser
from app.services import open_service as osvc
from app.services.access_engine import require_capability
from app.services.audit_log import write as audit_write
from app.utils.json_compat import JSJSONResponse

log = logging.getLogger("cwfly.public_api")
router = APIRouter(tags=["open"])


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


async def _json_body(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        return {}
    return body if isinstance(body, dict) else {}


# ==================== 公开只读 API ====================
@router.get("/public/v1")
async def public_api_index() -> JSJSONResponse:
    """API 索引：端点列表 / 版本 / OIDC scopes 说明（公开，无 PII）。"""
    return _ok(osvc.api_index())


@router.get("/public/v1/events")
async def public_events(limit: int = 20, db: AsyncSession = Depends(get_db)) -> JSJSONResponse:
    try:
        return _ok(await osvc.public_events(db, limit=limit))
    except Exception as exc:  # noqa: BLE001
        log.warning("[public_api] events 降级为空: %s", type(exc).__name__)
        return _ok([])


@router.get("/public/v1/leaderboard")
async def public_leaderboard(
    period: str = "week",
    role: str = "all",
    limit: int = 20,
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    try:
        return _ok(await osvc.public_leaderboard(db, period=period, role=role, limit=limit))
    except osvc.OpenError as exc:
        return _fail(exc.status_code, exc.message, code=exc.code)
    except Exception as exc:  # noqa: BLE001
        log.warning("[public_api] leaderboard 降级为空: %s", type(exc).__name__)
        return _ok([])


@router.get("/public/v1/roster")
async def public_roster(limit: int = 200, db: AsyncSession = Depends(get_db)) -> JSJSONResponse:
    try:
        return _ok(await osvc.public_roster(db, limit=limit))
    except Exception as exc:  # noqa: BLE001
        log.warning("[public_api] roster 降级为空: %s", type(exc).__name__)
        return _ok([])


@router.get("/public/v1/policies")
async def public_policies(
    category: str = "", db: AsyncSession = Depends(get_db)
) -> JSJSONResponse:
    try:
        return _ok(await osvc.list_public_policies(db, category=category))
    except osvc.OpenError as exc:
        return _fail(exc.status_code, exc.message, code=exc.code)
    except Exception as exc:  # noqa: BLE001
        log.warning("[public_api] policies 降级为空: %s", type(exc).__name__)
        return _ok([])


@router.get("/public/v1/policies/{slug}")
async def public_policy_detail(
    slug: str, version: str = "", db: AsyncSession = Depends(get_db)
) -> JSJSONResponse:
    try:
        policy = await osvc.get_public_policy(db, slug, version=version)
    except osvc.OpenError as exc:
        return _fail(exc.status_code, exc.message, code=exc.code)
    except Exception as exc:  # noqa: BLE001
        log.warning("[public_api] policy detail 降级: %s", type(exc).__name__)
        return _fail(404, "制度文档不存在", code="NOT_FOUND")
    if policy is None:
        return _fail(404, "制度文档不存在", code="NOT_FOUND")
    return _ok(policy)


@router.get("/public/v1/changelog")
async def public_changelog(limit: int = 20, db: AsyncSession = Depends(get_db)) -> JSJSONResponse:
    try:
        return _ok(await osvc.public_changelog(db, limit=limit))
    except Exception as exc:  # noqa: BLE001
        log.warning("[public_api] changelog 降级为空: %s", type(exc).__name__)
        return _ok([])


@router.get("/public/v1/status")
async def public_status(db: AsyncSession = Depends(get_db)) -> JSJSONResponse:
    try:
        return _ok(await osvc.public_status(db))
    except Exception as exc:  # noqa: BLE001
        log.warning("[public_api] status 降级: %s", type(exc).__name__)
        return _ok(osvc.status_view(None, []))


@router.get("/public/v1/releases")
async def public_releases(
    channel: str = "",
    platform: str = "",
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    """已发布客户端版本；未发布记录永远不出现。"""
    try:
        return _ok(
            await osvc.list_public_releases(db, channel=channel, platform=platform, limit=limit)
        )
    except osvc.OpenError as exc:
        return _fail(exc.status_code, exc.message, code=exc.code)
    except Exception as exc:  # noqa: BLE001
        log.warning("[public_api] releases 降级为空: %s", type(exc).__name__)
        return _ok([])


# ==================== 管理端：客户端版本发布 ====================
@router.get("/open/admin/releases")
async def admin_list_releases(
    current: CurrentUser = Depends(require_capability("releases.publish")),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    try:
        rows = await osvc.list_releases_admin(db)
        return _ok({"items": rows, "count": len(rows)})
    except Exception as exc:  # noqa: BLE001
        log.error("[public_api] 管理端版本列表失败: %s", type(exc).__name__)
        return _fail(500, "查询失败")


@router.post("/open/admin/releases")
async def admin_create_release(
    request: Request,
    current: CurrentUser = Depends(require_capability("releases.publish")),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    body = await _json_body(request)
    try:
        created = await osvc.create_release(db, body, current.cid)
    except osvc.OpenError as exc:
        return _fail(exc.status_code, exc.message, code=exc.code)
    except Exception as exc:  # noqa: BLE001
        log.error("[public_api] 创建版本失败: %s", type(exc).__name__)
        return _fail(500, "创建失败")
    await audit_write(
        db,
        "releases.create",
        f"创建客户端版本 {created['channel']}/{created['platform']}/{created['version']}（未发布）",
        current.cid,
        target_type="client_release",
        target_id=str(created["id"]),
    )
    return _ok(created, message="已创建（未发布）")


@router.post("/open/admin/releases/{release_id}/publish")
async def admin_publish_release(
    release_id: int,
    current: CurrentUser = Depends(require_capability("releases.publish")),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    try:
        release = await osvc.publish_release(db, release_id)
    except osvc.OpenError as exc:
        return _fail(exc.status_code, exc.message, code=exc.code)
    except Exception as exc:  # noqa: BLE001
        log.error("[public_api] 发布版本失败: %s", type(exc).__name__)
        return _fail(500, "发布失败")
    await audit_write(
        db,
        "releases.publish",
        f"发布客户端版本 {release['channel']}/{release['platform']}/{release['version']}",
        current.cid,
        target_type="client_release",
        target_id=str(release_id),
    )
    return _ok(release, message="已发布")


@router.post("/open/admin/releases/{release_id}/unpublish")
async def admin_unpublish_release(
    release_id: int,
    current: CurrentUser = Depends(require_capability("releases.publish")),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    try:
        release = await osvc.unpublish_release(db, release_id)
    except osvc.OpenError as exc:
        return _fail(exc.status_code, exc.message, code=exc.code)
    except Exception as exc:  # noqa: BLE001
        log.error("[public_api] 撤回版本失败: %s", type(exc).__name__)
        return _fail(500, "撤回失败")
    await audit_write(
        db,
        "releases.unpublish",
        f"撤回客户端版本 {release['channel']}/{release['platform']}/{release['version']}",
        current.cid,
        target_type="client_release",
        target_id=str(release_id),
    )
    return _ok(release, message="已撤回")


@router.delete("/open/admin/releases/{release_id}")
async def admin_delete_release(
    release_id: int,
    current: CurrentUser = Depends(require_capability("releases.publish")),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    try:
        await osvc.delete_release(db, release_id)
    except osvc.OpenError as exc:
        return _fail(exc.status_code, exc.message, code=exc.code)
    except Exception as exc:  # noqa: BLE001
        log.error("[public_api] 删除版本失败: %s", type(exc).__name__)
        return _fail(500, "删除失败")
    await audit_write(
        db,
        "releases.delete",
        f"删除客户端版本 #{release_id}",
        current.cid,
        target_type="client_release",
        target_id=str(release_id),
    )
    return _ok({"id": release_id, "deleted": True}, message="已删除")


__all__ = ["router"]
