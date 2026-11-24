import pandas as pd

from MT5_Bridge.mt5_bridge import MT5DataBridge
from Core.analysis_engine import AnalysisEngine
from Core.risk_manager import RiskManager
from Core.trade_manager import TradeManager


SYMBOL = "EURUSD"
TIMEFRAME = "M5"
# This standalone analysis example uses a clearly synthetic sizing balance.
PAPER_BALANCE = 10_000.0


def main() -> None:
    print()
    print("=" * 70)
    print(" PROJECT PHOENIX AI - READ-ONLY DEMO PIPELINE")
    print("=" * 70)

    print()
    print("[1] Connessione MT5...")
    bridge = MT5DataBridge(SYMBOL, TIMEFRAME)

    if not bridge.connect():
        raise RuntimeError("Impossibile collegarsi a MT5")

    try:
        print("[OK] MT5 collegato.")
        print()
        print("[2] Acquisizione mercato...")

        candles = bridge.candles(200)
        if not candles:
            raise RuntimeError("Nessuna candela ricevuta da MT5")

        data = pd.DataFrame(candles)
        tick = bridge.tick()
        price = float(tick["bid"])
        print(f"[OK] Candele: {len(data)}")
        print(f"[OK] Prezzo: {price}")
    finally:
        bridge.disconnect()

    print()
    print("[3] Analisi Phoenix...")
    analysis = AnalysisEngine().analyze(data, price, SYMBOL, PAPER_BALANCE)
    signal_data = analysis.get("signal", {})

    print()
    print(f"SIGNAL     : {signal_data.get('signal')}")
    print(f"CONFIDENCE : {signal_data.get('confidence')}")
    print(f"SCORE      : {signal_data.get('score')}")
    print(f"DIRECTION  : {signal_data.get('dominant_direction')}")

    print()
    print("[4] Risk Manager...")
    risk_result = RiskManager().evaluate(analysis)
    print("RISK RESULT:")
    print(risk_result)

    print()
    print("[5] Trade Manager (simulazione)...")
    atr = analysis.get("indicators", {}).get("ATR")
    if atr is None:
        atr = 0.001
    trade = TradeManager().generate_trade(
        SYMBOL, price, signal_data.get("signal"), float(atr), PAPER_BALANCE
    )
    print()
    print("TRADE RESULT:")
    print(trade)

    print()
    print("=" * 70)
    print(" PIPELINE DEMO COMPLETATA")
    print("=" * 70)
    print()
    print("MT5: sola lettura; ordini disabilitati")
    print("Saldo usato per la simulazione: 10.000 (sintetico)")
    print()


if __name__ == "__main__":
    main()
