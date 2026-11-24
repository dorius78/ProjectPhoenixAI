from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import Execution.mt5_broker as broker_module
from Core.mt5_account_scope_binding import MT5AccountScopeBinding, SyntheticBrokerSession
from Core.mt5_session_attestation import SyntheticAccountObservation, SyntheticAttestation
from Execution.mt5_opening_authorization import OpeningAttempt, SyntheticSessionEvidence, reserved_opening
from test_mt5_opening_integration import CONTEXT, STORE_BINDING, TRADE, make_engine


@pytest.fixture
def boundary(tmp_path, monkeypatch):
    terminal = Mock(ORDER_TYPE_BUY=0, ORDER_TYPE_SELL=1, SYMBOL_TRADE_MODE_DISABLED=4)
    terminal.symbol_info.return_value = SimpleNamespace(trade_mode=0)
    terminal.symbol_info_tick.return_value = SimpleNamespace(ask=1.2, bid=1.19)
    monkeypatch.setattr(broker_module, "mt5", terminal)
    monkeypatch.setattr(broker_module, "MODE", "DEMO")
    monkeypatch.setattr(broker_module, "MT5_DEMO_TRADING_ENABLED", True)
    broker = broker_module.MT5Broker.__new__(broker_module.MT5Broker)
    broker.magic = CONTEXT.magic
    broker.connected = True
    broker._mt5_symbol = lambda _: CONTEXT.broker_symbol
    broker._risk_to_volume = lambda *args, **kwargs: 0.1
    broker._validate_order_risk = lambda **kwargs: (True, "mock risk check")
    broker.get_phoenix_positions = Mock(return_value=[])
    live, _, _ = make_engine(tmp_path, None, wrapped=True)
    live.execution.mt5 = broker
    yield live, broker
    terminal.order_send.assert_not_called()


@pytest.mark.parametrize("route", ["direct", "wrapper", "live"])
def test_dispatch_paths_require_authority(boundary, route):
    live, broker = boundary
    if route == "live":
        assert live._submit_mt5_opening(TRADE, broker, guard_decision=(True, None)) is False
        assert live._mt5_opening_store.recover() is None  # This call proved NOT_SENT.
        broker.get_phoenix_positions.assert_called_once()
    else:
        result = (broker if route == "direct" else live.execution).execute(TRADE)
        assert result["submission_status"] == "NOT_SENT"
        assert result.get("mt5", result)["reason"] == "OPENING_RESERVATION_REQUIRED"


@pytest.mark.parametrize("state", ["PREPARED", "ACCEPTED", "SUBMISSION_UNKNOWN"])
def test_reopened_archive_never_reissues_permission(boundary, tmp_path, state):
    live, broker = boundary
    store = live._mt5_opening_store
    intent = store.prepare(CONTEXT)
    if state != "PREPARED":
        store.record_outcome(intent, state)
    reopened = type(store)(tmp_path / "fixture.mt5-openings.sqlite", **STORE_BINDING)
    live._mt5_opening_store = reopened
    assert live._submit_mt5_opening(TRADE, broker) is False
    attempt = OpeningAttempt(reopened, intent, CONTEXT, "BUY", TRADE["stop_loss"],
                             TRADE["take_profit"], (True, None))
    with reserved_opening(attempt):
        for _ in range(2):
            assert broker.execute(TRADE)["submission_status"] == "NOT_SENT"
    assert reopened.recover()["state"] == state


@pytest.mark.parametrize("case,reason", [
    ("synthetic", "BROKER_ACCOUNT_SESSION_UNVERIFIED"), ("account", "ACCOUNT_ID_MISMATCH"),
    ("session", "SESSION_ID_MISMATCH"), ("expired", "EXPIRED"), ("revoked", "REVOKED"),
    ("scope", "OPENING_SESSION_BINDING_MISMATCH"), ("intent", "OPENING_RESERVATION_MISMATCH"),
    ("negative_guard", "OPENING_GUARD_REQUIRED"), ("missing_guard", "OPENING_GUARD_REQUIRED"),
    ("changed_stop", "OPENING_REQUEST_MISMATCH"),
])
def test_attempt_and_session_cannot_grant_dispatch(boundary, case, reason):
    live, broker = boundary
    store = live._mt5_opening_store
    intent = store.prepare(CONTEXT)
    session_id = "00000000-0000-4000-8000-000000000080"
    session = SyntheticBrokerSession(account_scope_id=CONTEXT.account_scope_id,
                                    server_id=CONTEXT.server_id, session_id=session_id)
    now = datetime.now(timezone.utc)
    hour = timedelta(hours=1)
    first = SyntheticAccountObservation(account_id=1, trade_mode="DEMO", session=session,
                                        observed_at=now-hour)
    current = replace(first, observed_at=now)
    claim = SyntheticAttestation(attestation_id=session_id, session=session, origin="SYNTHETIC_FIXTURE",
                                 acquired_at=now-2*hour, valid_from=now-2*hour,
                                 valid_until=now+hour)
    context = CONTEXT
    decision = (True, None)
    if case == "account":
        current = replace(current, account_id=2)
    elif case == "session":
        current = replace(current, session=replace(session, session_id=STORE_BINDING["archive_id"]))
    elif case == "expired":
        claim = replace(claim, valid_until=now)
    elif case == "revoked":
        claim = replace(claim, disposition="REVOKED")
    elif case == "scope":
        context = replace(context, account_scope_id=session_id)
    elif case == "intent":
        intent = session_id
    elif case == "negative_guard":
        decision = (False, "limit")
    elif case == "missing_guard":
        decision = None
    binding = MT5AccountScopeBinding(context=context, expected_session_id=session_id)
    evidence = SyntheticSessionEvidence(binding, 1, first, current, (claim,))
    stop_loss = 0.9 if case == "changed_stop" else TRADE["stop_loss"]
    attempt = OpeningAttempt(store, intent, CONTEXT, "BUY", stop_loss,
                             TRADE["take_profit"], decision, evidence)
    with reserved_opening(attempt):
        assert broker.execute(TRADE)["reason"] == reason
