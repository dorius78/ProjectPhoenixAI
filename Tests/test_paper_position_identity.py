from dataclasses import replace, FrozenInstanceError
from uuid import uuid4

import pytest

from Core.paper_position_identity import PaperPositionIdentity


@pytest.fixture
def identity():
    return PaperPositionIdentity(
        account_scope_id=str(uuid4()),
        server_id="PAPER-TEST",
        position_id=str(uuid4()),
        account_currency="USD",
    )


def test_stable_trade_id(identity):
    assert identity.trade_id == replace(identity).trade_id


def test_distinct_positions(identity):
    other = replace(identity, position_id=str(uuid4()))
    assert identity.trade_id != other.trade_id


def test_distinct_accounts(identity):
    other = replace(identity, account_scope_id=str(uuid4()))
    assert identity.trade_id != other.trade_id


def test_immutable(identity):
    with pytest.raises(FrozenInstanceError):
        identity.position_id = str(uuid4())


@pytest.mark.parametrize("field,value", [
    ("position_id", ""),
    ("position_id", "invalid"),
    ("position_id", str(uuid4()).upper()),
    ("position_id", "00000000-0000-0000-0000-000000000000"),
    ("account_scope_id", ""),
    ("server_id", ""),
    ("account_currency", "usd"),
    ("account_currency", "US"),
    ("account_currency", "123"),
    ("account_currency", None),
])
def test_invalid_identity(identity, field, value):
    with pytest.raises((ValueError, TypeError)):
        replace(identity, **{field: value})
