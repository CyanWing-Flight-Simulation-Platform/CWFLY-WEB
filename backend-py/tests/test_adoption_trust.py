"""G 模块：公共信任层 —— 纯规则/脱敏投影单测 + 路由权限接线测试（不连 DB、不联网）。"""
from __future__ import annotations

import datetime as dt
import json

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.db.session import get_db
from app.deps import AuthFailure, CurrentUser, get_current_user, get_verified_user
from app.routers import trust as trust_router
from app.services import trust_service as ts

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
# 公开名录脱敏投影（纯函数）
# ---------------------------------------------------------------------------
def _roster_row(cid: str, username: str, qualification: str, scope: str = "", **extra) -> dict:
    row = {
        "cid": cid,
        "username": username,
        "qualification": qualification,
        "scope": scope,
        "realname": "真实姓名-" + cid,
        "email": f"secret-{cid}@example.com",
        "qq": "qq-" + cid,
        "latitude": 39.9042,
        "longitude": 116.4074,
        "password": "hash-" + cid,
        "token": "token-" + cid,
    }
    row.update(extra)
    return row


def test_roster_projection_never_leaks_sensitive_fields() -> None:
    rows = [
        _roster_row("1001", "飞行小明", "pilot.basic", ""),
        _roster_row("1001", "飞行小明", "atc.seat.TWR", "ZBAA"),
        _roster_row("1001", "飞行小明", "atc.seat.TWR", "ZBAA"),  # 重复资格应去重
        _roster_row("1002", "塔台小红", "atc.seat.GND", "ZBAA"),
        _roster_row("1003", "塔台小红", "atc.seat.GND", "ZBAA"),  # 同名不同 cid 不合并
    ]
    out = ts.project_roster(rows, limit=200)
    assert len(out) == 3
    for item in out:
        assert set(item) == {"displayName", "qualifications", "roleLabel"}
        for qualification in item["qualifications"]:
            assert set(qualification) == {"qualification", "scope"}

    dumped = json.dumps(out, ensure_ascii=False)
    for secret in (
        "1001",
        "1002",
        "1003",
        "真实姓名",
        "secret-",
        "@example.com",
        "qq-",
        "39.9042",
        "116.4074",
        "hash-",
        "token-",
        "password",
        "realname",
        "email",
        "cid",
    ):
        assert secret not in dumped, f"公开名录泄露敏感字段：{secret}"

    first = out[0]
    assert first["displayName"] == "飞行小明"
    assert first["roleLabel"] == "塔台管制员"  # 塔台席位优先于飞行员
    assert first["qualifications"] == [
        {"qualification": "pilot.basic", "scope": ""},
        {"qualification": "atc.seat.TWR", "scope": "ZBAA"},
    ]
    assert out[1]["displayName"] == "塔台小红"
    assert out[1]["roleLabel"] == "地面管制员"


def test_roster_projection_empty_and_limit_clamp() -> None:
    assert ts.project_roster([], 200) == []
    rows = [_roster_row(str(1000 + i), f"用户{i}", "pilot.basic") for i in range(5)]
    assert len(ts.project_roster(rows, 2)) == 2
    assert len(ts.project_roster(rows, 0)) == 1  # 下限 1
    assert len(ts.project_roster(rows, -5)) == 1
    assert len(ts.project_roster(rows, 9999)) == 5  # 不超过行数
    assert len(ts.project_roster(rows, "bad")) == 5  # 非法 limit 回退默认值
    # 空 cid / 空 qualification 的行被跳过
    mixed = [
        _roster_row("", "无cid", "pilot.basic"),
        _roster_row("2001", "无资格", ""),
        _roster_row("2002", "正常用户", "pilot.basic"),
    ]
    out = ts.project_roster(mixed, 10)
    assert [item["displayName"] for item in out] == ["正常用户"]


def test_roster_display_name_fallback_never_uses_cid() -> None:
    rows = [
        _roster_row("3001", "", "pilot.basic", callsign="B-1001"),
        _roster_row("3002", "", "pilot.basic"),
    ]
    out = ts.project_roster(rows, 10)
    assert out[0]["displayName"] == "B-1001"
    assert out[1]["displayName"] == "未命名成员"
    dumped = json.dumps(out, ensure_ascii=False)
    assert "3001" not in dumped and "3002" not in dumped


def test_role_label_priority_and_fallback() -> None:
    assert ts.role_label(["atc.seat.GND"]) == "地面管制员"
    assert ts.role_label(["atc.seat.GND", "atc.seat.TWR"]) == "塔台管制员"
    assert ts.role_label(["atc.seat.APP", "atc.seat.TWR"]) == "进近管制员"
    assert ts.role_label(["atc.seat.CTR", "atc.seat.APP"]) == "区域管制员"
    assert ts.role_label(["atc.seat.DEL", "atc.trainee"]) == "放行管制员"
    assert ts.role_label(["atc.examiner", "atc.seat.TWR"]) == "考官"
    assert ts.role_label(["atc.instructor", "atc.seat.APP"]) == "教员"
    assert ts.role_label(["atc.mentor"]) == "带教"
    assert ts.role_label(["pilot.basic"]) == "飞行员"
    assert ts.role_label(["atc.trainee"]) == "ATC 学员"
    assert ts.role_label(["event.controller"]) == "活动管制员"
    assert ts.role_label([]) == "成员"
    assert ts.role_label(["unknown.qualification"]) == "成员"
    assert ts.role_label([{"qualification": "atc.seat.GND", "scope": "ZBAA"}]) == "地面管制员"


# ---------------------------------------------------------------------------
# 文档摘要 / 摘要文本（纯函数）
# ---------------------------------------------------------------------------
def test_excerpt_markdown_strips_markup_and_truncates() -> None:
    md = (
        "# 第一章 总则\n\n"
        "**飞行安全**是底线，详见[运行手册](https://example.com/manual)与`规则`。\n\n"
        "```\nsecret-code-block\n```\n\n"
        "> 引用内容\n\n"
        "- 列表项\n"
    )
    out = ts.excerpt_markdown(md, 120)
    assert "secret-code-block" not in out
    assert "#" not in out and "**" not in out and "`" not in out
    assert "https://example.com" not in out
    assert "飞行安全" in out and "运行手册" in out and "列表项" in out
    assert "\n" not in out
    assert len(out) <= 121
    assert out.endswith("列表项")

    assert ts.excerpt_markdown("短文本") == "短文本"
    long_out = ts.excerpt_markdown("字" * 300, 50)
    assert long_out.endswith("…")
    assert len(long_out) == 51
    assert ts.excerpt_markdown(None) == ""


def test_doc_public_summary_never_contains_full_content() -> None:
    content = "# 标题\n\n" + "正文内容" * 200
    row = {
        "id": 1,
        "slug": "pilot-rules",
        "title": "飞行员守则",
        "category": "飞行",
        "version": "v1.0",
        "status": "published",
        "effectiveAt": NOW,
        "contentMd": content,
        "changelog": "首次发布",
        "updatedBy": "9001",
        "publishedAt": NOW,
        "updatedAt": NOW,
        "createdAt": NOW,
    }
    summary = ts.doc_public_summary(row)
    assert set(summary) == {
        "id",
        "slug",
        "title",
        "category",
        "version",
        "effectiveAt",
        "publishedAt",
        "updatedAt",
        "changelog",
        "excerpt",
    }
    assert "contentMd" not in summary
    assert "contentMd" not in json.dumps(summary, ensure_ascii=False)
    assert len(summary["excerpt"]) < len(content)
    assert summary["excerpt"].endswith("…")
    assert "正文内容" in summary["excerpt"]
    assert summary["effectiveAt"].startswith("2026-12-26T12:00:00")

    detail = ts.doc_public_detail(row)
    assert detail["contentMd"] == content
    assert "updatedBy" not in detail
    admin = ts.doc_admin_view(row)
    assert admin["updatedBy"] == "9001"
    assert admin["createdAt"].startswith("2026-12-26T12:00:00")


def test_incident_and_appeal_views_shape() -> None:
    incident = ts.incident_view(
        {
            "id": 3,
            "title": "官网短时不可用",
            "level": "major",
            "status": "resolved",
            "body": "已恢复",
            "startedAt": NOW,
            "resolvedAt": NOW + dt.timedelta(minutes=5),
            "createdAt": NOW,
        }
    )
    assert set(incident) == {"id", "title", "level", "status", "body", "startedAt", "resolvedAt", "createdAt"}
    assert incident["resolvedAt"].startswith("2026-12-26T12:05:00")

    row = {
        "id": 1,
        "cid": "1001",
        "username": "小明",
        "category": "other",
        "target": "活动 A",
        "reason": "这是一个足够长的申诉理由",
        "status": "pending",
        "resolution": None,
        "reviewedBy": None,
        "createdAt": NOW,
        "reviewedAt": None,
    }
    own = ts.appeal_view(row)
    assert set(own) == {
        "id",
        "category",
        "target",
        "reason",
        "status",
        "resolution",
        "reviewedBy",
        "createdAt",
        "reviewedAt",
    }
    assert "cid" not in own and "username" not in own
    admin = ts.appeal_view(row, admin=True)
    assert admin["cid"] == "1001" and admin["username"] == "小明"


# ---------------------------------------------------------------------------
# 入参校验（纯函数）
# ---------------------------------------------------------------------------
def test_validate_slug_and_version() -> None:
    assert ts.validate_slug(" Pilot-Rules ") == "pilot-rules"
    assert ts.validate_slug("a") == "a"
    assert ts.validate_version(" v1.0 ") == "v1.0"
    for bad in ("", None, "Bad Slug", "../x", "x" * 65, "中文", "a/b", "a b"):
        with pytest.raises(ts.ValidationError):
            ts.validate_slug(bad)
    for bad in ("", None, "v 1", "v" * 33, "版本一", "a/b"):
        with pytest.raises(ts.ValidationError):
            ts.validate_version(bad)


def test_validate_doc_payload_valid_and_draft() -> None:
    data = ts.validate_doc_payload(
        {
            "slug": " Pilot-Rules ",
            "title": " 飞行员守则 ",
            "category": " 飞行 ",
            "version": " v1.0 ",
            "effectiveAt": "2026-12-01T08:00:00Z",
            "contentMd": "# 正文\n内容",
            "changelog": " 首次发布 ",
            "publish": True,
        }
    )
    assert data["slug"] == "pilot-rules"
    assert data["title"] == "飞行员守则"
    assert data["category"] == "飞行"
    assert data["version"] == "v1.0"
    assert data["effectiveAt"] == dt.datetime(2026, 12, 1, 8, 0, 0)
    assert data["contentMd"] == "# 正文\n内容"
    assert data["changelog"] == "首次发布"
    assert data["publish"] is True

    draft = ts.validate_doc_payload({"slug": "draft-doc", "title": "草稿", "category": "其他", "version": "v2"})
    assert draft["publish"] is False
    assert draft["contentMd"] == ""
    assert draft["effectiveAt"] is None
    # 字符串/数字形式的 publish 宽松转 bool
    draft_true = ts.validate_doc_payload(
        {"slug": "d2", "title": "t", "category": "c", "version": "v2", "contentMd": "x", "publish": "true"}
    )
    assert draft_true["publish"] is True


@pytest.mark.parametrize(
    "overrides",
    [
        {"slug": ""},
        {"slug": "Bad Slug"},
        {"slug": "../x"},
        {"title": ""},
        {"title": "x" * 192},
        {"category": ""},
        {"category": "c" * 65},
        {"version": ""},
        {"version": "v 1"},
        {"effectiveAt": "not-a-date"},
        {"contentMd": 123},
        {"changelog": 123},
        {"changelog": "x" * 5001},
    ],
)
def test_validate_doc_payload_rejects_bad_fields(overrides) -> None:
    payload = {
        "slug": "valid-doc",
        "title": "标题",
        "category": "分类",
        "version": "v1",
        "contentMd": "正文",
        "publish": False,
    }
    payload.update(overrides)
    with pytest.raises(ts.ValidationError):
        ts.validate_doc_payload(payload)


def test_validate_doc_payload_publish_requires_content() -> None:
    with pytest.raises(ts.ValidationError):
        ts.validate_doc_payload(
            {"slug": "valid-doc", "title": "标题", "category": "分类", "version": "v1", "contentMd": "   ", "publish": True}
        )
    with pytest.raises(ts.ValidationError):
        ts.validate_doc_payload("not-a-dict")


def test_validate_changelog_payload() -> None:
    data = ts.validate_changelog_payload({"version": "v1.2", "title": " 更新 ", "body": " 内容 "})
    assert data == {"version": "v1.2", "title": "更新", "body": "内容"}
    for bad in (
        None,
        {},
        {"version": "v1", "title": "", "body": "x"},
        {"version": "v 1", "title": "t", "body": "x"},
        {"version": "v1", "title": "x" * 192, "body": "x"},
        {"version": "v1", "title": "t", "body": ""},
        {"version": "v1", "title": "t", "body": "x" * 20001},
        {"version": "v1", "title": "t", "body": 123},
    ):
        with pytest.raises(ts.ValidationError):
            ts.validate_changelog_payload(bad)


def test_validate_status_payload() -> None:
    data = ts.validate_status_payload(
        {"level": "degraded", "summary": " 部分服务波动 ", "components": [{"name": "官网", "status": "degraded"}]}
    )
    assert data["level"] == "degraded"
    assert data["summary"] == "部分服务波动"
    assert data["components"] == [{"name": "官网", "status": "degraded"}]

    # 省略 components 时保留当前组件；无当前值则为 []
    keep = ts.validate_status_payload({"level": "operational", "summary": ""}, [{"name": "旧组件"}])
    assert keep["components"] == [{"name": "旧组件"}]
    empty = ts.validate_status_payload({"level": "maintenance"})
    assert empty["components"] == []
    assert empty["summary"] == ""
    dict_components = ts.validate_status_payload({"level": "operational", "components": {"api": "ok"}})
    assert dict_components["components"] == {"api": "ok"}

    with pytest.raises(ts.ValidationError):
        ts.validate_status_payload(None)
    for bad_level in ("", "ok", "healthy", "error", None, "unknown"):
        with pytest.raises(ts.ValidationError):
            ts.validate_status_payload({"level": bad_level})
    with pytest.raises(ts.ValidationError):
        ts.validate_status_payload({"level": "operational", "summary": "x" * 501})
    with pytest.raises(ts.ValidationError):
        ts.validate_status_payload({"level": "operational", "summary": 123})
    with pytest.raises(ts.ValidationError):
        ts.validate_status_payload({"level": "operational", "components": "not-json"})
    with pytest.raises(ts.ValidationError):
        ts.validate_status_payload({"level": "operational", "components": {"x": object()}})
    with pytest.raises(ts.ValidationError):
        ts.validate_status_payload({"level": "operational", "components": ["x" * 20001]})


def test_validate_incident_create_and_resolve() -> None:
    data = ts.validate_incident_create({"title": " 官网短时不可用 ", "level": "major", "body": " 正在排查 "}, now=NOW)
    assert data == {
        "title": "官网短时不可用",
        "body": "正在排查",
        "level": "major",
        "status": "investigating",
        "startedAt": NOW,
    }
    defaults = ts.validate_incident_create({"title": "小故障", "body": "说明"}, now=NOW)
    assert defaults["level"] == "minor"
    assert defaults["status"] == "investigating"
    started = ts.validate_incident_create(
        {"title": "小故障", "body": "说明", "startedAt": "2026-12-01T08:00:00Z", "status": "identified"}, now=NOW
    )
    assert started["startedAt"] == dt.datetime(2026, 12, 1, 8, 0, 0)
    assert started["status"] == "identified"

    for bad in (
        None,
        {},
        {"title": "", "body": "x"},
        {"title": "x" * 192, "body": "x"},
        {"title": "x", "body": ""},
        {"title": "x", "body": 123},
        {"title": "x", "body": "x" * 10001},
        {"title": "x", "body": "x", "level": "catastrophic"},
        {"title": "x", "body": "x", "status": "open"},
        {"title": "x", "body": "x", "startedAt": "not-a-date"},
    ):
        with pytest.raises(ts.ValidationError):
            ts.validate_incident_create(bad, now=NOW)

    assert ts.validate_incident_resolve(None) == {"body": ""}
    assert ts.validate_incident_resolve({}) == {"body": ""}
    assert ts.validate_incident_resolve({"body": " 已恢复 "}) == {"body": "已恢复"}
    for bad in ("not-a-dict", {"body": 123}, {"body": "x" * 10001}):
        with pytest.raises(ts.ValidationError):
            ts.validate_incident_resolve(bad)

    assert ts.can_resolve_incident("investigating") is True
    assert ts.can_resolve_incident("identified") is True
    assert ts.can_resolve_incident("monitoring") is True
    assert ts.can_resolve_incident("resolved") is False
    assert ts.can_resolve_incident("bogus") is False
    assert ts.can_resolve_incident(None) is False


def test_validate_appeal_payload() -> None:
    data = ts.validate_appeal_payload(
        {"category": " other ", "target": " 活动 A ", "reason": " 这是十个字的申诉理由 "}
    )
    assert data == {"category": "other", "target": "活动 A", "reason": "这是十个字的申诉理由"}

    # 边界：恰好 10 字通过、9 字拒绝；恰好 2000 字通过、2001 字拒绝
    ten = "一二三四五六七八九十"
    assert ts.validate_appeal_payload({"category": "c", "target": "t", "reason": ten})["reason"] == ten
    with pytest.raises(ts.ValidationError):
        ts.validate_appeal_payload({"category": "c", "target": "t", "reason": ten[:9]})
    assert len(ts.validate_appeal_payload({"category": "c", "target": "t", "reason": "理" * 2000})["reason"]) == 2000
    with pytest.raises(ts.ValidationError):
        ts.validate_appeal_payload({"category": "c", "target": "t", "reason": "理" * 2001})

    for bad in (
        None,
        {},
        {"category": "", "target": "t", "reason": ten},
        {"category": "c" * 33, "target": "t", "reason": ten},
        {"category": "c\x00", "target": "t", "reason": ten},
        {"category": "c", "target": "", "reason": ten},
        {"category": "c", "target": "t" * 201, "reason": ten},
        {"category": "c", "target": "t", "reason": "  " + ten[:9] + "  "},
        {"category": "c", "target": "t", "reason": 123},
        {"category": "c", "target": "t"},
    ):
        with pytest.raises(ts.ValidationError):
            ts.validate_appeal_payload(bad)


def test_validate_appeal_decision_and_state() -> None:
    assert ts.validate_appeal_decision({"decision": "accepted", "resolution": " 属实，已更正 "}) == {
        "decision": "accepted",
        "resolution": "属实，已更正",
    }
    assert ts.validate_appeal_decision({"decision": "REJECTED", "resolution": "不符合规则"})["decision"] == "rejected"
    for bad in (
        None,
        {},
        {"decision": "approved", "resolution": "x"},
        {"decision": "", "resolution": "x"},
        {"decision": "accepted", "resolution": ""},
        {"decision": "accepted", "resolution": "   "},
        {"decision": "rejected", "resolution": "x" * 2001},
        {"decision": "rejected", "resolution": 123},
    ):
        with pytest.raises(ts.ValidationError):
            ts.validate_appeal_decision(bad)

    assert ts.can_resolve_appeal("pending") is True
    assert ts.can_resolve_appeal("accepted") is False
    assert ts.can_resolve_appeal("rejected") is False
    assert ts.can_resolve_appeal(None) is False

    assert ts.is_self_appeal("1001", "1001") is True
    assert ts.is_self_appeal(1001, "1001") is True
    assert ts.is_self_appeal("1001", "1002") is False
    assert ts.is_self_appeal("", "") is False
    assert ts.is_self_appeal("", "1002") is False


def test_appeal_daily_rate_limit() -> None:
    three = [
        NOW - dt.timedelta(hours=1),
        NOW - dt.timedelta(hours=5),
        NOW - dt.timedelta(hours=20),
    ]
    assert ts.count_recent_appeals(three, NOW) == 3
    assert ts.appeal_rate_limited(three, NOW) is True
    # 最早一条（20 小时前）再过 4 小时滑出 24h 窗口
    assert ts.appeal_retry_after_seconds(three, NOW) == 4 * 3600

    two = three[1:]
    assert ts.appeal_rate_limited(two, NOW) is False
    assert ts.appeal_retry_after_seconds(two, NOW) == 0

    # 恰好 24 小时前的不计入
    assert ts.count_recent_appeals(three + [NOW - dt.timedelta(hours=24)], NOW) == 3
    # 4 条在窗口内：需第 2 早的（10 小时前）滑出 → 14 小时
    four = [
        NOW - dt.timedelta(hours=20),
        NOW - dt.timedelta(hours=10),
        NOW - dt.timedelta(hours=5),
        NOW - dt.timedelta(hours=1),
    ]
    assert ts.appeal_rate_limited(four, NOW) is True
    assert ts.appeal_retry_after_seconds(four, NOW) == 14 * 3600
    assert ts.appeal_rate_limited([], NOW) is False
    assert ts.appeal_retry_after_seconds([], NOW) == 0


def test_validate_filters() -> None:
    assert ts.validate_appeal_status_filter("") == ""
    assert ts.validate_appeal_status_filter("all") == ""
    assert ts.validate_appeal_status_filter(" Pending ") == "pending"
    assert ts.validate_appeal_status_filter("accepted") == "accepted"
    with pytest.raises(ts.ValidationError):
        ts.validate_appeal_status_filter("bogus")
    assert ts.validate_doc_status_filter("") == ""
    assert ts.validate_doc_status_filter("all") == ""
    assert ts.validate_doc_status_filter("published") == "published"
    with pytest.raises(ts.ValidationError):
        ts.validate_doc_status_filter("removed")


# ---------------------------------------------------------------------------
# Schema / 路由注册
# ---------------------------------------------------------------------------
def test_schema_statements_and_seed_are_growth_only() -> None:
    assert len(ts.SCHEMA_STATEMENTS) == 5
    assert set(ts.SCHEMA_TABLES) == {
        "growth_policy_docs",
        "growth_changelog",
        "growth_system_status",
        "growth_status_incidents",
        "growth_appeals",
    }
    joined = "\n".join(ts.SCHEMA_STATEMENTS)
    for name in ts.SCHEMA_TABLES:
        assert f"CREATE TABLE IF NOT EXISTS `{name}`" in joined
    for stmt in ts.SCHEMA_STATEMENTS:
        assert stmt.startswith("CREATE TABLE IF NOT EXISTS `growth_")
        for forbidden in ("DROP ", "ALTER ", "TRUNCATE ", "DELETE "):
            assert forbidden not in stmt.upper()
    assert "UNIQUE KEY `uq_growth_policy_docs_slug_version` (`slug`,`version`)" in joined
    for col in (
        "contentMd",
        "effectiveAt",
        "publishedAt",
        "componentsJson",
        "resolvedAt",
        "reviewedBy",
        "reviewedAt",
        "resolution",
    ):
        assert f"`{col}`" in joined

    # ensure 只写默认 operational 状态，绝不 seed 制度正文
    assert ts.DEFAULT_SYSTEM_STATUS["level"] == "operational"
    assert ts.DEFAULT_SYSTEM_STATUS["components"] == []
    assert ts.STATUS_SEED_SQL.startswith("INSERT INTO `growth_system_status`")
    assert "'operational'" in ts.STATUS_SEED_SQL
    assert "growth_policy_docs" not in ts.STATUS_SEED_SQL
    assert "growth_changelog" not in ts.STATUS_SEED_SQL
    assert "INSERT INTO `growth_policy_docs`" not in joined
    assert "INSERT INTO `growth_policy_docs`" not in ts.STATUS_SEED_SQL
    # 没有捏造制度文档的常量
    assert not hasattr(ts, "DEFAULT_POLICY_DOCS")
    assert not hasattr(ts, "DEFAULT_DOCS")


def test_router_registers_all_contract_routes() -> None:
    expected = {
        ("GET", "/trust/docs"),
        ("GET", "/trust/docs/{slug}"),
        ("GET", "/trust/changelog"),
        ("GET", "/trust/status"),
        ("GET", "/trust/roster"),
        ("POST", "/trust/appeals"),
        ("GET", "/trust/appeals/me"),
        ("POST", "/trust/appeals/{appeal_id}/resolve"),
        ("GET", "/trust/admin/docs"),
        ("POST", "/trust/admin/docs"),
        ("POST", "/trust/admin/changelog"),
        ("PUT", "/trust/admin/status"),
        ("POST", "/trust/admin/incidents"),
        ("POST", "/trust/admin/incidents/{incident_id}/resolve"),
        ("GET", "/trust/admin/appeals"),
    }
    assert _routes(trust_router.router, "/trust") == expected


# ---------------------------------------------------------------------------
# 路由级：公开接口、权限、校验（不触达 DB）
# ---------------------------------------------------------------------------
def test_public_endpoints_work_without_login(monkeypatch) -> None:
    app = _make_app(trust_router.router)
    client = TestClient(app)
    seen: dict = {}

    async def fake_docs(db, category="", limit=100):  # noqa: ANN001
        seen["docs"] = (category, limit)
        return [{"id": 1, "slug": "pilot-rules"}]

    async def fake_doc(db, slug, version=""):  # noqa: ANN001
        seen["doc"] = (slug, version)
        return {"slug": slug, "version": version or "v1", "contentMd": "# 正文"} if slug == "pilot-rules" else None

    async def fake_changelog(db, limit=20):  # noqa: ANN001
        seen["changelog"] = limit
        return [{"id": 1, "version": "v1", "title": "更新"}]

    async def fake_status(db):  # noqa: ANN001
        return {"level": "operational", "summary": "", "components": [], "incidents": []}

    async def fake_roster(db, limit=200):  # noqa: ANN001
        seen["roster"] = limit
        return [{"displayName": "飞行小明", "qualifications": [], "roleLabel": "飞行员"}]

    monkeypatch.setattr(trust_router.ts, "list_public_docs", fake_docs)
    monkeypatch.setattr(trust_router.ts, "get_public_doc", fake_doc)
    monkeypatch.setattr(trust_router.ts, "list_public_changelog", fake_changelog)
    monkeypatch.setattr(trust_router.ts, "get_public_status", fake_status)
    monkeypatch.setattr(trust_router.ts, "get_public_roster", fake_roster)

    resp = client.get("/api/trust/docs", params={"category": "飞行", "limit": 5})
    assert resp.status_code == 200
    assert resp.json()["success"] is True and resp.json()["data"][0]["slug"] == "pilot-rules"
    assert seen["docs"] == ("飞行", 5)

    resp = client.get("/api/trust/docs/pilot-rules", params={"version": "v1.2"})
    assert resp.status_code == 200
    assert resp.json()["data"]["contentMd"] == "# 正文"
    assert seen["doc"] == ("pilot-rules", "v1.2")

    resp = client.get("/api/trust/docs/not-exist")
    assert resp.status_code == 404
    assert resp.json()["success"] is False and resp.json()["code"] == "DOC_NOT_FOUND"

    resp = client.get("/api/trust/changelog", params={"limit": 5})
    assert resp.status_code == 200 and resp.json()["data"][0]["title"] == "更新"
    assert seen["changelog"] == 5

    resp = client.get("/api/trust/status")
    assert resp.status_code == 200 and resp.json()["data"]["level"] == "operational"

    resp = client.get("/api/trust/roster", params={"limit": 7})
    assert resp.status_code == 200
    assert resp.json()["data"][0] == {"displayName": "飞行小明", "qualifications": [], "roleLabel": "飞行员"}
    assert seen["roster"] == 7


def test_appeals_require_login() -> None:
    app = _make_app(trust_router.router)
    client = TestClient(app)
    resp = client.post(
        "/api/trust/appeals", json={"category": "other", "target": "活动 A", "reason": "这是一个足够长的申诉理由"}
    )
    assert resp.status_code == 401
    assert client.get("/api/trust/appeals/me").status_code == 401


def _admin_client(app: FastAPI, user: CurrentUser) -> TestClient:
    app.dependency_overrides[get_verified_user] = lambda: user
    return TestClient(app)


def test_admin_routes_require_capabilities() -> None:
    app = _make_app(trust_router.router)
    client = _admin_client(app, CurrentUser(cid="1001", rating=1, permissions=""))
    requests = [
        ("GET", "/api/trust/admin/docs", None),
        ("POST", "/api/trust/admin/docs", {}),
        ("POST", "/api/trust/admin/changelog", {}),
        ("PUT", "/api/trust/admin/status", {}),
        ("POST", "/api/trust/admin/incidents", {}),
        ("POST", "/api/trust/admin/incidents/1/resolve", {}),
        ("GET", "/api/trust/admin/appeals", None),
        ("POST", "/api/trust/appeals/1/resolve", {}),
    ]
    for method, path, body in requests:
        resp = client.request(method, path, json=body) if body is not None else client.request(method, path)
        assert resp.status_code == 403, (method, path, resp.text)
        assert resp.json()["success"] is False


def test_docs_publish_capability_from_staff_but_not_governance_review() -> None:
    app = _make_app(trust_router.router)
    client = _admin_client(app, CurrentUser(cid="2002", rating=1, permissions="staff"))
    # staff → docs.publish 通过 capability；坏入参 → 400（触达 DB 前校验）
    resp = client.put("/api/trust/admin/status", json={"level": "broken"})
    assert resp.status_code == 400
    assert resp.json()["code"] == "INVALID_INPUT"
    resp = client.post("/api/trust/admin/docs", json={})
    assert resp.status_code == 400
    resp = client.post("/api/trust/admin/changelog", json={})
    assert resp.status_code == 400
    resp = client.post("/api/trust/admin/incidents", json={})
    assert resp.status_code == 400
    # staff 无 governance.review（需 rating >= 11）
    assert client.get("/api/trust/admin/appeals").status_code == 403
    assert client.post("/api/trust/appeals/1/resolve", json={}).status_code == 403


def test_governance_review_capability_for_rating_11_and_validation_before_db() -> None:
    app = _make_app(trust_router.router)
    client = _admin_client(app, CurrentUser(cid="9001", rating=11, permissions=""))
    # 非法 ID / 状态筛选 → 400（未触达 DB）
    resp = client.post("/api/trust/appeals/not-a-number/resolve", json={})
    assert resp.status_code == 400 and resp.json()["code"] == "INVALID_APPEAL_ID"
    resp = client.get("/api/trust/admin/appeals", params={"status": "bogus"})
    assert resp.status_code == 400
    resp = client.post("/api/trust/appeals/12/resolve", json={"decision": "maybe", "resolution": "x"})
    assert resp.status_code == 400
    resp = client.post("/api/trust/appeals/12/resolve", json={"decision": "accepted", "resolution": " "})
    assert resp.status_code == 400
    resp = client.post("/api/trust/admin/incidents/not-a-number/resolve", json={})
    assert resp.status_code == 400 and resp.json()["code"] == "INVALID_INCIDENT_ID"


def test_appeal_submit_validates_before_db() -> None:
    app = _make_app(trust_router.router)
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(cid="5005")
    client = TestClient(app)
    resp = client.post(
        "/api/trust/appeals", json={"category": "other", "target": "活动 A", "reason": "太短"}
    )
    assert resp.status_code == 400
    body = resp.json()
    assert body["success"] is False and body["code"] == "INVALID_INPUT"
    assert "10" in body["message"] and "2000" in body["message"]

    resp = client.post("/api/trust/appeals", json={"category": "other", "target": "活动 A", "reason": "理" * 2001})
    assert resp.status_code == 400

    resp = client.post("/api/trust/appeals", json={"category": "", "target": "", "reason": "这是一个足够长的申诉理由"})
    assert resp.status_code == 400
