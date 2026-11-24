from decimal import Decimal, InvalidOperation

from Core.analysis_engine import AnalysisEngine
from Core.paper_trading_engine import PaperTradingEngine
from Core.paper_risk_profile import load_paper_risk_profile
from Database.database_manager import DatabaseManager
from Data.mt5_provider import MT5Provider
from Config.settings import SYMBOL


class PaperDecisionBridge:

    def __init__(
        self, *, ordinary_risk_for_symbol=None, ordinary_profile_path=None,
        day_start_equity_for_symbol=None,
    ):

        if ordinary_profile_path is not None:
            if ordinary_risk_for_symbol is not None:
                raise ValueError("Specify one ordinary paper risk source")
            ordinary_risk_for_symbol = load_paper_risk_profile(
                ordinary_profile_path, day_start_equity_for_symbol,
            )

        self.provider = MT5Provider()
        self.last_processed_candle = None
        self.analysis_engine = AnalysisEngine()

        self.paper_database = DatabaseManager("phoenix_paper.db")
        self.paper_engine = PaperTradingEngine(database=self.paper_database)
        self.ordinary_risk_for_symbol = ordinary_risk_for_symbol

    def _open_paper_trade(self, trade):
        if self.paper_engine.has_position():
            return None

        terms = {name: trade[name] for name in ("side", "entry", "stop_loss", "take_profit", "symbol")}
        if self.ordinary_risk_for_symbol is None:
            return self.paper_engine.open_trade(**terms, size=trade["size"])

        risk = self.ordinary_risk_for_symbol(terms["symbol"])
        if risk is None:
            return None
        try:
            for name in ("entry", "stop_loss", "take_profit"):
                terms[name] = Decimal(str(terms[name]))
        except InvalidOperation:
            return None
        return self.paper_engine.open_ordinary_trade(**terms, **risk)

    # =====================================
    # SINGOLA ITERAZIONE
    # =====================================

    def run_once(
        self,
        symbol=SYMBOL,
        period="5d",
        interval="1h"
    ):

        print()
        print("=" * 90)
        print("PHOENIX AI - PAPER DECISION BRIDGE")
        print("=" * 90)

        # =================================
        # 1. MT5
        # =================================

        if not self.provider.connect():

            return {
                "status": "ERROR",
                "reason": "MT5 connection failed"
            }

        # =================================
        # 2. DATI STORICI
        # =================================

        data = self.provider.get_historical_data(
            symbol=symbol,
            period=period,
            interval=interval
        )

        if data is None or data.empty:

            self.provider.disconnect()

            return {
                "status": "ERROR",
                "reason": "No market data"
            }

        # =================================
        # 3. ESCLUDI CANDLE CORRENTE
        # =================================

        if len(data) < 20:

            self.provider.disconnect()

            return {
                "status": "ERROR",
                "reason": "Insufficient candles"
            }

        closed_data = data.iloc[:-1].copy()

        if closed_data.empty:

            self.provider.disconnect()

            return {
                "status": "ERROR",
                "reason": "No closed candle"
            }

        closed_candle = closed_data.index[-1]

        if self.last_processed_candle == closed_candle:

            self.provider.disconnect()

            return {
                "status": "WAIT",
                "reason": "Candle already processed",
                "candle": closed_candle
            }

        self.last_processed_candle = closed_candle

        price = float(
            closed_data["Close"].iloc[-1]
        )

        print()
        print("[MT5]")
        print("SYMBOL =", symbol)
        print("CLOSED CANDLE =", closed_data.index[-1])
        print("PRICE =", price)

        # =================================
        # 4. PAPER ACCOUNT
        # =================================

        account_balance = (
            self.paper_engine.get_balance()
        )

        print()
        print("[PAPER ACCOUNT]")
        print("BALANCE =", account_balance)

        # =================================
        # 5. PHOENIX ANALYSIS
        # =================================

        result = self.analysis_engine.analyze(

            data=closed_data,

            price=price,

            symbol=symbol,

            account_balance=account_balance

        )

        if not isinstance(result, dict):

            self.provider.disconnect()

            return {
                "status": "ERROR",
                "reason": "Analysis returned invalid result"
            }

        analysis = result.get(
            "analysis",
            {}
        )

        decision = result.get(
            "decision",
            {}
        )

        risk = result.get(
            "risk",
            {}
        )

        signal = result.get(
            "signal",
            {}
        )

        # =================================
        # 6. OUTPUT DECISION
        # =================================

        action = decision.get(
            "action"
        )

        confidence = decision.get(
            "confidence"
        )

        signal_valid = signal.get(
            "valid",
            False
        )

        allow_trade = risk.get(
            "allow_trade",
            False
        )

        atr = analysis.get(
            "atr"
        )

        print()
        print("[PHOENIX DECISION]")
        print("ACTION       =", action)
        print("CONFIDENCE   =", confidence)
        print("RISK LEVEL   =", risk.get("risk_level"))
        print("RISK SCORE   =", risk.get("risk_score"))
        print("ALLOW TRADE  =", allow_trade)
        print("SIGNAL       =", signal.get("signal"))
        print("SIGNAL VALID =", signal_valid)
        print("ATR          =", atr)

        # =================================
        # 7. SAFETY GATE
        # =================================

        if not signal_valid:

            self.provider.disconnect()

            print()
            print("[PAPER]")
            print("WAIT - SIGNAL NON VALIDO")
            print("NESSUNA POSIZIONE APERTA")

            return {
                "status": "WAIT",
                "reason": signal.get(
                    "rejection_reason",
                    "Signal invalid"
                ),
                "analysis": analysis,
                "decision": decision,
                "risk": risk,
                "signal": signal,
                "trade": None,
                "position": None
            }

        if not allow_trade:

            self.provider.disconnect()

            print()
            print("[PAPER]")
            print("WAIT - RISK GATE")
            print("NESSUNA POSIZIONE APERTA")

            return {
                "status": "WAIT",
                "reason": "Risk gate blocked trade",
                "analysis": analysis,
                "decision": decision,
                "risk": risk,
                "signal": signal,
                "trade": None,
                "position": None
            }

        if action not in (
            "BUY",
            "SELL",
            "STRONG BUY",
            "STRONG SELL"
        ):

            self.provider.disconnect()

            print()
            print("[PAPER]")
            print("WAIT - ACTION NON OPERATIVA")

            return {
                "status": "WAIT",
                "reason": "Action not tradable",
                "analysis": analysis,
                "decision": decision,
                "risk": risk,
                "signal": signal,
                "trade": None,
                "position": None
            }

        if atr is None or float(atr) <= 0:

            self.provider.disconnect()

            return {
                "status": "WAIT",
                "reason": "Invalid ATR",
                "analysis": analysis,
                "decision": decision,
                "risk": risk,
                "signal": signal,
                "trade": None,
                "position": None
            }

        # =================================
        # 8. TRADE MANAGER
        # =================================

        trade = self.analysis_engine.trade_manager.generate_trade(

            symbol=symbol,

            price=price,

            signal=action,

            atr=float(atr),

            account_balance=account_balance

        )

        if trade is None:

            self.provider.disconnect()

            print()
            print("[PAPER]")
            print("WAIT - TRADE BUILDER / RISK MANAGER")

            return {
                "status": "WAIT",
                "reason": "Trade rejected by TradeManager",
                "analysis": analysis,
                "decision": decision,
                "risk": risk,
                "signal": signal,
                "trade": None,
                "position": None
            }

        # =================================
        # 9. PAPER POSITION
        # =================================

        position = self._open_paper_trade(trade)

        self.provider.disconnect()

        # =================================
        # 10. RISULTATO
        # =================================

        print()
        print("[PAPER TRADE]")

        if position is None:

            print("NESSUNA NUOVA POSIZIONE")

            status = "NO_TRADE"

        else:

            print("POSIZIONE APERTA")
            print("SIDE       =", position["side"])
            print("ENTRY      =", position["entry"])
            print("STOP LOSS  =", position["stop_loss"])
            print("TAKE PROFIT =", position["take_profit"])
            print("SIZE       =", position["size"])

            status = "TRADE_OPENED"

        print()
        print("=" * 90)
        print("PAPER DECISION BRIDGE COMPLETATO")
        print("=" * 90)
        print("NESSUN ORDER_SEND")
        print("NESSUN ORDINE MT5")
        print("NESSUN TRADING LIVE")
        print("=" * 90)

        return {
            "status": status,
            "analysis": analysis,
            "decision": decision,
            "risk": risk,
            "signal": signal,
            "trade": trade,
            "position": position
        }


    # =================================
    # PAPER AUTONOMOUS LOOP
    # =================================

    def run_loop(
        self,
        symbol=SYMBOL,
        period="5d",
        interval="1h",
        delay=30
    ):

        import time

        print()
        print("=" * 90)
        print("PHOENIX AI - PAPER AUTONOMOUS LOOP")
        print("=" * 90)
        print("SYMBOL =", symbol)
        print("INTERVAL =", interval)
        print("DELAY =", delay)
        print("MODE = PAPER")
        print("NESSUN ORDER_SEND")
        print("NESSUN ORDINE MT5")
        print("NESSUN LIVE")

        while True:

            try:

                if self.paper_engine.has_position():

                    position = self.paper_engine.get_position()

                    if position is not None:

                        current_price = self.provider.get_price(symbol)

                        if current_price is None:
                            print("[PAPER LOOP] Prezzo corrente non disponibile")
                        else:
                            self.paper_engine.update_price(
                                current_price
                            )


                result = self.run_once(
                    symbol=symbol,
                    period=period,
                    interval=interval
                )

                status = result.get("status")

                if status == "WAIT":
                    print("[PAPER LOOP] WAIT")

                elif status == "TRADE_OPENED":
                    print("[PAPER LOOP] TRADE_OPENED")

                elif status == "NO_TRADE":
                    print("[PAPER LOOP] NO_TRADE")

                elif status == "ERROR":
                    print("[PAPER LOOP] ERROR:", result.get("reason"))

                time.sleep(delay)

            except KeyboardInterrupt:

                print()
                print("[PAPER LOOP] ARRESTO MANUALE")
                print("NESSUN ORDER_SEND")
                print("NESSUN ORDINE MT5")
                print("NESSUN LIVE")
                break

            except Exception as e:

                print("[PAPER LOOP] ERROR:", e)
                time.sleep(delay)
