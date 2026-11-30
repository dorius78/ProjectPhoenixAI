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





    def run_quantitative_backtest(
        self, *, data, symbol, analysis,
        initial_capital, account_currency,
        sizing_provider, economic_inputs_provider,
    ):
        """Isolated historical simulation with explicit monetary inputs."""
        from math import isfinite
        from datetime import timezone
        from Core.position_controller import PositionController
        from Core.backtest_economic_adapter import (
            BacktestEconomicAdapter, BacktestEconomicInputs,
        )

        if (
            not isinstance(initial_capital, Decimal)
            or not initial_capital.is_finite()
            or initial_capital <= 0
            or not callable(sizing_provider)
            or not callable(economic_inputs_provider)
            or not isinstance(symbol, str)
            or not symbol
            or len(data) <= 100
            or not data.index.is_monotonic_increasing
            or not data.index.is_unique
            or getattr(data.index, "tz", None) is None
        ):
            raise ValueError("INVALID_QUANTITATIVE_INPUTS")

        self.reset()
        controller = PositionController()
        balance = self.get_monetary_balance(
            initial_capital=initial_capital,
            account_currency=account_currency,
        )
        if balance is None:
            raise ValueError("INVALID_MONETARY_ACCOUNT")

        self.initial_capital = float(initial_capital)
        if not isfinite(self.initial_capital) or self.initial_capital <= 0:
            raise ValueError("INVALID_REPORT_CAPITAL")

        day = None
        day_start = balance
        opening_terms = None
        processed = 0
        status = "COMPLETED"
        reason = None

        for i in range(100, len(data)):
            window = data.iloc[:i + 1]
            candle = window.iloc[-1]
            at = window.index[-1]
            current_day = at.astimezone(timezone.utc).date()

            price = float(candle["Close"])
            high = float(candle["High"])
            low = float(candle["Low"])

            if not (
                all(isfinite(x) and x > 0 for x in (price, high, low))
                and low <= price <= high
            ):
                status = "NOT_VALIDATED"
                reason = "INVALID_HISTORICAL_PRICE"
                break

            processed += 1

            if current_day != day:
                if day is not None and controller.has_position():
                    status = "NOT_VALIDATED"
                    reason = "OVERNIGHT_EQUITY_UNAVAILABLE"
                    break
                day = current_day
                day_start = balance

            if controller.has_position():
                closed = controller.update(
                    price, at, high=high, low=low
                )

                if closed is not None and closed["status"] == "CLOSED":
                    trade = dict(closed)
                    trade["size_unit"] = "lots"

                    try:
                        inputs = economic_inputs_provider(dict(trade))

                        if (
                            not isinstance(inputs, BacktestEconomicInputs)
                            or inputs.quantity_unit != "lots"
                            or inputs.price_basis != "MID"
                            or inputs.instrument is None
                            or inputs.instrument != opening_terms
                        ):
                            raise ValueError("ECONOMIC_CONTRACT_MISMATCH")

                        adapter = BacktestEconomicAdapter(
                            inputs_provider=lambda _: inputs
                        )
                        evaluation = adapter.evaluate_trade(trade)

                    except Exception:
                        status = "NOT_VALIDATED"
                        reason = "CLOSE_EVIDENCE_UNAVAILABLE"
                        break

                    self.add_trade(trade)
                    self.record_economic_evaluation(
                        len(self.history) - 1, evaluation
                    )

                    balance = self.get_monetary_balance(
                        initial_capital=initial_capital,
                        account_currency=account_currency,
                    )

                    if balance is None:
                        status = "NOT_VALIDATED"
                        reason = "MONETARY_CLOSE_NOT_VALIDATED"
                        break

                    opening_terms = None

                # Never reopen on the same candle as a close.
                continue

            result = analysis.analyze(
                window, price, symbol,
                account_balance=balance,
            )
            trade = result.get("trade")

            if trade is None or not result.get("signal", {}).get("valid"):
                continue

            try:
                if trade.get("symbol") != symbol:
                    raise ValueError("SYMBOL_MISMATCH")

                side = trade["side"]
                entry = Decimal(str(trade["entry"]))
                stop = Decimal(str(trade["stop_loss"]))
                target = Decimal(str(trade["take_profit"]))

                if not all(
                    x.is_finite() and x > 0
                    for x in (entry, stop, target)
                ):
                    raise ValueError("INVALID_TRADE_PRICE")

                if not (
                    (side == "BUY" and stop < entry < target)
                    or (side == "SELL" and target < entry < stop)
                ):
                    raise ValueError("INVALID_TRADE_DIRECTION")

                if entry != Decimal(str(price)):
                    raise ValueError("ENTRY_PRICE_MISMATCH")

                sizing = sizing_provider(dict(trade), at)

                if not isinstance(sizing, dict):
                    raise ValueError("INVALID_SIZING_INPUTS")

                if sizing.get("price_basis") != "MID":
                    raise ValueError("UNVERIFIED_PRICE_BASIS")

                assessment = self.assess_monetary_size(
                    symbol=symbol,
                    side=side,
                    entry=entry,
                    stop_loss=stop,
                    instrument=sizing["instrument"],
                    estimated_cost_per_lot=sizing["estimated_cost_per_lot"],
                    cost_evidence=sizing["cost_evidence"],
                    evaluated_at=at,
                    conversions=sizing["conversions"],
                    account_currency=account_currency,
                    equity=balance,
                    day_start_equity=day_start,
                    minimum_volume=sizing["minimum_volume"],
                    maximum_volume=sizing["maximum_volume"],
                    volume_step=sizing["volume_step"],
                )

                if assessment is None:
                    status = "NOT_VALIDATED"
                    reason = "MONETARY_SIZING_REJECTED"
                    break

                volume = float(assessment.volume)

                if (
                    not isfinite(volume)
                    or Decimal(str(volume)) != assessment.volume
                ):
                    raise ValueError("VOLUME_PRECISION_LOSS")

                opening_terms = sizing["instrument"]

                opened = controller.open_position(
                    side=side,
                    entry=entry,
                    stop_loss=stop,
                    take_profit=target,
                    symbol=symbol,
                    size=volume,
                    timestamp=at,
                )

                if not opened:
                    raise ValueError("SIMULATED_OPEN_FAILED")

            except Exception:
                status = "NOT_VALIDATED"
                reason = "OPENING_INPUTS_REJECTED"
                break

        self.set_open_trade(controller.get_position())
        self.set_total_bars(processed)

        if status == "COMPLETED" and controller.has_position():
            status = "NOT_VALIDATED"
            reason = "OPEN_POSITION_AT_DATASET_END"

        stats = self.run()
        stats["quantitative_status"] = status
        stats["quantitative_reason"] = reason
        stats["monetary_balance"] = (
            balance if status == "COMPLETED" else None
        )
        stats["execution_authorized"] = False
        stats["promotion_authorized"] = False
        stats["daily_boundary"] = "UTC"
        return stats

    def get_monetary_balance(
        self, *, initial_capital, account_currency
    ):
        """Reconstruct closed-trade monetary balance offline."""
        try:
            if (
                not isinstance(initial_capital, Decimal)
                or not initial_capital.is_finite()
                or initial_capital <= 0
                or not isinstance(account_currency, str)
                or len(account_currency) != 3
                or not account_currency.isascii()
                or not account_currency.isalpha()
                or account_currency != account_currency.upper()
            ):
                return None

            if set(self.economic_evaluations) != set(
                range(len(self.history))
            ):
                return None

            balance = initial_capital

            for index in range(len(self.history)):
                evaluation = self.economic_evaluations[index]

                if (
                    evaluation.validation_status != "VALIDATED"
                    or evaluation.account_currency != account_currency
                    or evaluation.gross_pnl_verified is not True
                    or evaluation.costs_verified is not True
                    or evaluation.net_pnl_verified is not True
                ):
                    return None

                pnl = evaluation.net_pnl_account_currency

                if not isinstance(pnl, Decimal) or not pnl.is_finite():
                    return None

                balance += pnl

                if not balance.is_finite() or balance <= 0:
                    return None

            return balance

        except (ArithmeticError, AttributeError, TypeError, ValueError):
            return None

    def assess_monetary_size(
        self, *, symbol, side, entry, stop_loss,
        instrument, estimated_cost_per_lot,
        cost_evidence, evaluated_at, conversions,
        account_currency, equity, day_start_equity,
        minimum_volume, maximum_volume, volume_step,
    ):
        """Offline monetary sizing proposal; no execution authority."""
        from Config import settings
        from Core.economic_model import EconomicModelV1
        from Core.ordinary_account_risk import assess_ordinary_position

        try:
            if self.open_trade is not None:
                return None

            if (
                not isinstance(account_currency, str)
                or len(account_currency) != 3
                or not account_currency.isascii()
                or not account_currency.isalpha()
                or account_currency != account_currency.upper()
                or instrument.account_currency != account_currency
            ):
                return None

            loss_per_lot = EconomicModelV1().estimate_stop_loss_per_lot(
                symbol=symbol,
                side=side,
                entry=entry,
                stop_loss=stop_loss,
                instrument=instrument,
                estimated_cost_per_lot=estimated_cost_per_lot,
                cost_evidence=cost_evidence,
                evaluated_at=evaluated_at,
                conversions=conversions,
            )

            if loss_per_lot is None:
                return None

            return assess_ordinary_position(
                equity=equity,
                day_start_equity=day_start_equity,
                risk_per_trade_percent=Decimal(str(settings.MAX_RISK)),
                daily_loss_percent=Decimal(
                    str(settings.MAX_DAILY_LOSS_PERCENT)
                ),
                loss_per_lot=loss_per_lot,
                minimum_volume=minimum_volume,
                maximum_volume=maximum_volume,
                volume_step=volume_step,
            )

        except (ArithmeticError, AttributeError, TypeError, ValueError):
            return None

    def _build_net_metrics(self, economics):
        """Closed-trade monetary diagnostics; not an OOS approval."""
        if economics.get("status") != "VALIDATED":
            return None

        try:
            capital = Decimal(str(self.initial_capital))
            if not capital.is_finite() or capital <= 0:
                return None

            initial = capital
            peak = capital
            drawdown = Decimal(0)
            profits = Decimal(0)
            losses = Decimal(0)
            wins = 0
            defeats = 0
            breakeven = 0

            for index in range(len(self.history)):
                evaluation = self.economic_evaluations[index]
                pnl = evaluation.net_pnl_account_currency

                if not isinstance(pnl, Decimal) or not pnl.is_finite():
                    return None

                if pnl > 0:
                    wins += 1
                    profits += pnl
                elif pnl < 0:
                    defeats += 1
                    losses -= pnl
                else:
                    breakeven += 1

                capital += pnl
                peak = max(peak, capital)
                drawdown = max(drawdown, peak - capital)

            total = wins + defeats + breakeven
            net = profits - losses

            if not total or net != economics["net_pnl"]:
                return None

            return {
                "account_currency": economics["account_currency"],
                "initial_capital": initial,
                "capital": capital,
                "net_profit": net,
                "winning_trade_pnl": profits,
                "losing_trade_pnl": losses,
                "wins": wins,
                "losses": defeats,
                "breakeven": breakeven,
                "total_trades": total,
                "win_rate": Decimal(wins) * 100 / total,
                "profit_factor": profits / losses if losses else None,
                "roi": net * 100 / initial,
                "max_drawdown": drawdown,
                "max_drawdown_unit": "account_currency",
                "drawdown_basis": "closed_trade_balance",
                "promotion_authorized": False,
            }

        except (ArithmeticError, KeyError, TypeError, ValueError):
            return None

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
            "net_metrics": self._build_net_metrics(economic_validation),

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
            replacement = list(trades)
            self.reset()
            self.history = replacement
            self.closed_trades = len(replacement)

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
