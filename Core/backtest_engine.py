"""
========================================
PROJECT PHOENIX AI
Backtest Engine
Versione 12.0
========================================
"""

from Logs.logger import Logger
from decimal import Decimal

from Core.economic_model import EconomicEvaluation, MODEL_VERSION


class BacktestEngine:

    def __init__(self):

        Logger.success("Backtest Engine V12 inizializzato.")

        self.history = []

        self.initial_capital = 10000.0

        self.closed_trades = 0

        # Posizione eventualmente ancora aperta
        # alla fine del dataset di backtest.
        # NON viene conteggiata nelle statistiche
        # dei trade chiusi.
        self.open_trade = None

        self.total_bars = 0

        # Economic evaluations are keyed separately from the legacy trade
        # records: trade['pnl'] and the persisted schema remain untouched.
        self.economic_evaluations = {}

    # =====================================
    # AGGIUNGI TRADE
    # =====================================

    def add_trade(self, trade):

        if trade is None:

            return

        self.history.append(trade)

        self.closed_trades += 1

        Logger.info(

            f"Trade chiuso #{self.closed_trades}"

        )

    def record_economic_evaluation(self, trade_index, evaluation):
        """Attach a separate economic result to one already-added backtest trade."""
        if isinstance(trade_index, bool) or not isinstance(trade_index, int):
            raise TypeError("trade_index must be an integer")
        if trade_index < 0 or trade_index >= len(self.history):
            raise IndexError("trade_index is outside the closed-trade history")
        if not isinstance(evaluation, EconomicEvaluation):
            raise TypeError("evaluation must be an EconomicEvaluation")
        if trade_index in self.economic_evaluations:
            raise ValueError("trade already has an economic evaluation")
        self.economic_evaluations[trade_index] = evaluation

    @staticmethod
    def _decimal_text(value):
        return None if value is None else format(value, "f")

    def _build_economic_summary(self):
        total = len(self.history)
        evaluations = self.economic_evaluations
        ordered = [evaluations[index] for index in sorted(evaluations)]
        currencies = {
            result.account_currency
            for result in ordered
            if result.account_currency is not None
        }
        single_account_currency = len(currencies) == 1 and all(
            result.account_currency in currencies for result in ordered
        )
        complete_coverage = (
            total > 0
            and len(evaluations) == total
            and set(evaluations) == set(range(total))
        )

        ledger = []
        for index in sorted(evaluations):
            result = evaluations[index]
            row = {
                "trade_index": index,
                "symbol": self.history[index].get("symbol"),
                "status": result.validation_status,
                "gross_pnl": self._decimal_text(
                    result.gross_pnl_account_currency
                ),
                "spread_cost": self._decimal_text(
                    result.spread_cost_account_currency
                ),
                "commission_cost": self._decimal_text(
                    result.commission_cost_account_currency
                ),
                "slippage_cost": self._decimal_text(
                    result.slippage_cost_account_currency
                ),
                # Financing is signed: positive is a debit, negative a credit.
                "financing_cost": self._decimal_text(
                    result.financing_cost_account_currency
                ),
                "net_pnl": self._decimal_text(
                    result.net_pnl_account_currency
                ),
                "account_currency": result.account_currency,
                "provenance": dict(result.provenance),
                "reasons": list(result.reasons),
            }
            ledger.append(row)

        reasons = []
        if total == 0:
            reasons.append("no closed trades are available for economic evaluation")
        if not complete_coverage:
            reasons.append("economic evaluation is missing for one or more closed trades")
        for index in sorted(evaluations):
            for reason in evaluations[index].reasons:
                reasons.append(f"trade {index}: {reason}")
        if ordered and not single_account_currency:
            reasons.append("economic trades do not share one verified account currency")

        def total_if_complete(field_name):
            if not complete_coverage or not single_account_currency:
                return None
            values = [getattr(result, field_name) for result in ordered]
            if any(value is None for value in values):
                return None
            return sum(values, Decimal(0))

        all_validated = (
            complete_coverage
            and single_account_currency
            and all(
                result.validation_status == "VALIDATED"
                and result.net_pnl_verified is True
                and result.net_pnl_account_currency is not None
                for result in ordered
            )
        )
        if all_validated:
            reasons = []

        net_pnl = (
            total_if_complete("net_pnl_account_currency")
            if all_validated else None
        )
        account_currency = next(iter(currencies)) if single_account_currency else None
        has_evaluation = bool(ordered)

        return {
            "status": "VALIDATED" if all_validated else "NOT_VALIDATED",
            "pnl_basis": (
                "net_after_costs_and_slippage"
                if all_validated else "gross_price_move_before_costs"
            ),
            "costs_applied": all_validated,
            "slippage_applied": all_validated,
            "model_version": MODEL_VERSION if has_evaluation else None,
            "account_currency": account_currency,
            "gross_pnl_account_currency": total_if_complete(
                "gross_pnl_account_currency"
            ),
            "spread_cost_account_currency": total_if_complete(
                "spread_cost_account_currency"
            ),
            "commission_cost_account_currency": total_if_complete(
                "commission_cost_account_currency"
            ),
            "slippage_cost_account_currency": total_if_complete(
                "slippage_cost_account_currency"
            ),
            "financing_cost_account_currency": total_if_complete(
                "financing_cost_account_currency"
            ),
            "net_pnl_account_currency": net_pnl,
            "net_pnl": net_pnl,
            "net_pnl_verified": net_pnl is not None,
            "cost_ledger": ledger,
            "reasons": reasons,
        }

    # =====================================
    # OPEN TRADE AT END
    # =====================================

    def set_open_trade(self, trade):

        if trade is None:
            self.open_trade = None
            return

        self.open_trade = trade.copy()

        Logger.info(
            "Backtest: posizione aperta "
            "rilevata alla fine del dataset."
        )

    # =====================================
    # ULTIMO TRADE
    # =====================================

    def last_trade(self):

        if not self.history:

            return None

        return self.history[-1]

    # =====================================
    # CANDELE TOTALI (per il calcolo di "activity")
    # =====================================

    def set_total_bars(self, total_bars):

        self.total_bars = int(total_bars)

    # =====================================
    # REPORT
    # =====================================

    def run(self):

        Logger.section("BACKTEST ENGINE")

        total = len(self.history)

        open_trades = (
            1
            if self.open_trade is not None
            else 0
        )

        buy = 0
        sell = 0

        wins = 0
        losses = 0

        gross_profit = 0.0
        gross_loss = 0.0

        capital = self.initial_capital

        peak = capital

        max_drawdown = 0.0

        for trade in self.history:

            side = str(

                trade.get("side", "HOLD")

            ).upper()

            pnl = float(

                trade.get("pnl", 0.0)

            )

            if "BUY" in side:

                buy += 1

            elif "SELL" in side:

                sell += 1

            capital += pnl

            if pnl > 0:

                wins += 1

                gross_profit += pnl

            elif pnl < 0:

                losses += 1

                gross_loss += abs(pnl)

            if capital > peak:

                peak = capital

            drawdown = peak - capital

            if drawdown > max_drawdown:

                max_drawdown = drawdown

        executed = wins + losses

        if executed > 0:

            win_rate = round(

                wins / executed * 100,

                2

            )

        else:

            win_rate = 0.0

        net_profit = gross_profit - gross_loss

        roi = round(

            net_profit /

            self.initial_capital * 100,

            2

        )

        if gross_loss > 0:

            profit_factor = round(

                gross_profit /

                gross_loss,

                2

            )

        else:

            profit_factor = 0.0

        # The simulator currently has no verified transaction-cost model.
        # Preserve the price-movement statistics for diagnostics, but never
        # expose them as net/economic results that could pass OOS gates.
        gross_capital = capital
        gross_max_drawdown = max_drawdown

        # Prima "activity" era (buy+sell)/total*100: siccome ogni trade
        # e' sempre o BUY o SELL, questo era matematicamente sempre
        # uguale a 100, indipendentemente da quanto la strategia
        # tradasse davvero. Ora misura la vera frequenza: quante
        # candele su cento, delle candele effettivamente analizzate,
        # hanno prodotto un trade.
        if self.total_bars > 0:

            activity = round(
                total / self.total_bars * 100,
                2
            )

        else:

            activity = 0.0

        if buy > sell:

            market_bias = "LONG"

        elif sell > buy:

            market_bias = "SHORT"

        else:

            market_bias = "NEUTRAL"

        Logger.success(

            "Backtest completato."

        )

        economic_validation = self._build_economic_summary()

        return {

            "total_trades": total,

            "closed_trades": self.closed_trades,

            "open_trades": open_trades,

            "buy": buy,

            "sell": sell,

            "wins": None,

            "wins_before_costs": wins,

            "losses": None,

            "losses_before_costs": losses,

            "win_rate": None,

            "win_rate_before_costs": win_rate,

            "gross_profit": round(

                gross_profit,

                2

            ),

            "gross_loss": round(

                gross_loss,

                2

            ),

            "net_profit": None,

            "pnl_before_costs": round(

                net_profit,

                2

            ),

            "capital": None,

            "capital_before_costs": round(

                gross_capital,

                2

            ),

            "roi": None,

            "roi_before_costs": roi,

            "profit_factor": None,

            "profit_factor_before_costs": profit_factor,

            "max_drawdown": None,

            "max_drawdown_before_costs": round(

                gross_max_drawdown,

                2

            ),

            # The generic simulator does not prove an account-currency unit.
            "max_drawdown_unit": "unverified_pnl_units",

            # The current execution path uses price movement multiplied by
            # the generic position size. It has no verified spread,
            # commission, slippage, financing, or currency-conversion ledger.
            # Keep that limitation machine-readable so OOS validation cannot
            # mistake gross simulated PnL for net economic performance.
            "net_pnl": economic_validation["net_pnl_account_currency"],

            "economic_validation": economic_validation,

            "activity": activity,

            "market_bias": market_bias

        }

    # =====================================
    # E71 HISTORICAL RESEARCH
    # =====================================

    def run_backtest(self, trades=None):
        """
        E71: esegue il calcolo storico utilizzando
        i trade forniti al BacktestEngine.

        Il motore non esegue ordini reali.
        """

        if trades is not None:
            self.history = list(trades)

        return self.run()

    # =====================================
    # RISULTATI E71
    # =====================================

    def get_results(self):
        """
        Restituisce i risultati dell'ultima analisi
        storica eseguita.
        """

        return self.run()

    # =====================================
    # RESET
    # =====================================

    def reset(self):

        self.history.clear()

        self.closed_trades = 0

        self.open_trade = None

        self.total_bars = 0

        self.economic_evaluations.clear()

        Logger.info(

            "Backtest azzerato."

        )
