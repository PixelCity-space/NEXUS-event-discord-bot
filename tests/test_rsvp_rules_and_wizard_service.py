"""Unit tests for pure RSVP rules and wizard service helpers (no DB or Discord mocks)."""

from services.wizard_service import (
    compute_role_limit_mismatch_warning,
    parse_wizard_event_times,
    prepare_lobby_payload,
    sanitize_wizard_data,
    validate_wizard_for_preview,
)
from utils.rsvp_rules import evaluate_rsvp_assignment, evaluate_waitlist_promotions


def test_evaluate_rsvp_assignment_capacity_and_waitlist():
    rsvps = [
        {"user_id": 1, "status": "tank"},
        {"user_id": 2, "status": "dps"},
    ]

    # Role capped -> routes to waitlist when enabled
    res_wait = evaluate_rsvp_assignment(
        rsvps=rsvps,
        user_id=3,
        status="tank",
        positive_statuses=["tank", "dps"],
        max_accepted=5,
        role_limits={"tank": 1},
        use_waiting_list=True,
    )
    assert res_wait["is_full"] is False
    assert res_wait["is_waitlist"] is True
    assert res_wait["target_status"] == "wait_tank"

    # Global cap reached with waitlist disabled -> position_full
    res_full = evaluate_rsvp_assignment(
        rsvps=rsvps,
        user_id=3,
        status="dps",
        positive_statuses=["tank", "dps"],
        max_accepted=2,
        use_waiting_list=False,
    )
    assert res_full["is_full"] is True
    assert res_full["error"] == "position_full"

    # Waitlist limit reached -> waitlist_full
    rsvps_with_wait = rsvps + [{"user_id": 4, "status": "wait_dps"}]
    res_wfull = evaluate_rsvp_assignment(
        rsvps=rsvps_with_wait,
        user_id=5,
        status="dps",
        positive_statuses=["tank", "dps"],
        max_accepted=2,
        use_waiting_list=True,
        waiting_list_limit=1,
    )
    assert res_wfull["is_full"] is True
    assert res_wfull["error"] == "waitlist_full"


def test_evaluate_waitlist_promotions_fifo_and_role_limits():
    rsvps = [
        {"user_id": 1, "status": "tank", "joined_at": 100},
        {"user_id": 2, "status": "wait_tank", "joined_at": 200},  # role full
        {"user_id": 3, "status": "wait_dps", "joined_at": 300},   # eligible
        {"user_id": 4, "status": "wait_dps", "joined_at": 400},   # capped by max_accepted=2
    ]
    promoted = evaluate_waitlist_promotions(
        rsvps=rsvps,
        positive_statuses=["tank", "dps"],
        max_accepted=2,
        role_limits={"tank": 1, "dps": 2},
    )
    assert promoted == [(3, "dps")]


def test_wizard_service_validation_and_payloads():
    # Missing step1
    err = validate_wizard_for_preview("single", {"step1": False}, {}, guild_id=None)
    assert err is not None

    # Invalid relative combo
    err_rel = validate_wizard_for_preview(
        "series",
        {"step1": True, "step2": True},
        {"recurrence_type": "relative", "relative_combo": ["wk_first"]},
        guild_id=None,
    )
    assert err_rel is not None

    # Valid single
    assert validate_wizard_for_preview("single", {"step1": True}, {}, guild_id=None) is None

    # Sanitize
    cleaned = sanitize_wizard_data({"a": [1, 2], "b": "ok", "c": object()})
    assert cleaned["a"] == "1,2"
    assert cleaned["b"] == "ok"
    assert isinstance(cleaned["c"], str)

    # Lobby prep
    active_set = {"options": [{"id": "accepted", "positive": True}]}
    lobby_data = {"max_accepted": 5, "lobby_expire_offset": "2h", "reminder_type": "dm"}
    assert prepare_lobby_payload(lobby_data, active_set, compute_expiry=True) is True
    assert lobby_data["lobby_mode"] is True
    assert lobby_data["start_time"] is None
    assert lobby_data["lobby_remind_on_fill"] is True
    assert lobby_data["lobby_expires_at"] > 0

    invalid_lobby = {"max_accepted": 0}
    assert prepare_lobby_payload(invalid_lobby, active_set) is False

    # Time parsing
    start_ts, end_ts = parse_wizard_event_times(
        {"timezone": "UTC", "start_str": "2026-12-01 18:00", "end_str": "2026-12-01 20:00"}
    )
    assert end_ts is not None and end_ts > start_ts

    # Role mismatch warning
    warn = compute_role_limit_mismatch_warning(
        {"max_accepted": 5, "extra_data": '{"role_limits": {"accepted": 3}}'},
        active_set,
        guild_id=None,
    )
    assert warn != ""

