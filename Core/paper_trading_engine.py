from Core.position_controller import PositionController
from Core.portfolio_manager import PortfolioManager
from Core.ordinary_account_risk import assess_ordinary_position
from Database.database_manager import DatabaseManager
from datetime import datetime
from decimal import Decimal, DecimalException
from math import isfinite


class PaperTradingEngine:

    def __init__(self, database=None):

        self.position_controller = PositionController()
        self.portfolio = PortfolioManager()

        self.mode = "PAPER"

        # Database opzionale:
        # Paper Trading continua a funzionare
        # anche senza database esplicito.
        self.database = database

    def open_ordinary_trade(
        self, *, side, entry, stop_loss, take_profit, symbol,
        day_start_equity, risk_per_trade_percent, daily_loss_percent,
        units_per_lot, estimated_cost_per_lot, minimum_volume, maximum_volume, volume_step,
        timestamp=None,
    ):
        """Size and open a paper position with a linear account-currency payoff.

        Prices are denominated in account currency per unit. The estimate
        includes costs for sizing and for the simulated closing result.
        """
        if self.mode != "PAPER":
            raise RuntimeError("PaperTradingEngine non è in modalità PAPER.")

        if self.has_position() or side not in ("BUY", "SELL"):
            return None

        if not all(isinstance(value, Decimal) and value.is_finite() and value > 0
                   for value in (entry, stop_loss, take_profit, units_per_lot)):
            return None

        if (not isinstance(estimated_cost_per_lot, Decimal)
                or not estimated_cost_per_lot.is_finite() or estimated_cost_per_lot < 0):
            return None

        if not (stop_loss < entry < take_profit if side == "BUY" else take_profit < entry < stop_loss):
            return None

        try:
            assessment = assess_ordinary_position(
                equity=Decimal(str(self.get_equity())),
                day_start_equity=day_start_equity,
                risk_per_trade_percent=risk_per_trade_percent,
                daily_loss_percent=daily_loss_percent,
                loss_per_lot=abs(entry - stop_loss) * units_per_lot + estimated_cost_per_lot,
                minimum_volume=minimum_volume,
                maximum_volume=maximum_volume,
                volume_step=volume_step,
            )
            if assessment is None:
                return None
            size = float(assessment.volume * units_per_lot)
            costs = float(assessment.volume * estimated_cost_per_lot)
            entry_price, stop_price, target_price = map(float, (entry, stop_loss, take_profit))
        except (DecimalException, OverflowError):
            return None

        if not all(isfinite(value) and value > 0 for value in (size, entry_price, stop_price, target_price)):
            return None
        if not isfinite(costs):
            return None
        if not (stop_price < entry_price < target_price if side == "BUY"
                else target_price < entry_price < stop_price):
            return None

        position = self.open_trade(
            side, entry_price, stop_price, target_price, symbol, size, timestamp=timestamp,
        )
        if position is not None:
            position["paper_estimated_cost"] = costs
        return position

    # =====================================
    # APERTURA PAPER POSITION
    # =====================================

    def open_trade(
        self,
        side,
        entry,
        stop_loss,
        take_profit,
        symbol,
        size,
        *, timestamp=None,
    ):

        if self.mode != "PAPER":
            raise RuntimeError(
                "PaperTradingEngine non è in modalità PAPER."
            )

        if self.position_controller.has_position():
            return None

        opened = self.position_controller.open_position(
            side=side,
            entry=entry,
            stop_loss=stop_loss,
            take_profit=take_profit,
            symbol=symbol,
            size=size,
            timestamp=timestamp,
        )

        if not opened:
            return None

        position = self.position_controller.get_position()

        self.portfolio.add(
            symbol,
            position
        )

        return position

    # =====================================
    # AGGIORNAMENTO PREZZO
    # =====================================

    def update_price(
        self,
        current_price,
        *, timestamp=None, high=None, low=None,
    ):

        position = self.position_controller.update(
            current_price=current_price,
            timestamp=timestamp,
            high=high,
            low=low,
        )

        if position is None:
            return None

        if position.get("status") == "CLOSED":

            symbol = position.get("symbol")

            pnl = float(
                position.get(
                    "current_profit",
                    0
                )
            )

            if "paper_estimated_cost" in position:
                position["paper_gross_pnl"] = pnl
                pnl = round(pnl - position["paper_estimated_cost"], 6)
                for field in ("current_profit", "pnl", "profit", "result"):
                    position[field] = pnl

            self.portfolio.update_balance(
                pnl
            )

            self.portfolio.remove(
                symbol
            )

            # =====================================
            # PAPER TRADE DATABASE
            # =====================================

            if self.database is not None:

                trade_record = dict(
                    position
                )

                trade_record["symbol"] = symbol

                trade_record["pnl"] = pnl

                trade_record["profit"] = pnl

                trade_record["result"] = pnl

                entry_price = float(
                    trade_record.get(
                        "entry",
                        0.0
                    )
                )

                exit_price = float(
                    trade_record.get(
                        "current_price",
                        entry_price
                    )
                )

                stop_price = float(
                    trade_record.get(
                        "initial_stop_loss",
                        trade_record.get(
                            "stop_loss",
                            entry_price
                        )
                    )
                )

                risk = abs(
                    entry_price - stop_price
                )

                reward = abs(
                    exit_price - entry_price
                )

                if risk > 0:

                    trade_record["risk_reward"] = round(
                        reward / risk,
                        6
                    )

                else:

                    trade_record["risk_reward"] = 0.0

                trade_record["status"] = "CLOSED"

                trade_record["exit"] = position.get(
                    "current_price"
                )

                trade_record["close_time"] = timestamp if timestamp is not None else datetime.now()

                trade_record["reason"] = (
                    position.get(
                        "close_reason",
                        "PAPER"
                    )
                    or "PAPER"
                )

                open_time = position.get(
                    "open_time"
                )

                close_time = trade_record.get(
                    "close_time"
                )

                if (
                    open_time is not None
                    and close_time is not None
                ):

                    trade_record["duration"] = (
                        close_time - open_time
                    ).total_seconds()

                else:

                    trade_record["duration"] = 0.0

                self.database.save_trade(
                    trade_record
                )

        else:

            symbol = position.get("symbol")

            self.portfolio.update(
                symbol,
                position
            )

        return position

    # =====================================
    # STATO
    # =====================================

    def get_position(self):

        return self.position_controller.get_position()

    def get_balance(self):

        return self.portfolio.get_balance()

    def get_equity(self):

        return self.portfolio.get_equity()

    def has_position(self):

        return self.position_controller.has_position()

    # =====================================
    # RESET
    # =====================================

    def reset(self):

        self.position_controller.reset()
        self.portfolio.reset()
