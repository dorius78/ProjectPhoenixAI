from types import SimpleNamespace

import pytest

import Execution.mt5_broker as broker_module


class FakeMT5:
    def __init__(self, deals, positions):
        self.deals = deals
        self.positions = positions
        self.history_calls = []
        self.positions_calls = 0
        self.order_send_calls = []

    def history_deals_get(self, ticket=None):
        self.history_calls.append(ticket)
        # Match the documented API meaning: ticket filters by ORDER ticket.
        return [deal for deal in self.deals if deal.order == ticket]

    def positions_get(self):
        self.positions_calls += 1
        return self.positions

    def order_send(self, request):
        self.order_send_calls.append(request)
        raise AssertionError("resolver tests must never send orders")


def make_deal(
    *, order=7001, ticket=7002, position_id=8003,
    magic=260813, symbol="EURUSD",
):
    return SimpleNamespace(
        order=order,
        ticket=ticket,
        position_id=position_id,
        magic=magic,
        symbol=symbol,
    )


def make_position(
    *, ticket=8103, identifier=8003, magic=260813, symbol="EURUSD",
):
    return SimpleNamespace(
        ticket=ticket,
        identifier=identifier,
        magic=magic,
        symbol=symbol,
    )


def setup(monkeypatch, deals, positions):
    fake = FakeMT5(deals, positions)
    monkeypatch.setattr(broker_module, "mt5", fake)
    broker = broker_module.MT5Broker.__new__(broker_module.MT5Broker)
    broker.magic = 260813
    return broker, fake


def resolve(broker, order_ticket=7001, deal_ticket=7002, symbol="EURUSD"):
    return broker._resolve_position_ticket(order_ticket, deal_ticket, symbol)


def test_lookup_uses_order_ticket_then_selects_exact_deal_ticket(monkeypatch):
    other_deal = make_deal(ticket=7003, position_id=8004)
    target = make_deal()
    broker, fake = setup(
        monkeypatch, [other_deal, target],
        [make_position(ticket=8103, identifier=8003)],
    )

    result = resolve(broker)

    assert result.status == "RESOLVED"
    assert result.order_ticket == 7001
    assert result.deal_ticket == 7002
    assert result.position_identifier == 8003
    assert result.position_ticket == 8103
    assert fake.history_calls == [7001]
    assert fake.positions_calls == 1
    assert fake.order_send_calls == []


@pytest.mark.parametrize(
    "order_ticket,deal_ticket,reason",
    [
        (None, 7002, "INVALID_OR_MISSING_ORDER_TICKET"),
        (7001, None, "INVALID_OR_MISSING_DEAL_TICKET"),
        ("7001", 7002, "INVALID_OR_MISSING_ORDER_TICKET"),
        (7001, 7002.0, "INVALID_OR_MISSING_DEAL_TICKET"),
    ],
)
def test_missing_or_invalid_ticket_fails_before_history_lookup(
    monkeypatch, order_ticket, deal_ticket, reason
):
    broker, fake = setup(monkeypatch, [make_deal()], [make_position()])

    result = resolve(broker, order_ticket, deal_ticket)

    assert result.status == "UNRESOLVED"
    assert result.reason == reason
    assert fake.history_calls == []
    assert fake.positions_calls == 0
    assert fake.order_send_calls == []


def test_history_none_is_unavailable(monkeypatch):
    broker, fake = setup(monkeypatch, [make_deal()], [make_position()])
    fake.history_deals_get = lambda ticket=None: None

    result = resolve(broker)

    assert result.status == "UNRESOLVED"
    assert result.reason == "HISTORY_UNAVAILABLE"
    assert fake.positions_calls == 0


def test_empty_history_is_not_treated_as_closed_or_resolved(monkeypatch):
    broker, fake = setup(monkeypatch, [], [make_position()])

    result = resolve(broker)

    assert result.status == "UNRESOLVED"
    assert result.reason == "HISTORY_EMPTY"
    assert fake.positions_calls == 0


def test_missing_deal_for_order_is_unresolved(monkeypatch):
    broker, fake = setup(
        monkeypatch, [make_deal(ticket=7999)], [make_position()]
    )

    result = resolve(broker)

    assert result.status == "UNRESOLVED"
    assert result.reason == "DEAL_NOT_FOUND_FOR_ORDER"
    assert fake.history_calls == [7001]
    assert fake.positions_calls == 0


def test_multiple_distinct_deals_are_disambiguated_by_deal_ticket(monkeypatch):
    broker, fake = setup(
        monkeypatch,
        [make_deal(ticket=7003, position_id=8004), make_deal()],
        [make_position()],
    )

    result = resolve(broker)

    assert result.resolved is True
    assert result.position_identifier == 8003
    assert fake.history_calls == [7001]


def test_duplicate_deal_ticket_is_ambiguous(monkeypatch):
    duplicate_a = make_deal()
    duplicate_b = make_deal()
    broker, fake = setup(
        monkeypatch, [duplicate_a, duplicate_b], [make_position()]
    )

    result = resolve(broker)

    assert result.status == "AMBIGUOUS"
    assert result.reason == "DUPLICATE_DEAL_TICKET"
    assert fake.positions_calls == 0


def test_malformed_history_or_order_mismatch_is_ambiguous(monkeypatch):
    broker, fake = setup(
        monkeypatch,
        [SimpleNamespace(ticket=7002, order=None)],
        [make_position()],
    )
    fake.history_deals_get = lambda ticket=None: [
        SimpleNamespace(ticket=7002, order=None)
    ]
    malformed = resolve(broker)
    assert malformed.status == "AMBIGUOUS"
    assert malformed.reason == "MALFORMED_HISTORY_DEAL"

    broker, fake = setup(
        monkeypatch, [make_deal(order=9999)], [make_position()]
    )
    fake.history_deals_get = lambda ticket=None: [make_deal(order=9999)]
    mismatch = resolve(broker)
    assert mismatch.status == "AMBIGUOUS"
    assert mismatch.reason == "HISTORY_ORDER_MISMATCH"


def test_deal_without_position_identifier_is_unresolved(monkeypatch):
    broker, fake = setup(
        monkeypatch, [make_deal(position_id=None)], [make_position()]
    )

    result = resolve(broker)

    assert result.status == "UNRESOLVED"
    assert result.reason == "MISSING_POSITION_IDENTIFIER"
    assert fake.positions_calls == 0


@pytest.mark.parametrize(
    "deal,reason",
    [
        (make_deal(magic=999), "DEAL_IDENTITY_MISMATCH"),
        (make_deal(symbol="GBPUSD"), "DEAL_IDENTITY_MISMATCH"),
    ],
)
def test_deal_magic_or_symbol_mismatch_is_rejected(monkeypatch, deal, reason):
    broker, fake = setup(monkeypatch, [deal], [make_position()])

    result = resolve(broker)

    assert result.status == "UNRESOLVED"
    assert result.reason == reason
    assert fake.positions_calls == 0


def test_position_ticket_may_differ_from_stable_identifier(monkeypatch):
    broker, _ = setup(
        monkeypatch,
        [make_deal()],
        [make_position(ticket=9103, identifier=8003)],
    )

    result = resolve(broker)

    assert result.status == "RESOLVED"
    assert result.position_identifier == 8003
    assert result.position_ticket == 9103


def test_changed_position_ticket_resolves_by_identifier_only(monkeypatch):
    broker, _ = setup(
        monkeypatch,
        [make_deal()],
        [make_position(ticket=9103, identifier=8003)],
    )

    result = resolve(broker)

    assert result.position_ticket == 9103
    assert result.position_identifier == 8003


def test_position_ticket_equal_to_identifier_cannot_replace_mismatched_identifier(
    monkeypatch,
):
    broker, _ = setup(
        monkeypatch,
        [make_deal()],
        [make_position(ticket=8003, identifier=8999)],
    )

    result = resolve(broker)

    assert result.status == "UNRESOLVED"
    assert result.reason == "OPEN_POSITION_NOT_FOUND"


def test_other_positions_on_same_symbol_do_not_create_symbol_only_match(
    monkeypatch,
):
    broker, _ = setup(
        monkeypatch,
        [make_deal()],
        [make_position(ticket=8004, identifier=8004), make_position()],
    )

    result = resolve(broker)

    assert result.status == "RESOLVED"
    assert result.position_ticket == 8103


def test_duplicate_identifier_or_inconsistent_identity_is_ambiguous(monkeypatch):
    broker, _ = setup(
        monkeypatch,
        [make_deal()],
        [make_position(ticket=8103), make_position(ticket=8104)],
    )
    duplicate = resolve(broker)
    assert duplicate.status == "AMBIGUOUS"
    assert duplicate.reason == "DUPLICATE_POSITION_IDENTIFIER"

    broker, _ = setup(
        monkeypatch,
        [make_deal()],
        [make_position(magic=123)],
    )
    mismatch = resolve(broker)
    assert mismatch.status == "AMBIGUOUS"
    assert mismatch.reason == "POSITION_IDENTITY_MISMATCH"


def test_positions_none_empty_and_invalid_records_fail_closed(monkeypatch):
    broker, _ = setup(monkeypatch, [make_deal()], None)
    unavailable = resolve(broker)
    assert unavailable.status == "UNRESOLVED"
    assert unavailable.reason == "POSITIONS_UNAVAILABLE"

    broker, _ = setup(monkeypatch, [make_deal()], [])
    missing = resolve(broker)
    assert missing.status == "UNRESOLVED"
    assert missing.reason == "OPEN_POSITION_NOT_FOUND"

    broker, _ = setup(
        monkeypatch, [make_deal()], [SimpleNamespace(ticket=8103)]
    )
    malformed = resolve(broker)
    assert malformed.status == "AMBIGUOUS"
    assert malformed.reason == "MALFORMED_POSITION_RECORD"


def test_resolves_verified_position_ticket(monkeypatch):
    broker, _ = setup(monkeypatch, [make_deal()], [make_position(ticket=8003)])
    result = resolve(broker)
    assert result.resolved
    assert result.position_ticket == result.position_identifier == 8003


def test_rejects_foreign_magic_and_symbol(monkeypatch):
    broker, _ = setup(monkeypatch, [make_deal(magic=999)], [make_position(ticket=8003)])
    result = resolve(broker)
    assert result.status == "UNRESOLVED"
    assert result.reason == "DEAL_IDENTITY_MISMATCH"

    broker, _ = setup(monkeypatch, [make_deal()], [make_position(ticket=8003, symbol="GBPUSD")])
    result = resolve(broker)
    assert result.status == "AMBIGUOUS"
    assert result.reason == "POSITION_IDENTITY_MISMATCH"


def test_rejects_ambiguous_position_match(monkeypatch):
    positions = [make_position(ticket=8003), make_position(ticket=8004)]
    broker, _ = setup(monkeypatch, [make_deal()], positions)
    result = resolve(broker)
    assert result.status == "AMBIGUOUS"
    assert result.reason == "DUPLICATE_POSITION_IDENTIFIER"
