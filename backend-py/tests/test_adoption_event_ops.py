"""B 模块：活动 2.0（生命周期/阈值/席位/到场覆盖率/申诉/预填）纯规则测试，不连 DB。"""
from __future__ import annotations

import datetime as dt

import pytest

from app.services import event_ops_service as eo
from app.routers import event_ops as event_ops_router


def test_lifecycle_only_next_or_cancel_and_terminal_states():
    assert eo.can_transition("draft", "published")
    assert eo.can_transition("published", "registration_open")
    assert eo.can_transition("registration_open", "registration_closed")
    assert eo.can_transition("registration_closed", "live")
    assert eo.can_transition("live", "completed")
    assert eo.can_transition("registration_open", "cancelled")
    assert eo.can_transition("draft", "cancelled")
    assert not eo.can_transition("draft", "registration_open")  # no skipping
    assert not eo.can_transition("completed", "registration_open")
    assert not eo.can_transition("cancelled", "draft")
    assert not eo.can_transition("completed", "completed")
    assert eo.next_states("draft") == ["published", "cancelled"]


def test_normalize_lifecycle_filter():
    assert eo.normalize_lifecycle_filter("") is None
    assert eo.normalize_lifecycle_filter(None) is None
    assert eo.normalize_lifecycle_filter("LEGACY") == "legacy"
    with pytest.raises(eo.EventOpsError):
        eo.normalize_lifecycle_filter("unknown")


def test_attendance_threshold_short_formula_and_explicit_override():
    # 窗口 30 分钟：20% = 6 → max(5,6)=6 → min(15,6)=6
    assert eo.attendance_threshold(30) == 6
    # 窗口 75 分钟：15 → min(15,15)=15；90 分钟：floor(18) capped 15
    assert eo.attendance_threshold(75) == 15
    assert eo.attendance_threshold(90) == 15
    # 20 分钟：4 → max(5,4)=5
    assert eo.attendance_threshold(20) == 5
    # 缺失/非法 → 15；管理员显式设置优先（不被短活动公式压低）
    assert eo.attendance_threshold(None) == 15
    assert eo.attendance_threshold(0) == 15
    assert eo.attendance_threshold(30, configured=12) == 12
    assert eo.attendance_threshold(30, configured=0) == 6
    assert eo.attendance_threshold(30, configured=True) == 6


def test_points_and_attendance_normalization():
    assert eo.normalize_points_reward(None) == 0
    assert eo.normalize_points_reward("0") == 0
    assert eo.normalize_points_reward("15") == 15
    assert eo.normalize_points_reward(20.0) == 20
    for bad in (-1, 100001, True, 1.5, "abc"):
        with pytest.raises(ValueError):
            eo.normalize_points_reward(bad)
    assert eo.normalize_attendance_minutes(None) is None
    assert eo.normalize_attendance_minutes("") is None
    assert eo.normalize_attendance_minutes(0) is None
    assert eo.normalize_attendance_minutes("12") == 12
    assert eo.normalize_attendance_minutes(1440) == 1440
    for bad in (-1, 1441, True, 1.5, "abc"):
        with pytest.raises(ValueError):
            eo.normalize_attendance_minutes(bad)


def test_coverage_guardrails():
    assert eo.compute_coverage(0, 0) == 0.0
    assert eo.compute_coverage(1, 10) == 0.1
    assert eo.compute_coverage("9", "10") == 0.9
    assert eo.compute_coverage(5, 3) == 1.0
    assert eo.compute_coverage(-1, 3) == 0.0


def test_idempotency_keys_stable():
    assert eo.build_attendance_key(7, " 5966 ") == "event:7:attendance:5966"
    assert eo.build_appeal_key(42) == "appeal:42"
    assert eo.build_attendance_key(7, "5966") == eo.build_attendance_key(7, "5966")


def test_split_qualifications():
    assert eo.split_qualifications("atc.trainee, atc.seat.GND") == ["atc.trainee", "atc.seat.GND"]
    assert eo.split_qualifications("a|b;c，d") == ["a", "b", "c", "d"]
    assert eo.split_qualifications(["x", "x", " y "]) == ["x", "y"]
    assert eo.split_qualifications(None) == []


def test_match_seat_role_position_callsign_and_no_seats():
    seats = [
        {"id": 1, "role": "controller", "position": "ZBAA_TWR", "capacity": 1},
        {"id": 2, "role": "pilot", "position": "", "capacity": 5},
    ]
    assert eo.match_seat(seats, "controller", "", "zbaa_twr")[0]["id"] == 1
    assert eo.match_seat(seats, "controller", "ZBAA_TWR", "")[0]["id"] == 1
    assert eo.match_seat(seats, "controller", "ZBAA_GND", "")[1] == "所选席位不属于该活动"
    assert eo.match_seat(seats, "controller", "", "")[1] == "请选择席位"
    assert eo.match_seat(seats, "pilot", "", "")[0]["id"] == 2
    assert eo.match_seat([], "pilot", "", "") == (None, None)  # legacy fallback
    assert eo.match_seat([], "controller", "", "") == (None, None)


def test_seat_requirement_errors():
    seat = {"minRating": 11, "minFsdLevel": 3, "requiredQualification": "atc.seat.GND"}
    assert eo.seat_requirement_errors(seat, 11, 3, {"atc.seat.GND"}) == []
    errors = eo.seat_requirement_errors(seat, 8, 1, set())
    assert len(errors) == 3
    assert any("等级" in e for e in errors)
    assert any("FSD" in e for e in errors)
    assert any("atc.seat.GND" in e for e in errors)
    # 活动级 required_qualifications 去重合并
    errors2 = eo.seat_requirement_errors(None, 0, 0, {"atc.trainee"}, ["atc.trainee", "event.controller"])
    assert len(errors2) == 1 and "event.controller" in errors2[0]
    assert eo.seat_requirement_errors(None, 0, 0, set()) == []


def test_build_occupancy_counts_by_role_and_position():
    seats = [
        {"id": 1, "role": "controller", "position": "ZBAA_TWR", "capacity": 1},
        {"id": 2, "role": "pilot", "position": "", "capacity": 4},
    ]
    regs = [
        {"type": "controller", "position": "ZBAA_TWR"},
        {"type": "pilot", "position": ""},
        {"type": "pilot", "position": ""},
    ]
    occ = eo.build_occupancy(seats, regs)
    assert occ["capacity"] == 5 and occ["used"] == 3
    assert occ["fillRate"] == 0.6
    assert occ["occupancy"][0]["taken"] == 1 and occ["occupancy"][0]["remaining"] == 0
    assert occ["occupancy"][1]["taken"] == 2 and occ["occupancy"][1]["remaining"] == 2
    assert eo.build_occupancy([], [])["fillRate"] == 0.0


def test_appeal_window_48_hours_inclusive():
    end = dt.datetime(2026, 12, 26, 12, 0)
    assert eo.appeal_window_state(end - dt.timedelta(minutes=1), end) == (False, "活动尚未结束，暂不能申诉")
    assert eo.appeal_window_state(end, end)[0] is True
    assert eo.appeal_window_state(end + dt.timedelta(hours=48), end)[0] is True
    ok, msg = eo.appeal_window_state(end + dt.timedelta(hours=48, seconds=1), end)
    assert ok is False and "48" in msg
    assert eo.appeal_window_state(end, None)[0] is False
    assert eo.appeal_deadline(end) == end + dt.timedelta(hours=48)
    assert eo.appeal_deadline(None) is None


def test_deeplink_and_prefill_prefers_user_plan_with_event_fallback():
    event = {"id": 12, "dep": "ZBAA", "arr": "ZSSS", "route": "A1 B2", "notams": "event note"}
    base = eo.build_prefill(None, event)
    assert base["source"] == "event"
    assert base["dep"] == "ZBAA" and base["arr"] == "ZSSS" and base["remarks"] == "event note"
    assert base["cwlink2_deeplink"] == "cwlink2://flight-plan/import?event=12"
    plan = {
        "depIcao": "ZBAD", "arrIcao": "ZGGG", "route": "W1", "aircraft": "A320",
        "flightType": "IFR", "cruiseAlt": "FL300", "remarks": "", "shareId": "abc/def",
    }
    prefill = eo.build_prefill(plan, event)
    assert prefill["source"] == "mine"
    assert prefill["dep"] == "ZBAD" and prefill["arr"] == "ZGGG" and prefill["aircraft"] == "A320"
    assert prefill["remarks"] == "event note"  # empty plan field falls back
    assert prefill["shareId"] == "abc/def"
    assert "share=abc%2Fdef" in prefill["cwlink2_deeplink"]
    assert eo.build_deeplink(9) == "cwlink2://flight-plan/import?event=9"


def test_event_router_contract_paths_registered():
    routes = {(m, getattr(r, "path", "")) for r in event_ops_router.router.routes if hasattr(r, "methods") for m in r.methods}
    expected = {
        ("GET", "/event-ops/templates"), ("POST", "/event-ops/templates"),
        ("PUT", "/event-ops/templates/{template_id}"), ("DELETE", "/event-ops/templates/{template_id}"),
        ("GET", "/event-ops/events"), ("GET", "/event-ops/events/{event_id}"),
        ("POST", "/event-ops/events/{event_id}/configure"), ("POST", "/event-ops/events/{event_id}/status"),
        ("GET", "/event-ops/events/{event_id}/me"), ("POST", "/event-ops/events/{event_id}/join"),
        ("DELETE", "/event-ops/events/{event_id}/join"), ("POST", "/event-ops/events/{event_id}/settle"),
        ("GET", "/event-ops/events/{event_id}/stats"),
        ("POST", "/event-ops/events/{event_id}/attendance/{cid}/correct"),
        ("POST", "/event-ops/events/{event_id}/appeals"),
        ("POST", "/event-ops/events/{event_id}/prefill"),
        ("GET", "/event-ops/appeals/my"), ("GET", "/event-ops/admin/appeals"),
        ("POST", "/event-ops/appeals/{appeal_id}/resolve"),
    }
    assert expected <= routes
