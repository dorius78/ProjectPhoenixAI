"""Synthetic fixtures only. Account identifiers never leave the comparison."""

import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest

from Core.live_trading_engine import LiveTradingEngine
from Core.mt5_account_context import MT5AccountContext
from Core.mt5_account_scope_binding import MT5AccountScopeBinding, SyntheticBrokerSession
from Core.mt5_session_attestation import (
    SyntheticAccountObservation, SyntheticAttestation, check_synthetic_account_session,
)


SCOPE, SESSION, RECORD, OTHER = (
    f"00000000-0000-4000-8000-{i:012d}" for i in range(1, 5)
)
NOW = datetime(2026, 11, 23, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)
ACCOUNT = 123456789  # Synthetic comparison sentinel.
CONTEXT = MT5AccountContext(account_scope_id=SCOPE, server_id="Demo", magic=1,
                            phoenix_symbol="EURUSD", broker_symbol="EURUSD")
BINDING = MT5AccountScopeBinding(context=CONTEXT, expected_session_id=SESSION)
SESSION_CLAIM = SyntheticBrokerSession(account_scope_id=SCOPE, server_id="Demo", session_id=SESSION)
OBS = SyntheticAccountObservation(account_id=ACCOUNT, trade_mode="DEMO",
                                  session=SESSION_CLAIM, observed_at=NOW)
CLAIM = SyntheticAttestation(attestation_id=RECORD, session=SESSION_CLAIM,
                             origin="SYNTHETIC_FIXTURE", acquired_at=NOW-HOUR,
                             valid_from=NOW-HOUR, valid_until=NOW+HOUR)


def check(**changes):
    args = dict(authorized_account_id=ACCOUNT, intent_scope_id=SCOPE, first=OBS,
                current=OBS, records=(CLAIM,), evaluated_at=NOW)
    args.update(changes)
    return check_synthetic_account_session(BINDING, **args)


@pytest.mark.parametrize("changes", [
    {"first": replace(OBS, account_id=ACCOUNT+1), "current": replace(OBS, account_id=ACCOUNT+1)},
    {"current": replace(OBS, account_id=ACCOUNT+1)},
    {"current": replace(OBS, trade_mode="LIVE")}, {"current": replace(OBS, trade_mode=None)},
    {"current": replace(OBS, session=replace(SESSION_CLAIM, server_id="Other"))},
    {"current": replace(OBS, session=replace(SESSION_CLAIM, session_id=OTHER))},
    {"current": replace(OBS, session=replace(SESSION_CLAIM, position_mode="HEDGING"))},
    {"first": None}, {"current": replace(OBS, session=None)},
    {"current": replace(OBS, account_id=None)}, {"authorized_account_id": None},
    {"current": replace(OBS, account_id=True), "authorized_account_id": 1},
    {"intent_scope_id": OTHER}, {"records": ()}, {"records": (CLAIM, CLAIM)},
    {"records": (replace(CLAIM, disposition="REVOKED"), CLAIM)},
    {"records": (replace(CLAIM, disposition="REPLACED"), CLAIM)},
    {"evaluated_at": NOW+HOUR}, {"current": replace(OBS, observed_at=NOW-HOUR)},
    {"first": replace(OBS, observed_at=NOW-2*HOUR)}, {"evaluated_at": None},
])
def test_invalid_observation_or_history_blocks(changes):
    assert check(**changes).status == "BLOCKED"


@pytest.mark.parametrize("changes,expected", [
    ({}, "SYNTHETIC_MATCH"),
    ({"current": replace(OBS, account_id=ACCOUNT+1)}, "BLOCKED"),
])
def test_result_is_safe_to_report_and_cannot_supply_live_context(changes, expected, caplog, tmp_path):
    result = check(**changes)
    assert result.status == expected
    assert result.to_dict()["broker_session_verification"] == "NOT_VERIFIED"
    report = tmp_path / "result.json"
    report.write_text(json.dumps(result.to_dict()), encoding="utf-8")
    for account in (ACCOUNT, ACCOUNT+1):
        assert str(account) not in report.read_text() + repr(OBS) + repr(result) + caplog.text

    engine = LiveTradingEngine.__new__(LiveTradingEngine)
    engine.position_controller = Mock()
    engine.position_controller.has_position.return_value = False
    engine._mt5_opening_ready = lambda: True
    engine._verified_mt5_opening_context = lambda *_: result
    bridge = Mock(magic=CONTEXT.magic)
    engine.execution = bridge
    assert engine._submit_mt5_opening({"symbol": "EURUSD"}, bridge) is False
    bridge.execute.assert_not_called()
    bridge.get_phoenix_positions.assert_not_called()
