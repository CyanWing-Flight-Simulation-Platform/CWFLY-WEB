"""E 模块：ATC 培养学院 MVP + R3 Go/No-Go 硬门禁 单测。

全部为纯单测 / 假对象：不连接数据库、不访问网络。
覆盖：
- 状态机 / 面试动作 / 撤回 / 申请表单校验；
- R3 门禁判定（enabled + 有效教员 + 有效考官 + active 理论题）与公开版脱敏；
- 理论判分（服务端、不下发答案）、尝试次数上限、题目校验、配置校验；
- 预约时段 / 考官回避 / 培训与考核完成权限（reviewer 身份规则）；
- 双人放行审批计数与资格校验；
- gate_status 真实查询 growth_qualifications（假 DB 验证 SQL）与 ensure_schema 幂等性/不 seed；
- router 层 gate 未开放时 403 + ACADEMY_NOT_OPEN + reasons、公开状态脱敏、能力依赖。
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
from types import SimpleNamespace
from typing import Any

import pytest

from app.deps import CurrentUser
from app.routers import academy as academy_router
from app.services import academy_service as ac


# ---------------------------------------------------------------------------
# 假对象
# ---------------------------------------------------------------------------
class _Result:
    def __init__(self, rows: list[dict[str, Any]] | None = None) -> None:
        self._rows = list(rows or [])

    def first(self) -> Any:
        return _Row(self._rows[0]) if self._rows else None

    def all(self) -> list[Any]:
        return [_Row(r) for r in self._rows]


class _Row:
    def __init__(self, data: dict[str, Any]) -> None:
        self._mapping = dict(data)


class _FakeDB:
    """记录 execute 的 SQL / 参数；不需要 commit 返回。"""

    def __init__(self) -> None:
        self.executed: list[tuple[str, Any]] = []
        self.commits = 0
        self.rollbacks = 0

    async def execute(self, stmt: Any, params: Any = None) -> _Result:
        self.executed.append((str(stmt), dict(params or {})))
        return _Result()

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1


class _FakeRequest:
    def __init__(self, body: Any = None) -> None:
        self._body = {} if body is None else body

    async def json(self) -> Any:
        return self._body


def _body(resp: Any) -> dict[str, Any]:
    return json.loads(resp.body.decode("utf-8"))


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


NOW = dt.datetime(2027, 1, 10, 12, 0, 0)


def _q(qid: int, correct: int, options: list[str] | None = None) -> dict[str, Any]:
    return {
        "id": qid,
        "prompt": f"理论题 {qid}",
        "options": options or ["A", "B", "C", "D"],
        "correctIndex": correct,
        "explanation": f"解析 {qid}",
    }


# ===========================================================================
# 1. 状态机 / 面试 / 撤回
# ===========================================================================
HAPPY_CHAIN = [
    "applied",
    "interview_scheduled",
    "interview_passed",
    "exam_passed",
    "sim_training",
    "sim_exam_passed",
    "final_review",
    "released",
]


def test_full_happy_path_transitions_are_allowed() -> None:
    for current, target in zip(HAPPY_CHAIN, HAPPY_CHAIN[1:]):
        assert ac.can_transition(current, target), f"{current} -> {target}"
    assert ac.next_statuses("released") == ()


def test_state_machine_rejects_skips_and_terminal() -> None:
    assert not ac.can_transition("applied", "exam_passed")
    assert not ac.can_transition("applied", "sim_training")
    assert not ac.can_transition("interview_passed", "exam_passed") is False  # 正向允许
    assert not ac.can_transition("interview_passed", "sim_training")
    assert not ac.can_transition("exam_passed", "sim_exam_passed")
    assert not ac.can_transition("sim_training", "final_review")
    assert not ac.can_transition("final_review", "sim_exam_passed")
    for terminal in ("released", "rejected", "withdrawn"):
        assert ac.next_statuses(terminal) == ()
        for target in ac.STATUSES:
            assert not ac.can_transition(terminal, target)
    assert not ac.can_transition("unknown", "applied")
    # 已安排面试可改约（同状态）
    assert ac.can_transition("interview_scheduled", "interview_scheduled")


def test_rejected_and_withdrawn_allowed_from_every_active_stage() -> None:
    for status in ac.ACTIVE_APPLICATION_STATUSES:
        assert ac.can_transition(status, "rejected"), status
        assert ac.can_transition(status, "withdrawn"), status
        assert ac.can_withdraw(status) is True, status
    for terminal in ac.TERMINAL_STATUSES:
        assert ac.can_withdraw(terminal) is False, terminal
    assert "released" not in ac.ACTIVE_APPLICATION_STATUSES


def test_interview_action_rules() -> None:
    at = dt.datetime(2027, 1, 11, 9, 0, 0)
    # scheduled 必须带 at
    ok, _, reason = ac.interview_action("applied", "scheduled", None)
    assert not ok and "at" in reason
    ok, target, _ = ac.interview_action("applied", "scheduled", at)
    assert ok and target == "interview_scheduled"
    # 改约
    ok, target, _ = ac.interview_action("interview_scheduled", "scheduled", at)
    assert ok and target == "interview_scheduled"
    # 其他阶段不能安排面试
    assert not ac.interview_action("exam_passed", "scheduled", at)[0]
    # 直接通过（applied）或面试后通过
    assert ac.interview_action("applied", "passed")[1] == "interview_passed"
    assert ac.interview_action("interview_scheduled", "passed")[1] == "interview_passed"
    assert not ac.interview_action("exam_passed", "passed")[0]
    assert not ac.interview_action("interview_passed", "passed")[0]
    # rejected 任意非终态
    for status in ac.ACTIVE_APPLICATION_STATUSES:
        assert ac.interview_action(status, "rejected")[1] == "rejected"
    for terminal in ac.TERMINAL_STATUSES:
        assert not ac.interview_action(terminal, "rejected")[0]
    # no_show 仅 interview_scheduled，且状态保持
    ok, target, _ = ac.interview_action("interview_scheduled", "no_show")
    assert ok and target == "interview_scheduled"
    assert not ac.interview_action("applied", "no_show")[0]
    # 非法结果
    assert not ac.interview_action("applied", "hired")[0]


def test_validate_application_payload() -> None:
    form, errors = ac.validate_application_payload(
        {"targetPosition": "twr", "motivation": " 想学管制 ", "experience": "飞过"}
    )
    assert not errors and form is not None
    assert form["targetPosition"] == "TWR"
    assert form["motivation"] == "想学管制"
    assert form["experience"] == "飞过"

    # experience 可省略
    form2, errors2 = ac.validate_application_payload(
        {"targetPosition": "GND", "motivation": "想学"}
    )
    assert not errors2 and form2 is not None and form2["experience"] == ""

    for bad in (
        {"targetPosition": "XYZ", "motivation": "x"},
        {"targetPosition": "TWR", "motivation": "   "},
        {"targetPosition": "TWR"},
        {"targetPosition": "TWR", "motivation": "x" * (ac.TEXT_MAX + 1)},
        {"targetPosition": "TWR", "motivation": "x", "experience": "y" * (ac.TEXT_MAX + 1)},
    ):
        form, errors = ac.validate_application_payload(bad)
        assert form is None and errors
    assert ac.validate_application_payload("not-a-dict")[0] is None


# ===========================================================================
# 2. R3 门禁判定 / 公开脱敏
# ===========================================================================
OPEN_SETTINGS = {**ac.DEFAULT_SETTINGS, "enabled": True}


def test_gate_open_only_when_all_four_conditions_met() -> None:
    ev = ac.evaluate_gate(OPEN_SETTINGS, 1, 1, 5)
    assert ev["open"] is True
    assert ev["reasons"] == []
    assert ev["minTheoryQuestions"] == 5

    # 任一条件缺失即不开放
    cases = [
        ({"enabled": False}, 1, 1, 5, "启用"),
        (OPEN_SETTINGS, 0, 1, 5, "atc.instructor"),
        (OPEN_SETTINGS, 1, 0, 5, "atc.examiner"),
        (OPEN_SETTINGS, 1, 1, 4, "理论题不足"),
        (OPEN_SETTINGS, 1, 1, 0, "理论题不足"),
    ]
    for settings, ins, exa, qcount, keyword in cases:
        result = ac.evaluate_gate(settings, ins, exa, qcount)
        assert result["open"] is False
        assert any(keyword in reason for reason in result["reasons"]), result


def test_gate_reports_all_missing_reasons_and_never_zero_questions() -> None:
    ev = ac.evaluate_gate(ac.DEFAULT_SETTINGS, 0, 0, 0)
    assert ev["open"] is False
    assert len(ev["reasons"]) == 4
    # 即使管理员把 minTheoryQuestions 设为 0，硬门禁也至少需要 1 题
    ev2 = ac.evaluate_gate({**OPEN_SETTINGS, "minTheoryQuestions": 0}, 1, 1, 0)
    assert ev2["open"] is False and ev2["minTheoryQuestions"] == 1


def test_gate_min_questions_setting_is_respected() -> None:
    settings = {**OPEN_SETTINGS, "minTheoryQuestions": 8}
    assert ac.evaluate_gate(settings, 1, 1, 7)["open"] is False
    assert ac.evaluate_gate(settings, 1, 1, 8)["open"] is True


def test_public_gate_status_strips_identities() -> None:
    gate = {
        "open": False,
        "reasons": ["缺少有效的 atc.instructor 教员资格（至少 1 名）"],
        "instructors": [
            {"cid": "secret-instructor", "qualification": "atc.instructor", "scope": "", "expiresAt": None}
        ],
        "examiners": [
            {"cid": "secret-examiner", "qualification": "atc.examiner", "scope": "", "expiresAt": None}
        ],
        "instructorCount": 1,
        "examinerCount": 1,
        "theoryQuestionCount": 2,
        "minTheoryQuestions": 5,
        "settings": {**OPEN_SETTINGS, "updatedBy": "secret-admin", "updatedAt": "2027-01-01T00:00:00.000Z"},
    }
    pub = ac.public_gate_status(gate)
    assert pub["open"] is False
    assert pub["instructorCount"] == 1 and pub["examinerCount"] == 1
    assert pub["theoryQuestionCount"] == 2 and pub["minTheoryQuestions"] == 5
    assert "instructors" not in pub and "examiners" not in pub
    assert "updatedBy" not in pub["settings"] and "updatedAt" not in pub["settings"]
    blob = json.dumps(pub, ensure_ascii=False)
    assert "secret-instructor" not in blob
    assert "secret-examiner" not in blob
    assert "secret-admin" not in blob


# ===========================================================================
# 3. 配置 / 题目校验
# ===========================================================================
def test_validate_settings_patch_partial_and_bounds() -> None:
    existing = {**ac.DEFAULT_SETTINGS, "enabled": True, "passScore": 80}
    merged, errors = ac.validate_settings_patch(existing, {"passScore": 70})
    assert not errors and merged is not None
    assert merged["passScore"] == 70
    assert merged["enabled"] is True
    assert merged["minTheoryQuestions"] == 5

    merged, errors = ac.validate_settings_patch(existing, {"enabled": "0", "minInternshipMinutes": "90"})
    assert not errors and merged is not None
    assert merged["enabled"] is False and merged["minInternshipMinutes"] == 90
    assert isinstance(merged["minInternshipMinutes"], int)

    merged, errors = ac.validate_settings_patch(existing, {"enabled": "on"})
    assert not errors and merged is not None and merged["enabled"] is True

    for bad in (
        {"passScore": 0},
        {"passScore": 101},
        {"passScore": "abc"},
        {"passScore": True},
        {"minTheoryQuestions": 0},
        {"minTheoryQuestions": 501},
        {"minPilotMinutes": -1},
        {"minAccountAgeHours": -5},
    ):
        merged, errors = ac.validate_settings_patch(existing, bad)
        assert merged is None and errors, bad

    assert ac.validate_settings_patch(existing, {})[0] is None
    assert ac.validate_settings_patch(existing, "x")[0] is None
    # 未知字段被忽略，但不允许空补丁
    merged, errors = ac.validate_settings_patch(existing, {"unknownField": 1})
    assert merged is None and errors


def test_validate_question() -> None:
    good = {
        "prompt": " 地面席位的首要职责是？ ",
        "options": ["放行", "维持地面安全与秩序", "雷达引导", "气象观测"],
        "correctIndex": 1,
        "explanation": "地面席位负责机坪与滑行道运行安全。",
    }
    question, errors = ac.validate_question(good)
    assert not errors and question is not None
    assert question["prompt"] == "地面席位的首要职责是？"
    assert question["correctIndex"] == 1
    assert question["active"] is True
    assert len(question["options"]) == 4

    # active 显式关闭
    question2, errors2 = ac.validate_question({**good, "active": 0})
    assert not errors2 and question2 is not None and question2["active"] is False

    bad_cases: list[Any] = [
        "not-a-dict",
        {**good, "prompt": "   "},
        {**good, "prompt": "x" * (ac.QUESTION_PROMPT_MAX + 1)},
        {**good, "options": []},
        {**good, "options": ["只有一个"]},
        {**good, "options": ["a", "b", "c", "d", "e", "f", "g", "h", "i"]},
        {**good, "options": ["a", " "]},
        {**good, "options": "a,b,c"},
        {**good, "options": ["a", "b", "c", "d", 5]},
        {**good, "correctIndex": 4},
        {**good, "correctIndex": -1},
        {**good, "correctIndex": True},
        {**good, "correctIndex": "abc"},
        {**good, "explanation": "y" * (ac.QUESTION_EXPLANATION_MAX + 1)},
    ]
    for bad in bad_cases:
        question, errors = ac.validate_question(bad)
        assert question is None and errors, bad


# ===========================================================================
# 4. 理论判分 / 尝试次数
# ===========================================================================
def test_score_theory_full_pass_and_threshold() -> None:
    questions = [_q(1, 0), _q(2, 1), _q(3, 2), _q(4, 3), _q(5, 0)]
    perfect = ac.score_theory(questions, [0, 1, 2, 3, 0], 80)
    assert perfect == {
        "score": 100,
        "passed": True,
        "correctCount": 5,
        "total": 5,
        "passScore": 80,
    }
    four = ac.score_theory(questions, [0, 1, 2, 3, 1], 80)
    assert four["score"] == 80 and four["passed"] is True and four["correctCount"] == 4
    three = ac.score_theory(questions, [0, 1, 2, 0, 1], 80)
    assert three["score"] == 60 and three["passed"] is False and three["correctCount"] == 3
    # 严格小于 passScore 不通过
    assert ac.score_theory(questions, [0, 1, 2, 3, 1], 81)["passed"] is False


def test_score_theory_answer_shapes() -> None:
    questions = [_q(11, 0), _q(12, 1), _q(13, 2)]
    by_id = ac.score_theory(questions, {11: 0, 12: 1, 13: 2}, 80)
    assert by_id["score"] == 100
    by_id_str = ac.score_theory(questions, {"11": 0, "12": 1, "13": 2}, 80)
    assert by_id_str["score"] == 100
    by_objects = ac.score_theory(
        questions, [{"id": 11, "chosen": 0}, {"id": 12, "chosen": 1}, {"id": 13, "chosen": 0}], 80
    )
    assert by_objects["score"] == 67 and by_objects["passed"] is False
    # optionsJson 形式也支持
    legacy = [
        {"id": 1, "prompt": "p", "optionsJson": json.dumps(["a", "b", "c"]), "correctIndex": 2},
        {"id": 2, "prompt": "q", "optionsJson": json.dumps(["a", "b"]), "correctIndex": 0},
    ]
    assert ac.score_theory(legacy, [2, 0], 100)["score"] == 100


def test_score_theory_invalid_or_missing_answers_count_wrong() -> None:
    questions = [_q(1, 0), _q(2, 1), _q(3, 2)]
    # 缺答、越界、类型错误、bool 都不算正确
    res = ac.score_theory(questions, [0, 9, True], 80)
    assert res["correctCount"] == 1 and res["score"] == 33 and res["passed"] is False
    res2 = ac.score_theory(questions, [0], 80)
    assert res2["correctCount"] == 1 and res2["total"] == 3
    res3 = ac.score_theory(questions, "garbage", 80)
    assert res3["correctCount"] == 0 and res3["score"] == 0 and res3["passed"] is False
    # 字符串数字容忍（"1" → 1）
    assert ac.score_theory([_q(1, 1)], ["1"], 100)["passed"] is True


def test_score_theory_never_returns_answers_or_explanations() -> None:
    questions = [_q(1, 0), _q(2, 1)]
    result = ac.score_theory(questions, [0, 0], 80)
    assert set(result.keys()) == {"score", "passed", "correctCount", "total", "passScore"}
    blob = json.dumps(result, ensure_ascii=False)
    for forbidden in ("correctIndex", "explanation", "解析", "理论题 1", "options"):
        assert forbidden not in blob
    assert ac.score_theory([], [], 80) == {
        "score": 0,
        "passed": False,
        "correctCount": 0,
        "total": 0,
        "passScore": 80,
    }


def test_can_start_theory_attempt_limits_and_status() -> None:
    assert ac.can_start_theory("interview_passed", 0)[0] is True
    assert ac.can_start_theory("interview_passed", 2)[0] is True
    ok, reason = ac.can_start_theory("interview_passed", ac.MAX_THEORY_ATTEMPTS)
    assert ok is False and "3" in reason
    ok, reason = ac.can_start_theory("interview_passed", 99)
    assert ok is False
    ok, reason = ac.can_start_theory("exam_passed", 0)
    assert ok is False and "已通过" in reason
    for status in ("applied", "interview_scheduled", "sim_training", "released", "withdrawn"):
        assert ac.can_start_theory(status, 0)[0] is False, status


# ===========================================================================
# 5. 预约时段 / 回避 / 完成权限
# ===========================================================================
def test_validate_slot() -> None:
    now = NOW
    start = now + dt.timedelta(hours=2)
    end = start + dt.timedelta(hours=1)
    assert ac.validate_slot(start, end, now)[0] is True
    # 结束不晚于开始
    ok, reason = ac.validate_slot(end, start, now)
    assert ok is False and "晚于" in reason
    assert ac.validate_slot(start, start, now)[0] is False
    # 过去时间
    ok, reason = ac.validate_slot(now - dt.timedelta(hours=1), start, now)
    assert ok is False and "早于当前" in reason
    # 5 分钟宽限内允许
    assert ac.validate_slot(now - dt.timedelta(minutes=1), end, now)[0] is True
    # 超过 24h
    ok, reason = ac.validate_slot(start, start + dt.timedelta(hours=25), now)
    assert ok is False and "24" in reason
    assert ac.validate_slot(None, end, now)[0] is False
    assert ac.validate_slot(start, None, now)[0] is False


def test_slots_overlap() -> None:
    base = NOW
    a = (base, base + dt.timedelta(hours=1))
    assert ac.slots_overlap(a[0], a[1], base + dt.timedelta(minutes=30), base + dt.timedelta(hours=2))
    assert ac.slots_overlap(base - dt.timedelta(hours=1), base + dt.timedelta(minutes=1), a[0], a[1])
    # 首尾相接不算重叠
    assert not ac.slots_overlap(a[0], a[1], a[1], a[1] + dt.timedelta(hours=1))
    assert not ac.slots_overlap(a[0], a[1], a[0] - dt.timedelta(hours=1), a[0])


def test_check_examiner_avoidance() -> None:
    assert ac.check_examiner_avoidance("ex1", "u1", ["t1", "t2"])[0] is True
    ok, reason = ac.check_examiner_avoidance("u1", "u1", [])
    assert ok is False and "本人" in reason
    ok, reason = ac.check_examiner_avoidance("t1", "u1", ["t1", "t2"])
    assert ok is False and "回避" in reason
    ok, reason = ac.check_examiner_avoidance("", "u1", [])
    assert ok is False and "考官" in reason
    # 无训练记录（空列表）不触发教员回避
    assert ac.check_examiner_avoidance("ex1", "u1", [])[0] is True
    assert ac.check_examiner_avoidance("ex1", "u1", ["", None])[0] is True


def test_booking_eligibility() -> None:
    assert ac.booking_eligibility("training", "exam_passed", False)[0] is True
    # 进入 sim_training 后仍可复训 / 重约
    assert ac.booking_eligibility("training", "sim_training", False)[0] is True
    assert ac.booking_eligibility("training", "interview_passed", False)[0] is False
    assert ac.booking_eligibility("training", "sim_exam_passed", False)[0] is False
    # exam 需要 sim_training 且完成培训
    ok, reason = ac.booking_eligibility("exam", "sim_training", False)
    assert ok is False and "完成模拟机培训" in reason
    assert ac.booking_eligibility("exam", "sim_training", True)[0] is True
    assert ac.booking_eligibility("exam", "sim_training", 1)[0] is True
    assert ac.booking_eligibility("exam", "exam_passed", True)[0] is False
    assert ac.booking_eligibility("exam", "sim_exam_passed", True)[0] is False
    assert ac.booking_eligibility("other", "sim_training", True)[0] is False


def test_can_complete_booking_training_reviewer_rules() -> None:
    base = dict(
        kind="training",
        reviewer_cid="t1",
        applicant_cid="u1",
        trainer_cid="t1",
        examiner_cid="",
        trainer_qualified=True,
        examiner_qualified=False,
        reviewer_is_manager=False,
    )
    assert ac.can_complete_booking(**base)[0] is True
    # 资格失效的指定教员不能确认
    ok, reason = ac.can_complete_booking(**{**base, "trainer_qualified": False})
    assert ok is False and "atc.instructor" in reason
    # 无关第三人（非管理员）不能确认
    ok, _ = ac.can_complete_booking(**{**base, "reviewer_cid": "other"})
    assert ok is False
    # 管理员可代为确认
    assert ac.can_complete_booking(**{**base, "reviewer_cid": "admin", "reviewer_is_manager": True})[0] is True
    # 申请人不能给自己评分（即使同时是管理员）
    ok, reason = ac.can_complete_booking(
        **{**base, "reviewer_cid": "u1", "reviewer_is_manager": True}
    )
    assert ok is False and "自己" in reason


def test_can_complete_booking_exam_reviewer_rules() -> None:
    base = dict(
        kind="exam",
        reviewer_cid="e1",
        applicant_cid="u1",
        trainer_cid="",
        examiner_cid="e1",
        trainer_qualified=False,
        examiner_qualified=True,
        reviewer_is_manager=False,
    )
    assert ac.can_complete_booking(**base)[0] is True
    # 指定考官资格失效：无论谁确认都不能算最终考试通过
    for reviewer, manager in (("e1", False), ("admin", True)):
        ok, reason = ac.can_complete_booking(
            **{**base, "reviewer_cid": reviewer, "reviewer_is_manager": manager, "examiner_qualified": False}
        )
        assert ok is False and "atc.examiner" in reason
    # 无关第三人非管理员拒绝
    ok, reason = ac.can_complete_booking(**{**base, "reviewer_cid": "t1"})
    assert ok is False and "指定考官" in reason
    # atc.academy.manage 管理员可代为确认（前提：指定考官仍有效）
    assert ac.can_complete_booking(**{**base, "reviewer_cid": "admin", "reviewer_is_manager": True})[0] is True
    # 申请人不能自评
    assert ac.can_complete_booking(**{**base, "reviewer_cid": "u1"})[0] is False


# ===========================================================================
# 6. 放行双人审批
# ===========================================================================
def test_release_progress_counts_distinct_approvers() -> None:
    p0 = ac.release_progress([], "a")
    assert p0["count"] == 1 and p0["pending"] is True and p0["ready"] is False
    assert p0["required"] == 2 and p0["duplicate"] is False

    p1 = ac.release_progress(["a"], "b")
    assert p1["count"] == 2 and p1["pending"] is False and p1["ready"] is True
    assert p1["approvers"] == ["a", "b"]

    # 同一人重复签批：不增加计数
    dup = ac.release_progress(["a"], "a")
    assert dup["count"] == 1 and dup["duplicate"] is True and dup["ready"] is False

    # 已满 2 人后同一人重试（用于资格授予失败后的幂等补偿）：count 不增加但仍 ready
    retry = ac.release_progress(["a", "b"], "a")
    assert retry["count"] == 2 and retry["duplicate"] is True and retry["ready"] is True

    # 即使传入 required=1 也强制至少 2 人
    assert ac.release_progress(["a"], None, required=1)["required"] == 2
    assert ac.release_progress(["a"], None, required=1)["ready"] is False
    # 去重 + 忽略空值
    p = ac.release_progress(["a", "a", "", None, "b"], None)
    assert p["count"] == 2 and p["approvers"] == ["a", "b"]


def test_validate_release_approval() -> None:
    common = dict(
        reviewer_cid="r1",
        applicant_cid="u1",
        qualified=True,
        qualification="atc.seat.TWR",
        target_position="TWR",
        existing_qualifications=(),
    )
    assert ac.validate_release_approval(**common) == (True, "", 200)
    # 申请人自己
    ok, msg, status = ac.validate_release_approval(**{**common, "reviewer_cid": "u1"})
    assert not ok and status == 403 and "自己" in msg
    # 不是当前有效的教员/考官（仅 rating 不够）
    ok, msg, status = ac.validate_release_approval(**{**common, "qualified": False})
    assert not ok and status == 403 and "atc.examiner" in msg and "atc.instructor" in msg
    # 资格名非法 / 与目标席位不一致
    ok, _, status = ac.validate_release_approval(**{**common, "qualification": "atc.seat.CTR"})
    assert not ok and status == 400
    ok, _, status = ac.validate_release_approval(**{**common, "qualification": "atc.examiner"})
    assert not ok and status == 400
    # 已有审批使用了不同的资格
    ok, _, status = ac.validate_release_approval(
        **{**common, "existing_qualifications": ["atc.seat.GND"]}
    )
    assert not ok and status == 409
    # 历史审批资格一致则通过
    assert ac.validate_release_approval(
        **{**common, "existing_qualifications": ["atc.seat.TWR"]}
    )[0] is True
    assert ac.seat_qualification("twr") == "atc.seat.TWR"
    assert ac.valid_seat_qualification("atc.seat.APP") is True
    assert ac.valid_seat_qualification("atc.seat.XXX") is False


# ===========================================================================
# 7. ensure_schema：幂等 + 只初始化 settings（不 seed 教员/考官/题库）
# ===========================================================================
REQUIRED_TABLES = (
    "growth_academy_settings",
    "growth_academy_applications",
    "growth_academy_theory_questions",
    "growth_academy_theory_attempts",
    "growth_academy_bookings",
    "growth_academy_reviews",
    "growth_academy_release_approvals",
)


def test_schema_covers_all_tables_and_does_not_seed_people_or_questions() -> None:
    stmts = ac.SCHEMA_STATEMENTS
    for table in REQUIRED_TABLES:
        assert any(f"`{table}`" in s for s in stmts), table
    for stmt in stmts:
        assert stmt.lstrip().upper().startswith("CREATE TABLE IF NOT EXISTS")
        assert "growth_qualifications" not in stmt
        assert "INSERT" not in stmt.upper()
    assert "growth_academy_settings" in ac.DEFAULT_SETTINGS_INSERT
    assert "INSERT IGNORE" in ac.DEFAULT_SETTINGS_INSERT.upper()
    # 默认行 enabled=0（R3 由真实内容/人力开启，默认关闭）
    assert "(1, 0," in ac.DEFAULT_SETTINGS_INSERT
    # 不 seed 任何理论题
    assert not any("INSERT INTO `growth_academy_theory_questions`" in s for s in stmts)


def test_ensure_schema_is_idempotent_and_parameterized() -> None:
    async def _run() -> _FakeDB:
        db = _FakeDB()
        await ac.ensure_schema(db)
        await ac.ensure_schema(db)
        return db

    db = _run(_run()) if False else asyncio.run(_run())
    assert db.commits == 2 and db.rollbacks == 0
    assert len(db.executed) == 2 * (len(ac.SCHEMA_STATEMENTS) + 1)
    # 两次调用 SQL 完全一致（IF NOT EXISTS 幂等）
    half = len(ac.SCHEMA_STATEMENTS) + 1
    assert [s for s, _ in db.executed[:half]] == [s for s, _ in db.executed[half:]]
    for stmt, params in db.executed[: len(ac.SCHEMA_STATEMENTS)]:
        assert stmt.startswith("CREATE TABLE IF NOT EXISTS")
        assert ":" not in params  # DDL 无参数
    last_stmt, last_params = db.executed[half - 1]
    assert last_stmt is ac.DEFAULT_SETTINGS_INSERT or last_stmt == ac.DEFAULT_SETTINGS_INSERT
    assert isinstance(last_params.get("now"), dt.datetime)
    assert last_params["now"].tzinfo is None


# ===========================================================================
# 8. gate_status 真实查询 growth_qualifications（假 DB）
# ===========================================================================
class _GateDB:
    def __init__(
        self,
        *,
        enabled: bool = True,
        instructor_rows: list[dict[str, Any]] | None = None,
        examiner_rows: list[dict[str, Any]] | None = None,
        question_count: int = 5,
    ) -> None:
        self.enabled = enabled
        self.instructor_rows = instructor_rows if instructor_rows is not None else [
            {"cid": "inst-1", "qualification": "atc.instructor", "scope": "", "expiresAt": None}
        ]
        self.examiner_rows = examiner_rows if examiner_rows is not None else [
            {"cid": "exam-1", "qualification": "atc.examiner", "scope": "", "expiresAt": None}
        ]
        self.question_count = question_count
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def execute(self, stmt: Any, params: Any = None) -> _Result:
        sql = str(stmt)
        p = dict(params or {})
        self.calls.append((sql, p))
        if "FROM `growth_academy_settings`" in sql:
            return _Result(
                [
                    {
                        "id": 1,
                        "enabled": 1 if self.enabled else 0,
                        "passScore": 80,
                        "minPilotMinutes": 60,
                        "minAccountAgeHours": 24,
                        "minInternshipMinutes": 60,
                        "minTheoryQuestions": 5,
                        "updatedBy": "admin-x",
                        "updatedAt": NOW,
                    }
                ]
            )
        if "FROM `growth_qualifications`" in sql:
            return _Result(self.instructor_rows if p.get("q") == "atc.instructor" else self.examiner_rows)
        if "COUNT(*)" in sql and "growth_academy_theory_questions" in sql:
            return _Result([{"cnt": self.question_count}])
        return _Result([])


def test_gate_status_queries_valid_qualifications_and_active_questions() -> None:
    db = _GateDB()
    gate = _run(ac.gate_status(db))
    assert gate["open"] is True
    assert gate["reasons"] == []
    assert gate["instructorCount"] == 1 and gate["examinerCount"] == 1
    assert gate["theoryQuestionCount"] == 5
    assert gate["instructors"][0]["cid"] == "inst-1"
    assert gate["examiners"][0]["cid"] == "exam-1"
    assert gate["settings"]["enabled"] is True

    # 确认真实查询了 growth_qualifications，且带 active + 过期过滤 + 参数化 now
    qual_calls = [(sql, p) for sql, p in db.calls if "FROM `growth_qualifications`" in sql]
    assert len(qual_calls) == 2
    for sql, p in qual_calls:
        assert "`status`='active'" in sql
        assert "`expiresAt`" in sql and "> :now" in sql
        assert isinstance(p.get("now"), dt.datetime)
        assert p["q"] in ("atc.instructor", "atc.examiner")
    # 确认题目统计只算 active=1
    q_calls = [(sql, p) for sql, p in db.calls if "COUNT(*)" in sql and "theory_questions" in sql]
    assert len(q_calls) == 1 and "`active`=1" in q_calls[0][0]


def test_gate_status_closed_when_qualifications_missing_or_expired_rows_absent() -> None:
    # 过期/撤销的资格不会出现在查询结果中（SQL 过滤；这里模拟“无有效行”）
    db = _GateDB(instructor_rows=[])
    gate = _run(ac.gate_status(db))
    assert gate["open"] is False
    assert any("atc.instructor" in r for r in gate["reasons"])
    assert gate["instructorCount"] == 0
    # 公开投影不泄露 cid
    pub = ac.public_gate_status(gate)
    assert "inst-1" not in json.dumps(pub)

    db2 = _GateDB(examiner_rows=[])
    gate2 = _run(ac.gate_status(db2))
    assert gate2["open"] is False and any("atc.examiner" in r for r in gate2["reasons"])

    db3 = _GateDB(question_count=4)
    gate3 = _run(ac.gate_status(db3))
    assert gate3["open"] is False and any("理论题不足" in r and "4" in r for r in gate3["reasons"])

    db4 = _GateDB(enabled=False)
    gate4 = _run(ac.gate_status(db4))
    assert gate4["open"] is False and any("启用" in r for r in gate4["reasons"])


def test_gate_status_counts_people_not_rows() -> None:
    # 同一 cid 的多条 scope 记录只算 1 名教员
    dup_instructor = [
        {"cid": "inst-1", "qualification": "atc.instructor", "scope": "TWR", "expiresAt": None},
        {"cid": "inst-1", "qualification": "atc.instructor", "scope": "APP", "expiresAt": None},
    ]
    gate = _run(ac.gate_status(_GateDB(instructor_rows=dup_instructor)))
    assert gate["instructorCount"] == 1
    assert len(gate["instructors"]) == 1
    assert gate["instructors"][0]["cid"] == "inst-1"


def test_gate_status_fails_closed_when_queries_raise() -> None:
    class _BoomDB:
        async def execute(self, stmt: Any, params: Any = None) -> Any:
            raise RuntimeError("db down")

    gate = _run(ac.gate_status(_BoomDB()))
    assert gate["open"] is False
    assert len(gate["reasons"]) >= 1
    assert gate["instructorCount"] == 0 and gate["theoryQuestionCount"] == 0


def test_require_open_raises_403_with_code_and_reasons() -> None:
    db = _GateDB(instructor_rows=[])
    with pytest.raises(ac.AcademyError) as excinfo:
        _run(ac.require_open(db))
    err = excinfo.value
    assert err.status_code == 403
    assert err.code == "ACADEMY_NOT_OPEN"
    assert err.extra.get("reasons") and any("atc.instructor" in r for r in err.extra["reasons"])

    ok_db = _GateDB()
    gate = _run(ac.require_open(ok_db))
    assert gate["open"] is True


def test_eligibility_hints_are_non_blocking_hints() -> None:
    class _UserDB:
        def __init__(self, created: dt.datetime, pminutes: int) -> None:
            self.row = {"createdAt": created, "totalPilotTime": pminutes}

        async def execute(self, stmt: Any, params: Any = None) -> _Result:
            return _Result([self.row])

    settings = {**ac.DEFAULT_SETTINGS, "minPilotMinutes": 60, "minAccountAgeHours": 24}
    short = _run(ac.eligibility_hints(_UserDB(ac.now_utc() - dt.timedelta(hours=2), 30), "u1", settings))
    assert short["eligible"] is False
    assert short["pilotMinutes"] == 30
    assert len(short["missing"]) == 2
    assert any("30" in h for h in short["hints"])
    qualified = _run(
        ac.eligibility_hints(_UserDB(ac.now_utc() - dt.timedelta(hours=48), 120), "u1", settings)
    )
    assert qualified["eligible"] is True and qualified["missing"] == []

    class _BoomDB:
        async def execute(self, stmt: Any, params: Any = None) -> Any:
            raise RuntimeError("no User table")

    # 查询失败时仍返回结构（不抛错），不阻断申请
    fallback = _run(ac.eligibility_hints(_BoomDB(), "u1", settings))
    assert fallback["eligible"] is False and fallback["pilotMinutes"] == 0


# ===========================================================================
# 9. normalize 辅助
# ===========================================================================
def test_normalizers_convert_bools_datetimes_and_option_json() -> None:
    app = ac.normalize_application(
        {
            "id": 7,
            "cid": "u1",
            "targetPosition": "twr",
            "motivation": "m",
            "experience": None,
            "status": "sim_training",
            "interviewAt": dt.datetime(2027, 1, 1, 0, 0, 0),
            "interviewBy": "admin",
            "interviewNote": None,
            "theoryAttempts": 2,
            "simTrainingDone": 1,
            "simExamScore": None,
            "simExamBy": "",
            "simExamAt": None,
            "internshipMinutes": 0,
            "internshipNote": None,
            "releasedAt": None,
            "createdAt": dt.datetime(2026, 12, 31, 0, 0, 0),
            "updatedAt": dt.datetime(2027, 1, 1, 0, 0, 0),
        }
    )
    assert app["targetQualification"] == "atc.seat.TWR"
    assert app["simTrainingDone"] is True and app["simTrainingDone"] is not False
    assert app["createdAt"] == "2026-12-31T00:00:00.000Z"
    assert app["interviewAt"] == "2027-01-01T00:00:00.000Z"
    assert app["experience"] == ""
    assert "username" not in app

    q = ac.normalize_question(
        {
            "id": 2,
            "prompt": "p",
            "optionsJson": '["a","b","c"]',
            "correctIndex": 1,
            "explanation": "e",
            "active": 1,
            "createdBy": "admin",
            "createdAt": dt.datetime(2027, 1, 1),
        }
    )
    assert q["options"] == ["a", "b", "c"] and q["active"] is True and q["correctIndex"] == 1
    public_q = ac.normalize_question({"id": 2, "prompt": "p", "optionsJson": '["a","b"]'}, include_answer=False)
    assert set(public_q.keys()) == {"id", "prompt", "options"}
    assert "correctIndex" not in public_q and "explanation" not in public_q


# ===========================================================================
# 10. Router 层：gate 403、公开脱敏、能力依赖
# ===========================================================================
CLOSED_GATE = {
    "open": False,
    "reasons": [
        "缺少有效的 atc.instructor 教员资格（至少 1 名）",
        "有效理论题不足：当前 0 题，至少需要 5 题",
    ],
    "instructors": [],
    "examiners": [],
    "instructorCount": 0,
    "examinerCount": 0,
    "theoryQuestionCount": 0,
    "minTheoryQuestions": 5,
    "settings": dict(ac.DEFAULT_SETTINGS),
}


def _patch_closed_gate(monkeypatch: Any) -> None:
    async def _closed(db: Any) -> dict[str, Any]:
        return json.loads(json.dumps(CLOSED_GATE))

    monkeypatch.setattr(ac, "gate_status", _closed)


def test_router_gate_closed_returns_403_for_application_theory_booking(monkeypatch: Any) -> None:
    _patch_closed_gate(monkeypatch)
    user = CurrentUser(cid="u1", username="u1")
    db = object()

    async def _call_all() -> list[Any]:
        return [
            await academy_router.academy_apply(_FakeRequest({"targetPosition": "TWR", "motivation": "x"}), db=db, current=user),
            await academy_router.academy_withdraw(1, db=db, current=user),
            await academy_router.academy_theory_start(1, db=db, current=user),
            await academy_router.academy_theory_submit(1, _FakeRequest({"answers": [0]}), db=db, current=user),
            await academy_router.academy_booking_create(1, _FakeRequest({"kind": "training"}), db=db, current=user),
            await academy_router.academy_booking_cancel(1, db=db, current=user),
        ]

    responses = _run(_call_all())
    for resp in responses:
        assert resp.status_code == 403
        body = _body(resp)
        assert body["success"] is False
        assert body["code"] == "ACADEMY_NOT_OPEN"
        assert body["message"] == "ATC 学院尚未开放"
        assert body["reasons"] == CLOSED_GATE["reasons"]


def test_router_public_status_has_counts_but_no_identities(monkeypatch: Any) -> None:
    gate_with_ids = {
        **CLOSED_GATE,
        "open": True,
        "reasons": [],
        "instructors": [{"cid": "secret-inst", "qualification": "atc.instructor", "scope": "", "expiresAt": None}],
        "examiners": [{"cid": "secret-exam", "qualification": "atc.examiner", "scope": "", "expiresAt": None}],
        "instructorCount": 1,
        "examinerCount": 1,
        "theoryQuestionCount": 5,
        "settings": {**OPEN_SETTINGS, "updatedBy": "secret-admin"},
    }

    async def _gate(db: Any) -> dict[str, Any]:
        return gate_with_ids

    monkeypatch.setattr(ac, "gate_status", _gate)
    resp = _run(academy_router.academy_status(db=object()))
    assert resp.status_code == 200
    body = _body(resp)
    assert body["success"] is True
    data = body["data"]
    assert data["open"] is True and data["reasons"] == []
    assert data["instructorCount"] == 1 and data["examinerCount"] == 1
    assert data["theoryQuestionCount"] == 5 and data["minTheoryQuestions"] == 5
    assert "instructors" not in data and "examiners" not in data
    blob = json.dumps(body, ensure_ascii=False)
    for secret in ("secret-inst", "secret-exam", "secret-admin", "updatedBy"):
        assert secret not in blob, secret


def test_router_admin_gate_keeps_instructor_identities(monkeypatch: Any) -> None:
    async def _gate(db: Any) -> dict[str, Any]:
        return {
            **CLOSED_GATE,
            "instructors": [{"cid": "inst-1", "qualification": "atc.instructor", "scope": "", "expiresAt": None}],
            "instructorCount": 1,
        }

    monkeypatch.setattr(ac, "gate_status", _gate)
    admin = CurrentUser(cid="admin", username="admin")
    resp = _run(academy_router.academy_admin_gate(db=object(), admin=admin))
    body = _body(resp)
    assert resp.status_code == 200
    assert body["data"]["instructors"][0]["cid"] == "inst-1"
    assert body["data"]["instructorCount"] == 1


def test_router_routes_cover_contract_endpoints_and_capabilities() -> None:
    routes = {(m, r.path): r for r in academy_router.router.routes if hasattr(r, "methods") for m in r.methods}
    expected = {
        ("GET", "/academy/status"),
        ("GET", "/academy/me"),
        ("POST", "/academy/apply"),
        ("POST", "/academy/applications/{application_id}/withdraw"),
        ("POST", "/academy/applications/{application_id}/theory/start"),
        ("POST", "/academy/applications/{application_id}/theory/submit"),
        ("POST", "/academy/applications/{application_id}/bookings"),
        ("GET", "/academy/bookings/my"),
        ("POST", "/academy/bookings/{booking_id}/cancel"),
        ("GET", "/academy/admin/gate"),
        ("PUT", "/academy/admin/config"),
        ("GET", "/academy/admin/theory/questions"),
        ("POST", "/academy/admin/theory/questions"),
        ("POST", "/academy/admin/theory/questions/import"),
        ("PUT", "/academy/admin/theory/questions/{question_id}"),
        ("DELETE", "/academy/admin/theory/questions/{question_id}"),
        ("GET", "/academy/admin/applications"),
        ("GET", "/academy/admin/applications/{application_id}"),
        ("POST", "/academy/admin/applications/{application_id}/interview"),
        ("POST", "/academy/admin/bookings/{booking_id}/complete"),
        ("POST", "/academy/admin/applications/{application_id}/internship"),
        ("POST", "/academy/admin/applications/{application_id}/release/approve"),
    }
    actual = set(routes.keys())
    assert expected <= actual

    # 管理端能力依赖：atc.academy.manage
    def caps_of(path: str, method: str) -> set[str]:
        route = routes[(method, path)]
        found: set[str] = set()
        for dep in route.dependant.dependencies:
            call = getattr(dep, "call", None)
            for cell in getattr(call, "__closure__", None) or ():
                try:
                    value = cell.cell_contents
                except ValueError:
                    continue
                if isinstance(value, str):
                    found.add(value)
        return found

    assert "atc.academy.manage" in caps_of("/academy/admin/gate", "GET")
    assert "atc.academy.manage" in caps_of("/academy/admin/config", "PUT")
    assert "atc.academy.manage" in caps_of("/academy/admin/applications/{application_id}/internship", "POST")
    # 放行审批独立使用 atc.release（而不是 atc.academy.manage）
    release_caps = caps_of("/academy/admin/applications/{application_id}/release/approve", "POST")
    assert "atc.release" in release_caps
    assert "atc.academy.manage" not in release_caps
    # complete 端点不绑定粗粒度管理能力（指定教员/考官也可确认；身份由 service 校验）
    complete_caps = caps_of("/academy/admin/bookings/{booking_id}/complete", "POST")
    assert "atc.academy.manage" not in complete_caps and "atc.release" not in complete_caps
    # 学员侧路由不应带管理能力
    for path, method in (
        ("/academy/apply", "POST"),
        ("/academy/applications/{application_id}/theory/start", "POST"),
        ("/academy/applications/{application_id}/bookings", "POST"),
    ):
        caps = caps_of(path, method)
        assert "atc.academy.manage" not in caps and "atc.release" not in caps


def test_router_unknown_admin_interview_error_maps_through(monkeypatch: Any) -> None:
    async def _interview(db: Any, application_id: int, body: Any, reviewer: str) -> dict[str, Any]:
        raise ac.AcademyError(409, "当前状态不可安排面试")

    monkeypatch.setattr(ac, "interview", _interview)
    admin = CurrentUser(cid="admin")
    resp = _run(
        academy_router.academy_admin_interview(
            1, _FakeRequest({"result": "scheduled", "at": "2027-01-11T09:00:00Z"}), db=object(), admin=admin
        )
    )
    assert resp.status_code == 409
    body = _body(resp)
    assert body == {"success": False, "message": "当前状态不可安排面试"}


def test_router_gate_open_apply_delegates_to_service(monkeypatch: Any) -> None:
    called: dict[str, Any] = {}

    async def _apply(db: Any, cid: str, body: Any) -> dict[str, Any]:
        called.update({"cid": cid, "body": body})
        return {
            "id": 9,
            "cid": cid,
            "targetPosition": body["targetPosition"],
            "status": "applied",
            "targetQualification": "atc.seat.TWR",
        }

    monkeypatch.setattr(ac, "apply", _apply)
    user = CurrentUser(cid="u1")
    req = _FakeRequest({"targetPosition": "TWR", "motivation": "想学管制"})
    resp = _run(academy_router.academy_apply(req, db=object(), current=user))
    assert resp.status_code == 200
    body = _body(resp)
    assert body["success"] is True
    assert body["data"]["id"] == 9 and body["data"]["status"] == "applied"
    assert called["cid"] == "u1" and called["body"]["targetPosition"] == "TWR"
