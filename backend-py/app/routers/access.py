"""统一访问中心：/api/me/access 与 /api/access/*（D 模块 + shadow 报告）。"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.deps import CurrentUser, get_verified_user
from app.services import access_engine as ae
from app.services.audit_log import write as audit_write
from app.utils.json_compat import JSJSONResponse
from app.utils.security import string_to_perms

log = logging.getLogger("cwfly.access")
router = APIRouter(tags=["access"])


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


def _truthy(value: Any) -> bool:
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


@router.get("/access/catalog")
async def catalog() -> JSJSONResponse:
    """Capability / Qualification 目录（公开，不含任何用户数据）。"""
    caps = [
        {
            "key": key,
            "label": meta["label"],
            "category": meta["category"],
            "description": meta["description"],
        }
        for key, meta in ae.CAPABILITY_CATALOG.items()
    ]
    quals = [
        {"key": key, "label": meta["label"], "category": meta["category"]}
        for key, meta in ae.QUALIFICATION_CATALOG.items()
    ]
    return _ok({"capabilities": caps, "qualifications": quals, "mode": ae.get_mode()})


@router.get("/me/access")
async def my_access(
    current: CurrentUser = Depends(get_verified_user),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    """前端唯一的权限/资格来源。前端只读这里，不再自行拼 rating/permissions 判定。"""
    snapshot = {"rating": current.rating, "permissions": current.permissions, "fsdLevel": current.fsdLevel}
    quals = await ae.get_qualifications(db, current.cid, active_only=True)
    return _ok({
        "cid": current.cid,
        "username": current.username,
        "mode": ae.get_mode(),
        "legacy": {
            "rating": current.rating,
            "permissions": string_to_perms(current.permissions),
            "fsdLevel": current.fsdLevel,
        },
        "capabilities": ae.public_capabilities(snapshot),
        "capabilityDetails": ae.capability_details(snapshot),
        "qualifications": quals,
        "qualificationKeys": [q.get("qualification") for q in quals],
    })


@router.get("/access/admin/qualifications")
async def list_qualifications(
    cid: str = "",
    limit: int = 200,
    current: CurrentUser = Depends(ae.require_capability("access.admin")),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    rows = await ae.list_qualifications_admin(db, cid=cid.strip(), limit=limit)
    return _ok({"items": rows, "count": len(rows)})


@router.post("/access/admin/qualifications/grant")
async def api_grant_qualification(
    request: Request,
    current: CurrentUser = Depends(ae.require_capability("access.admin")),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    body = await _json_body(request)
    cid = str(body.get("cid") or "").strip()
    qualification = str(body.get("qualification") or "").strip()
    scope = str(body.get("scope") or "").strip()
    evidence = str(body.get("evidence") or "管理员授予").strip()
    expires_at = body.get("expiresAt")
    if not cid or not qualification:
        return _fail(400, "缺少 CID 或资格类型")
    target = (await db.execute(text("SELECT cid FROM `User` WHERE cid=:cid LIMIT 1"), {"cid": cid})).first()
    if not target:
        return _fail(404, "用户不存在")
    try:
        saved = await ae.grant_qualification(
            db, cid, qualification, scope=scope, evidence=evidence,
            granted_by=current.cid, expires_at=expires_at,
        )
    except ValueError as exc:
        return _fail(400, str(exc))
    except Exception as exc:  # noqa: BLE001
        log.error("[access] grant qualification failed: %s", exc)
        return _fail(500, "授予失败")
    await audit_write(
        db, "qualification_grant",
        f"授予用户 {cid} 资格 {qualification}" + (f"（scope={scope}）" if scope else ""),
        current.cid, target_type="user", target_id=cid,
    )
    await db.commit()
    return _ok(saved, message="已授予")


@router.post("/access/admin/qualifications/revoke")
async def api_revoke_qualification(
    request: Request,
    current: CurrentUser = Depends(ae.require_capability("access.admin")),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    body = await _json_body(request)
    cid = str(body.get("cid") or "").strip()
    qualification = str(body.get("qualification") or "").strip()
    scope = body.get("scope")
    reason = str(body.get("reason") or "").strip()
    if not cid or not qualification:
        return _fail(400, "缺少 CID 或资格类型")
    if not reason:
        return _fail(400, "撤销资格必须填写原因")
    try:
        result = await ae.revoke_qualification(
            db, cid, qualification, scope=(str(scope) if scope not in (None, "") else None), reason=reason,
        )
    except Exception as exc:  # noqa: BLE001
        log.error("[access] revoke qualification failed: %s", exc)
        return _fail(500, "撤销失败")
    if not result.get("revoked"):
        return _fail(404, "未找到有效资格")
    await audit_write(
        db, "qualification_revoke", f"撤销用户 {cid} 资格 {qualification}：{reason}",
        current.cid, target_type="user", target_id=cid,
    )
    await db.commit()
    return _ok(result, message="已撤销")


async def _compute_shadow_report(db: AsyncSession) -> dict[str, Any]:
    rows = (
        await db.execute(text(
            "SELECT cid, username, rating, permissions FROM `User` ORDER BY CAST(cid AS UNSIGNED)"
        ))
    ).all()
    return ae.run_shadow_report(rows, include_synthetic=True)


@router.get("/access/admin/shadow-report")
async def shadow_report(
    refresh: str = "",
    current: CurrentUser = Depends(ae.require_capability("access.admin")),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    """查看/刷新 Capability 迁移 shadow 对比。refresh=1 会真实扫描当前用户并落库。"""
    if _truthy(refresh):
        try:
            report = await _compute_shadow_report(db)
            run_id = await ae.record_shadow_run(db, current.cid, report)
            await audit_write(
                db, "access_shadow_run",
                f"执行 capability shadow：用户 {report.get('usersTested')}，检查 {report.get('totalChecks')} 项，差异 {report.get('diffCount')}",
                current.cid, target_type="access", target_id=str(run_id),
            )
            await db.commit()
            return _ok({"runId": run_id, "report": report, "latest": await ae.latest_shadow_run(db)})
        except Exception as exc:  # noqa: BLE001
            log.error("[access] shadow run failed: %s", exc)
            return _fail(500, "shadow 对比执行失败")
    latest = await ae.latest_shadow_run(db)
    if not latest:
        return _ok({"runId": None, "report": None, "latest": None})
    return _ok({"runId": latest.get("id"), "report": latest.get("report"), "latest": latest})


@router.get("/access/admin/shadow-mismatches")
async def shadow_mismatches(
    current: CurrentUser = Depends(ae.require_capability("access.admin")),
) -> JSJSONResponse:
    """运行期最近记录的旧/新判定差异（内存，最多 50 条）。"""
    return _ok({"items": ae.recent_shadow_mismatches(), "mode": ae.get_mode()})


# 兼容别名：计划文档中写作 /api/access/me，前端可能使用；与 /me/access 返回一致。
@router.get("/access/me")
async def my_access_alias(
    current: CurrentUser = Depends(get_verified_user),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    return await my_access(current=current, db=db)
