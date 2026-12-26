"""C 模块：自动会话时长/履历（纯规则 + 路由表面，不连 DB）。"""
from __future__ import annotations

import datetime as dt

import pytest

from app.services import flight_sessions as fs
from app.routers import sessions as sessions_router


def _dt(hour=12, minute=0, day=26):
    return dt.datetime(2026, 12, day, hour, minute)


def test_overlap_minutes_clips_to_window_and_handles_boundaries():
    ws, we = _dt(12, 0), _dt(13, 0)
    assert fs.overlap_minutes(_dt(11, 30), _dt(12, 30), ws, we) == 30
    assert fs.overlap_minutes(_dt(11, 0), _dt(12, 0), ws, we) == 0  # touch only
    assert fs.overlap_minutes(_dt(13, 0), _dt(14, 0), ws, we) == 0
    assert fs.overlap_minutes(_dt(12, 10), _dt(13, 10), ws, we) == 50
    assert fs.overlap_minutes(_dt(11, 0), _dt(14, 0), ws, we) == 60
    assert fs.overlap_minutes(_dt(12, 0), None, ws, we) == 0  # still online not counted
    assert fs.overlap_minutes(_dt(12, 0), _dt(12, 0, ), ws, we) == 0  # zero-length


def test_is_valid_session_requires_role_identity_and_minimum_duration():
    assert fs.is_valid_session("pilot", "5966", "CES5966", 300) == (True, [])
    assert fs.is_valid_session("controller", "5966", "ZBAA_TWR", 3600) == (True, [])
    valid, flags = fs.is_valid_session("pilot", "", "CES5966", 299)
    assert valid is False and "missing_cid" in flags and "too_short" in flags
    valid, flags = fs.is_valid_session("admin", "1", "X", 600)
    assert valid is False and "invalid_role" in flags
    valid, flags = fs.is_valid_session("pilot", "1", "", 600)
    assert valid is False and flags == ["missing_callsign"]
    assert fs.is_valid_session("PILOT", "1", "X", "300") == (True, [])


def test_session_minutes_floor_and_negative():
    assert fs.session_minutes(300) == 5
    assert fs.session_minutes(359) == 5
    assert fs.session_minutes(-1) == 0
    assert fs.session_minutes("bad") == 0


def test_merge_intervals_and_attendance_dedupe():
    a = (_dt(12, 0), _dt(12, 40))
    b = (_dt(12, 30), _dt(13, 0))
    c = (_dt(13, 0), _dt(13, 10))  # touching counts as mergeable
    merged = fs.merge_intervals([a, b, c])
    assert len(merged) == 1
    assert merged[0] == (_dt(12, 0), _dt(13, 10))
    # 两个重叠会话不应把 30 分钟当成 60 分钟
    assert fs.merged_overlap_minutes([a, b], _dt(12, 0), _dt(13, 0)) == 60
    assert fs.merged_overlap_minutes([(_dt(12, 0), _dt(12, 30)), (_dt(12, 0), _dt(12, 30))], _dt(12, 0), _dt(13, 0)) == 30
    # 窗口裁剪
    assert fs.merged_overlap_minutes([a, b], _dt(12, 20), _dt(12, 50)) == 30


def test_detect_overlapping_sessions_same_list():
    rows = [
        {"connectedAt": _dt(12, 0), "disconnectedAt": _dt(12, 30)},
        {"connectedAt": _dt(12, 20), "disconnectedAt": _dt(12, 50)},
        {"connectedAt": _dt(12, 20), "disconnectedAt": _dt(12, 25)},  # also overlaps both
        {"connectedAt": _dt(13, 0), "disconnectedAt": _dt(13, 30)},
    ]
    assert fs.detect_overlap_indices(rows) == {0, 1, 2}
    assert fs.detect_overlap_indices([]) == set()


def test_compute_daily_only_valid_sessions_and_role_split():
    rows = [
        {"cid": "1", "role": "pilot", "durationSeconds": 3600, "valid": 1, "connectedAt": _dt(12, 0)},
        {"cid": "1", "role": "pilot", "durationSeconds": 299, "valid": 1, "connectedAt": _dt(12, 0)},  # too short
        {"cid": "1", "role": "controller", "durationSeconds": 600, "valid": 1, "connectedAt": _dt(12, 0)},
        {"cid": "1", "role": "pilot", "durationSeconds": 1200, "valid": 0, "connectedAt": _dt(12, 0)},  # invalidated
        {"cid": "2", "role": "pilot", "durationSeconds": 1800, "valid": 1, "connectedAt": _dt(12, 0)},
        {"cid": "1", "role": "pilot", "durationSeconds": 600, "valid": 1, "connectedAt": _dt(1, 0, 27)},
    ]
    assert fs.compute_daily(rows, "1", "2026-12-26") == {"pilotMinutes": 60, "controllerMinutes": 10, "flights": 1}
    assert fs.compute_daily(rows, "2", _dt(12, 0).date()) == {"pilotMinutes": 30, "controllerMinutes": 0, "flights": 1}
    assert fs.compute_daily([], "1") == {"pilotMinutes": 0, "controllerMinutes": 0, "flights": 0}
    # durationSeconds missing → 由 connectedAt/disconnectedAt 计算
    rows2 = [{"cid": "3", "role": "pilot", "valid": True, "connectedAt": _dt(12, 0), "disconnectedAt": _dt(12, 20)}]
    assert fs.compute_daily(rows2, "3")["pilotMinutes"] == 20


def test_period_start_week_monday_month_first_and_all():
    today = dt.date(2026, 12, 26)  # Saturday
    assert fs.period_start("week", today) == dt.date(2026, 12, 21)
    assert fs.period_start("month", today) == dt.date(2026, 12, 1)
    assert fs.period_start("all", today) is None
    with pytest.raises(fs.SessionError):
        fs.period_start("year", today)


def test_leaderboard_args_clamp_and_reject():
    assert fs.normalize_leaderboard_args(None, None, None) == ("week", "all", 20)
    assert fs.normalize_leaderboard_args("month", "pilot", 999) == ("month", "pilot", 100)
    assert fs.normalize_leaderboard_args("week", "controller", 0) == ("week", "controller", 1)
    assert fs.normalize_leaderboard_args("ALL", "ALL", "bad") == ("all", "all", 20)
    with pytest.raises(fs.SessionError):
        fs.normalize_leaderboard_args("year", "all", 20)
    with pytest.raises(fs.SessionError):
        fs.normalize_leaderboard_args("week", "admin", 20)


def test_verify_ingest_token_constant_time_cases():
    assert fs.verify_ingest_token("", None, None)[1] == 503
    assert fs.verify_ingest_token("secret", None, None)[1] == 401
    assert fs.verify_ingest_token("secret", "wrong", None)[1] == 401
    assert fs.verify_ingest_token("secret", "secret", None) == (True, 200, "")
    assert fs.verify_ingest_token("secret", None, "Bearer secret") == (True, 200, "")
    assert fs.verify_ingest_token("secret", None, "bearer secret") == (True, 200, "")
    assert fs.verify_ingest_token("secret", "secret", "Bearer wrong")[0] is True  # X-Gateway takes precedence


def test_normalize_ingest_event_rejects_bad_role_and_accepts_gateway_payload():
    raw = {
        "sessionId": "fsd-abc",
        "cid": "5966",
        "callsign": "CES5966",
        "role": "pilot",
        "connectedAt": "2026-12-26T12:00:00Z",
        "disconnectedAt": "2026-12-26T13:00:00Z",
    }
    item = fs.normalize_ingest_event(raw, source="gateway")
    assert item["sessionId"] == "fsd-abc"
    assert item["cid"] == "5966"
    assert item["role"] == "pilot"
    assert item["durationSeconds"] == 3600
    assert item["valid"] == 1
    with pytest.raises(fs.SessionError):
        fs.normalize_ingest_event({**raw, "role": "admin"}, source="gateway")
    with pytest.raises(fs.SessionError):
        fs.normalize_ingest_event({**raw, "sessionId": ""}, source="gateway")


def test_sessions_router_registers_contract_endpoints():
    paths = {getattr(r, "path", "") for r in sessions_router.router.routes}
    for expected in (
        "/sessions/leaderboard", "/sessions/summary", "/sessions/me", "/sessions/ingest",
        "/sessions/sync", "/sessions/recompute", "/sessions/admin/list",
        "/sessions/admin/{session_id}/invalidate", "/sessions/admin/{session_id}/restore",
    ):
        assert expected in paths
