"""
========================================
PROJECT PHOENIX AI
Trading Guard
Versione 1.0

Protezione automatica per il Live Trading: ferma il ciclo se la
perdita giornaliera o le perdite consecutive superano una soglia
configurata in Config/settings.py. Non sostituisce la supervisione
umana, ma limita il danno se qualcosa va storto mentre non stai
guardando lo schermo.
========================================
"""

from datetime import date

from Config.settings import (
    MAX_DAILY_LOSS_PERCENT,
    MAX_CONSECUTIVE_LOSSES
)

from Logs.logger import Logger


class TradingGuard:

    def __init__(self, start_balance):

        self.day_start_balance = float(start_balance)

        self.current_day = date.today()

        self.daily_pnl = 0.0

        self.consecutive_losses = 0

        Logger.success("Trading Guard V1 inizializzato.")

    # =====================================
    # NUOVO GIORNO
    # =====================================

    def _check_new_day(
        self,
        current_balance,
        current_day=None
    ):

        if current_day is None:
            today = date.today()

        elif hasattr(current_day, "date"):
            today = current_day.date()

        else:
            today = current_day

        if today != self.current_day:

            self.current_day = today

            self.day_start_balance = current_balance

            self.daily_pnl = 0.0

            Logger.info(
                "Trading Guard: nuovo giorno, contatori azzerati."
            )

    # =====================================
    # REGISTRA UN TRADE CHIUSO
    # =====================================

    def register_trade(
        self,
        pnl,
        current_balance,
        current_day=None
    ):

        self._check_new_day(
            current_balance,
            current_day
        )

        self.daily_pnl += float(pnl)

        if pnl < 0:

            self.consecutive_losses += 1

        else:

            self.consecutive_losses = 0

        Logger.info(
            f"Trading Guard: PnL giorno {self.daily_pnl:.2f} | "
            f"Perdite consecutive: {self.consecutive_losses}"
        )

    # =====================================
    # SI PUO' ANCORA OPERARE?
    # =====================================

    def can_trade(
        self,
        current_balance,
        current_day=None
    ):

        self._check_new_day(
            current_balance,
            current_day
        )

        if self.day_start_balance > 0:

            daily_loss_percent = (
                -self.daily_pnl / self.day_start_balance * 100
            )

        else:

            daily_loss_percent = 0.0

        if daily_loss_percent >= MAX_DAILY_LOSS_PERCENT:

            return False, (
                f"Limite perdita giornaliera raggiunto "
                f"({daily_loss_percent:.2f}% >= "
                f"{MAX_DAILY_LOSS_PERCENT}%)"
            )

        if self.consecutive_losses >= MAX_CONSECUTIVE_LOSSES:

            return False, (
                f"Troppe perdite consecutive "
                f"({self.consecutive_losses} >= "
                f"{MAX_CONSECUTIVE_LOSSES})"
            )

        return True, None


    def assess_ftmo_opening(
        self,
        *,
        phase,
        symbol,
        initial_capital,
        day_start_balance,
        balance_day,
        equity,
        equity_at,
        evaluated_at,
        max_equity_age,
        estimated_loss,
        events,
        calendar_verified,
        calendar_valid_from,
        calendar_valid_until,
        market_close_at,
        market_reopen_at,
        schedule_verified,
        safety_buffer,
    ):
        """Offline FTMO assessment. Never authorizes broker orders."""

        from decimal import Decimal, DecimalException
        from Core.ftmo_2_step_risk import (
            assess_ftmo_2_step_snapshot,
        )
        from Core.ftmo_news_session_guard import (
            RestrictionAssessment,
            assess_news_restriction,
            assess_session_restriction,
        )

        try:
            if (
                not isinstance(estimated_loss, Decimal)
                or not estimated_loss.is_finite()
                or estimated_loss <= 0
            ):
                return RestrictionAssessment(
                    True, "INVALID_ESTIMATED_LOSS"
                )

            loss = assess_ftmo_2_step_snapshot(
                initial_capital=initial_capital,
                day_start_balance=day_start_balance,
                balance_day=balance_day,
                equity=equity,
                equity_at=equity_at,
                evaluated_at=evaluated_at,
                max_equity_age=max_equity_age,
            )

            if loss is None:
                return RestrictionAssessment(
                    True, "FTMO_SNAPSHOT_UNAVAILABLE"
                )

            if not loss.has_loss_headroom:
                return RestrictionAssessment(
                    True, "FTMO_LOSS_LIMIT"
                )

            projected = loss.project_order_loss(
                estimated_loss
            )

            if (
                projected is None
                or not projected.has_loss_headroom
            ):
                return RestrictionAssessment(
                    True, "FTMO_PROJECTED_LOSS_LIMIT"
                )

            news = assess_news_restriction(
                phase=phase,
                symbol=symbol,
                evaluated_at=evaluated_at,
                events=events,
                calendar_verified=calendar_verified,
                calendar_valid_from=calendar_valid_from,
                calendar_valid_until=calendar_valid_until,
            )

            if news.blocked:
                return news

            session = assess_session_restriction(
                phase=phase,
                evaluated_at=evaluated_at,
                market_close_at=market_close_at,
                market_reopen_at=market_reopen_at,
                schedule_verified=schedule_verified,
                safety_buffer=safety_buffer,
            )

            if session.blocked:
                return session

            return RestrictionAssessment(
                False, "FTMO_OFFLINE_CHECKS_PASSED"
            )

        except (
            DecimalException,
            ValueError,
            TypeError,
            OverflowError,
        ):
            return RestrictionAssessment(
                True, "FTMO_ASSESSMENT_ERROR"
            )


    def assess_combined_ftmo_opening(self, **context):
        """Combine offline FTMO checks with internal Phoenix limits."""

        from decimal import Decimal, DecimalException
        from Core.ftmo_news_session_guard import RestrictionAssessment

        try:
            result = self.assess_ftmo_opening(**context)

            if result.blocked:
                return result

            from Core.ftmo_news_session_guard import assess_news_restriction

            phoenix_news = assess_news_restriction(
                phase=context["phase"],
                symbol=context["symbol"],
                evaluated_at=context["evaluated_at"],
                events=context["events"],
                calendar_verified=context["calendar_verified"],
                calendar_valid_from=context["calendar_valid_from"],
                calendar_valid_until=context["calendar_valid_until"],
                phoenix_policy=True,
            )

            if phoenix_news.blocked:
                return RestrictionAssessment(
                    True, "PHOENIX_" + phoenix_news.reason
                )

            if self.current_day != context["balance_day"]:
                return RestrictionAssessment(
                    True, "PHOENIX_DAY_STATE_UNAVAILABLE"
                )

            if (
                type(self.consecutive_losses) is not int
                or self.consecutive_losses < 0
            ):
                return RestrictionAssessment(
                    True, "PHOENIX_STATE_INVALID"
                )

            if self.consecutive_losses >= MAX_CONSECUTIVE_LOSSES:
                return RestrictionAssessment(
                    True, "PHOENIX_CONSECUTIVE_LOSS_LIMIT"
                )

            start = Decimal(str(self.day_start_balance))
            pnl = Decimal(str(self.daily_pnl))
            limit = Decimal(str(MAX_DAILY_LOSS_PERCENT))
            estimate = context["estimated_loss"]

            if (
                not all(
                    value.is_finite()
                    for value in (start, pnl, limit)
                )
                or start <= 0
                or limit <= 0
                or limit > 100
            ):
                return RestrictionAssessment(
                    True, "PHOENIX_STATE_INVALID"
                )

            if start != context["day_start_balance"]:
                return RestrictionAssessment(
                    True, "PHOENIX_DAY_BALANCE_MISMATCH"
                )

            allowance = start * limit / Decimal("100")

            if -pnl >= allowance:
                return RestrictionAssessment(
                    True, "PHOENIX_DAILY_LOSS_LIMIT"
                )

            if -pnl + estimate >= allowance:
                return RestrictionAssessment(
                    True, "PHOENIX_PROJECTED_DAILY_LOSS_LIMIT"
                )

            equity_floor = (
                context["day_start_balance"]
                * (Decimal("1") - limit / Decimal("100"))
            )

            if context["equity"] - estimate <= equity_floor:
                return RestrictionAssessment(
                    True, "PHOENIX_PROJECTED_EQUITY_LIMIT"
                )

            from Config.settings import MAX_RISK

            risk_limit = Decimal(str(MAX_RISK))
            equity = context["equity"]

            if (
                not risk_limit.is_finite()
                or risk_limit <= 0
                or risk_limit > 100
                or not equity.is_finite()
                or equity <= 0
            ):
                return RestrictionAssessment(
                    True, "PHOENIX_RISK_LIMIT_INVALID"
                )

            maximum_loss = (
                equity * risk_limit / Decimal("100")
            )

            if estimate > maximum_loss:
                return RestrictionAssessment(
                    True, "PHOENIX_PER_TRADE_RISK_LIMIT"
                )

            return RestrictionAssessment(
                False, "PHOENIX_FTMO_OFFLINE_CHECKS_PASSED"
            )

        except (
            DecimalException,
            ValueError,
            TypeError,
            OverflowError,
            KeyError,
        ):
            return RestrictionAssessment(
                True, "PHOENIX_FTMO_ASSESSMENT_ERROR"
            )
