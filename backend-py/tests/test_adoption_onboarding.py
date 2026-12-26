"""A 模块：首连与规则入门 —— 纯规则单测 + 路由/门禁接线测试（不连 DB、不联网）。"""
from __future__ import annotations

import datetime as dt
import json

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.db.session import get_db
from app.deps import AuthFailure, CurrentUser, get_current_user, get_verified_user
from app.routers import auth as auth_router
from app.routers import onboarding as onboarding_router
from app.services import onboarding_service as ob

NOW = dt.datetime(2026, 12, 26, 12, 0, 0)


# ---------------------------------------------------------------------------
# 测试辅助
# ---------------------------------------------------------------------------
class _NoDB:
    """任何 DB 访问都立即失败：用于证明校验/权限路径不会触碰数据库。"""

    async def execute(self, *args, **kwargs):  # noqa: ANN002, ANN003
        raise AssertionError("此测试不应访问数据库")

    async def commit(self):  # noqa: ANN201
        raise AssertionError("此测试不应访问数据库")

    async def rollback(self):  # noqa: ANN201
        raise AssertionError("此测试不应访问数据库")

    async def close(self):  # noqa: ANN201
        return None


async def _fake_db():
    yield _NoDB()


def _question_rows() -> list[dict]:
    """把默认题库转成 DB 行形态（id 从 1 开始，options 为 list）。"""
    return [
        {
            "id": i + 1,
            "orderNo": i + 1,
            "prompt": q["prompt"],
            "options": list(q["options"]),
            "correctIndex": q["correctIndex"],
            "explanation": q["explanation"],
        }
        for i, q in enumerate(ob.DEFAULT_QUESTIONS)
    ]


def _make_app(router) -> FastAPI:
    app = FastAPI()
    app.include_router(router, prefix="/api")

    @app.exception_handler(AuthFailure)
    async def _auth_failure(_request, exc: AuthFailure):  # noqa: ANN001
        return JSONResponse({"success": False, "message": exc.message}, status_code=exc.status_code)

    app.dependency_overrides[get_db] = _fake_db
    return app


def _routes(router, prefix: str) -> set[tuple[str, str]]:
    out: set[tuple[str, str]] = set()
    for route in router.routes:
        path = getattr(route, "path", "")
        if not path.startswith(prefix):
            continue
        for method in getattr(route, "methods", set()) or set():
            if method in ("HEAD", "OPTIONS"):
                continue
            out.add((method, path))
    return out


# ---------------------------------------------------------------------------
# 题库与校验
# ---------------------------------------------------------------------------
def test_default_question_bank_shape_and_quality() -> None:
    assert len(ob.DEFAULT_QUESTIONS) == 8
    prompts = [q["prompt"] for q in ob.DEFAULT_QUESTIONS]
    assert len(set(prompts)) == 8
    correct_indexes = []
    corpus = ""
    for q in ob.DEFAULT_QUESTIONS:
        assert len(q["options"]) == 4, "每题必须 4 个选项"
        assert len(set(q["options"])) == 4, "选项不应重复"
        assert all(isinstance(o, str) and o.strip() for o in q["options"])
        assert isinstance(q["correctIndex"], int) and 0 <= q["correctIndex"] < 4
        assert len(q["explanation"].strip()) >= 10
        assert "无可奉告" not in q["options"][q["correctIndex"]]
        correct_indexes.append(q["correctIndex"])
        corpus += q["prompt"] + " " + q["options"][q["correctIndex"]] + " " + q["explanation"]
    # 正确项不应集中在同一个位置
    assert len(set(correct_indexes)) >= 3
    # 覆盖契约要求的主题：礼仪/无线电/滑行/起飞/席位/冲突避让/复飞
    for kw in ("滑行", "起飞", "席位", "冲突", "复飞"):
        assert kw in corpus, f"题库应覆盖主题：{kw}"
    assert ("通话" in corpus) or ("无线电" in corpus)
    # 首题涉及首次连入 FSD 的礼仪
    assert "FSD" in ob.DEFAULT_QUESTIONS[0]["prompt"]


def test_default_questions_pass_validator_and_are_ordered() -> None:
    payload = {"version": "v-test", "questions": list(ob.DEFAULT_QUESTIONS)}
    data = ob.validate_version_payload(payload)
    assert data["version"] == "v-test"
    assert data["passScore"] == 80
    assert data["timeLimitSec"] == 600
    assert len(data["questions"]) == 8
    assert [q["orderNo"] for q in data["questions"]] == list(range(1, 9))
    for q in data["questions"]:
        assert set(q) == {"prompt", "options", "correctIndex", "explanation", "orderNo"}


def test_default_question_bank_constants() -> None:
    assert ob.DEFAULT_PASS_SCORE == 80
    assert ob.DEFAULT_TIME_LIMIT_SEC == 600
    assert ob.ATTEMPTS_PER_HOUR == 3
    assert ob.ATTEMPT_WINDOW_SEC == 3600
    assert ob.SEED_VERSION == "v1"


def test_validate_version_payload_order_and_defaults() -> None:
    def q(prompt: str, order: int) -> dict:
        return {"prompt": prompt, "options": ["A", "B", "C", "D"], "correctIndex": 1, "explanation": "e", "orderNo": order}

    data = ob.validate_version_payload(
        {"version": "v2", "passScore": 60, "timeLimitSec": 300, "questions": [q("题三", 3), q("题一", 1), q("题二", 2)]}
    )
    assert data["passScore"] == 60 and data["timeLimitSec"] == 300
    assert [item["prompt"] for item in data["questions"]] == ["题一", "题二", "题三"]
    assert [item["orderNo"] for item in data["questions"]] == [1, 2, 3]


def _base_q(**overrides) -> dict:
    item = {"prompt": "题干", "options": ["A", "B", "C", "D"], "correctIndex": 0, "explanation": "解析"}
    item.update(overrides)
    return item


@pytest.mark.parametrize(
    "payload",
    [
        None,
        [],
        {},
        {"version": "", "questions": [_base_q()]},
        {"version": "v 1", "questions": [_base_q()]},
        {"version": "v" * 33, "questions": [_base_q()]},
        {"version": "v2", "questions": []},
        {"version": "v2", "questions": "not-a-list"},
    ],
)
def test_validate_version_payload_rejects_bad_envelope(payload) -> None:
    with pytest.raises(ob.ValidationError):
        ob.validate_version_payload(payload)


@pytest.mark.parametrize(
    "overrides",
    [
        {"passScore": 0},
        {"passScore": 101},
        {"passScore": True},
        {"passScore": "80"},
        {"passScore": 79.5},
        {"timeLimitSec": 59},
        {"timeLimitSec": 3601},
        {"timeLimitSec": False},
        {"timeLimitSec": "600"},
    ],
)
def test_validate_version_payload_rejects_bad_limits(overrides) -> None:
    payload = {"version": "v2", "questions": [_base_q()]}
    payload.update(overrides)
    with pytest.raises(ob.ValidationError):
        ob.validate_version_payload(payload)


@pytest.mark.parametrize(
    "question",
    [
        "not-a-dict",
        _base_q(prompt=""),
        _base_q(prompt="x" * 501),
        _base_q(options=["A"]),
        _base_q(options=["A", "B", "C", "D", "E", "F", "G"]),
        _base_q(options=["A", "A", "B", "C"]),
        _base_q(options=["A", "", "B", "C"]),
        _base_q(options="ABCD"),
        _base_q(correctIndex=4),
        _base_q(correctIndex=-1),
        _base_q(correctIndex=True),
        _base_q(correctIndex="1"),
        _base_q(explanation=123),
        _base_q(orderNo=0),
        _base_q(orderNo="1"),
    ],
)
def test_normalize_question_rejects_bad_question(question) -> None:
    with pytest.raises(ob.ValidationError):
        ob.validate_version_payload({"version": "v2", "questions": [question]})


def test_validate_version_payload_rejects_duplicate_order_and_too_many() -> None:
    with pytest.raises(ob.ValidationError):
        ob.validate_version_payload(
            {"version": "v2", "questions": [_base_q(orderNo=1), _base_q(prompt="另一个题干", orderNo=1)]}
        )
    too_many = [_base_q(prompt=f"题 {i}") for i in range(ob.MAX_QUESTIONS + 1)]
    with pytest.raises(ob.ValidationError):
        ob.validate_version_payload({"version": "v2", "questions": too_many})


def test_validate_exemption_payload() -> None:
    assert ob.validate_exemption_payload({"cid": "12345", "reason": " 老飞友补录 "}) == {
        "cid": "12345",
        "reason": "老飞友补录",
    }
    for bad in (
        None,
        {},
        {"cid": "", "reason": "x"},
        {"cid": "12 34", "reason": "x"},
        {"cid": "1234", "reason": ""},
        {"cid": "1234", "reason": "x" * 201},
        {"cid": "../1234", "reason": "x"},
    ):
        with pytest.raises(ob.ValidationError):
            ob.validate_exemption_payload(bad)


# ---------------------------------------------------------------------------
# 判分（纯函数）
# ---------------------------------------------------------------------------
def test_grade_full_marks() -> None:
    qs = _question_rows()
    answers = [q["correctIndex"] for q in qs]
    graded = ob.grade_attempt(answers, qs, 80)
    assert graded["score"] == 100
    assert graded["passed"] is True
    assert graded["correctCount"] == 8
    assert graded["total"] == 8
    assert len(graded["results"]) == 8
    for result in graded["results"]:
        assert result["correct"] is True
        assert result["chosen"] == result["correctIndex"]
        assert result["explanation"]
        assert set(result) == {"id", "chosen", "correctIndex", "correct", "explanation"}


def test_grade_below_threshold_exposes_results() -> None:
    qs = _question_rows()
    answers = [q["correctIndex"] for q in qs]
    # 故意答错最后两题
    for i in (6, 7):
        answers[i] = (qs[i]["correctIndex"] + 1) % 4
    graded = ob.grade_attempt(answers, qs, 80)
    assert graded["correctCount"] == 6
    assert graded["total"] == 8
    assert graded["score"] == 75
    assert graded["passed"] is False
    wrong = [r for r in graded["results"] if not r["correct"]]
    assert len(wrong) == 2
    for r in wrong:
        assert r["chosen"] != r["correctIndex"]
        assert r["chosen"] is not None


def test_grade_threshold_boundary() -> None:
    qs = _question_rows()[:5]
    # 5 题答对 4 题 → 80 分，恰好达到 80 分及格线
    answers = [q["correctIndex"] for q in qs]
    answers[4] = (answers[4] + 1) % 4
    graded = ob.grade_attempt(answers, qs, 80)
    assert graded["score"] == 80
    assert graded["passed"] is True
    # 答对 3 题 → 60 分，不通过
    answers[3] = (answers[3] + 1) % 4
    graded = ob.grade_attempt(answers, qs, 80)
    assert graded["score"] == 60
    assert graded["passed"] is False
    # 阈值可配置
    assert ob.grade_attempt(answers, qs, 60)["passed"] is True


def test_grade_accepts_list_and_dict_answer_formats() -> None:
    qs = _question_rows()
    correct = [q["correctIndex"] for q in qs]
    by_dict = {str(q["id"]): q["correctIndex"] for q in qs}
    assert ob.grade_attempt(correct, qs, 80)["score"] == 100
    assert ob.grade_attempt(by_dict, qs, 80)["score"] == 100
    # dict 的键为 int 也可识别；未知题目键被忽略
    by_int = {q["id"]: q["correctIndex"] for q in qs}
    by_int[99999] = 0
    assert ob.grade_attempt(by_int, qs, 80)["score"] == 100


def test_grade_short_answers_count_as_unanswered() -> None:
    qs = _question_rows()
    graded = ob.grade_attempt([qs[0]["correctIndex"]], qs, 80)
    assert graded["correctCount"] == 1
    assert graded["score"] == 13  # 12.5 → half-up 13
    assert graded["passed"] is False
    assert graded["results"][0]["correct"] is True
    assert all(r["chosen"] is None for r in graded["results"][1:])


def test_grade_invalid_or_out_of_range_choices_are_wrong() -> None:
    qs = _question_rows()
    bad_answers = [99, -1, True, "abc", None, 1.5, {"x": 1}, [0]]
    graded = ob.grade_attempt(bad_answers, qs[: len(bad_answers)], 80)
    assert graded["correctCount"] == 0
    assert graded["score"] == 0
    assert graded["passed"] is False
    assert all(r["chosen"] is None for r in graded["results"])
    assert all(r["correct"] is False for r in graded["results"])


def test_normalize_answer_map_rules() -> None:
    qids = [11, 22, 33]
    assert ob.normalize_answer_map([1, "2", None], qids) == {11: 1, 22: 2, 33: None}
    assert ob.normalize_answer_map(["abc", 1.5], qids) == {11: None, 22: None, 33: None}
    assert ob.normalize_answer_map([], qids) == {11: None, 22: None, 33: None}
    assert ob.normalize_answer_map(123, qids) == {11: None, 22: None, 33: None}
    got = ob.normalize_answer_map({"11": 3, "22": -1, "33": True, "99": 1, "bad": 2}, qids)
    assert got == {11: 3, 22: None, 33: None}
    # 1.0 / "1" / 1 均视为同一合法序号
    got = ob.normalize_answer_map([1.0, "1", 1], qids)
    assert got == {11: 1, 22: 1, 33: 1}


def test_grade_empty_questions_scores_zero() -> None:
    graded = ob.grade_attempt([0, 1], [], 80)
    assert graded == {"score": 0, "passed": False, "correctCount": 0, "total": 0, "results": []}


# ---------------------------------------------------------------------------
# 时限与限流（纯函数）
# ---------------------------------------------------------------------------
def test_attempt_expiry_and_duration() -> None:
    start = NOW - dt.timedelta(seconds=599)
    assert ob.attempt_is_expired(start, 600, NOW) is False
    assert ob.attempt_is_expired(NOW - dt.timedelta(seconds=600), 600, NOW) is True
    assert ob.attempt_is_expired(NOW - dt.timedelta(seconds=601), 600, NOW) is True
    assert ob.attempt_is_expired(NOW + dt.timedelta(seconds=5), 600, NOW) is False
    # 非法输入按超时处理（fail-closed）
    assert ob.attempt_is_expired(None, 600, NOW) is True
    assert ob.attempt_is_expired("garbage", 600, NOW) is True

    start2 = NOW - dt.timedelta(seconds=700)
    assert ob.attempt_duration_seconds(start2, NOW, 600) == 600
    assert ob.attempt_duration_seconds(NOW - dt.timedelta(seconds=125), NOW, 600) == 125
    assert ob.attempt_duration_seconds(NOW + dt.timedelta(seconds=5), NOW, 600) == 0


def test_attempt_hourly_rate_limit() -> None:
    starts = [
        NOW - dt.timedelta(minutes=10),
        NOW - dt.timedelta(minutes=30),
        NOW - dt.timedelta(minutes=50),
    ]
    assert ob.count_attempts_last_hour(starts, NOW) == 3
    assert ob.remaining_attempts(starts, NOW) == 0
    assert ob.retry_after_seconds(starts, NOW) == 600  # 最早一次（50 分钟前）再过 10 分钟滑出窗口

    # 恰好 1 小时前的不计入
    assert ob.count_attempts_last_hour(starts + [NOW - dt.timedelta(hours=1)], NOW) == 3
    # 2 次 → 还剩 1 次，无需等待
    two = starts[1:]
    assert ob.count_attempts_last_hour(two, NOW) == 2
    assert ob.remaining_attempts(two, NOW) == 1
    assert ob.retry_after_seconds(two, NOW) == 0

    # 4 次在窗口内：需等第二早的（40 分钟前）滑出 → 20 分钟 = 1200 秒
    four = [
        NOW - dt.timedelta(minutes=55),
        NOW - dt.timedelta(minutes=40),
        NOW - dt.timedelta(minutes=20),
        NOW - dt.timedelta(minutes=5),
    ]
    assert ob.remaining_attempts(four, NOW) == 0
    assert ob.retry_after_seconds(four, NOW) == 1200


def test_attempt_hourly_rate_limit_handles_empty_and_naive_tz() -> None:
    assert ob.count_attempts_last_hour([], NOW) == 0
    assert ob.remaining_attempts([], NOW) == 3
    assert ob.retry_after_seconds([], NOW) == 0
    aware = NOW.replace(tzinfo=dt.timezone.utc) + dt.timedelta(hours=8)
    assert ob.attempt_is_expired(aware - dt.timedelta(seconds=599), 600, aware) is False
    assert ob.count_attempts_last_hour([aware], aware + dt.timedelta(seconds=1)) == 1


# ---------------------------------------------------------------------------
# 老用户自动豁免（纯函数）
# ---------------------------------------------------------------------------
def test_legacy_exempt_reason() -> None:
    assert ob.legacy_exempt_reason(True, 0, 0) is not None
    assert ob.legacy_exempt_reason(False, 1, 0) is not None
    assert ob.legacy_exempt_reason(False, 0, 0.5) is not None
    assert ob.legacy_exempt_reason(False, "12.5", 0) is not None
    assert ob.legacy_exempt_reason(False, 0, "1") is not None
    assert ob.legacy_exempt_reason(False, 0, 0) is None
    assert ob.legacy_exempt_reason(False, None, None) is None
    assert ob.legacy_exempt_reason(False, -10, -2) is None
    assert ob.legacy_exempt_reason(0, "0", "0") is None
    assert ob.legacy_exempt_reason(False, "not-a-number", 0) is None


# ---------------------------------------------------------------------------
# 公开投影
# ---------------------------------------------------------------------------
def test_public_question_strips_answers() -> None:
    row = {
        "id": 7,
        "orderNo": 3,
        "prompt": "题干",
        "optionsJson": json.dumps(["A", "B", "C", "D"], ensure_ascii=False),
        "correctIndex": 2,
        "explanation": "因为 C 对",
    }
    public = ob.public_question(row)
    assert set(public) == {"id", "prompt", "options", "orderNo"}
    assert public["options"] == ["A", "B", "C", "D"]
    assert public["id"] == 7 and public["orderNo"] == 3
    dumped = json.dumps(public, ensure_ascii=False)
    assert "correctIndex" not in dumped
    assert "explanation" not in dumped
    assert "因为 C 对" not in dumped


def test_attempt_summary_shape() -> None:
    row = {
        "id": 9,
        "versionId": 2,
        "score": 88,
        "passed": 1,
        "startedAt": NOW,
        "submittedAt": NOW + dt.timedelta(minutes=3),
        "durationSec": 180,
    }
    summary = ob.attempt_summary(row)
    assert set(summary) == {"id", "versionId", "score", "passed", "startedAt", "submittedAt", "durationSec"}
    assert summary["passed"] is True
    assert summary["score"] == 88
    assert summary["startedAt"].endswith("T12:00:00.000Z")
    assert ob.attempt_summary(None) is None


# ---------------------------------------------------------------------------
# Schema / 路由注册
# ---------------------------------------------------------------------------
def test_schema_statements_only_create_growth_tables() -> None:
    assert len(ob.SCHEMA_STATEMENTS) == 5
    assert len(set(ob.SCHEMA_TABLES)) == 5
    for name in ob.SCHEMA_TABLES:
        assert name.startswith("growth_onboarding_") or name == "growth_user_onboarding"
    joined = "\n".join(ob.SCHEMA_STATEMENTS)
    for name in ob.SCHEMA_TABLES:
        assert f"CREATE TABLE IF NOT EXISTS `{name}`" in joined
    for stmt in ob.SCHEMA_STATEMENTS:
        assert stmt.startswith("CREATE TABLE IF NOT EXISTS `growth_")
        for forbidden in ("DROP ", "ALTER ", "TRUNCATE ", "DELETE "):
            assert forbidden not in stmt.upper()
    # 必备列（按契约）
    for col in ("passScore", "timeLimitSec", "answersJson", "correctIndex", "completedAt", "grantedAt"):
        assert f"`{col}`" in joined


def test_router_registers_all_contract_routes() -> None:
    expected = {
        ("GET", "/onboarding/status"),
        ("POST", "/onboarding/attempts/start"),
        ("POST", "/onboarding/attempts/{attempt_id}/submit"),
        ("POST", "/onboarding/admin/versions"),
        ("GET", "/onboarding/admin/overview"),
        ("POST", "/onboarding/admin/exemptions"),
    }
    assert _routes(onboarding_router.router, "/onboarding") == expected


# ---------------------------------------------------------------------------
# 路由级：权限与校验（均不触达 DB）
# ---------------------------------------------------------------------------
def test_admin_routes_require_onboarding_manage_capability() -> None:
    app = _make_app(onboarding_router.router)
    app.dependency_overrides[get_verified_user] = lambda: CurrentUser(cid="1001", rating=1, permissions="")
    client = TestClient(app)
    for method, path, body in (
        ("POST", "/api/onboarding/admin/versions", {}),
        ("GET", "/api/onboarding/admin/overview", None),
        ("POST", "/api/onboarding/admin/exemptions", {"cid": "1", "reason": "x"}),
    ):
        resp = client.request(method, path, json=body) if body is not None else client.request(method, path)
        assert resp.status_code == 403, (method, path, resp.text)
        assert resp.json()["success"] is False


def test_staff_permission_grants_onboarding_manage_then_validates() -> None:
    app = _make_app(onboarding_router.router)
    app.dependency_overrides[get_verified_user] = lambda: CurrentUser(cid="2002", rating=1, permissions="staff")
    client = TestClient(app)
    # 通过 capability 后进入入参校验（未触达 DB）：空 body → 400
    resp = client.post("/api/onboarding/admin/versions", json={})
    assert resp.status_code == 400
    body = resp.json()
    assert body["success"] is False and body["code"] == "INVALID_INPUT"
    # 豁免：理由为空 → 400（不触达 DB）
    resp = client.post("/api/onboarding/admin/exemptions", json={"cid": "1234", "reason": ""})
    assert resp.status_code == 400


def test_regular_user_cannot_call_admin_routes_even_with_rating() -> None:
    app = _make_app(onboarding_router.router)
    # rating 8 但没有任何权限：admin.access 不成立，onboarding.manage 也不成立
    app.dependency_overrides[get_verified_user] = lambda: CurrentUser(cid="3003", rating=8, permissions="")
    client = TestClient(app)
    resp = client.get("/api/onboarding/admin/overview")
    assert resp.status_code == 403


def test_auth_required_for_status_start_and_submit() -> None:
    app = _make_app(onboarding_router.router)
    client = TestClient(app)
    assert client.get("/api/onboarding/status").status_code == 401
    assert client.post("/api/onboarding/attempts/start").status_code == 401
    assert client.post("/api/onboarding/attempts/1/submit", json={"answers": []}).status_code == 401


def test_submit_route_validates_attempt_id_and_answers_before_db() -> None:
    app = _make_app(onboarding_router.router)
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(cid="5005")
    client = TestClient(app)
    resp = client.post("/api/onboarding/attempts/not-a-number/submit", json={"answers": []})
    assert resp.status_code == 400
    assert resp.json()["code"] == "INVALID_ATTEMPT_ID"
    resp = client.post("/api/onboarding/attempts/12/submit", json={})
    assert resp.status_code == 400
    assert resp.json()["code"] == "INVALID_ANSWERS"
    resp = client.post("/api/onboarding/attempts/12/submit", json={"answers": "oops"})
    assert resp.status_code == 400
    assert resp.json()["code"] == "INVALID_ANSWERS"


# ---------------------------------------------------------------------------
# /auth/fsd-token 门禁接线
# ---------------------------------------------------------------------------
def _fsd_token_client(monkeypatch, gate_allowed: bool):
    app = FastAPI()
    app.include_router(auth_router.router, prefix="/api")
    app.dependency_overrides[get_db] = _fake_db
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(cid="9001", username="newbie")
    app.dependency_overrides[auth_router.fsd_token_limiter] = lambda: None

    calls = {"gate": [], "issue": 0}

    async def fake_find_user_public(_db, cid):  # noqa: ANN001
        return {"cid": cid, "fsdLevel": 0}

    async def fake_gate(_db, cid):  # noqa: ANN001
        calls["gate"].append(cid)
        return gate_allowed

    async def fake_issue(_db, cid, level, ip):  # noqa: ANN001
        calls["issue"] += 1
        return {"token": "fsd-test-token", "expiresIn": 300}

    monkeypatch.setattr(auth_router.users, "find_user_public", fake_find_user_public)
    monkeypatch.setattr(auth_router.onboarding_service, "check_fsd_gate", fake_gate)
    monkeypatch.setattr(auth_router.fsd_token_service, "issue_token", fake_issue)
    return TestClient(app), calls


def test_fsd_token_denied_when_onboarding_not_completed(monkeypatch) -> None:
    client, calls = _fsd_token_client(monkeypatch, gate_allowed=False)
    resp = client.post("/api/auth/fsd-token")
    assert resp.status_code == 403
    body = resp.json()
    assert body == {"success": False, "message": "请先完成首连规则入门", "code": "ONBOARDING_REQUIRED"}
    assert calls["gate"] == ["9001"]
    assert calls["issue"] == 0, "未通过门禁时不得签发 FSD Token"


def test_fsd_token_issued_when_onboarding_passed_or_exempt(monkeypatch) -> None:
    client, calls = _fsd_token_client(monkeypatch, gate_allowed=True)
    resp = client.post("/api/auth/fsd-token")
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert body["data"]["token"] == "fsd-test-token"
    assert calls["gate"] == ["9001"]
    assert calls["issue"] == 1
