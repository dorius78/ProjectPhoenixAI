import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

"""
========================================
PROJECT PHOENIX AI
Backtest Engine Tests
Versione 1.0
========================================
"""

from Core.backtest_engine import BacktestEngine


def test_backtest_engine():

    print("\n===================================")
    print("TEST BACKTEST ENGINE")
    print("===================================\n")

    engine = BacktestEngine()

    assert engine is not None

    # Impostiamo il numero di candele analizzate
    engine.set_total_bars(100)

    # =====================================
    # TRADE BUY VINCENTE
    # =====================================

    engine.add_trade({
        "symbol": "BTC-USD",
        "side": "BUY",
        "pnl": 200.0
    })

    # =====================================
    # TRADE SELL PERDENTE
    # =====================================

    engine.add_trade({
        "symbol": "BTC-USD",
        "side": "SELL",
        "pnl": -100.0
    })

    # =====================================
    # TRADE BUY VINCENTE
    # =====================================

    engine.add_trade({
        "symbol": "BTC-USD",
        "side": "BUY",
        "pnl": 300.0
    })

    report = engine.run()

    # =====================================
    # VERIFICHE
    # =====================================

    assert report["total_trades"] == 3
    assert report["closed_trades"] == 3

    assert report["buy"] == 2
    assert report["sell"] == 1

    assert report["wins"] is None
    assert report["losses"] is None
    assert report["wins_before_costs"] == 2
    assert report["losses_before_costs"] == 1

    assert report["win_rate"] is None
    assert report["win_rate_before_costs"] == 66.67

    assert report["gross_profit"] == 500.0
    assert report["gross_loss"] == 100.0

    assert report["net_profit"] is None
    assert report["pnl_before_costs"] == 400.0

    assert report["capital"] is None
    assert report["capital_before_costs"] == 10400.0

    assert report["roi"] is None
    assert report["roi_before_costs"] == 4.0

    assert report["profit_factor"] is None
    assert report["profit_factor_before_costs"] == 5.0

    assert report["max_drawdown"] is None
    assert report["max_drawdown_before_costs"] == 100.0
    assert report["max_drawdown_unit"] == "unverified_pnl_units"
    assert report["win_rate"] is None
    assert report["win_rate_before_costs"] == 66.67

    assert report["activity"] == 3.0

    assert report["market_bias"] == "LONG"
    assert report["economic_validation"]["status"] == "NOT_VALIDATED"
    assert report["economic_validation"]["costs_applied"] is False
    assert report["economic_validation"]["slippage_applied"] is False
    assert report["economic_validation"]["cost_ledger"] == []

    # =====================================
    # ULTIMO TRADE
    # =====================================

    last = engine.last_trade()

    assert last is not None
    assert last["pnl"] == 300.0

    print("OK - Backtest Engine funzionante.")


if __name__ == "__main__":
    test_backtest_engine()
