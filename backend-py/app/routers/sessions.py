"""自动会话时长与履历（C 模块）：/api/sessions/*。

- 公开榜单只输出 rank/displayName/callsign/role/minutes/flights；
- 网关 ingest 需要 SESSION_INGEST_TOKEN；用户只能看自己的明细；
- 管理员（sessions.manage）可查看异常、作废/恢复、同步 FlightLog、重算。
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.session import get_db
from app.deps import CurrentUser, get_verified_user
from app.services import flight_sessions as fs
from app.services.access_engine import require_capability
from app.services.audit_log import write as audit_write
from app.utils.json_compat import JSJSONResponse

log = logging.getLogger("cwfly.sessions")
router = APIRouter(prefix="/sessions", tags=["sessions"])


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


def _error(exc: fs.SessionError) -> JSJSONResponse:
    return _fail(int(exc.status_code or 400), exc.message)


@router.get("/leaderboard")
async def leaderboard(
    period: str = "week",
    role: str = "all",
    limit: int = 20,
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    """公开榜单：只输出呼应脱敏字段，不含 cid/真实姓名/邮箱/坐标。"""
    try:
        rows = await fs.leaderboard(db, period=period, role=role, limit=limit)
        return _ok(rows)
    except fs.SessionError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[sessions.leaderboard] %s", exc)
        return _fail(500, "查询榜单失败")


@router.get("/summary")
async def summary(db: AsyncSession = Depends(get_db)) -> JSJSONResponse:
    try:
        return _ok(await fs.summary(db))
    except Exception as exc:  # noqa: BLE001
        log.error("[sessions.summary] %s", exc)
        return _fail(500, "查询会话概览失败")


@router.get("/me")
async def my_sessions(
    limit: int = 100,
    current: CurrentUser = Depends(get_verified_user),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    try:
        return _ok(await fs.get_my_sessions(db, current.cid, limit=limit))
    except Exception as exc:  # noqa: BLE001
        log.error("[sessions.me] %s", exc)
        return _fail(500, "查询我的履历失败")


@router.post("/ingest")
async def ingest_sessions(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    """CWLink2 / FSD 网关服务端上报会话事件（幂等）。需 SESSION_INGEST_TOKEN。"""
    ok, status_code, message = fs.verify_ingest_token(
        settings.SESSION_INGEST_TOKEN,
        request.headers.get("x-gateway-token"),
        request.headers.get("authorization"),
    )
    if not ok:
        return _fail(status_code, message)
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        return _fail(400, "请求体不是合法 JSON")
    if isinstance(body, dict) and isinstance(body.get("events"), list):
        events = body["events"]
    elif isinstance(body, list):
        events = body
    elif isinstance(body, dict):
        events = [body]
    else:
        return _fail(400, "events 必须为数组")
    try:
        result = await fs.ingest_events(db, events, source="gateway", strict=True)
    except fs.SessionError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[sessions.ingest] %s", exc)
        return _fail(500, "会话事件入库失败")
    return _ok(result)


@router.post("/sync")
async def sync_from_flightlog(
    current: CurrentUser = Depends(require_capability("sessions.manage")),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    try:
        result = await fs.sync_from_flightlog(db)
    except Exception as exc:  # noqa: BLE001
        log.error("[sessions.sync] %s", exc)
        return _fail(500, "同步 FlightLog 会话失败")
    await audit_write(db, "sessions_sync", f"手动同步 FlightLog 会话：scanned={result.get('scanned')} inserted={result.get('inserted')} updated={result.get('updated')}", current.cid,
                      target_type="session", target_id="sync")
    await db.commit()
    return _ok(result, message="已同步")


@router.post("/recompute")
async def recompute_sessions(
    current: CurrentUser = Depends(require_capability("sessions.manage")),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    try:
        result = await fs.recompute_all(db)
    except Exception as exc:  # noqa: BLE001
        log.error("[sessions.recompute] %s", exc)
        return _fail(500, "重算会话统计失败")
    await audit_write(db, "sessions_recompute", f"重算全部会话异常/日聚合：{result}", current.cid,
                      target_type="session", target_id="recompute")
    await db.commit()
    return _ok(result, message="已重算")


@router.get("/admin/list")
async def admin_list_sessions(
    status: str = "all",
    limit: int = 50,
    cid: str = "",
    offset: int = 0,
    current: CurrentUser = Depends(require_capability("sessions.manage")),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    try:
        return _ok(await fs.list_admin_sessions(db, status=status, limit=limit, cid=cid, offset=offset))
    except fs.SessionError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[sessions.admin.list] %s", exc)
        return _fail(500, "查询会话列表失败")


@router.post("/admin/{session_id}/invalidate")
async def invalidate_session(
    session_id: int,
    request: Request,
    current: CurrentUser = Depends(require_capability("sessions.manage")),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    body = await _json_body(request)
    try:
        item = await fs.invalidate_session(db, session_id, str(body.get("reason") or ""))
    except fs.SessionError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[sessions.invalidate] %s", exc)
        return _fail(500, "作废会话失败")
    if item is None:
        return _fail(404, "会话不存在")
    await audit_write(db, "session_invalidate", f"作废会话 #{session_id}：{body.get('reason')}", current.cid,
                      target_type="session", target_id=str(session_id))
    await db.commit()
    return _ok(item, message="已作废并重算日聚合")


@router.post("/admin/{session_id}/restore")
async def restore_session(
    session_id: int,
    current: CurrentUser = Depends(require_capability("sessions.manage")),
    db: AsyncSession = Depends(get_db),
) -> JSJSONResponse:
    try:
        item = await fs.restore_session(db, session_id)
    except fs.SessionError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        log.error("[sessions.restore] %s", exc)
        return _fail(500, "恢复会话失败")
    if item is None:
        return _fail(404, "会话不存在")
    await audit_write(db, "session_restore", f"恢复会话 #{session_id}（按系统规则重判）", current.cid,
                      target_type="session", target_id=str(session_id))
    await db.commit()
    return _ok(item, message="已恢复并重算")


__all__ = ["router"]
