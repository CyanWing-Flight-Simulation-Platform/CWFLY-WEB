"""CAPABILITY/QUALIFICATION 迁移零差异门禁（纯规则，不连 DB）。"""
from __future__ import annotations

import pytest

from app.services import access_engine as ae

PROD_PROFILES = [
    {"cid": "u0", "rating": 0, "permissions": ""},
    {"cid": "u8", "rating": 8, "permissions": "controller,user,flightplan,ticket"},
    {"cid": "u9", "rating": 9, "permissions": "event"},
    {"cid": "u11", "rating": 11, "permissions": "flightplan,event,controller,staff,ticket,online"},
    {"cid": "u12a", "rating": 12, "permissions": "user,flightplan,event,controller,staff,ticket,online"},
    {"cid": "u12b", "rating": 12, "permissions": "user,flightplan,event,ticket,staff,online,controller"},
]


def test_guard_catalog_is_complete():
    guards = ae.guard_catalog()
    keys = [ae._guard_key(g) for g in guards]
    assert len(guards) == 4 + 7 + 14 + 1
    for expected in ("rating>=8", "rating>=9", "rating>=11", "rating>=12", "perm:event", "perm:ticket&rating>=12", "admin_access"):
        assert expected in keys
    assert len(keys) == len(set(keys))


@pytest.mark.parametrize("user,cap,expected", [
    ({"rating": 8, "permissions": "controller,user,flightplan,ticket"}, "admin.access", True),
    ({"rating": 8, "permissions": "controller,user,flightplan,ticket"}, "user.manage", True),
    ({"rating": 8, "permissions": "controller,user,flightplan,ticket"}, "event.manage", False),
    ({"rating": 8, "permissions": "controller,user,flightplan,ticket"}, "onboarding.manage", False),
    ({"rating": 9, "permissions": "event"}, "event.manage", True),
    ({"rating": 9, "permissions": "event"}, "event.settle", True),
    ({"rating": 9, "permissions": "event"}, "sessions.manage", True),
    ({"rating": 9, "permissions": "event"}, "docs.publish", False),
    ({"rating": 11, "permissions": "flightplan,event,controller,staff,ticket,online"}, "docs.publish", True),
    ({"rating": 11, "permissions": "flightplan,event,controller,staff,ticket,online"}, "governance.review", True),
    ({"rating": 11, "permissions": ""}, "user.manage", True),
    # admin.access 精确沿用旧 require_admin_access：rating>=8 且有任意细分权限
    ({"rating": 11, "permissions": ""}, "admin.access", False),
    ({"rating": 12, "permissions": ""}, "admin.access", False),
    ({"rating": 7, "permissions": "user,event"}, "admin.access", False),
    ({"rating": 0, "permissions": ""}, "user.manage", False),
])
def test_has_capability_semantics(user, cap, expected):
    assert ae.has_capability(user, cap) is expected


def test_rating_threshold_capabilities_preserve_ordering():
    caps12 = ae.capabilities_for({"rating": 12, "permissions": ""})
    assert {"rank.at_least.8", "rank.at_least.9", "rank.at_least.10", "rank.at_least.11", "rank.at_least.12"} <= caps12
    caps8 = ae.capabilities_for({"rating": 8, "permissions": "user"})
    assert "rank.at_least.8" in caps8 and "rank.at_least.9" not in caps8
    caps0 = ae.capabilities_for({"rating": 0, "permissions": "event"})
    assert "rank.at_least.8" not in caps0
    # 旧 has_permission：rating<11 只看 permissions 字符串（旧字段里的未知权限会被 string_to_perms 过滤）
    assert ae.legacy_decide({"rating": 8, "permissions": "unknown"}, {"kind": "permission", "perm": "unknown"}) is False
    assert ae.capability_decide({"rating": 8, "permissions": "unknown"}, {"kind": "permission", "perm": "unknown"}) is False


def test_shadow_report_zero_diff_for_prod_profiles_and_synthetic():
    before = len(ae.recent_shadow_mismatches())
    report = ae.run_shadow_report(PROD_PROFILES, include_synthetic=True)
    assert report["diffCount"] == 0
    assert report["zeroDiff"] is True
    assert report["diffs"] == []
    assert report["usersTested"] == len(PROD_PROFILES)
    assert report["guardCount"] == 26
    assert report["syntheticSnapshots"] == 13 * (1 << len(ae.ALL_PERMISSIONS))
    assert report["totalChecks"] == (len(PROD_PROFILES) + report["syntheticSnapshots"]) * 26
    assert all(row["diff"] == 0 for row in report["perUser"])
    assert report["userProfiles"][0]["rating"] == 0
    # 运行期没有产生 mismatch
    assert len(ae.recent_shadow_mismatches()) == before


def test_decide_guard_shadow_and_new_modes_are_equivalent(monkeypatch):
    original = __import__("app.config", fromlist=["settings"]).settings.ACCESS_ENGINE_MODE
    try:
        for mode in ("shadow", "new"):
            monkeypatch.setattr(__import__("app.config", fromlist=["settings"]).settings, "ACCESS_ENGINE_MODE", mode)
            assert ae.get_mode() == mode
            for u in PROD_PROFILES:
                for g in ae.guard_catalog():
                    assert ae.decide_guard(u, g) == ae.legacy_decide(u, g)
    finally:
        monkeypatch.setattr(__import__("app.config", fromlist=["settings"]).settings, "ACCESS_ENGINE_MODE", original)


def test_invalid_mode_falls_back_to_shadow(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "ACCESS_ENGINE_MODE", "bogus")
    assert ae.get_mode() == "shadow"


def test_capability_catalog_matches_expected_contract():
    expected = {
        "admin.access", "user.manage", "event.manage", "event.settle", "training.review",
        "atc.academy.manage", "atc.release", "points.adjust", "docs.publish", "releases.publish",
        "onboarding.manage", "access.admin", "governance.review", "sessions.manage",
        "flightplan.review", "controller.manage", "staff.manage", "ticket.manage", "online.manage",
    }
    assert expected <= set(ae.CAPABILITY_CATALOG)
    for key, rule in ae.CAPABILITY_CATALOG.items():
        assert rule["label"] and rule["category"]
        assert key != "admin.access" or not rule["permissions"]


def test_qualification_catalog_has_required_roles():
    assert {"atc.instructor", "atc.examiner", "atc.mentor", "atc.trainee", "pilot.basic"} <= set(ae.QUALIFICATION_CATALOG)
    for seat in ("GND", "DEL", "TWR", "APP", "CTR"):
        assert f"atc.seat.{seat}" in ae.QUALIFICATION_CATALOG


def test_public_capabilities_hide_legacy_internals():
    caps = ae.public_capabilities({"rating": 8, "permissions": "controller,user,flightplan,ticket"})
    assert set(caps) == {"admin.access", "user.manage", "flightplan.review", "controller.manage", "ticket.manage", "points.adjust", "releases.publish", "access.admin", "atc.academy.manage", "training.review"}
    assert all(not c.startswith(("rank.", "legacy.")) for c in caps)
    details = ae.capability_details({"rating": 8, "permissions": "user"})
    assert {d["key"] for d in details} == {"admin.access", "user.manage", "points.adjust", "releases.publish", "access.admin"}
