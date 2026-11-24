from datetime import datetime, timedelta, timezone

import pytest

from Core.ftmo_2_step_risk import FTMOPhase
from Core.ftmo_news_session_guard import (
    RestrictedNewsEvent,
    assess_news_restriction,
    assess_session_restriction,
)


NOW = datetime(2026, 11, 24, 13, 30, tzinfo=timezone.utc)


def news(**changes):
    params = {
        "phase": FTMOPhase.ACCOUNT,
        "symbol": "EURUSD",
        "evaluated_at": NOW,
        "events": (),
        "calendar_verified": True,
        "calendar_valid_from": NOW - timedelta(hours=1),
        "calendar_valid_until": NOW + timedelta(hours=1),
    }
    params.update(changes)
    return assess_news_restriction(**params)


def session(**changes):
    params = {
        "phase": FTMOPhase.ACCOUNT,
        "evaluated_at": NOW,
        "market_close_at": NOW + timedelta(minutes=10),
        "market_reopen_at": NOW + timedelta(days=2),
        "schedule_verified": True,
        "safety_buffer": timedelta(minutes=15),
    }
    params.update(changes)
    return assess_session_restriction(**params)


@pytest.mark.parametrize("minutes", [-2, -1, 0, 1, 2])
def test_news_restricted_window(minutes):
    event = RestrictedNewsEvent(
        NOW + timedelta(minutes=minutes),
        ("EURUSD",),
    )
    assert news(events=(event,)).blocked


@pytest.mark.parametrize("minutes", [-3, 3])
def test_news_outside_window(minutes):
    event = RestrictedNewsEvent(
        NOW + timedelta(minutes=minutes),
        ("EURUSD",),
    )
    assert not news(events=(event,)).blocked


def test_unaffected_symbol():
    event = RestrictedNewsEvent(NOW, ("USDJPY",))
    assert not news(events=(event,)).blocked


def test_unverified_calendar():
    assert news(calendar_verified=False).blocked


def test_invalid_calendar_coverage():
    assert news(calendar_valid_until=NOW).blocked


def test_invalid_event():
    assert news(events=(None,)).blocked


def test_invalid_phase():
    assert news(phase="ACCOUNT").blocked


def test_naive_timestamp():
    assert news(evaluated_at=NOW.replace(tzinfo=None)).blocked


@pytest.mark.parametrize(
    "phase",
    [FTMOPhase.CHALLENGE, FTMOPhase.VERIFICATION],
)
def test_news_phase_exemption(phase):
    event = RestrictedNewsEvent(NOW, ("EURUSD",))
    assert not news(phase=phase, events=(event,)).blocked


def test_long_market_break():
    assert session().blocked


def test_before_safety_buffer():
    assert not session(
        evaluated_at=NOW - timedelta(hours=1)
    ).blocked


def test_market_closed():
    assert session(
        evaluated_at=NOW + timedelta(minutes=20)
    ).blocked


def test_short_market_break():
    assert not session(
        market_reopen_at=NOW + timedelta(hours=1)
    ).blocked


def test_exact_two_hour_break():
    assert not session(
        market_reopen_at=NOW + timedelta(minutes=130)
    ).blocked


def test_unverified_schedule():
    assert session(schedule_verified=False).blocked


def test_invalid_schedule():
    assert session(market_reopen_at=NOW).blocked


def test_invalid_safety_buffer():
    assert session(safety_buffer=timedelta(0)).blocked


@pytest.mark.parametrize(
    "phase",
    [FTMOPhase.CHALLENGE, FTMOPhase.VERIFICATION],
)
def test_session_phase_exemption(phase):
    assert not session(phase=phase).blocked


def test_no_operational_authorization():
    assert news().release_authorized is False
    assert session().release_authorized is False
    assert news(calendar_verified=False).release_authorized is False
