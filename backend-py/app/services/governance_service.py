"""I 模块：轻量治理与双人复核审计。

流程：
    admin.access 请求者创建 ``/governance/requests``（pending）
      → governance.review 审核人批准（不能是申请人、不能批准涉及自己的操作、
        同一审核人只能批准一次、存在回避声明时不得参与）
      → 达到 requiredApprovals（默认 2，禁止改小）→ 执行对应 handler
      → 成功 status='executed'；执行抛错 status='failed' + 安全错误摘要（不泄露堆栈）

支持的 kind：
    - qualification.grant  → access_engine.grant_qualification
    - qualification.revoke → access_engine.revoke_qualification
    - points.adjust        → community_points.adjust_points（并行模块，lazily import）
``academy.release`` 由 ATC 培养学院自己的双人放行流程处理，这里返回 400。

对应表：growth_governance_requests / growth_conflict_declarations（growth_ 前缀，幂等建表）。
"""
from __future__ import annotations

import datetime as dt
import inspect
import json
import logging
import re
from typing import Any, Awaitable, Callable, Iterable, Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.audit_log import write as audit_write
from app.utils.json_compat import js_iso

log = logging.getLogger("cwfly.governance")

SUPPORTED_KINDS: tuple[str, ...] = (
    "qualification.grant",
    "qualification.revoke",
    "points.adjust",
)
REQUEST_STATUSES: tuple[str, ...] = ("pending", "approved", "rejected", "executed", "failed")
DEFAULT_REQUIRED_APPROVALS = 2
MIN_REQUIRED_APPROVALS = 2
MAX_AMOUNT = 100000
MAX_APPROVAL_NOTE = 500
MAX_DECISION_NOTE = 1000

# 与 access_engine.QUALIFICATION_CATALOG 对齐；作为 access_engine 暂不可用时的兜底。
_QUALIFICATION_FALLBACK = frozenset(
    {
        "pilot.basic",
        "atc.trainee",
        "atc.seat.GND",
        "atc.seat.DEL",
        "atc.seat.TWR",
        "atc.seat.APP",
        "atc.seat.CTR",
        "atc.instructor",
        "atc.mentor",
        "atc.examiner",
        "event.controller",
    }
)

_CID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,24}$")
_INT_TEXT_RE = re.compile(r"^[+-]?\d{1,7}$")


class GovernanceError(Exception):
    """治理模块业务错误（路由层转成 ``{success:false,message,code}``）。"""

    def __init__(self, message: str, status_code: int = 400, code: str = "GOVERNANCE_ERROR") -> None:
        self.message = message
        self.status_code = int(status_code)
        self.code = code
        super().__init__(message)


# --------------------------------------------------------------------------- #
# 基础工具（纯函数）
# --------------------------------------------------------------------------- #
def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return js_iso(value)
    if isinstance(value, dt.date):
        return value.strftime("%Y-%m-%d")
    return str(value)


def _int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _clamp(value: Any, low: int, high: int, default: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = default
    return max(low, min(high, number))


def _json_loads(raw: Any, fallback: Any) -> Any:
    if raw is None:
        return fallback
    if isinstance(raw, (dict, list)):
        return raw
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8", "replace")
    if isinstance(raw, str):
        value = raw.strip()
        if not value:
            return fallback
        try:
            return json.loads(value)
        except Exception:  # noqa: BLE001
            return fallback
    return fallback


def _required_text(value: Any, field: str, *, max_len: int) -> str:
    if value is None:
        raise GovernanceError(f"缺少 {field}", 400, "VALIDATION_ERROR")
    if not isinstance(value, str):
        raise GovernanceError(f"{field} 必须是字符串", 400, "VALIDATION_ERROR")
    out = value.strip()
    if not out:
        raise GovernanceError(f"缺少 {field}", 400, "VALIDATION_ERROR")
    if len(out) > max_len:
        raise GovernanceError(f"{field} 长度不能超过 {max_len}", 400, "VALIDATION_ERROR")
    return out


def _optional_text(value: Any, field: str, *, max_len: int, default: str = "") -> str:
    if value is None:
        return default
    if not isinstance(value, str):
        raise GovernanceError(f"{field} 必须是字符串", 400, "VALIDATION_ERROR")
    out = value.strip()
    if len(out) > max_len:
        raise GovernanceError(f"{field} 长度不能超过 {max_len}", 400, "VALIDATION_ERROR")
    return out


def _validate_cid(value: Any, field: str = "cid") -> str:
    cid = _required_text(value, field, max_len=24)
    if not _CID_RE.match(cid):
        raise GovernanceError(f"{field} 格式不正确", 400, "VALIDATION_ERROR")
    return cid


def parse_iso_datetime(value: Any) -> Optional[dt.datetime]:
    """解析 ISO 时间（支持 Z / 时区偏移 / naive）；返回 UTC naive。非法值抛 ValueError。"""
    if value is None or value == "":
        return None
    if isinstance(value, dt.datetime):
        return value.astimezone(dt.timezone.utc).replace(tzinfo=None) if value.tzinfo else value
    raw = str(value).strip()
    if not raw:
        return None
    parsed = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(dt.timezone.utc).replace(tzinfo=None)
    return parsed


def _qualification_names() -> frozenset[str]:
    try:
        from app.services import access_engine as ae

        catalog = getattr(ae, "QUALIFICATION_CATALOG", None)
        if isinstance(catalog, dict) and catalog:
            return frozenset(str(k) for k in catalog)
    except Exception:  # noqa: BLE001
        pass
    return _QUALIFICATION_FALLBACK


# --------------------------------------------------------------------------- #
# Payload / 请求校验（纯函数）
# --------------------------------------------------------------------------- #
def validate_governance_payload(kind: str, payload: Any) -> dict[str, Any]:
    """按 kind 校验并归一化 payload；不合法抛 GovernanceError(400)。"""
    kind = str(kind or "").strip()
    if kind == "academy.release":
        raise GovernanceError(
            "academy.release 由 ATC 培养学院双人放行流程处理，不在治理请求中受理",
            400,
            "UNSUPPORTED_KIND",
        )
    if kind not in SUPPORTED_KINDS:
        raise GovernanceError("不支持的治理请求类型", 400, "UNSUPPORTED_KIND")
    if not isinstance(payload, dict):
        raise GovernanceError("payload 必须是对象", 400, "VALIDATION_ERROR")

    if kind == "qualification.grant":
        cid = _validate_cid(payload.get("cid"))
        qualification = _required_text(payload.get("qualification"), "qualification", max_len=64)
        if qualification not in _qualification_names():
            raise GovernanceError("未知资格类型", 400, "INVALID_QUALIFICATION")
        scope = _optional_text(payload.get("scope"), "scope", max_len=64)
        evidence = _optional_text(payload.get("evidence"), "evidence", max_len=512)
        expires_raw = payload.get("expiresAt")
        expires_at: Optional[str] = None
        if expires_raw not in (None, ""):
            if not isinstance(expires_raw, str):
                raise GovernanceError("expiresAt 必须是 ISO 时间字符串", 400, "VALIDATION_ERROR")
            try:
                parse_iso_datetime(expires_raw)
            except Exception:  # noqa: BLE001
                raise GovernanceError("expiresAt 不是合法的 ISO 时间", 400, "VALIDATION_ERROR") from None
            expires_at = expires_raw.strip()
        return {
            "cid": cid,
            "qualification": qualification,
            "scope": scope,
            "evidence": evidence,
            "expiresAt": expires_at,
        }

    if kind == "qualification.revoke":
        cid = _validate_cid(payload.get("cid"))
        qualification = _required_text(payload.get("qualification"), "qualification", max_len=64)
        if qualification not in _qualification_names():
            raise GovernanceError("未知资格类型", 400, "INVALID_QUALIFICATION")
        raw_scope = payload.get("scope")
        if raw_scope is None:
            scope: Optional[str] = None  # None = 撤销该资格的全部 scope
        else:
            scope = _optional_text(raw_scope, "scope", max_len=64)
        reason = _required_text(payload.get("reason"), "reason", max_len=500)
        return {"cid": cid, "qualification": qualification, "scope": scope, "reason": reason}

    # points.adjust
    cid = _validate_cid(payload.get("cid"))
    amount_raw = payload.get("amount")
    if isinstance(amount_raw, bool) or amount_raw is None:
        raise GovernanceError("amount 必须是非零整数", 400, "VALIDATION_ERROR")
    if isinstance(amount_raw, int):
        amount = amount_raw
    elif isinstance(amount_raw, str) and _INT_TEXT_RE.match(amount_raw.strip()):
        amount = int(amount_raw.strip())
    else:
        raise GovernanceError("amount 必须是非零整数", 400, "VALIDATION_ERROR")
    if amount == 0:
        raise GovernanceError("amount 不能为 0", 400, "VALIDATION_ERROR")
    if abs(amount) > MAX_AMOUNT:
        raise GovernanceError(f"amount 绝对值不能超过 {MAX_AMOUNT}", 400, "VALIDATION_ERROR")
    reason = _required_text(payload.get("reason"), "reason", max_len=500)
    return {"cid": cid, "amount": amount, "reason": reason, "refType": "governance"}


def validate_request_input(data: Any) -> dict[str, Any]:
    """校验创建治理请求的入参；requiredApprovals 不接受客户端改写（固定从 2 起）。"""
    if not isinstance(data, dict):
        raise GovernanceError("请求体格式不正确", 400, "VALIDATION_ERROR")
    kind = str(data.get("kind") or "").strip()
    payload = validate_governance_payload(kind, data.get("payload"))
    title = _required_text(data.get("title"), "title", max_len=191)
    detail = _optional_text(data.get("detail"), "detail", max_len=4000)
    reason = _optional_text(data.get("reason"), "reason", max_len=1000)
    if not detail and reason:
        detail = reason
    target_type = _optional_text(data.get("targetType"), "targetType", max_len=32) or "user"
    target_raw = data.get("targetId")
    target_id = "" if target_raw is None else str(target_raw).strip()
    if len(target_id) > 64:
        raise GovernanceError("targetId 长度不能超过 64", 400, "VALIDATION_ERROR")
    if target_id and target_id != payload["cid"]:
        raise GovernanceError("targetId 与 payload.cid 不一致", 400, "VALIDATION_ERROR")
    return {
        "kind": kind,
        "title": title,
        "detail": detail,
        "reason": reason,
        "targetType": target_type,
        "targetId": target_id or payload["cid"],
        "payload": payload,
        "requiredApprovals": DEFAULT_REQUIRED_APPROVALS,
    }


def effective_required_approvals(value: Any) -> int:
    """审批阈值：任何情况下不得小于 2（“禁止改小”）。"""
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = DEFAULT_REQUIRED_APPROVALS
    return max(MIN_REQUIRED_APPROVALS, number)


# --------------------------------------------------------------------------- #
# 审批规则（纯函数）
# --------------------------------------------------------------------------- #
def target_subject(request: dict[str, Any]) -> str:
    """被审批操作的対象 CID：优先 payload.cid，其次规范化后的 targetId。"""
    payload = request.get("payload") if isinstance(request.get("payload"), dict) else {}
    value = payload.get("cid")
    if value is None or str(value).strip() == "":
        value = request.get("targetId")
    return str(value or "").strip()


def is_self_target(request: dict[str, Any], approver_cid: str) -> bool:
    """涉及审批人本人的请求一律不得批准（payload.cid 或 targetId == 审批人）。"""
    approver = str(approver_cid or "").strip()
    if not approver:
        return False
    payload = request.get("payload") if isinstance(request.get("payload"), dict) else {}
    if str(payload.get("cid") or "").strip() == approver:
        return True
    if str(request.get("targetId") or "").strip() == approver:
        return True
    return False


def is_conflicted(
    conflicts: Iterable[dict[str, Any]],
    reviewer_cid: str,
    subject_cid: str,
    request_id: Any = None,
) -> bool:
    """审核人与被操作对象之间存在回避声明时不得参与该请求。

    - requestId 为空的声明是全局回避（适用于任意请求）；
    - 指定 requestId 的声明只对同一请求生效（request_id 为 None 时宽松匹配全部）。
    """
    reviewer = str(reviewer_cid or "").strip()
    subject = str(subject_cid or "").strip()
    if not reviewer or not subject:
        return False
    for item in conflicts or []:
        if not isinstance(item, dict):
            continue
        if str(item.get("reviewerCid") or "").strip() != reviewer:
            continue
        if str(item.get("subjectCid") or "").strip() != subject:
            continue
        rid = item.get("requestId")
        if rid is None or str(rid).strip() == "":
            return True
        if request_id is None or str(rid).strip() == str(request_id):
            return True
    return False


def _existing_approvals(request: dict[str, Any]) -> list[dict[str, Any]]:
    raw = request.get("approvals")
    if not isinstance(raw, list):
        return []
    return [dict(item) for item in raw if isinstance(item, dict)]


def _decision(
    allowed: bool,
    status_code: int,
    code: str,
    message: str,
    *,
    approvals: Optional[list[dict[str, Any]]] = None,
    required: int = DEFAULT_REQUIRED_APPROVALS,
    should_execute: bool = False,
) -> dict[str, Any]:
    items = list(approvals or [])
    return {
        "allowed": bool(allowed),
        "statusCode": int(status_code),
        "code": code,
        "message": message,
        "approvals": items,
        "approvalCount": len(items),
        "requiredApprovals": int(required),
        "shouldExecute": bool(allowed and should_execute),
    }


def _clean_note(note: Any, *, max_len: int = MAX_APPROVAL_NOTE) -> str:
    if note is None:
        return ""
    return str(note).strip()[:max_len]


def evaluate_approval(
    request: dict[str, Any],
    approver_cid: str,
    *,
    note: Any = "",
    conflicts: Optional[Iterable[dict[str, Any]]] = None,
    target_cid: Optional[str] = None,
    now_iso: Optional[str] = None,
) -> dict[str, Any]:
    """判断一次批准是否合法，并返回应记录的 approvals / 是否达到执行阈值。

    不修改入参（返回新的 approvals 列表）。规则顺序：
      1. 请求必须仍是 pending；
      2. 申请人不得批准自己的请求；
      3. 同一审核人只能批准一次；
      4. 不得批准涉及本人的敏感操作（self-target）；
      5. 存在回避声明（reviewer ↔ subject）时不得参与该请求。
    """
    approver = str(approver_cid or "").strip()
    status = str(request.get("status") or "pending").strip().lower()
    required = effective_required_approvals(request.get("requiredApprovals"))
    approvals = _existing_approvals(request)
    if status != "pending":
        return _decision(False, 409, "REQUEST_NOT_PENDING", "该请求当前状态不可批准", approvals=approvals, required=required)
    if not approver:
        return _decision(False, 403, "APPROVER_REQUIRED", "缺少审核人身份", approvals=approvals, required=required)
    requested_by = str(request.get("requestedBy") or "").strip()
    if requested_by and approver == requested_by:
        return _decision(False, 403, "SELF_APPROVAL_FORBIDDEN", "申请人不得批准自己提出的请求", approvals=approvals, required=required)
    if any(str(item.get("reviewerCid") or "").strip() == approver for item in approvals):
        return _decision(False, 409, "ALREADY_APPROVED", "同一审核人只能批准一次", approvals=approvals, required=required)
    if is_self_target(request, approver) or (
        target_cid is not None and str(target_cid or "").strip() == approver
    ):
        return _decision(False, 403, "SELF_TARGET_FORBIDDEN", "不得批准涉及本人的敏感操作", approvals=approvals, required=required)
    subject = target_subject(request) if target_cid is None else str(target_cid or "").strip()
    if is_conflicted(conflicts or [], approver, subject, request.get("id")):
        return _decision(False, 403, "CONFLICT_OF_INTEREST", "已声明回避关系，不得参与该请求的审批", approvals=approvals, required=required)

    entry = {
        "reviewerCid": approver,
        "note": _clean_note(note),
        "at": now_iso or js_iso(utcnow()),
    }
    new_approvals = [*approvals, entry]
    should_execute = len(new_approvals) >= required
    return _decision(
        True,
        200,
        "OK",
        "",
        approvals=new_approvals,
        required=required,
        should_execute=should_execute,
    )


def evaluate_rejection(
    request: dict[str, Any],
    approver_cid: str,
    *,
    note: Any = "",
    conflicts: Optional[Iterable[dict[str, Any]]] = None,
    target_cid: Optional[str] = None,
) -> dict[str, Any]:
    """判断一次拒绝是否合法：pending、非申请人、无回避声明。"""
    approver = str(approver_cid or "").strip()
    status = str(request.get("status") or "pending").strip().lower()
    required = effective_required_approvals(request.get("requiredApprovals"))
    if status != "pending":
        return _decision(False, 409, "REQUEST_NOT_PENDING", "该请求当前状态不可拒绝", required=required)
    if not approver:
        return _decision(False, 403, "APPROVER_REQUIRED", "缺少审核人身份", required=required)
    requested_by = str(request.get("requestedBy") or "").strip()
    if requested_by and approver == requested_by:
        return _decision(False, 403, "SELF_APPROVAL_FORBIDDEN", "申请人不得拒绝自己提出的请求", required=required)
    subject = target_subject(request) if target_cid is None else str(target_cid or "").strip()
    if is_conflicted(conflicts or [], approver, subject, request.get("id")):
        return _decision(False, 403, "CONFLICT_OF_INTEREST", "已声明回避关系，不得参与该请求的审批", required=required)
    return _decision(True, 200, "OK", "", approvals=_existing_approvals(request), required=required, should_execute=False)


def validate_reject_note(note: Any) -> str:
    text_value = _clean_note(note, max_len=MAX_DECISION_NOTE)
    if not text_value:
        raise GovernanceError("请填写拒绝理由", 400, "VALIDATION_ERROR")
    return text_value


# --------------------------------------------------------------------------- #
# 执行（可注入 executor，便于无 DB 单测）
# --------------------------------------------------------------------------- #
def safe_error_summary(exc: BaseException) -> str:
    """安全错误摘要：仅异常类型 + 截断后的单行消息，不含堆栈。"""
    name = type(exc).__name__
    raw = str(exc or "")
    raw = raw.replace("\r", " ").replace("\n", " ")
    raw = re.sub(r"\s+", " ", raw).strip()
    if "Traceback (most recent call last)" in raw:
        raw = raw.split("Traceback (most recent call last)", 1)[0].strip()
    if len(raw) > 180:
        raw = raw[:180] + "…"
    return f"{name}: {raw}" if raw else name


async def _maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


async def default_executor(db: AsyncSession, request: dict[str, Any], operator: str = "") -> Any:
    """默认执行器：根据 kind 调用 access_engine / community_points 的实际函数。"""
    kind = str(request.get("kind") or "")
    payload = request.get("payload") if isinstance(request.get("payload"), dict) else {}
    request_id = request.get("id")
    if kind == "qualification.grant":
        from app.services import access_engine as ae

        evidence = str(payload.get("evidence") or f"governance:{request_id}")
        result = await ae.grant_qualification(
            db,
            payload["cid"],
            payload["qualification"],
            scope=str(payload.get("scope") or ""),
            evidence=evidence,
            granted_by=str(operator or ""),
            expires_at=payload.get("expiresAt"),
        )
        return {"kind": kind, "result": result}

    if kind == "qualification.revoke":
        from app.services import access_engine as ae

        result = await ae.revoke_qualification(
            db,
            payload["cid"],
            payload["qualification"],
            scope=payload.get("scope"),
            reason=str(payload.get("reason") or ""),
        )
        return {"kind": kind, "result": result}

    if kind == "points.adjust":
        try:
            from app.services import community_points
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError("积分服务模块不可用") from exc
        fn = getattr(community_points, "adjust_points", None)
        if not callable(fn):
            raise RuntimeError("积分调整执行器不可用（community_points.adjust_points 未实现）")
        result = await _maybe_await(
            fn(
                db,
                payload["cid"],
                int(payload["amount"]),
                str(payload.get("reason") or ""),
                str(operator or ""),
                ref_type="governance",
                ref_id=str(request_id),
            )
        )
        return {"kind": kind, "result": result}

    raise ValueError(f"不支持的治理请求类型: {kind}")


Executor = Callable[[AsyncSession, dict[str, Any], str], Any]


async def execute_request(
    db: AsyncSession,
    request: dict[str, Any],
    *,
    executor: Optional[Executor] = None,
    operator: str = "",
) -> dict[str, Any]:
    """执行已满足审批阈值的请求，永不向外抛错；返回 ``{ok, result}`` / ``{ok:False, error}``。"""
    handler = executor or default_executor
    try:
        result = handler(db, request, str(operator or ""))
        result = await _maybe_await(result)
        return {"ok": True, "result": result}
    except Exception as exc:  # noqa: BLE001
        try:
            await db.rollback()
        except Exception:  # noqa: BLE001
            pass
        summary = safe_error_summary(exc)
        log.warning("[governance] 执行请求 #%s 失败: %s", request.get("id"), summary)
        return {"ok": False, "error": summary}


def result_update_for(outcome: dict[str, Any], approver_cid: str) -> tuple[str, str]:
    """根据执行结果返回 (最终 status, resultJson 文本)。status ∈ executed|failed。"""
    if outcome.get("ok"):
        payload = {
            "ok": True,
            "approver": str(approver_cid or ""),
            "result": outcome.get("result"),
        }
        return "executed", json.dumps(payload, ensure_ascii=False, default=str)
    payload = {
        "ok": False,
        "approver": str(approver_cid or ""),
        "error": str(outcome.get("error") or "执行失败"),
    }
    return "failed", json.dumps(payload, ensure_ascii=False, default=str)


# --------------------------------------------------------------------------- #
# 行 → 请求（纯函数）
# --------------------------------------------------------------------------- #
def _request_mapping(row: Any) -> dict[str, Any]:
    if hasattr(row, "_mapping"):
        return dict(row._mapping)
    if isinstance(row, dict):
        return row
    return dict(row)


def request_from_row(row: Any) -> dict[str, Any]:
    """把 DB 行转成接口对象：解析 payloadJson / approvalsJson / resultJson。"""
    m = _request_mapping(row)
    payload = _json_loads(m.get("payloadJson"), {})
    if not isinstance(payload, dict):
        payload = {}
    approvals_raw = _json_loads(m.get("approvalsJson"), [])
    approvals = [a for a in approvals_raw if isinstance(a, dict)] if isinstance(approvals_raw, list) else []
    result_raw = m.get("resultJson")
    result = _json_loads(result_raw, None) if result_raw is not None else None
    return {
        "id": _int(m.get("id")),
        "kind": str(m.get("kind") or ""),
        "title": str(m.get("title") or ""),
        "detail": str(m.get("detail") or ""),
        "targetType": str(m.get("targetType") or ""),
        "targetId": str(m.get("targetId") or ""),
        "payload": payload,
        "requestedBy": str(m.get("requestedBy") or ""),
        "status": str(m.get("status") or "pending"),
        "requiredApprovals": effective_required_approvals(m.get("requiredApprovals")),
        "approvals": approvals,
        "approvalCount": len(approvals),
        "decisionNote": str(m.get("decisionNote") or ""),
        "result": result,
        "resultJson": (str(result_raw) if isinstance(result_raw, str) else None),
        "createdAt": _iso(m.get("createdAt")),
        "updatedAt": _iso(m.get("updatedAt")),
        "executedAt": _iso(m.get("executedAt")),
    }


def conflict_from_row(row: Any) -> dict[str, Any]:
    m = _request_mapping(row)
    rid = m.get("requestId")
    return {
        "id": _int(m.get("id")),
        "requestId": (_int(rid) if rid is not None else None),
        "reviewerCid": str(m.get("reviewerCid") or ""),
        "subjectCid": str(m.get("subjectCid") or ""),
        "relation": str(m.get("relation") or ""),
        "note": str(m.get("note") or ""),
        "createdAt": _iso(m.get("createdAt")),
    }


# --------------------------------------------------------------------------- #
# DDL / ensure
# --------------------------------------------------------------------------- #
REQUESTS_DDL = (
    "CREATE TABLE IF NOT EXISTS `growth_governance_requests` ("
    "`id` BIGINT NOT NULL AUTO_INCREMENT,"
    "`kind` VARCHAR(32) NOT NULL,"
    "`title` VARCHAR(191) NOT NULL,"
    "`detail` TEXT NOT NULL,"
    "`targetType` VARCHAR(32) NOT NULL DEFAULT '',"
    "`targetId` VARCHAR(64) NOT NULL DEFAULT '',"
    "`payloadJson` LONGTEXT NOT NULL,"
    "`requestedBy` VARCHAR(24) NOT NULL,"
    "`status` VARCHAR(16) NOT NULL DEFAULT 'pending',"
    "`requiredApprovals` INT NOT NULL DEFAULT 2,"
    "`approvalsJson` LONGTEXT NOT NULL,"
    "`decisionNote` VARCHAR(1000) NOT NULL DEFAULT '',"
    "`resultJson` LONGTEXT NULL,"
    "`createdAt` DATETIME(3) NOT NULL,"
    "`updatedAt` DATETIME(3) NOT NULL,"
    "`executedAt` DATETIME(3) NULL,"
    "PRIMARY KEY (`id`),"
    "KEY `idx_growth_gov_status` (`status`,`createdAt`),"
    "KEY `idx_growth_gov_requester` (`requestedBy`,`createdAt`)"
    ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"
)

CONFLICTS_DDL = (
    "CREATE TABLE IF NOT EXISTS `growth_conflict_declarations` ("
    "`id` BIGINT NOT NULL AUTO_INCREMENT,"
    "`requestId` BIGINT NULL,"
    "`reviewerCid` VARCHAR(24) NOT NULL,"
    "`subjectCid` VARCHAR(24) NOT NULL,"
    "`relation` VARCHAR(64) NOT NULL DEFAULT '',"
    "`note` VARCHAR(1000) NOT NULL DEFAULT '',"
    "`createdAt` DATETIME(3) NOT NULL,"
    "PRIMARY KEY (`id`),"
    "KEY `idx_growth_conflict_request` (`requestId`),"
    "KEY `idx_growth_conflict_lookup` (`reviewerCid`,`subjectCid`)"
    ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"
)

_REQUEST_COLS = (
    "`id`, `kind`, `title`, `detail`, `targetType`, `targetId`, `payloadJson`, "
    "`requestedBy`, `status`, `requiredApprovals`, `approvalsJson`, `decisionNote`, "
    "`resultJson`, `createdAt`, `updatedAt`, `executedAt`"
)
_CONFLICT_COLS = (
    "`id`, `requestId`, `reviewerCid`, `subjectCid`, `relation`, `note`, `createdAt`"
)


async def ensure_schema(db: Optional[AsyncSession] = None) -> None:
    """幂等建表；``db is None`` 时自行打开会话。"""
    if db is None:
        from app.db.session import SessionLocal

        async with SessionLocal() as own_db:
            await ensure_schema(own_db)
        return
    try:
        await db.execute(text(REQUESTS_DDL))
        await db.execute(text(CONFLICTS_DDL))
        await db.commit()
    except Exception:
        await db.rollback()
        raise


# --------------------------------------------------------------------------- #
# DB 读取辅助
# --------------------------------------------------------------------------- #
async def _fetch_request_row(db: AsyncSession, request_id: int) -> Any:
    result = await db.execute(
        text(f"SELECT {_REQUEST_COLS} FROM `growth_governance_requests` WHERE `id` = :id LIMIT 1"),
        {"id": int(request_id)},
    )
    return result.first()


async def _load_conflicts_for(db: AsyncSession, request_id: Any, reviewer_cid: str) -> list[dict[str, Any]]:
    """加载适用于该请求的回避声明（指定本请求 + 全局）。查询失败按 fail-closed 处理。"""
    try:
        rows = (
            await db.execute(
                text(
                    f"SELECT {_CONFLICT_COLS} FROM `growth_conflict_declarations` "
                    "WHERE `reviewerCid` = :reviewer "
                    "  AND (`requestId` = :rid OR `requestId` IS NULL)"
                ),
                {"reviewer": str(reviewer_cid or ""), "rid": int(request_id)},
            )
        ).all()
        return [dict(row._mapping) for row in rows]
    except Exception as exc:  # noqa: BLE001
        try:
            await db.rollback()
        except Exception:  # noqa: BLE001
            pass
        log.warning("[governance] 回避声明校验失败: %s", type(exc).__name__)
        raise GovernanceError("无法校验回避声明，请稍后重试", 503, "CONFLICT_CHECK_FAILED") from None


async def get_request_by_id(db: AsyncSession, request_id: int) -> Optional[dict[str, Any]]:
    row = await _fetch_request_row(db, request_id)
    return request_from_row(row) if row is not None else None


async def get_request_for_user(
    db: AsyncSession, request_id: int, current_cid: str, can_review: bool
) -> Optional[dict[str, Any]]:
    request = await get_request_by_id(db, request_id)
    if request is None:
        return None
    if not can_review and str(request.get("requestedBy") or "") != str(current_cid or ""):
        raise GovernanceError("无权查看该治理请求", 403, "FORBIDDEN")
    return request


async def list_requests(
    db: AsyncSession,
    *,
    current_cid: str,
    can_review: bool,
    status: str = "",
    mine: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """列表：非 governance.review 只能看自己提出的；reviewer 可看全部；mine=1 只看自己。"""
    st = str(status or "").strip().lower()
    if st and st not in REQUEST_STATUSES:
        raise GovernanceError("status 参数不正确", 400, "VALIDATION_ERROR")
    lim = _clamp(limit, 1, 200, 50)
    off = _clamp(offset, 0, 100000, 0)
    clauses = ["1 = 1"]
    params: dict[str, Any] = {}
    if st:
        clauses.append("`status` = :status")
        params["status"] = st
    if (not can_review) or mine:
        clauses.append("`requestedBy` = :me")
        params["me"] = str(current_cid or "")
    where = " AND ".join(clauses)
    rows = (
        await db.execute(
            text(
                f"SELECT {_REQUEST_COLS} FROM `growth_governance_requests` WHERE {where} "
                "ORDER BY `id` DESC LIMIT :lim OFFSET :off"
            ),
            {**params, "lim": lim, "off": off},
        )
    ).all()
    count_row = (
        await db.execute(
            text(f"SELECT COUNT(*) AS c FROM `growth_governance_requests` WHERE {where}"),
            params,
        )
    ).first()
    total = int(count_row._mapping["c"]) if count_row is not None else 0
    items = [request_from_row(row) for row in rows]
    return {"requests": items, "count": len(items), "total": total, "limit": lim, "offset": off}


# --------------------------------------------------------------------------- #
# 创建请求
# --------------------------------------------------------------------------- #
async def create_request(db: AsyncSession, requested_by: str, data: Any) -> dict[str, Any]:
    clean = validate_request_input(data)
    now = utcnow()
    payload_json = json.dumps(clean["payload"], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    result = await db.execute(
        text(
            "INSERT INTO `growth_governance_requests` "
            "(`kind`, `title`, `detail`, `targetType`, `targetId`, `payloadJson`, `requestedBy`, "
            " `status`, `requiredApprovals`, `approvalsJson`, `decisionNote`, `resultJson`, "
            " `createdAt`, `updatedAt`, `executedAt`) "
            "VALUES (:kind, :title, :detail, :targetType, :targetId, :payloadJson, :requestedBy, "
            " 'pending', :requiredApprovals, '[]', '', NULL, :now, :now, NULL)"
        ),
        {
            "kind": clean["kind"],
            "title": clean["title"],
            "detail": clean["detail"],
            "targetType": clean["targetType"],
            "targetId": clean["targetId"],
            "payloadJson": payload_json,
            "requestedBy": str(requested_by or "")[:24],
            "requiredApprovals": DEFAULT_REQUIRED_APPROVALS,
            "now": now,
        },
    )
    await db.commit()
    request_id = int(result.lastrowid or 0)
    request = await get_request_by_id(db, request_id)
    if request is None:
        raise GovernanceError("创建治理请求失败", 500, "CREATE_FAILED")
    await audit_write(
        db,
        "governance.request.create",
        f"创建治理请求 #{request_id}（{clean['kind']}）：{clean['title']}"
        + (f"；理由：{clean['reason']}" if clean["reason"] else ""),
        str(requested_by or ""),
        target_type="governance_request",
        target_id=str(request_id),
    )
    return request


# --------------------------------------------------------------------------- #
# 批准 / 拒绝（CAS 更新，避免并发重复批准）
# --------------------------------------------------------------------------- #
async def approve_request(
    db: AsyncSession,
    request_id: int,
    approver_cid: str,
    note: Any = "",
    *,
    executor: Optional[Executor] = None,
) -> dict[str, Any]:
    note_text = _clean_note(note)
    row = await _fetch_request_row(db, request_id)
    if row is None:
        raise GovernanceError("治理请求不存在", 404, "NOT_FOUND")
    m = dict(row._mapping)
    request = request_from_row(row)
    old_approvals_json = str(m.get("approvalsJson") or "[]")
    old_required_raw = _int(m.get("requiredApprovals"), DEFAULT_REQUIRED_APPROVALS)
    conflicts = await _load_conflicts_for(db, request_id, approver_cid)
    decision = evaluate_approval(
        request, approver_cid, note=note_text, conflicts=conflicts, now_iso=js_iso(utcnow())
    )
    if not decision["allowed"]:
        raise GovernanceError(decision["message"], decision["statusCode"], decision["code"])

    new_approvals_json = json.dumps(decision["approvals"], ensure_ascii=False, separators=(",", ":"))
    now = utcnow()
    if not decision["shouldExecute"]:
        updated = await db.execute(
            text(
                "UPDATE `growth_governance_requests` SET `approvalsJson` = :ap, `updatedAt` = :now "
                "WHERE `id` = :id AND `status` = 'pending' AND `approvalsJson` = :old "
                "  AND `requiredApprovals` = :oldreq"
            ),
            {
                "ap": new_approvals_json,
                "now": now,
                "id": int(request_id),
                "old": old_approvals_json,
                "oldreq": old_required_raw,
            },
        )
        await db.commit()
        if int(updated.rowcount or 0) != 1:
            raise GovernanceError("请求状态已变化，请刷新后重试", 409, "STATE_CHANGED")
        await audit_write(
            db,
            "governance.request.approve",
            f"审核人批准治理请求 #{request_id}（{decision['approvalCount']}/{decision['requiredApprovals']}）",
            str(approver_cid or ""),
            target_type="governance_request",
            target_id=str(request_id),
        )
        fresh = await get_request_by_id(db, request_id)
        return fresh or request

    # 达到阈值：先原子置为 approved（CAS），再执行 handler，最后落 executed / failed。
    updated = await db.execute(
        text(
            "UPDATE `growth_governance_requests` SET `approvalsJson` = :ap, `status` = 'approved', "
            "`updatedAt` = :now WHERE `id` = :id AND `status` = 'pending' "
            "  AND `approvalsJson` = :old AND `requiredApprovals` = :oldreq"
        ),
        {
            "ap": new_approvals_json,
            "now": now,
            "id": int(request_id),
            "old": old_approvals_json,
            "oldreq": old_required_raw,
        },
    )
    await db.commit()
    if int(updated.rowcount or 0) != 1:
        raise GovernanceError("请求状态已变化，请刷新后重试", 409, "STATE_CHANGED")
    await audit_write(
        db,
        "governance.request.approved",
        f"治理请求 #{request_id} 达到双人复核阈值（{decision['approvalCount']}/{decision['requiredApprovals']}），开始执行 {request['kind']}",
        str(approver_cid or ""),
        target_type="governance_request",
        target_id=str(request_id),
    )

    executing = {
        **request,
        "approvals": decision["approvals"],
        "approvalCount": len(decision["approvals"]),
        "status": "approved",
        "requiredApprovals": decision["requiredApprovals"],
    }
    outcome = await execute_request(
        db, executing, executor=executor, operator=str(approver_cid or "")
    )
    final_status, result_json = result_update_for(outcome, approver_cid)
    now2 = utcnow()
    if final_status == "executed":
        await db.execute(
            text(
                "UPDATE `growth_governance_requests` SET `status` = 'executed', `resultJson` = :rj, "
                "`executedAt` = :now, `updatedAt` = :now WHERE `id` = :id AND `status` = 'approved'"
            ),
            {"rj": result_json, "now": now2, "id": int(request_id)},
        )
    else:
        await db.execute(
            text(
                "UPDATE `growth_governance_requests` SET `status` = 'failed', `resultJson` = :rj, "
                "`executedAt` = NULL, `updatedAt` = :now WHERE `id` = :id AND `status` = 'approved'"
            ),
            {"rj": result_json, "now": now2, "id": int(request_id)},
        )
    await db.commit()

    if final_status == "executed":
        await audit_write(
            db,
            "governance.request.executed",
            f"治理请求 #{request_id} 已执行（{request['kind']}，{decision['approvalCount']} 人复核）",
            str(approver_cid or ""),
            target_type="governance_request",
            target_id=str(request_id),
        )
    else:
        await audit_write(
            db,
            "governance.request.failed",
            f"治理请求 #{request_id} 执行失败（{request['kind']}）：{outcome.get('error')}",
            str(approver_cid or ""),
            target_type="governance_request",
            target_id=str(request_id),
        )
    fresh = await get_request_by_id(db, request_id)
    return fresh or executing


async def reject_request(
    db: AsyncSession, request_id: int, approver_cid: str, note: Any = ""
) -> dict[str, Any]:
    note_text = validate_reject_note(note)
    row = await _fetch_request_row(db, request_id)
    if row is None:
        raise GovernanceError("治理请求不存在", 404, "NOT_FOUND")
    m = dict(row._mapping)
    request = request_from_row(row)
    conflicts = await _load_conflicts_for(db, request_id, approver_cid)
    decision = evaluate_rejection(request, approver_cid, note=note_text, conflicts=conflicts)
    if not decision["allowed"]:
        raise GovernanceError(decision["message"], decision["statusCode"], decision["code"])
    now = utcnow()
    updated = await db.execute(
        text(
            "UPDATE `growth_governance_requests` SET `status` = 'rejected', `decisionNote` = :note, "
            "`updatedAt` = :now WHERE `id` = :id AND `status` = 'pending' AND `approvalsJson` = :old"
        ),
        {
            "note": note_text,
            "now": now,
            "id": int(request_id),
            "old": str(m.get("approvalsJson") or "[]"),
        },
    )
    await db.commit()
    if int(updated.rowcount or 0) != 1:
        raise GovernanceError("请求状态已变化，请刷新后重试", 409, "STATE_CHANGED")
    await audit_write(
        db,
        "governance.request.reject",
        f"审核人拒绝治理请求 #{request_id}：{note_text}",
        str(approver_cid or ""),
        target_type="governance_request",
        target_id=str(request_id),
    )
    fresh = await get_request_by_id(db, request_id)
    return fresh or request


# --------------------------------------------------------------------------- #
# 回避声明（利益冲突）
# --------------------------------------------------------------------------- #
async def create_conflict(db: AsyncSession, current_cid: str, data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise GovernanceError("请求体格式不正确", 400, "VALIDATION_ERROR")
    subject_cid = _validate_cid(data.get("subjectCid"), "subjectCid")
    reviewer_cid = str(current_cid or "").strip()
    if subject_cid == reviewer_cid:
        raise GovernanceError("不能声明与自己的回避关系", 400, "VALIDATION_ERROR")
    relation = _required_text(data.get("relation"), "relation", max_len=64)
    note = _optional_text(data.get("note"), "note", max_len=1000)

    request_raw = data.get("requestId")
    request_id: Optional[int] = None
    if request_raw not in (None, ""):
        if isinstance(request_raw, bool):
            raise GovernanceError("requestId 不正确", 400, "VALIDATION_ERROR")
        try:
            request_id = int(request_raw)
        except (TypeError, ValueError):
            raise GovernanceError("requestId 不正确", 400, "VALIDATION_ERROR") from None
        if request_id <= 0:
            raise GovernanceError("requestId 不正确", 400, "VALIDATION_ERROR")
        exists = (
            await db.execute(
                text("SELECT `id` FROM `growth_governance_requests` WHERE `id` = :id LIMIT 1"),
                {"id": request_id},
            )
        ).first()
        if exists is None:
            raise GovernanceError("治理请求不存在", 404, "NOT_FOUND")

    now = utcnow()
    result = await db.execute(
        text(
            "INSERT INTO `growth_conflict_declarations` "
            "(`requestId`, `reviewerCid`, `subjectCid`, `relation`, `note`, `createdAt`) "
            "VALUES (:requestId, :reviewerCid, :subjectCid, :relation, :note, :now)"
        ),
        {
            "requestId": request_id,
            "reviewerCid": reviewer_cid[:24],
            "subjectCid": subject_cid,
            "relation": relation,
            "note": note,
            "now": now,
        },
    )
    await db.commit()
    conflict_id = int(result.lastrowid or 0)
    conflict = {
        "id": conflict_id,
        "requestId": request_id,
        "reviewerCid": reviewer_cid,
        "subjectCid": subject_cid,
        "relation": relation,
        "note": note,
        "createdAt": js_iso(now),
    }
    await audit_write(
        db,
        "governance.conflict.create",
        f"声明回避关系：审核人 {reviewer_cid} ↔ 对象 {subject_cid}（{relation}）"
        + (f"，请求 #{request_id}" if request_id else ""),
        reviewer_cid,
        target_type="governance_request",
        target_id=str(request_id or ""),
    )
    return conflict


async def list_conflicts(
    db: AsyncSession, request_id: Optional[int] = None, limit: int = 200
) -> list[dict[str, Any]]:
    lim = _clamp(limit, 1, 500, 200)
    params: dict[str, Any] = {"lim": lim}
    where = "1 = 1"
    if request_id is not None:
        where = "(`requestId` = :rid OR `requestId` IS NULL)"
        params["rid"] = int(request_id)
    rows = (
        await db.execute(
            text(
                f"SELECT {_CONFLICT_COLS} FROM `growth_conflict_declarations` WHERE {where} "
                "ORDER BY `id` DESC LIMIT :lim"
            ),
            params,
        )
    ).all()
    return [conflict_from_row(row) for row in rows]


__all__ = [
    "CONFLICTS_DDL",
    "DEFAULT_REQUIRED_APPROVALS",
    "GovernanceError",
    "MAX_AMOUNT",
    "MIN_REQUIRED_APPROVALS",
    "REQUESTS_DDL",
    "REQUEST_STATUSES",
    "SUPPORTED_KINDS",
    "approve_request",
    "conflict_from_row",
    "create_conflict",
    "create_request",
    "default_executor",
    "effective_required_approvals",
    "ensure_schema",
    "evaluate_approval",
    "evaluate_rejection",
    "execute_request",
    "get_request_by_id",
    "get_request_for_user",
    "is_conflicted",
    "is_self_target",
    "list_conflicts",
    "list_requests",
    "parse_iso_datetime",
    "reject_request",
    "request_from_row",
    "result_update_for",
    "safe_error_summary",
    "target_subject",
    "validate_governance_payload",
    "validate_reject_note",
    "validate_request_input",
]
