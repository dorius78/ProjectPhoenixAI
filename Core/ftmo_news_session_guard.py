"""PROJECT PHOENIX AI - FTMO News & Session Guard V1.

Offline assessment only. Never authorizes broker orders.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from Core.ftmo_2_step_risk import FTMOPhase


@dataclass(frozen=True, slots=True)
class RestrictedNewsEvent:
    event_at: datetime
    affected_symbols: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RestrictionAssessment:
    blocked: bool
    reason: str

    @property
    def release_authorized(self) -> bool:
        return False


def _utc(value):
    if not isinstance(value, datetime):
        return None
    try:
        if value.utcoffset() is None:
            return None
        return value.astimezone(timezone.utc)
    except (ValueError, OverflowError, TypeError):
        return None


def assess_news_restriction(
    *,
    phase: FTMOPhase,
    symbol: str,
    evaluated_at: datetime,
    events: tuple[RestrictedNewsEvent, ...],
    calendar_verified: bool,
    calendar_valid_from: datetime,
    calendar_valid_until: datetime,
    phoenix_policy: bool = False,
) -> RestrictionAssessment:

    if not isinstance(phase, FTMOPhase):
        return RestrictionAssessment(True, "INVALID_PHASE")

    now = _utc(evaluated_at)

    if now is None or not isinstance(symbol, str) or not symbol.strip():
        return RestrictionAssessment(True, "INVALID_INPUT")

    if type(phoenix_policy) is not bool:
        return RestrictionAssessment(True, "INVALID_NEWS_POLICY")

    if not phoenix_policy and phase is not FTMOPhase.ACCOUNT:
        return RestrictionAssessment(False, "PHASE_EXEMPT")

    if calendar_verified is not True:
        return RestrictionAssessment(True, "CALENDAR_UNVERIFIED")

    start = _utc(calendar_valid_from)
    end = _utc(calendar_valid_until)
    minutes = 2

    if phoenix_policy:
        from Config.settings import PHOENIX_NEWS_WINDOW_MINUTES

        minutes = PHOENIX_NEWS_WINDOW_MINUTES

        if type(minutes) is not int or not 15 <= minutes <= 1440:
            return RestrictionAssessment(True, "INVALID_NEWS_POLICY")

    window = timedelta(minutes=minutes)

    if (
        start is None
        or end is None
        or start > now - window
        or end < now + window
    ):
        return RestrictionAssessment(True, "CALENDAR_COVERAGE_INVALID")

    if not isinstance(events, tuple):
        return RestrictionAssessment(True, "INVALID_EVENTS")

    restricted = False

    for event in events:
        if not isinstance(event, RestrictedNewsEvent):
            return RestrictionAssessment(True, "INVALID_EVENT")

        event_time = _utc(event.event_at)

        if (
            event_time is None
            or not isinstance(event.affected_symbols, tuple)
            or not event.affected_symbols
            or not all(
                isinstance(item, str) and item.strip()
                for item in event.affected_symbols
            )
        ):
            return RestrictionAssessment(True, "INVALID_EVENT")

        if (
            symbol in event.affected_symbols
            and abs(now - event_time) <= window
        ):
            restricted = True

    if restricted:
        return RestrictionAssessment(True, "RESTRICTED_NEWS_WINDOW")

    return RestrictionAssessment(False, "NO_NEWS_RESTRICTION")


def assess_session_restriction(
    *,
    phase: FTMOPhase,
    evaluated_at: datetime,
    market_close_at: datetime,
    market_reopen_at: datetime,
    schedule_verified: bool,
    safety_buffer: timedelta,
) -> RestrictionAssessment:
    """Offline assessment of a supplied market break."""

    if not isinstance(phase, FTMOPhase):
        return RestrictionAssessment(True, "INVALID_PHASE")

    now = _utc(evaluated_at)

    if now is None:
        return RestrictionAssessment(True, "INVALID_TIME")

    if phase is not FTMOPhase.ACCOUNT:
        return RestrictionAssessment(False, "PHASE_EXEMPT")

    if schedule_verified is not True:
        return RestrictionAssessment(True, "SCHEDULE_UNVERIFIED")

    close_at = _utc(market_close_at)
    reopen_at = _utc(market_reopen_at)

    if (
        close_at is None
        or reopen_at is None
        or reopen_at <= close_at
        or now >= reopen_at
        or not isinstance(safety_buffer, timedelta)
        or safety_buffer <= timedelta(0)
    ):
        return RestrictionAssessment(True, "INVALID_SCHEDULE")

    if close_at <= now < reopen_at:
        return RestrictionAssessment(True, "MARKET_CLOSED")

    if (
        reopen_at - close_at > timedelta(hours=2)
        and now >= close_at - safety_buffer
    ):
        return RestrictionAssessment(True, "RESTRICTED_MARKET_BREAK")

    return RestrictionAssessment(False, "NO_SESSION_RESTRICTION")
