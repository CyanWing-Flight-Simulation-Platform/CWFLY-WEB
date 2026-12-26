"""H 模块单测：客户端发布校验 / 公开投影脱敏 / OIDC 细 scope 并集。

全部为纯函数与进程内路由测试：不连数据库、不访问网络。
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from app.config import settings
from app.services import oauth2
from app.services import open_service as osvc

NARROW_SCOPES = ("public:read", "logbook:read", "flightplans:read")
LEGACY_SCOPES = ("profile", "email", "qq", "openid")


def _release_payload(**overrides):
    data = {
        "channel": "stable",
        "platform": "win",
        "version": "2.4.0",
        "url": "https://downloads.cwflysim.cn/client/CWFLY-Setup-2.4.0.exe",
        "sha256": "a" * 64,
        "signature": "MEUCIQ-example-signature",
        "notes": "修复若干问题",
    }
    data.update(overrides)
    return data


# --------------------------------------------------------------------------- #
# OIDC scope 目录
# --------------------------------------------------------------------------- #
def test_scope_labels_registered_with_chinese_descriptions():
    for scope in NARROW_SCOPES:
        assert scope in oauth2.SCOPE_LABELS
        label = oauth2.SCOPE_LABELS[scope]
        assert isinstance(label, str) and label and label != scope
        assert any("\u4e00" <= ch <= "\u9fff" for ch in label), f"{scope} 需要中文说明"
    for scope in LEGACY_SCOPES:
        assert scope in oauth2.SCOPE_LABELS


def test_oauth2_scopes_union_keeps_legacy_and_adds_narrow():
    scopes = settings.oauth2_scopes
    assert isinstance(scopes, list)
    assert len(scopes) == len(set(scopes)), "scope 不应重复"
    for scope in (*LEGACY_SCOPES, *NARROW_SCOPES):
        assert scope in scopes
    # 不把宽 scope 悄悄加入白名单
    for wide in ("admin", "write", "*", "platform"):
        assert wide not in scopes


def test_parse_scope_for_accepts_narrow_scopes():
    allowed = list(NARROW_SCOPES)
    assert oauth2.parse_scope_for("public:read logbook:read", allowed) == [
        "public:read",
        "logbook:read",
    ]
    assert oauth2.parse_scope_for("public:read admin.write", allowed) is None
    assert oauth2.parse_scope("flightplans:read") == ["flightplans:read"]
    assert oauth2.parse_scope("public:read unknown:scope") is None


def test_scope_catalog_matches_settings_and_is_honest():
    catalog = osvc.scope_catalog()
    assert [item["scope"] for item in catalog] == list(settings.oauth2_scopes)
    by_scope = {item["scope"]: item for item in catalog}
    for scope in NARROW_SCOPES:
        item = by_scope[scope]
        assert item["label"] == oauth2.SCOPE_LABELS[scope]
        assert item["readOnly"] is True
        assert item["enforced"] is False, "窄 scope 仅目录登记，不宣称已强制"
        assert item["sensitiveClaims"] is False
        assert len(item["description"]) > 10
    assert by_scope["email"]["sensitiveClaims"] is True
    assert by_scope["qq"]["sensitiveClaims"] is True
    # 目录中的说明不承诺写入权限
    for scope in NARROW_SCOPES:
        desc = by_scope[scope]["description"]
        assert "写入" in desc and ("不" in desc)


def test_narrow_scopes_only_catalog_not_new_claims():
    # userinfo 的敏感字段仍只由 email / qq 触发；新增窄 scope 不会授予它们。
    import inspect

    from app.services import oauth2 as oauth_module

    source = inspect.getsource(oauth_module.user_profile)
    for scope in NARROW_SCOPES:
        assert scope not in source
    assert 'profile["email"]' in source and '"email" in granted' in source
    assert 'profile["qq"]' in source and '"qq" in granted' in source


# --------------------------------------------------------------------------- #
# 客户端发布：payload 校验
# --------------------------------------------------------------------------- #
def test_release_validation_accepts_valid_payload_and_ignores_published():
    clean = osvc.validate_release_payload(_release_payload(published=1, id=99, createdBy="x"))
    assert clean == {
        "channel": "stable",
        "platform": "win",
        "version": "2.4.0",
        "url": "https://downloads.cwflysim.cn/client/CWFLY-Setup-2.4.0.exe",
        "sha256": "a" * 64,
        "signature": "MEUCIQ-example-signature",
        "notes": "修复若干问题",
    }
    assert "published" not in clean and "id" not in clean and "createdBy" not in clean


def test_release_validation_normalizes_case_and_optional_fields():
    data = _release_payload(
        channel="BETA",
        platform="MAC",
        sha256="ABCDEF" + "0" * 58,
        version="v2.4.0-beta.1",
    )
    data.pop("signature")
    data.pop("notes")
    clean = osvc.validate_release_payload(data)
    assert clean["channel"] == "beta"
    assert clean["platform"] == "mac"
    assert clean["sha256"] == "abcdef" + "0" * 58
    assert clean["version"] == "v2.4.0-beta.1"
    assert clean["signature"] == "" and clean["notes"] == ""


@pytest.mark.parametrize(
    "overrides",
    [
        {"sha256": "a" * 63},
        {"sha256": "a" * 65},
        {"sha256": "g" * 64},
        {"sha256": "z" * 64},
        {"sha256": ""},
        {"sha256": "a" * 63 + " "},
        {"url": "http://downloads.cwflysim.cn/x.exe"},
        {"url": "ftp://downloads.cwflysim.cn/x.exe"},
        {"url": "javascript:alert(1)"},
        {"url": "https://"},
        {"url": "https:///x.exe"},
        {"url": "https://user:pass@downloads.cwflysim.cn/x.exe"},
        {"url": "https://downloads.cwflysim.cn/x.exe with space"},
        {"url": "https://downloads.cwflysim.cn/x.exe\nnext"},
        {"url": ""},
        {"channel": "nightly"},
        {"channel": ""},
        {"platform": "android"},
        {"platform": "ios"},
        {"platform": ""},
        {"version": ""},
        {"version": "../2.4.0"},
        {"version": "2.4.0 beta"},
        {"version": "v" * 65},
        {"version": 240},
        {"signature": 123},
        {"signature": "s" * 513},
        {"notes": 42},
        {"notes": "n" * 4001},
        {"url": 123},
        {"sha256": None},
    ],
)
def test_release_validation_rejects_invalid(overrides):
    data = _release_payload(**overrides)
    with pytest.raises(osvc.OpenError) as excinfo:
        osvc.validate_release_payload(data)
    assert excinfo.value.status_code == 400


@pytest.mark.parametrize("missing", ["channel", "platform", "version", "url", "sha256"])
def test_release_validation_requires_core_fields(missing):
    data = _release_payload()
    data.pop(missing)
    with pytest.raises(osvc.OpenError) as excinfo:
        osvc.validate_release_payload(data)
    assert excinfo.value.status_code == 400
    assert missing in excinfo.value.message


def test_release_validation_rejects_non_dict():
    for bad in (None, [], "x", 1):
        with pytest.raises(osvc.OpenError):
            osvc.validate_release_payload(bad)


def test_release_validation_allows_signed_https_with_port_and_query():
    clean = osvc.validate_release_payload(
        _release_payload(url="https://cdn.cwflysim.cn:8443/releases/win/2.4.0.exe?sig=abc")
    )
    assert clean["url"].startswith("https://cdn.cwflysim.cn:8443/")


def test_release_filter_validation():
    assert osvc.validate_release_filters("", "") == ("", "")
    assert osvc.validate_release_filters("BETA", "Linux") == ("beta", "linux")
    with pytest.raises(osvc.OpenError):
        osvc.validate_release_filters("nightly", "")
    with pytest.raises(osvc.OpenError):
        osvc.validate_release_filters("", "android")


# --------------------------------------------------------------------------- #
# 客户端发布：公开投影（未发布不可暴露）
# --------------------------------------------------------------------------- #
def _release_row(**overrides):
    row = {
        "id": 7,
        "channel": "stable",
        "platform": "win",
        "version": "2.4.0",
        "url": "https://downloads.cwflysim.cn/client/2.4.0.exe",
        "sha256": "b" * 64,
        "signature": "sig",
        "notes": "notes",
        "published": 1,
        "publishedAt": dt.datetime(2026, 12, 20, 8, 0, 0),
        "createdAt": dt.datetime(2026, 12, 19, 8, 0, 0),
        "createdBy": "admin-cid-42",
    }
    row.update(overrides)
    return row


def test_public_release_projection_whitelist_and_no_admin_fields():
    item = osvc.release_public(_release_row())
    assert set(item) == {
        "id",
        "channel",
        "platform",
        "version",
        "url",
        "sha256",
        "signature",
        "notes",
        "publishedAt",
        "createdAt",
    }
    assert item["publishedAt"].endswith("Z")
    assert "createdBy" not in item and "published" not in item
    assert "admin-cid-42" not in json.dumps(item, ensure_ascii=False)


@pytest.mark.parametrize("flag", [0, False, "0", None, 2])
def test_public_release_projection_rejects_unpublished(flag):
    row = _release_row()
    if flag is None:
        row.pop("published")
    else:
        row["published"] = flag
    with pytest.raises(osvc.OpenError) as excinfo:
        osvc.release_public(row)
    assert excinfo.value.status_code == 404


def test_project_public_releases_filters_unpublished():
    rows = [
        _release_row(id=1, version="1.0.0", published=1),
        _release_row(id=2, version="1.1.0", published=0),
        _release_row(id=3, version="1.2.0", published="0"),
        _release_row(id=4, version="1.3.0", published=True),
        {**_release_row(id=5, version="1.4.0"), "published": None},
    ]
    out = osvc.project_public_releases(rows)
    assert [item["id"] for item in out] == [1, 4]
    dumped = json.dumps(out, ensure_ascii=False)
    assert "1.1.0" not in dumped and "1.2.0" not in dumped and "1.4.0" not in dumped
    # 公开投影绝不能带出 createdBy / 内部发布标记
    for item in out:
        assert "createdBy" not in item and "published" not in item


def test_release_admin_view_exposes_state():
    view = osvc.release_admin_view(_release_row(published=0))
    assert view["published"] is False
    assert view["createdBy"] == "admin-cid-42"
    assert view["id"] == 7


def test_releases_ddl_is_idempotent_and_complete():
    ddl = osvc.RELEASES_DDL
    assert "CREATE TABLE IF NOT EXISTS `growth_client_releases`" in ddl
    for column in (
        "channel",
        "platform",
        "version",
        "url",
        "sha256",
        "signature",
        "notes",
        "published",
        "publishedAt",
        "createdAt",
        "createdBy",
    ):
        assert f"`{column}`" in ddl
    assert "UNIQUE KEY" in ddl
    assert "DEFAULT 0" in ddl  # 默认未发布
    import inspect

    assert inspect.iscoroutinefunction(osvc.ensure_schema)


# --------------------------------------------------------------------------- #
# 公开活动投影
# --------------------------------------------------------------------------- #
def _event(**overrides):
    row = {
        "id": 11,
        "title": "周六夜航",
        "date": "2026-12-27",
        "time": "20:00",
        "dep": "ZSPD",
        "arr": "ZBAA",
        "route": "PIX Y24 HCH",
        "status": "报名中",
        "publisher": "publisher-cid-secret",
        "notams": "内部备注",
        "desc": "内部说明",
        "poster": "https://cdn.example.com/poster.png",
        "atcPositions": "TWR",
        "distance": "1100",
    }
    row.update(overrides)
    return row


def test_public_event_projection_whitelist_and_no_pii():
    item = osvc.public_event_projection(
        _event(), lifecycle="registration_open", seats=8, seat_count=3
    )
    assert set(item) == {
        "id",
        "title",
        "date",
        "time",
        "dep",
        "arr",
        "route",
        "status",
        "lifecycle",
        "seats",
        "seatCount",
    }
    assert item["lifecycle"] == "registration_open"
    assert item["seats"] == 8 and item["seatCount"] == 3
    dumped = json.dumps(item, ensure_ascii=False)
    for secret in ("publisher-cid-secret", "内部备注", "内部说明", "poster.png", "TWR"):
        assert secret not in dumped


def test_project_events_filters_drafts_and_limits():
    events = [
        _event(id=1, title="草稿活动", status="报名中"),
        _event(id=2, title="已发布活动"),
        _event(id=3, title="旧版活动"),
        _event(id=4, title="已取消活动"),
        _event(id=5, title="状态为草稿", status="草稿"),
    ]
    lifecycles = {1: "draft", 2: "published", 4: "cancelled"}
    seats = {2: {"seats": 6, "seatCount": 2}}
    out = osvc.project_events(events, lifecycles=lifecycles, seats=seats, limit=20)
    assert [item["id"] for item in out] == [2, 3, 4]
    assert out[0]["lifecycle"] == "published" and out[0]["seats"] == 6
    assert out[1]["lifecycle"] == "legacy" and out[1]["seats"] == 0
    assert [item["id"] for item in osvc.project_events(events, lifecycles=lifecycles, limit=1)] == [2]
    # limit 被 clamp 到 [1, 100]
    assert len(osvc.project_events(events * 40, limit=9999)) == osvc.MAX_EVENT_LIMIT
    assert len(osvc.project_events(events, limit=0)) == 1


def test_is_public_lifecycle():
    assert osvc.is_public_lifecycle("legacy") is True
    assert osvc.is_public_lifecycle("published") is True
    assert osvc.is_public_lifecycle("registration_open") is True
    assert osvc.is_public_lifecycle("cancelled") is True
    assert osvc.is_public_lifecycle("draft") is False
    assert osvc.is_public_lifecycle("legacy", "草稿") is False


# --------------------------------------------------------------------------- #
# 公开榜单：脱敏
# --------------------------------------------------------------------------- #
def test_project_leaderboard_strips_all_pii():
    rows = [
        {
            "rank": 1,
            "displayName": "小飞",
            "callsign": "CSN1001",
            "role": "pilot",
            "minutes": 321,
            "flights": 4,
            "cid": "cid-secret-777",
            "realname": "张三真实姓名",
            "email": "zhangsan@example.com",
            "qq": "123456789",
            "lat": 31.2304,
            "lon": 121.4737,
            "avatar": "https://cdn.example.com/a.png",
            "userId": "cid-secret-777",
        },
        {
            "username": "管制员甲",
            "realname": "李四真实姓名",
            "callsign": "ZSPD_TWR",
            "role": "controller",
            "minutes": 200,
            "flights": 3,
            "cid": "cid-secret-888",
            "email": "lisi@example.com",
            "qq": "987654321",
        },
        "not-a-dict",
    ]
    out = osvc.project_leaderboard(rows)
    assert len(out) == 2
    for item in out:
        assert set(item) == {"rank", "displayName", "callsign", "role", "minutes", "flights"}
        assert isinstance(item["minutes"], int) and isinstance(item["flights"], int)
    assert out[0]["rank"] == 1 and out[0]["displayName"] == "小飞"
    assert out[1]["rank"] == 2 and out[1]["displayName"] == "管制员甲"
    assert out[1]["role"] == "controller"
    dumped = json.dumps(out, ensure_ascii=False)
    for secret in (
        "cid-secret-777",
        "cid-secret-888",
        "张三真实姓名",
        "李四真实姓名",
        "zhangsan@example.com",
        "lisi@example.com",
        "123456789",
        "987654321",
        "31.2304",
        "121.4737",
        "avatar",
        "realname",
        "email",
        "qq",
        "lat",
        "lon",
        "cid",
    ):
        assert secret not in dumped, f"榜单泄露了 {secret}"


def test_project_leaderboard_never_uses_realname_as_display():
    out = osvc.project_leaderboard(
        [{"realname": "真实姓名", "callsign": "CSN9", "role": "pilot", "minutes": 10}]
    )
    assert out[0]["displayName"] == "CSN9"
    assert "真实姓名" not in json.dumps(out, ensure_ascii=False)


def test_project_leaderboard_seconds_and_role_fallback():
    out = osvc.project_leaderboard(
        [
            {"username": "a", "role": "weird", "seconds": 615, "flights": "2"},
            {"displayName": "", "username": "", "callsign": "C2", "role": "controller", "minutes": 1},
        ]
    )
    assert out[0]["minutes"] == 10
    assert out[0]["flights"] == 2
    assert out[0]["role"] == "pilot"
    assert out[0]["rank"] == 1
    assert out[1]["displayName"] == "C2"
    assert out[1]["role"] == "controller"
    assert out[1]["rank"] == 2


def test_period_start_window():
    now = dt.datetime(2026, 12, 26, 13, 30, 0)  # 周六
    assert osvc._period_start("week", now) == dt.datetime(2026, 12, 21, 0, 0, 0)
    assert osvc._period_start("month", now) == dt.datetime(2026, 12, 1, 0, 0, 0)
    assert osvc._period_start("all", now) is None


# --------------------------------------------------------------------------- #
# 公开名录：只允许 displayName / qualifications / roleLabel
# --------------------------------------------------------------------------- #
def test_roster_projection_only_public_fields_and_no_pii():
    rows = [
        {
            "cid": "cid-secret-1001",
            "username": "飞行员甲",
            "realname": "真实姓名甲",
            "email": "pilot@example.com",
            "qq": "111222333",
            "lat": 39.9,
            "lon": 116.4,
            "qualification": "pilot.basic",
            "scope": "",
        },
        {
            "cid": "cid-secret-1001",
            "username": "飞行员甲",
            "realname": "真实姓名甲",
            "email": "pilot@example.com",
            "qq": "111222333",
            "qualification": "atc.seat.TWR",
            "scope": "ZSPD",
        },
        {
            "cid": "cid-secret-1002",
            "username": "教员乙",
            "realname": "真实姓名乙",
            "email": "instructor@example.com",
            "qq": "444555666",
            "qualification": "atc.examiner",
            "scope": "",
        },
        {"cid": "x", "username": "", "qualification": "pilot.basic"},  # 无展示名 → 丢弃
        {"cid": "y", "username": "空资格", "qualification": ""},  # 无资格 → 丢弃
    ]
    out = osvc.project_roster(rows)
    assert len(out) == 2
    for item in out:
        assert set(item) == {"displayName", "qualifications", "roleLabel"}
        for qual in item["qualifications"]:
            assert set(qual) == {"qualification", "scope"}
    by_name = {item["displayName"]: item for item in out}
    assert by_name["飞行员甲"]["qualifications"] == [
        {"qualification": "atc.seat.TWR", "scope": "ZSPD"},
        {"qualification": "pilot.basic", "scope": ""},
    ]
    assert by_name["飞行员甲"]["roleLabel"] == "管制员 / 飞行员"
    assert by_name["教员乙"]["roleLabel"] == "考官"
    dumped = json.dumps(out, ensure_ascii=False)
    for secret in (
        "cid-secret-1001",
        "cid-secret-1002",
        "真实姓名甲",
        "真实姓名乙",
        "pilot@example.com",
        "instructor@example.com",
        "111222333",
        "444555666",
        "39.9",
        "116.4",
        "cid",
        "realname",
        "email",
        "qq",
        "lat",
        "lon",
        "username",
    ):
        assert secret not in dumped, f"名录泄露了 {secret}"


def test_roster_does_not_merge_same_display_name_different_cid():
    rows = [
        {"cid": "c1", "username": "同名", "qualification": "pilot.basic", "scope": ""},
        {"cid": "c2", "username": "同名", "qualification": "atc.examiner", "scope": ""},
    ]
    out = osvc.project_roster(rows)
    assert len(out) == 2
    assert all(item["displayName"] == "同名" for item in out)
    assert {item["roleLabel"] for item in out} == {"飞行员", "考官"}


def test_roster_dedup_and_limit_and_role_labels():
    rows = [
        {"cid": "c1", "username": "A", "qualification": "pilot.basic", "scope": ""},
        {"cid": "c1", "username": "A", "qualification": "pilot.basic", "scope": ""},
        {"cid": "c2", "username": "B", "qualification": "atc.trainee", "scope": ""},
        {"cid": "c3", "username": "C", "qualification": "unknown.qual", "scope": ""},
        {"cid": "c4", "username": "D", "qualification": "atc.instructor", "scope": ""},
        {"cid": "c4", "username": "D", "qualification": "atc.mentor", "scope": ""},
    ]
    out = osvc.project_roster(rows)
    by_name = {item["displayName"]: item for item in out}
    assert len(by_name["A"]["qualifications"]) == 1
    assert by_name["B"]["roleLabel"] == "ATC 学员"
    assert by_name["C"]["roleLabel"] == "成员"
    assert by_name["D"]["roleLabel"] == "教员 / 带教"
    assert len(osvc.project_roster(rows, limit=2)) == 2
    assert osvc.role_label_for([]) == "成员"
    assert osvc.role_label_for(["event.controller"]) == "活动管制员"


# --------------------------------------------------------------------------- #
# 制度 / 更新日志 / 状态
# --------------------------------------------------------------------------- #
def test_latest_policies_picks_latest_published_per_slug():
    rows = [
        {
            "id": 1,
            "slug": "pilot-rules",
            "title": "飞行规则",
            "category": "飞行",
            "version": "1.0",
            "status": "published",
            "contentMd": "旧正文",
            "changelog": "初版",
            "effectiveAt": dt.datetime(2026, 1, 1),
            "publishedAt": dt.datetime(2026, 1, 1),
            "updatedAt": dt.datetime(2026, 1, 1),
        },
        {
            "id": 2,
            "slug": "pilot-rules",
            "title": "飞行规则",
            "category": "飞行",
            "version": "2.0",
            "status": "published",
            "contentMd": "新正文",
            "changelog": "修订",
            "effectiveAt": dt.datetime(2026, 6, 1),
            "publishedAt": dt.datetime(2026, 6, 1),
            "updatedAt": dt.datetime(2026, 6, 1),
        },
        {
            "id": 3,
            "slug": "pilot-rules",
            "title": "飞行规则",
            "category": "飞行",
            "version": "3.0-draft",
            "status": "draft",
            "contentMd": "草稿",
            "changelog": "",
            "publishedAt": dt.datetime(2026, 12, 1),
        },
        {
            "id": 4,
            "slug": "atc-rules",
            "title": "管制规则",
            "category": "管制",
            "version": "1.0",
            "status": "published",
            "contentMd": "管制正文",
            "changelog": "",
            "publishedAt": dt.datetime(2026, 5, 1),
        },
        {
            "id": 5,
            "slug": "old-archived",
            "title": "旧制度",
            "category": "飞行",
            "version": "0.9",
            "status": "archived",
            "contentMd": "不应出现",
            "publishedAt": dt.datetime(2026, 4, 1),
        },
    ]
    items = osvc.latest_policies(rows)
    assert [item["slug"] for item in items] == ["pilot-rules", "atc-rules"]
    by_slug = {item["slug"]: item for item in items}
    assert by_slug["pilot-rules"]["version"] == "2.0"
    assert "contentMd" not in by_slug["pilot-rules"]
    assert "草稿" not in json.dumps(items, ensure_ascii=False)
    assert "不应出现" not in json.dumps(items, ensure_ascii=False)

    detail = osvc.policy_detail(rows[1])
    assert detail["contentMd"] == "新正文"
    assert detail["slug"] == "pilot-rules"
    assert detail["version"] == "2.0"


def test_policy_summary_and_changelog_view_have_no_private_fields():
    summary = osvc.policy_summary(
        {
            "id": 1,
            "slug": "s",
            "title": "t",
            "category": "c",
            "version": "1",
            "status": "published",
            "contentMd": "正文",
            "updatedBy": "admin-cid-secret",
            "publishedBy": "admin-cid-secret",
        }
    )
    assert "updatedBy" not in summary and "publishedBy" not in summary and "contentMd" not in summary
    log_item = osvc.changelog_view(
        {
            "id": 2,
            "version": "1.1",
            "title": "更新",
            "body": "内容",
            "publishedAt": dt.datetime(2026, 12, 1),
            "publishedBy": "admin-cid-secret",
            "createdAt": dt.datetime(2026, 12, 1),
        }
    )
    assert set(log_item) == {"id", "version", "title", "body", "publishedAt", "createdAt"}
    assert "admin-cid-secret" not in json.dumps(log_item, ensure_ascii=False)


def test_parse_components_and_status_view():
    assert osvc.parse_components('[{"name":"API","status":"operational"}]') == [
        {"name": "API", "status": "operational"}
    ]
    assert osvc.parse_components('{"API":"ok","FSD":{"status":"degraded"}}') == [
        {"name": "API", "status": "ok"},
        {"name": "FSD", "status": "degraded"},
    ]
    assert osvc.parse_components("not-json") == []
    assert osvc.parse_components(None) == []
    assert osvc.parse_components("[]") == []

    empty = osvc.status_view(None, [])
    assert empty["available"] is False and empty["level"] == "unknown"
    assert empty["components"] == []

    row = {
        "level": "degraded",
        "summary": "部分服务波动",
        "componentsJson": '[{"name":"API","status":"operational"}]',
        "updatedBy": "admin-cid-secret",
        "updatedAt": dt.datetime(2026, 12, 26, 4, 0, 0),
    }
    incidents = [
        {
            "id": 9,
            "title": "FSD 延迟",
            "level": "degraded",
            "status": "monitoring",
            "body": "处理中",
            "startedAt": dt.datetime(2026, 12, 26, 3, 0, 0),
            "resolvedAt": None,
            "createdBy": "admin-cid-secret",
        }
    ]
    view = osvc.status_view(row, incidents)
    assert view["available"] is True and view["level"] == "degraded"
    assert view["components"] == [{"name": "API", "status": "operational"}]
    assert view["updatedAt"].endswith("Z")
    assert len(view["incidents"]) == 1
    assert "createdBy" not in view["incidents"][0]
    assert "updatedBy" not in view and "admin-cid-secret" not in json.dumps(view, ensure_ascii=False)


# --------------------------------------------------------------------------- #
# API index + 路由（进程内 TestClient，无 DB / 无网络）
# --------------------------------------------------------------------------- #
def test_api_index_lists_endpoints_and_scopes():
    index = osvc.api_index()
    assert index["version"] == "v1"
    assert index["readOnly"] is True and index["auth"] == "none"
    assert index["mountPath"] == "/api/public/v1"
    paths = {item["path"] for item in index["endpoints"]}
    for path in (
        "/public/v1",
        "/public/v1/events",
        "/public/v1/leaderboard",
        "/public/v1/roster",
        "/public/v1/policies",
        "/public/v1/policies/{slug}",
        "/public/v1/changelog",
        "/public/v1/status",
        "/public/v1/releases",
    ):
        assert path in paths
    for item in index["endpoints"]:
        assert item["method"] == "GET"
        assert item["auth"] == "none" and item["readOnly"] is True
        assert item["fullPath"].startswith("/api/public/v1")
    scopes = {item["scope"] for item in index["scopes"]}
    for scope in (*LEGACY_SCOPES, *NARROW_SCOPES):
        assert scope in scopes
    assert any("只读" in note for note in index["notes"])
    # 索引必须可直接 JSON 序列化
    json.dumps(index, ensure_ascii=False)


def test_public_index_route_serves_without_db_or_auth():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.routers import public_api

    app = FastAPI()
    app.include_router(public_api.router, prefix="/api")
    with TestClient(app) as client:
        res = client.get("/api/public/v1")
    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True
    data = body["data"]
    assert data["version"] == "v1"
    assert any(e["path"] == "/public/v1/releases" for e in data["endpoints"])
    assert {s["scope"] for s in data["scopes"]} >= set(NARROW_SCOPES)


def test_public_and_admin_routes_are_registered():
    from app.routers import public_api

    routes = {(method, route.path) for route in public_api.router.routes for method in route.methods}
    for method, path in (
        ("GET", "/public/v1"),
        ("GET", "/public/v1/events"),
        ("GET", "/public/v1/leaderboard"),
        ("GET", "/public/v1/roster"),
        ("GET", "/public/v1/policies"),
        ("GET", "/public/v1/policies/{slug}"),
        ("GET", "/public/v1/changelog"),
        ("GET", "/public/v1/status"),
        ("GET", "/public/v1/releases"),
        ("GET", "/open/admin/releases"),
        ("POST", "/open/admin/releases"),
        ("POST", "/open/admin/releases/{release_id}/publish"),
        ("POST", "/open/admin/releases/{release_id}/unpublish"),
        ("DELETE", "/open/admin/releases/{release_id}"),
    ):
        assert (method, path) in routes, f"缺少路由 {method} {path}"
