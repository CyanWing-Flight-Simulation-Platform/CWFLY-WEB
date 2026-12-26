"""I 模块单测：payload 校验 / 审批规则 / 回避冲突 / 执行器 / 安全错误摘要。

全部无 DB、无网络；执行路径用注入 executor 或 monkeypatch 实际函数验证签名。
"""
from __future__ import annotations

import asyncio
import json

import pytest

from app.services import governance_service as gsvc

KINDS = ("qualification.grant", "qualification.revoke", "points.adjust")


def _req(**overrides):
    base = {
        "id": 10,
        "kind": "points.adjust",
        "title": "调整积分",
        "detail": "补偿活动积分",
        "targetType": "user",
        "targetId": "target-2",
        "payload": {"cid": "target-2", "amount": 100, "reason": "补偿", "refType": "governance"},
        "requestedBy": "requester-1",
        "status": "pending",
        "requiredApprovals": 2,
        "approvals": [],
        "decisionNote": "",
        "result": None,
    }
    base.update(overrides)
    return base


def _approval(reviewer: str, **extra):
    entry = {"reviewerCid": reviewer, "note": "", "at": "2026-12-26T05:00:00.000Z"}
    entry.update(extra)
    return entry


# --------------------------------------------------------------------------- #
# payload / 请求校验
# --------------------------------------------------------------------------- #
def test_validate_grant_payload_normalizes():
    out = gsvc.validate_governance_payload(
        "qualification.grant",
        {
            "cid": " 1001 ",
            "qualification": "atc.seat.TWR",
            "scope": " ZSPD ",
            "evidence": " 考核通过 ",
            "expiresAt": "2027-01-01T00:00:00Z",
            "ignored": "x",
        },
    )
    assert out == {
        "cid": "1001",
        "qualification": "atc.seat.TWR",
        "scope": "ZSPD",
        "evidence": "考核通过",
        "expiresAt": "2027-01-01T00:00:00Z",
    }
    minimal = gsvc.validate_governance_payload(
        "qualification.grant", {"cid": "1001", "qualification": "pilot.basic"}
    )
    assert minimal == {
        "cid": "1001",
        "qualification": "pilot.basic",
        "scope": "",
        "evidence": "",
        "expiresAt": None,
    }


def test_validate_revoke_payload_scope_semantics():
    out = gsvc.validate_governance_payload(
        "qualification.revoke",
        {"cid": "1001", "qualification": "atc.seat.TWR", "reason": "复核撤销"},
    )
    assert out["scope"] is None  # 未指定 scope = 撤销该资格全部 scope
    assert out["reason"] == "复核撤销"
    exact = gsvc.validate_governance_payload(
        "qualification.revoke",
        {"cid": "1001", "qualification": "atc.seat.TWR", "scope": "", "reason": "r"},
    )
    assert exact["scope"] == ""
    scoped = gsvc.validate_governance_payload(
        "qualification.revoke",
        {"cid": "1001", "qualification": "atc.seat.TWR", "scope": "ZSPD", "reason": "r"},
    )
    assert scoped["scope"] == "ZSPD"


def test_validate_points_payload_bounds():
    out = gsvc.validate_governance_payload(
        "points.adjust", {"cid": "1001", "amount": 50, "reason": "奖励", "refType": "ignored"}
    )
    assert out == {"cid": "1001", "amount": 50, "reason": "奖励", "refType": "governance"}
    assert gsvc.validate_governance_payload(
        "points.adjust", {"cid": "1001", "amount": -100000, "reason": "扣减"}
    )["amount"] == -100000
    assert gsvc.validate_governance_payload(
        "points.adjust", {"cid": "1001", "amount": 100000, "reason": "奖励"}
    )["amount"] == 100000
    assert gsvc.validate_governance_payload(
        "points.adjust", {"cid": "1001", "amount": "50", "reason": "奖励"}
    )["amount"] == 50
    assert gsvc.validate_governance_payload(
        "points.adjust", {"cid": "1001", "amount": -7, "reason": "扣减"}
    )["amount"] == -7


@pytest.mark.parametrize(
    "amount",
    [0, 100001, -100001, True, False, None, 1.5, 100.0, "1.5", "abc", "", [100], {"v": 1}],
)
def test_validate_points_payload_rejects_bad_amount(amount):
    with pytest.raises(gsvc.GovernanceError) as excinfo:
        gsvc.validate_governance_payload(
            "points.adjust", {"cid": "1001", "amount": amount, "reason": "x"}
        )
    assert excinfo.value.status_code == 400


@pytest.mark.parametrize(
    "payload",
    [
        {"cid": "1001", "amount": 10, "reason": ""},
        {"cid": "1001", "amount": 10, "reason": "   "},
        {"cid": "1001", "amount": 10},
        {"cid": "", "amount": 10, "reason": "x"},
        {"amount": 10, "reason": "x"},
        {"cid": "bad cid!", "amount": 10, "reason": "x"},
        {"cid": "c" * 25, "amount": 10, "reason": "x"},
        {"cid": "1001", "amount": 10, "reason": "r" * 501},
        "not-a-dict",
        None,
        [],
    ],
)
def test_validate_points_payload_rejects_bad_shape(payload):
    with pytest.raises(gsvc.GovernanceError) as excinfo:
        gsvc.validate_governance_payload("points.adjust", payload)
    assert excinfo.value.status_code == 400


@pytest.mark.parametrize(
    "payload",
    [
        {"cid": "1001", "qualification": "not.a.real.qual"},
        {"cid": "1001", "qualification": ""},
        {"cid": "", "qualification": "pilot.basic"},
        {"qualification": "pilot.basic"},
        {"cid": "1001", "qualification": "pilot.basic", "scope": "s" * 65},
        {"cid": "1001", "qualification": "pilot.basic", "evidence": "e" * 513},
        {"cid": "1001", "qualification": "pilot.basic", "expiresAt": "not-a-date"},
        {"cid": "1001", "qualification": "pilot.basic", "expiresAt": 12345},
        {"cid": "1001", "qualification": "pilot.basic", "scope": 5},
        "oops",
    ],
)
def test_validate_grant_rejects_invalid(payload):
    with pytest.raises(gsvc.GovernanceError) as excinfo:
        gsvc.validate_governance_payload("qualification.grant", payload)
    assert excinfo.value.status_code == 400


@pytest.mark.parametrize(
    "payload",
    [
        {"cid": "1001", "qualification": "atc.seat.TWR"},  # 缺 reason
        {"cid": "1001", "qualification": "atc.seat.TWR", "reason": ""},
        {"cid": "1001", "qualification": "unknown.qual", "reason": "r"},
        {"cid": "1001", "reason": "r"},
    ],
)
def test_validate_revoke_rejects_invalid(payload):
    with pytest.raises(gsvc.GovernanceError) as excinfo:
        gsvc.validate_governance_payload("qualification.revoke", payload)
    assert excinfo.value.status_code == 400


def test_academy_release_is_rejected_with_clear_message():
    with pytest.raises(gsvc.GovernanceError) as excinfo:
        gsvc.validate_governance_payload(
            "academy.release", {"cid": "1001", "qualification": "atc.seat.GND"}
        )
    assert excinfo.value.status_code == 400
    assert excinfo.value.code == "UNSUPPORTED_KIND"
    assert "academy" in excinfo.value.message.lower()


@pytest.mark.parametrize("kind", ["", "unknown.kind", "qualification.update", "points.set"])
def test_unknown_kind_rejected(kind):
    with pytest.raises(gsvc.GovernanceError) as excinfo:
        gsvc.validate_governance_payload(kind, {"cid": "1001"})
    assert excinfo.value.status_code == 400
    assert excinfo.value.code == "UNSUPPORTED_KIND"


def test_supported_kinds_contract():
    assert set(gsvc.SUPPORTED_KINDS) == set(KINDS)
    assert "academy.release" not in gsvc.SUPPORTED_KINDS


def test_validate_request_input_defaults_and_ignores_tampered_approvals():
    clean = gsvc.validate_request_input(
        {
            "kind": "points.adjust",
            "title": " 调整积分 ",
            "detail": "",
            "reason": " 补偿 ",
            "payload": {"cid": "target-2", "amount": 10, "reason": "补偿"},
            "requiredApprovals": 1,
            "requestedBy": "attacker",
            "status": "executed",
            "approvals": [{"reviewerCid": "fake"}],
        }
    )
    assert clean["kind"] == "points.adjust"
    assert clean["title"] == "调整积分"
    assert clean["detail"] == "补偿"  # detail 为空时回落到 reason
    assert clean["targetType"] == "user"
    assert clean["targetId"] == "target-2"  # 默认取 payload.cid
    assert clean["requiredApprovals"] == 2  # 客户端无法改小 / 伪造
    assert "requestedBy" not in clean and "status" not in clean and "approvals" not in clean


def test_validate_request_input_target_mismatch_and_title_rules():
    base = {
        "kind": "points.adjust",
        "title": "标题",
        "payload": {"cid": "target-2", "amount": 10, "reason": "x"},
    }
    ok = gsvc.validate_request_input({**base, "targetId": "target-2", "targetType": "user"})
    assert ok["targetId"] == "target-2"
    with pytest.raises(gsvc.GovernanceError) as excinfo:
        gsvc.validate_request_input({**base, "targetId": "someone-else"})
    assert excinfo.value.status_code == 400
    for bad_title in ("", "   ", None, "t" * 192, 123):
        with pytest.raises(gsvc.GovernanceError):
            gsvc.validate_request_input({**base, "title": bad_title})
    with pytest.raises(gsvc.GovernanceError):
        gsvc.validate_request_input({**base, "detail": "d" * 4001})


def test_effective_required_approvals_never_below_two():
    assert gsvc.effective_required_approvals(None) == 2
    assert gsvc.effective_required_approvals(0) == 2
    assert gsvc.effective_required_approvals(1) == 2
    assert gsvc.effective_required_approvals(-5) == 2
    assert gsvc.effective_required_approvals("1") == 2
    assert gsvc.effective_required_approvals("bad") == 2
    assert gsvc.effective_required_approvals(2) == 2
    assert gsvc.effective_required_approvals(3) == 3


def test_parse_iso_datetime():
    assert gsvc.parse_iso_datetime("2026-12-26T05:00:00Z") is not None
    assert gsvc.parse_iso_datetime("2026-12-26T13:00:00+08:00") == gsvc.parse_iso_datetime(
        "2026-12-26T05:00:00Z"
    )
    naive = gsvc.parse_iso_datetime("2026-12-26T05:00:00")
    assert naive.tzinfo is None
    assert gsvc.parse_iso_datetime("") is None
    with pytest.raises(ValueError):
        gsvc.parse_iso_datetime("not-a-date")


# --------------------------------------------------------------------------- #
# 审批规则
# --------------------------------------------------------------------------- #
def test_first_approval_allowed_but_not_executed():
    request = _req()
    decision = gsvc.evaluate_approval(request, "reviewer-a", note=" 同意 ")
    assert decision["allowed"] is True
    assert decision["code"] == "OK"
    assert decision["shouldExecute"] is False
    assert decision["approvalCount"] == 1
    assert decision["requiredApprovals"] == 2
    assert [a["reviewerCid"] for a in decision["approvals"]] == ["reviewer-a"]
    assert decision["approvals"][0]["note"] == "同意"
    assert decision["approvals"][0]["at"].endswith("Z")
    # 不修改入参
    assert request["approvals"] == []


def test_second_distinct_approval_reaches_threshold():
    request = _req(approvals=[_approval("reviewer-a")])
    decision = gsvc.evaluate_approval(request, "reviewer-b", note="同意")
    assert decision["allowed"] is True
    assert decision["shouldExecute"] is True
    assert decision["approvalCount"] == 2
    assert [a["reviewerCid"] for a in decision["approvals"]] == ["reviewer-a", "reviewer-b"]
    # 入参 approvals 不被就地修改
    assert len(request["approvals"]) == 1


def test_requester_cannot_approve_own_request():
    request = _req(requestedBy="reviewer-a")
    decision = gsvc.evaluate_approval(request, "reviewer-a")
    assert decision["allowed"] is False
    assert decision["statusCode"] == 403
    assert decision["code"] == "SELF_APPROVAL_FORBIDDEN"
    assert decision["shouldExecute"] is False


def test_self_target_cannot_be_approved_even_by_other_reviewers():
    request = _req(payload={"cid": "reviewer-a", "amount": 10, "reason": "x"})
    decision = gsvc.evaluate_approval(request, "reviewer-a")
    assert decision["allowed"] is False
    assert decision["code"] == "SELF_TARGET_FORBIDDEN"
    assert decision["statusCode"] == 403


def test_self_target_via_target_id_blocked():
    request = _req(payload={"cid": "target-2", "amount": 10, "reason": "x"}, targetId="reviewer-a")
    decision = gsvc.evaluate_approval(request, "reviewer-a")
    assert decision["allowed"] is False
    assert decision["code"] == "SELF_TARGET_FORBIDDEN"


def test_self_target_via_explicit_target_cid():
    decision = gsvc.evaluate_approval(_req(), "reviewer-a", target_cid="reviewer-a")
    assert decision["allowed"] is False
    assert decision["code"] == "SELF_TARGET_FORBIDDEN"


def test_same_reviewer_cannot_approve_twice():
    request = _req(approvals=[_approval("reviewer-a")])
    decision = gsvc.evaluate_approval(request, "reviewer-a")
    assert decision["allowed"] is False
    assert decision["statusCode"] == 409
    assert decision["code"] == "ALREADY_APPROVED"


@pytest.mark.parametrize("status", ["approved", "rejected", "executed", "failed"])
def test_non_pending_request_cannot_be_approved(status):
    decision = gsvc.evaluate_approval(_req(status=status), "reviewer-b")
    assert decision["allowed"] is False
    assert decision["statusCode"] == 409
    assert decision["code"] == "REQUEST_NOT_PENDING"


def test_required_approvals_cannot_be_shrunk_by_tampering():
    first = gsvc.evaluate_approval(_req(requiredApprovals=1), "reviewer-a")
    assert first["allowed"] is True
    assert first["requiredApprovals"] == 2
    assert first["shouldExecute"] is False
    second = gsvc.evaluate_approval(
        _req(requiredApprovals=1, approvals=[_approval("reviewer-a")]), "reviewer-b"
    )
    assert second["shouldExecute"] is True
    assert second["requiredApprovals"] == 2
    # 完全没有 requiredApprovals 字段也按 2
    no_field = _req()
    no_field.pop("requiredApprovals")
    assert gsvc.evaluate_approval(no_field, "reviewer-a")["requiredApprovals"] == 2


def test_required_approvals_can_be_higher_than_two():
    request = _req(requiredApprovals=3)
    d1 = gsvc.evaluate_approval(request, "reviewer-a")
    assert d1["allowed"] and not d1["shouldExecute"]
    d2 = gsvc.evaluate_approval(_req(requiredApprovals=3, approvals=d1["approvals"]), "reviewer-b")
    assert d2["allowed"] and not d2["shouldExecute"]
    d3 = gsvc.evaluate_approval(_req(requiredApprovals=3, approvals=d2["approvals"]), "reviewer-c")
    assert d3["allowed"] and d3["shouldExecute"]
    assert d3["approvalCount"] == 3


def test_conflict_blocks_approval_and_rejection():
    conflicts = [
        {
            "id": 1,
            "requestId": 10,
            "reviewerCid": "reviewer-a",
            "subjectCid": "target-2",
            "relation": "mentor",
            "note": "带教关系",
        }
    ]
    blocked = gsvc.evaluate_approval(_req(), "reviewer-a", conflicts=conflicts)
    assert blocked["allowed"] is False
    assert blocked["statusCode"] == 403
    assert blocked["code"] == "CONFLICT_OF_INTEREST"
    blocked_reject = gsvc.evaluate_rejection(
        _req(), "reviewer-a", note="x", conflicts=conflicts
    )
    assert blocked_reject["allowed"] is False
    assert blocked_reject["code"] == "CONFLICT_OF_INTEREST"


def test_conflict_scoping_rules():
    request = _req(id=10)
    other_reviewer = [
        {"requestId": 10, "reviewerCid": "reviewer-b", "subjectCid": "target-2"}
    ]
    other_subject = [
        {"requestId": 10, "reviewerCid": "reviewer-a", "subjectCid": "someone-else"}
    ]
    other_request = [
        {"requestId": 11, "reviewerCid": "reviewer-a", "subjectCid": "target-2"}
    ]
    global_conflict = [{"requestId": None, "reviewerCid": "reviewer-a", "subjectCid": "target-2"}]
    assert gsvc.evaluate_approval(request, "reviewer-a", conflicts=other_reviewer)["allowed"] is True
    assert gsvc.evaluate_approval(request, "reviewer-a", conflicts=other_subject)["allowed"] is True
    assert gsvc.evaluate_approval(request, "reviewer-a", conflicts=other_request)["allowed"] is True
    assert gsvc.evaluate_approval(request, "reviewer-a", conflicts=global_conflict)["allowed"] is False
    assert gsvc.is_conflicted(global_conflict, "reviewer-a", "target-2", 10) is True
    assert gsvc.is_conflicted(global_conflict, "reviewer-a", "target-2", 999) is True
    assert gsvc.is_conflicted(other_request, "reviewer-a", "target-2", 10) is False
    assert gsvc.is_conflicted(other_request, "reviewer-a", "target-2", 11) is True
    assert gsvc.is_conflicted([], "reviewer-a", "target-2", 10) is False
    assert gsvc.is_conflicted(other_reviewer, "reviewer-a", "target-2", 10) is False


def test_self_target_helpers():
    request = _req(payload={"cid": "target-2"}, targetId="target-2")
    assert gsvc.target_subject(request) == "target-2"
    assert gsvc.is_self_target(request, "target-2") is True
    assert gsvc.is_self_target(request, "reviewer-a") is False
    assert gsvc.target_subject(_req(payload={}, targetId="t9")) == "t9"
    assert gsvc.target_subject(_req(payload={}, targetId="")) == ""


def test_rejection_rules():
    request = _req(requestedBy="requester-1")
    ok = gsvc.evaluate_rejection(request, "reviewer-a", note="理由")
    assert ok["allowed"] is True and ok["shouldExecute"] is False
    own = gsvc.evaluate_rejection(request, "requester-1", note="理由")
    assert own["allowed"] is False and own["code"] == "SELF_APPROVAL_FORBIDDEN"
    done = gsvc.evaluate_rejection(_req(status="executed"), "reviewer-a", note="x")
    assert done["allowed"] is False and done["code"] == "REQUEST_NOT_PENDING"
    with pytest.raises(gsvc.GovernanceError) as excinfo:
        gsvc.validate_reject_note("   ")
    assert excinfo.value.status_code == 400
    with pytest.raises(gsvc.GovernanceError):
        gsvc.validate_reject_note(None)
    assert gsvc.validate_reject_note(" 同意驳回 ") == "同意驳回"


# --------------------------------------------------------------------------- #
# 执行器（注入 / monkeypatch，不连 DB）
# --------------------------------------------------------------------------- #
def test_execute_request_success_with_injected_executor():
    captured = {}

    async def executor(db, request, operator):
        captured.update({"db": db, "id": request["id"], "operator": operator})
        return {"done": True}

    outcome = asyncio.run(
        gsvc.execute_request(None, _req(id=77), executor=executor, operator="reviewer-b")
    )
    assert outcome == {"ok": True, "result": {"done": True}}
    assert captured == {"db": None, "id": 77, "operator": "reviewer-b"}


def test_execute_request_supports_sync_executor():
    outcome = asyncio.run(
        gsvc.execute_request(None, _req(), executor=lambda db, request, operator: "ok")
    )
    assert outcome == {"ok": True, "result": "ok"}


def test_execute_request_failure_is_safe_and_does_not_raise():
    def executor(db, request, operator):
        raise RuntimeError("boom\nTraceback (most recent call last):\n  File x")

    outcome = asyncio.run(gsvc.execute_request(None, _req(), executor=executor, operator="r"))
    assert outcome["ok"] is False
    assert "RuntimeError" in outcome["error"]
    assert "boom" in outcome["error"]
    assert "Traceback" not in outcome["error"]
    assert "\n" not in outcome["error"]
    assert "result" not in outcome


def test_result_update_for_executed_and_failed():
    status, payload = gsvc.result_update_for({"ok": True, "result": {"x": 1}}, "reviewer-b")
    assert status == "executed"
    parsed = json.loads(payload)
    assert parsed["ok"] is True and parsed["result"] == {"x": 1} and parsed["approver"] == "reviewer-b"

    status, payload = gsvc.result_update_for(
        {"ok": False, "error": "RuntimeError: boom"}, "reviewer-b"
    )
    assert status == "failed"
    parsed = json.loads(payload)
    assert parsed["ok"] is False and parsed["error"] == "RuntimeError: boom"
    assert "Traceback" not in payload


def test_safe_error_summary():
    summary = gsvc.safe_error_summary(ValueError("line1\nline2"))
    assert summary == "ValueError: line1 line2"
    long = gsvc.safe_error_summary(RuntimeError("x" * 500))
    assert len(long) < 230 and long.startswith("RuntimeError: ") and long.endswith("…")
    assert gsvc.safe_error_summary(KeyError()) .startswith("KeyError")
    assert "\n" not in gsvc.safe_error_summary(RuntimeError("a\nb"))


def test_default_executor_grant_signature(monkeypatch):
    from app.services import access_engine as ae

    calls = {}

    async def fake_grant(db, cid, qualification, scope="", evidence="", granted_by="", expires_at=None):
        calls.update(
            {
                "db": db,
                "cid": cid,
                "qualification": qualification,
                "scope": scope,
                "evidence": evidence,
                "granted_by": granted_by,
                "expires_at": expires_at,
            }
        )
        return {"cid": cid, "qualification": qualification, "status": "active"}

    monkeypatch.setattr(ae, "grant_qualification", fake_grant)
    request = _req(
        id=42,
        kind="qualification.grant",
        payload={
            "cid": "1001",
            "qualification": "atc.seat.TWR",
            "scope": "ZSPD",
            "evidence": "考核通过",
            "expiresAt": "2027-01-01T00:00:00Z",
            "refType": None,
        },
    )
    result = asyncio.run(gsvc.default_executor(None, request, "reviewer-b"))
    assert result["kind"] == "qualification.grant"
    assert calls["cid"] == "1001" and calls["qualification"] == "atc.seat.TWR"
    assert calls["scope"] == "ZSPD" and calls["evidence"] == "考核通过"
    assert calls["granted_by"] == "reviewer-b"
    assert calls["expires_at"] == "2027-01-01T00:00:00Z"

    # 无 evidence 时回退为 governance:<id>
    calls.clear()
    minimal = _req(
        id=43,
        kind="qualification.grant",
        payload={"cid": "1002", "qualification": "pilot.basic", "scope": "", "evidence": ""},
    )
    asyncio.run(gsvc.default_executor(None, minimal, "reviewer-c"))
    assert calls["evidence"] == "governance:43"
    assert calls["granted_by"] == "reviewer-c"


def test_default_executor_revoke_signature(monkeypatch):
    from app.services import access_engine as ae

    calls = {}

    async def fake_revoke(db, cid, qualification, scope=None, reason=""):
        calls.update({"cid": cid, "qualification": qualification, "scope": scope, "reason": reason})
        return {"revoked": 1}

    monkeypatch.setattr(ae, "revoke_qualification", fake_revoke)
    request = _req(
        id=44,
        kind="qualification.revoke",
        payload={"cid": "1001", "qualification": "atc.seat.TWR", "scope": None, "reason": "复核撤销"},
    )
    result = asyncio.run(gsvc.default_executor(None, request, "reviewer-b"))
    assert result["kind"] == "qualification.revoke"
    assert calls == {
        "cid": "1001",
        "qualification": "atc.seat.TWR",
        "scope": None,
        "reason": "复核撤销",
    }


def test_default_executor_points_adjust_signature(monkeypatch):
    from app.services import community_points

    calls = {}

    async def fake_adjust(db, cid, amount, reason, operator, ref_type="governance", ref_id=""):
        calls.update(
            {
                "cid": cid,
                "amount": amount,
                "reason": reason,
                "operator": operator,
                "ref_type": ref_type,
                "ref_id": ref_id,
            }
        )
        return {"cid": cid, "amount": amount, "balance": 123}

    monkeypatch.setattr(community_points, "adjust_points", fake_adjust, raising=False)
    request = _req(id=55, kind="points.adjust", payload={"cid": "2002", "amount": -30, "reason": "扣减"})
    result = asyncio.run(gsvc.default_executor(None, request, "reviewer-b"))
    assert result["kind"] == "points.adjust"
    assert result["result"]["balance"] == 123
    assert calls == {
        "cid": "2002",
        "amount": -30,
        "reason": "扣减",
        "operator": "reviewer-b",
        "ref_type": "governance",
        "ref_id": "55",
    }


def test_default_executor_points_adjust_missing_is_safe_failure(monkeypatch):
    from app.services import community_points

    monkeypatch.delattr(community_points, "adjust_points", raising=False)
    request = _req(id=56, kind="points.adjust")
    outcome = asyncio.run(gsvc.execute_request(None, request, operator="reviewer-b"))
    assert outcome["ok"] is False
    assert "adjust_points" in outcome["error"]
    assert "Traceback" not in outcome["error"]


def test_default_executor_unknown_kind_raises():
    with pytest.raises(ValueError):
        asyncio.run(gsvc.default_executor(None, _req(kind="academy.release"), "r"))


# --------------------------------------------------------------------------- #
# 行 → 请求对象
# --------------------------------------------------------------------------- #
def _row(**overrides):
    row = {
        "id": 9,
        "kind": "qualification.grant",
        "title": "授予资格",
        "detail": "说明",
        "targetType": "user",
        "targetId": "1001",
        "payloadJson": json.dumps({"cid": "1001", "qualification": "pilot.basic"}),
        "requestedBy": "requester-1",
        "status": "pending",
        "requiredApprovals": 2,
        "approvalsJson": json.dumps([_approval("reviewer-a", note="同意")]),
        "decisionNote": "",
        "resultJson": None,
        "createdAt": None,
        "updatedAt": None,
        "executedAt": None,
    }
    row.update(overrides)
    return row


def test_request_from_row_parses_json_and_enforces_min_two():
    request = gsvc.request_from_row(_row())
    assert request["id"] == 9
    assert request["payload"] == {"cid": "1001", "qualification": "pilot.basic"}
    assert request["approvals"] == [_approval("reviewer-a", note="同意")]
    assert request["approvalCount"] == 1
    assert request["requiredApprovals"] == 2
    assert request["result"] is None and request["resultJson"] is None
    # DB 中被改成 1 也仍然从 2 起算
    assert gsvc.request_from_row(_row(requiredApprovals=1))["requiredApprovals"] == 2
    assert gsvc.request_from_row(_row(requiredApprovals=3))["requiredApprovals"] == 3


def test_request_from_row_tolerates_corrupt_json():
    request = gsvc.request_from_row(
        _row(payloadJson="{broken", approvalsJson="not-json", resultJson="{bad")
    )
    assert request["payload"] == {}
    assert request["approvals"] == []
    assert request["approvalCount"] == 0
    assert request["result"] is None


def test_request_from_row_parses_result_and_iso_times():
    import datetime as dt

    result = {"ok": False, "error": "RuntimeError: boom"}
    request = gsvc.request_from_row(
        _row(
            status="failed",
            resultJson=json.dumps(result),
            createdAt=dt.datetime(2026, 12, 26, 5, 0, 0),
            updatedAt=dt.datetime(2026, 12, 26, 5, 0, 1),
            executedAt=None,
        )
    )
    assert request["status"] == "failed"
    assert request["result"] == result
    assert request["resultJson"] == json.dumps(result)
    assert request["createdAt"].endswith("Z") and request["updatedAt"].endswith("Z")
    assert request["executedAt"] is None


# --------------------------------------------------------------------------- #
# DDL / 路由定义
# --------------------------------------------------------------------------- #
def test_governance_ddl_complete_and_idempotent():
    requests_ddl = gsvc.REQUESTS_DDL
    assert "CREATE TABLE IF NOT EXISTS `growth_governance_requests`" in requests_ddl
    for column in (
        "id",
        "kind",
        "title",
        "detail",
        "targetType",
        "targetId",
        "payloadJson",
        "requestedBy",
        "status",
        "requiredApprovals",
        "approvalsJson",
        "decisionNote",
        "resultJson",
        "createdAt",
        "updatedAt",
        "executedAt",
    ):
        assert f"`{column}`" in requests_ddl
    assert "`requiredApprovals` INT NOT NULL DEFAULT 2" in requests_ddl

    conflicts_ddl = gsvc.CONFLICTS_DDL
    assert "CREATE TABLE IF NOT EXISTS `growth_conflict_declarations`" in conflicts_ddl
    for column in (
        "id",
        "requestId",
        "reviewerCid",
        "subjectCid",
        "relation",
        "note",
        "createdAt",
    ):
        assert f"`{column}`" in conflicts_ddl
    import inspect

    assert inspect.iscoroutinefunction(gsvc.ensure_schema)
    assert list(inspect.signature(gsvc.ensure_schema).parameters) == ["db"]


def test_governance_routes_registered():
    from app.routers import governance

    assert governance.router.prefix == "/governance"
    routes = {(method, route.path) for route in governance.router.routes for method in route.methods}
    for method, path in (
        ("POST", "/governance/requests"),
        ("GET", "/governance/requests"),
        ("GET", "/governance/requests/{request_id}"),
        ("POST", "/governance/requests/{request_id}/approve"),
        ("POST", "/governance/requests/{request_id}/reject"),
        ("POST", "/governance/conflicts"),
        ("GET", "/governance/conflicts"),
    ):
        assert (method, path) in routes, f"缺少路由 {method} {path}"


# --------------------------------------------------------------------------- #
# 服务编排（内存 Fake DB，不连真实数据库 / 不联网）
# --------------------------------------------------------------------------- #
class _FakeRow:
    def __init__(self, mapping):
        self._mapping = dict(mapping)


class _FakeResult:
    def __init__(self, rows=None, rowcount=0, lastrowid=0):
        self._rows = [_FakeRow(row) for row in (rows or [])]
        self.rowcount = rowcount
        self.lastrowid = lastrowid

    def first(self):
        return self._rows[0] if self._rows else None

    def all(self):
        return list(self._rows)


class FakeGovernanceDB:
    """只实现 governance_service / audit_log 实际用到的 SQL，用于验证状态机与审计。"""

    def __init__(self):
        import datetime as _dt

        self.now = _dt.datetime(2026, 12, 26, 6, 0, 0)
        self.requests = {}
        self.conflicts = []
        self.audits = []
        self._seq_req = 0
        self._seq_conflict = 0
        self.commits = 0

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        return None

    def _match(self, sql, params):
        rows = list(self.requests.values())
        if "`status` = :status" in sql:
            rows = [row for row in rows if row["status"] == params["status"]]
        if "`requestedBy` = :me" in sql:
            rows = [row for row in rows if row["requestedBy"] == params["me"]]
        return rows

    async def execute(self, stmt, params=None):
        p = dict(params or {})
        sql = " ".join(str(stmt).split())

        if sql.startswith("INSERT INTO `growth_governance_requests`"):
            self._seq_req += 1
            rid = self._seq_req
            self.requests[rid] = {
                "id": rid,
                "kind": p["kind"],
                "title": p["title"],
                "detail": p["detail"],
                "targetType": p["targetType"],
                "targetId": p["targetId"],
                "payloadJson": p["payloadJson"],
                "requestedBy": p["requestedBy"],
                "status": "pending",
                "requiredApprovals": int(p["requiredApprovals"]),
                "approvalsJson": "[]",
                "decisionNote": "",
                "resultJson": None,
                "createdAt": p["now"],
                "updatedAt": p["now"],
                "executedAt": None,
            }
            return _FakeResult(rowcount=1, lastrowid=rid)

        if sql.startswith("INSERT INTO `growth_conflict_declarations`"):
            self._seq_conflict += 1
            cid = self._seq_conflict
            self.conflicts.append(
                {
                    "id": cid,
                    "requestId": p["requestId"],
                    "reviewerCid": p["reviewerCid"],
                    "subjectCid": p["subjectCid"],
                    "relation": p["relation"],
                    "note": p["note"],
                    "createdAt": p["now"],
                }
            )
            return _FakeResult(rowcount=1, lastrowid=cid)

        if sql.startswith("INSERT INTO `AuditLog`"):
            self.audits.append(
                {
                    "action": p.get("action"),
                    "detail": p.get("detail"),
                    "operator": p.get("uid"),
                    "targetType": p.get("targetType"),
                    "targetId": p.get("targetId"),
                }
            )
            return _FakeResult(rowcount=1)

        if "SELECT username, rating, permissions, fsdLevel FROM `User`" in sql:
            return _FakeResult(
                [{"username": "tester", "rating": 11, "permissions": "user", "fsdLevel": 2}]
            )

        if "FROM `growth_conflict_declarations`" in sql and sql.startswith("SELECT"):
            rows = list(self.conflicts)
            if "`reviewerCid` = :reviewer" in sql:
                rows = [
                    row
                    for row in rows
                    if row["reviewerCid"] == p["reviewer"]
                    and (row["requestId"] is None or row["requestId"] == int(p["rid"]))
                ]
            elif "`requestId` = :rid OR `requestId` IS NULL" in sql:
                rows = [row for row in rows if row["requestId"] is None or row["requestId"] == int(p["rid"])]
            rows.sort(key=lambda row: row["id"], reverse=True)
            return _FakeResult(rows)

        if sql.startswith("SELECT COUNT(*) AS c FROM `growth_governance_requests`"):
            return _FakeResult([{"c": len(self._match(sql, p))}])

        if sql.startswith("SELECT `id` FROM `growth_governance_requests` WHERE `id` = :id"):
            row = self.requests.get(int(p["id"]))
            return _FakeResult([{"id": row["id"]}] if row else [])

        if sql.startswith("SELECT") and "FROM `growth_governance_requests`" in sql:
            if "WHERE `id` = :id LIMIT 1" in sql:
                row = self.requests.get(int(p["id"]))
                return _FakeResult([dict(row)] if row else [])
            rows = self._match(sql, p)
            rows.sort(key=lambda row: row["id"], reverse=True)
            offset = int(p.get("off") or 0)
            limit = int(p.get("lim") or 50)
            return _FakeResult(rows[offset : offset + limit])

        if sql.startswith("UPDATE `growth_governance_requests`"):
            row = self.requests.get(int(p["id"]))
            if row is None:
                return _FakeResult(rowcount=0)
            if "`status` = 'rejected'" in sql:
                if row["status"] == "pending" and row["approvalsJson"] == p["old"]:
                    row["status"] = "rejected"
                    row["decisionNote"] = p["note"]
                    row["updatedAt"] = p["now"]
                    return _FakeResult(rowcount=1)
                return _FakeResult(rowcount=0)
            if "`status` = 'executed'" in sql:
                if row["status"] == "approved":
                    row["status"] = "executed"
                    row["resultJson"] = p["rj"]
                    row["executedAt"] = p["now"]
                    row["updatedAt"] = p["now"]
                    return _FakeResult(rowcount=1)
                return _FakeResult(rowcount=0)
            if "`status` = 'failed'" in sql:
                if row["status"] == "approved":
                    row["status"] = "failed"
                    row["resultJson"] = p["rj"]
                    row["executedAt"] = None
                    row["updatedAt"] = p["now"]
                    return _FakeResult(rowcount=1)
                return _FakeResult(rowcount=0)
            guard_ok = (
                row["status"] == "pending"
                and row["approvalsJson"] == p["old"]
                and int(row["requiredApprovals"]) == int(p["oldreq"])
            )
            if "`status` = 'approved'" in sql:
                if guard_ok:
                    row["approvalsJson"] = p["ap"]
                    row["status"] = "approved"
                    row["updatedAt"] = p["now"]
                    return _FakeResult(rowcount=1)
                return _FakeResult(rowcount=0)
            if guard_ok:
                row["approvalsJson"] = p["ap"]
                row["updatedAt"] = p["now"]
                return _FakeResult(rowcount=1)
            return _FakeResult(rowcount=0)

        raise AssertionError(f"FakeGovernanceDB 未实现 SQL: {sql}")


def _create_input(**overrides):
    data = {
        "kind": "points.adjust",
        "title": "调整积分",
        "detail": "活动补偿",
        "reason": "补偿",
        "payload": {"cid": "target-2", "amount": -30, "reason": "违规扣减"},
    }
    data.update(overrides)
    return data


def test_flow_requires_two_distinct_approvals_then_executes(monkeypatch):
    db = FakeGovernanceDB()
    calls = []

    async def fake_executor(db_arg, request, operator):
        calls.append({"id": request["id"], "operator": operator, "kind": request["kind"]})
        return {"adjusted": True, "balance": 70}

    async def scenario():
        created = await gsvc.create_request(db, "requester-1", _create_input())
        rid = created["id"]
        assert created["status"] == "pending"
        assert created["requestedBy"] == "requester-1"
        assert created["requiredApprovals"] == 2
        assert created["payload"]["amount"] == -30
        assert created["payload"]["refType"] == "governance"
        assert db.audits[-1]["action"] == "governance.request.create"

        # 申请人自己不能批准
        with pytest.raises(gsvc.GovernanceError) as ei:
            await gsvc.approve_request(db, rid, "requester-1")
        assert ei.value.code == "SELF_APPROVAL_FORBIDDEN"
        assert db.requests[rid]["approvalsJson"] == "[]"

        # 第一位审核人：只记录，不执行
        first = await gsvc.approve_request(db, rid, "reviewer-a", "同意")
        assert first["status"] == "pending"
        assert first["approvalCount"] == 1
        assert [a["reviewerCid"] for a in first["approvals"]] == ["reviewer-a"]
        assert calls == []
        assert db.audits[-1]["action"] == "governance.request.approve"

        # 同一人不能批两次
        with pytest.raises(gsvc.GovernanceError) as ei:
            await gsvc.approve_request(db, rid, "reviewer-a", "再次同意")
        assert ei.value.code == "ALREADY_APPROVED"

        # 第二位不同审核人：达到阈值 → 执行 → executed
        second = await gsvc.approve_request(db, rid, "reviewer-b", "同意", executor=fake_executor)
        assert second["status"] == "executed"
        assert second["approvalCount"] == 2
        assert second["approvals"][-1]["reviewerCid"] == "reviewer-b"
        assert second["result"]["ok"] is True
        assert second["result"]["result"] == {"adjusted": True, "balance": 70}
        assert second["result"]["approver"] == "reviewer-b"
        assert second["executedAt"] is not None
        assert calls == [{"id": rid, "operator": "reviewer-b", "kind": "points.adjust"}]
        assert db.audits[-1]["action"] == "governance.request.executed"
        assert db.requests[rid]["status"] == "executed"

        # 已执行后不能再批准
        with pytest.raises(gsvc.GovernanceError) as ei:
            await gsvc.approve_request(db, rid, "reviewer-c")
        assert ei.value.code == "REQUEST_NOT_PENDING"

    asyncio.run(scenario())


def test_flow_executor_failure_marks_failed_without_stack_leak():
    db = FakeGovernanceDB()

    def boom(db_arg, request, operator):
        raise RuntimeError("boom\nTraceback (most recent call last):\n  File secret.py")

    async def scenario():
        created = await gsvc.create_request(
            db,
            "requester-1",
            _create_input(
                kind="qualification.grant",
                title="授予席位资格",
                payload={"cid": "target-2", "qualification": "atc.seat.TWR", "scope": "ZSPD"},
            ),
        )
        rid = created["id"]
        await gsvc.approve_request(db, rid, "reviewer-a")
        failed = await gsvc.approve_request(db, rid, "reviewer-b", "同意", executor=boom)
        assert failed["status"] == "failed"
        assert failed["approvalCount"] == 2
        assert failed["result"]["ok"] is False
        assert failed["result"]["error"].startswith("RuntimeError: boom")
        assert "Traceback" not in failed["resultJson"]
        assert "File secret.py" not in failed["resultJson"]
        assert failed["executedAt"] is None
        assert db.requests[rid]["status"] == "failed"
        assert db.audits[-1]["action"] == "governance.request.failed"
        # 失败后不可重新批准（需重新发起请求）
        with pytest.raises(gsvc.GovernanceError) as ei:
            await gsvc.approve_request(db, rid, "reviewer-c")
        assert ei.value.code == "REQUEST_NOT_PENDING"
        # 审计里同样不记录堆栈
        failed_audits = [a for a in db.audits if a["action"] == "governance.request.failed"]
        assert len(failed_audits) == 1
        assert "Traceback" not in failed_audits[0]["detail"]

    asyncio.run(scenario())


def test_flow_self_target_request_blocked():
    db = FakeGovernanceDB()

    async def scenario():
        created = await gsvc.create_request(
            db,
            "requester-1",
            _create_input(payload={"cid": "reviewer-a", "amount": 100, "reason": "给自己加分"}),
        )
        with pytest.raises(gsvc.GovernanceError) as ei:
            await gsvc.approve_request(db, created["id"], "reviewer-a")
        assert ei.value.code == "SELF_TARGET_FORBIDDEN"
        assert db.requests[created["id"]]["status"] == "pending"
        assert db.requests[created["id"]]["approvalsJson"] == "[]"
        # 其他审核人（非对象本人、非申请人）仍可正常批准
        ok = await gsvc.approve_request(db, created["id"], "reviewer-b")
        assert ok["status"] == "pending" and ok["approvalCount"] == 1

    asyncio.run(scenario())


def test_flow_conflict_and_conflict_list():
    db = FakeGovernanceDB()

    async def scenario():
        created = await gsvc.create_request(db, "requester-1", _create_input())
        rid = created["id"]

        # 声明针对本请求的回避关系
        conflict = await gsvc.create_conflict(
            db,
            "reviewer-a",
            {"requestId": rid, "subjectCid": "target-2", "relation": "mentor", "note": "带教关系"},
        )
        assert conflict["id"] == 1
        assert conflict["reviewerCid"] == "reviewer-a"
        assert conflict["subjectCid"] == "target-2"
        assert db.audits[-1]["action"] == "governance.conflict.create"

        with pytest.raises(gsvc.GovernanceError) as ei:
            await gsvc.approve_request(db, rid, "reviewer-a", "同意")
        assert ei.value.code == "CONFLICT_OF_INTEREST"
        assert ei.value.status_code == 403
        assert db.requests[rid]["approvalsJson"] == "[]"

        # 无冲突的审核人不受影响
        ok = await gsvc.approve_request(db, rid, "reviewer-b", "同意")
        assert ok["status"] == "pending" and ok["approvalCount"] == 1

        # 全局回避（requestId 省略）适用于任意请求，并出现在该请求的查询结果中
        global_conflict = await gsvc.create_conflict(
            db, "reviewer-c", {"subjectCid": "target-2", "relation": "relative"}
        )
        assert global_conflict["requestId"] is None
        listed = await gsvc.list_conflicts(db, request_id=rid)
        assert {c["reviewerCid"] for c in listed} == {"reviewer-a", "reviewer-c"}

        # 校验
        with pytest.raises(gsvc.GovernanceError) as ei:
            await gsvc.create_conflict(db, "reviewer-a", {"subjectCid": "reviewer-a", "relation": "self"})
        assert ei.value.status_code == 400
        with pytest.raises(gsvc.GovernanceError) as ei:
            await gsvc.create_conflict(
                db, "reviewer-a", {"requestId": 9999, "subjectCid": "target-2", "relation": "x"}
            )
        assert ei.value.status_code == 404
        with pytest.raises(gsvc.GovernanceError):
            await gsvc.create_conflict(db, "reviewer-a", {"subjectCid": "target-2"})

    asyncio.run(scenario())


def test_flow_reject_rules_and_audit():
    db = FakeGovernanceDB()

    async def scenario():
        created = await gsvc.create_request(db, "requester-1", _create_input())
        rid = created["id"]
        with pytest.raises(gsvc.GovernanceError) as ei:
            await gsvc.reject_request(db, rid, "requester-1", "自己拒绝")
        assert ei.value.code == "SELF_APPROVAL_FORBIDDEN"
        with pytest.raises(gsvc.GovernanceError) as ei:
            await gsvc.reject_request(db, rid, "reviewer-a", "   ")
        assert ei.value.status_code == 400
        rejected = await gsvc.reject_request(db, rid, "reviewer-a", "资料不足，请补充")
        assert rejected["status"] == "rejected"
        assert rejected["decisionNote"] == "资料不足，请补充"
        assert db.audits[-1]["action"] == "governance.request.reject"
        with pytest.raises(gsvc.GovernanceError) as ei:
            await gsvc.approve_request(db, rid, "reviewer-b")
        assert ei.value.code == "REQUEST_NOT_PENDING"
        with pytest.raises(gsvc.GovernanceError) as ei:
            await gsvc.reject_request(db, rid, "reviewer-b", "再拒绝")
        assert ei.value.code == "REQUEST_NOT_PENDING"

    asyncio.run(scenario())


def test_flow_tampered_required_approvals_still_needs_two():
    db = FakeGovernanceDB()
    called = []

    async def fake_executor(db_arg, request, operator):
        called.append(request["id"])
        return {"ok": True}

    async def scenario():
        created = await gsvc.create_request(
            db, "requester-1", _create_input(requiredApprovals=1)
        )
        rid = created["id"]
        assert created["requiredApprovals"] == 2
        # 模拟数据库中的阈值被改成 1
        db.requests[rid]["requiredApprovals"] = 1
        first = await gsvc.approve_request(db, rid, "reviewer-a")
        assert first["status"] == "pending"
        assert first["approvalCount"] == 1
        assert called == []
        second = await gsvc.approve_request(db, rid, "reviewer-b", executor=fake_executor)
        assert second["status"] == "executed"
        assert called == [rid]

    asyncio.run(scenario())


def test_flow_list_visibility_and_mine_filter():
    db = FakeGovernanceDB()

    async def scenario():
        own1 = await gsvc.create_request(db, "requester-1", _create_input())
        own2 = await gsvc.create_request(db, "requester-1", _create_input(title="第二个请求"))
        other = await gsvc.create_request(db, "requester-2", _create_input(title="他人的请求"))
        await gsvc.approve_request(db, own1["id"], "reviewer-a")
        await gsvc.reject_request(db, own2["id"], "reviewer-b", "不需要")

        # 非 reviewer：只能看到自己提出的
        res = await gsvc.list_requests(db, current_cid="requester-2", can_review=False)
        assert res["count"] == 1 and res["total"] == 1
        assert [r["id"] for r in res["requests"]] == [other["id"]]

        # reviewer：看全部
        res = await gsvc.list_requests(db, current_cid="reviewer-a", can_review=True)
        assert res["count"] == 3 and res["total"] == 3
        assert {r["id"] for r in res["requests"]} == {own1["id"], own2["id"], other["id"]}

        # mine=1：reviewer 也只看自己的
        res = await gsvc.list_requests(
            db, current_cid="requester-1", can_review=True, mine=True
        )
        assert {r["id"] for r in res["requests"]} == {own1["id"], own2["id"]}

        # status 过滤
        res = await gsvc.list_requests(
            db, current_cid="reviewer-a", can_review=True, status="rejected"
        )
        assert [r["id"] for r in res["requests"]] == [own2["id"]]

        # 分页
        page = await gsvc.list_requests(
            db, current_cid="reviewer-a", can_review=True, limit=1, offset=1
        )
        assert page["count"] == 1 and page["total"] == 3 and page["limit"] == 1
        assert page["requests"][0]["id"] == own2["id"]

        with pytest.raises(gsvc.GovernanceError):
            await gsvc.list_requests(
                db, current_cid="reviewer-a", can_review=True, status="bogus"
            )

        # 详情：非申请人、非 reviewer 看不到
        got = await gsvc.get_request_for_user(db, own1["id"], "requester-1", False)
        assert got is not None and got["id"] == own1["id"]
        with pytest.raises(gsvc.GovernanceError) as ei:
            await gsvc.get_request_for_user(db, own1["id"], "requester-2", False)
        assert ei.value.status_code == 403
        assert await gsvc.get_request_for_user(db, 9999, "requester-2", True) is None

    asyncio.run(scenario())
