from Core.position_controller import PositionController
from Core.portfolio_manager import PortfolioManager
from Core.ordinary_account_risk import assess_ordinary_position
from Database.database_manager import DatabaseManager
from datetime import datetime
from decimal import Decimal, DecimalException
from math import isfinite


class PaperTradingEngine:

    def __init__(self, database=None, *, persistent_store=None):

        self.position_controller = PositionController()
        self.portfolio = PortfolioManager()

        self.mode = "PAPER"

        # Database opzionale:
        # Paper Trading continua a funzionare
        # anche senza database esplicito.
        self.database = database
        self.persistent_store = persistent_store

    def open_persistent_ftmo_trade(
        self, *, identity, ftmo_context,
        monetary_context, take_profit,
    ):
        from Core.paper_position_identity import PaperPositionIdentity
        from Database.trading_guard_state_store import TradingGuardStateStore

        store = self.persistent_store

        if self.mode != "PAPER":
            return None

        if not isinstance(store, TradingGuardStateStore):
            return None

        if not isinstance(identity, PaperPositionIdentity):
            return None

        if self.has_position() or self.portfolio.count() != 0:
            return None

        scope = {
            "account_scope_id": identity.account_scope_id,
            "server_id": identity.server_id,
        }

        try:
            if store.load_active_paper_position(**scope) is not None:
                return None

            state = store.load_latest(**scope)
            monetary = dict(monetary_context)
            context = dict(ftmo_context)

            assessment, restriction = self.assess_persistent_ftmo_position(
                store=store,
                account_currency=identity.account_currency,
                ftmo_context=context,
                monetary_context=monetary,
                **scope,
            )

            if assessment is None or restriction.blocked:
                return None

            if store.load_latest(**scope) != state:
                return None

            entry = monetary["entry"]
            stop = monetary["stop_loss"]
            side = monetary["side"]
            symbol = monetary["symbol"]
            opened_at = monetary["evaluated_at"]

            if not all(
                isinstance(v, Decimal)
                and v.is_finite()
                and v > 0
                for v in (entry, stop, take_profit)
            ):
                return None

            if side == "BUY":
                if not stop < entry < take_profit:
                    return None
            elif side == "SELL":
                if not take_profit < entry < stop:
                    return None
            else:
                return None

            payload = {
                "symbol": symbol,
                "side": side,
                "entry": str(entry),
                "stop_loss": str(stop),
                "take_profit": str(take_profit),
                "volume": str(assessment.volume),
                "quantity_unit": "lots",
                "estimated_loss": str(assessment.estimated_loss),
                "account_currency": identity.account_currency,
                "ftmo_phase": context["phase"].value,
            }

            digest = store.register_paper_opening(
                identity=identity,
                opening_revision=state.revision,
                opened_at=opened_at,
                payload=payload,
            )

            return {
                "identity": identity,
                "opening_revision": state.revision,
                "opened_at": opened_at,
                "payload": payload,
                "payload_digest": digest,
                "status": "PERSISTED_PENDING_ACTIVATION",
            }

        except (
            ArithmeticError, TypeError, ValueError,
            KeyError, AttributeError, RuntimeError,
        ):
            return None

    def activate_persistent_position(self, *, identity):
        from Core.paper_position_identity import PaperPositionIdentity
        from Database.trading_guard_state_store import TradingGuardStateStore

        store = self.persistent_store

        if self.mode != "PAPER":
            return None

        if not isinstance(store, TradingGuardStateStore):
            return None

        if not isinstance(identity, PaperPositionIdentity):
            return None

        if self.has_position() or self.portfolio.count() != 0:
            return None

        scope = {
            "account_scope_id": identity.account_scope_id,
            "server_id": identity.server_id,
        }

        try:
            stored = store.load_active_paper_position(**scope)

            if stored is None or stored["identity"] != identity:
                return None

            state = store.load_latest(**scope)

            if state.account_currency != identity.account_currency:
                return None

            from decimal import localcontext, Inexact

            with localcontext() as ctx:
                ctx.prec = 64
                ctx.traps[Inexact] = True
                balance = state.day_start_balance + state.daily_pnl

            if Decimal(str(self.get_balance())) != balance:
                return None

            payload = stored["payload"]

            if payload["quantity_unit"] != "lots":
                return None

            if payload["account_currency"] != identity.account_currency:
                return None

            symbol = payload["symbol"]
            side = payload["side"]

            if not isinstance(symbol, str) or not symbol.strip():
                return None

            values = tuple(
                Decimal(payload[key])
                for key in (
                    "entry", "stop_loss",
                    "take_profit", "volume",
                )
            )

            if not all(v.is_finite() and v > 0 for v in values):
                return None

            entry, stop, target, volume = map(float, values)

            if not all(
                isfinite(v) and v > 0
                for v in (entry, stop, target, volume)
            ):
                return None

            if side == "BUY":
                if not stop < entry < target:
                    return None
            elif side == "SELL":
                if not target < entry < stop:
                    return None
            else:
                return None

            if store.load_latest(**scope) != state:
                return None

            if store.load_active_paper_position(**scope) != stored:
                return None

            try:
                opened = self.position_controller.open_position(
                    side=side,
                    entry=entry,
                    stop_loss=stop,
                    take_profit=target,
                    symbol=symbol,
                    size=volume,
                    timestamp=stored["opened_at"],
                )

                if not opened:
                    return None

                position = self.position_controller.get_position()

                position["paper_identity"] = identity
                position["paper_payload_digest"] = stored["payload_digest"]
                position["paper_quantity_unit"] = "lots"
                position["paper_monetary_verified"] = False
                position["paper_lifecycle"] = "PERSISTENT_ACTIVE"

                protection = store.load_active_paper_position(**scope)

                if protection != stored:
                    raise RuntimeError("PERSISTENT_POSITION_CHANGED")

                if "dynamic_protection" in stored:
                    saved = stored["dynamic_protection"]

                    restored_stop = float(saved["stop_loss"])

                    if not isfinite(restored_stop) or restored_stop <= 0:
                        raise RuntimeError("PROTECTION_STOP_INVALID")

                    if Decimal(str(restored_stop)) != saved["stop_loss"]:
                        raise RuntimeError("PROTECTION_PRECISION_INVALID")

                    position["stop_loss"] = restored_stop
                    position["break_even"] = saved["break_even"]
                    position["paper_protection"] = saved

                self.portfolio.add(symbol, position)

                if store.load_active_paper_position(**scope) != stored:
                    raise RuntimeError("PERSISTENT_POSITION_CHANGED")

                if store.load_latest(**scope) != state:
                    raise RuntimeError("PERSISTENT_STATE_CHANGED")

                return position

            except Exception:
                self.portfolio.remove(symbol)
                self.position_controller.reset()
                return None

        except (
            ArithmeticError, TypeError, ValueError,
            KeyError, AttributeError, RuntimeError,
        ):
            return None

    def settle_persistent_position(
        self, *, identity, trade, instrument,
        costs, conversions,
    ):
        from Core.paper_position_identity import PaperPositionIdentity
        from Core.economic_model import EconomicTrade
        from Core.trading_guard_accounting import ClosedTradeRiskEvent
        from Database.trading_guard_state_store import TradingGuardStateStore

        store = self.persistent_store

        if self.mode != "PAPER":
            return None

        if not isinstance(store, TradingGuardStateStore):
            return None

        if not isinstance(identity, PaperPositionIdentity):
            return None

        if not isinstance(trade, EconomicTrade):
            return None

        scope = {
            "account_scope_id": identity.account_scope_id,
            "server_id": identity.server_id,
        }

        try:
            position = self.get_position()

            if not position:
                return None

            if position.get("paper_identity") != identity:
                return None

            if position.get("paper_lifecycle") != "PERSISTENT_ACTIVE":
                return None

            stored = store.load_active_paper_position(**scope)

            if stored is None or stored["identity"] != identity:
                return None

            if position.get("paper_payload_digest") != stored["payload_digest"]:
                return None

            payload = stored["payload"]

            if (
                trade.symbol != payload["symbol"]
                or trade.side != payload["side"]
                or trade.quantity_unit != "lots"
                or trade.price_basis != "MID"
                or trade.opened_at != stored["opened_at"]
            ):
                return None

            if not all(
                isinstance(v, Decimal)
                and v.is_finite()
                and v > 0
                for v in (
                    trade.entry_price,
                    trade.exit_price,
                    trade.quantity,
                )
            ):
                return None

            if trade.entry_price != Decimal(payload["entry"]):
                return None

            if trade.quantity != Decimal(payload["volume"]):
                return None

            if (
                trade.closed_at.utcoffset() is None
                or trade.closed_at <= stored["opened_at"]
            ):
                return None

            state = store.load_latest(**scope)

            from decimal import localcontext, Inexact

            with localcontext() as ctx:
                ctx.prec = 64
                ctx.traps[Inexact] = True
                balance = state.day_start_balance + state.daily_pnl

            if Decimal(str(self.get_balance())) != balance:
                return None

            result = self.assess_monetary_close(
                trade=trade,
                instrument=instrument,
                costs=costs,
                conversions=conversions,
                account_currency=identity.account_currency,
            )

            if result is None:
                return None

            if store.load_latest(**scope) != state:
                return None

            if store.load_active_paper_position(**scope) != stored:
                return None

            event = ClosedTradeRiskEvent(
                account_scope_id=identity.account_scope_id,
                server_id=identity.server_id,
                account_currency=identity.account_currency,
                trade_id=identity.trade_id,
                net_pnl=result.net_pnl_account_currency,
                closed_at=trade.closed_at,
            )

            close_options = {}

            if "dynamic_protection" in stored:
                protection = stored["dynamic_protection"]

                if position.get("paper_protection") != protection:
                    return None

                if trade.closed_at <= protection["evaluated_at"]:
                    return None

                if Decimal(str(position["stop_loss"])) != protection["stop_loss"]:
                    return None

                if position["break_even"] != protection["break_even"]:
                    return None

                close_options["expected_protection_digest"] = (
                    protection["payload_digest"]
                )

            updated = store.register_paper_close(
                identity=identity,
                event=event,
                **close_options,
            )

            position["paper_lifecycle"] = "PERSISTED_CLOSE_PENDING_RECONCILIATION"

            return {
                "identity": identity,
                "accounting_state": updated,
                "economic_result": result,
                "net_pnl": event.net_pnl,
                "status": "PERSISTED_CLOSE_PENDING_RECONCILIATION",
            }

        except (
            ArithmeticError, TypeError, ValueError,
            KeyError, AttributeError, RuntimeError,
        ):
            return None

    def reconcile_persistent_close(self, *, identity):
        from Core.paper_position_identity import PaperPositionIdentity
        from Database.trading_guard_state_store import TradingGuardStateStore
        from decimal import localcontext, Inexact

        store = self.persistent_store

        if self.mode != "PAPER":
            return None

        if not isinstance(store, TradingGuardStateStore):
            return None

        if not isinstance(identity, PaperPositionIdentity):
            return None

        scope = {
            "account_scope_id": identity.account_scope_id,
            "server_id": identity.server_id,
        }

        try:
            position = self.get_position()

            if not position:
                return None

            if position.get("paper_identity") != identity:
                return None

            if position.get("paper_lifecycle") != (
                "PERSISTED_CLOSE_PENDING_RECONCILIATION"
            ):
                return None

            if store.load_active_paper_position(**scope) is not None:
                return None

            state = store.load_latest(**scope)

            if state.account_currency != identity.account_currency:
                return None

            with localcontext() as ctx:
                ctx.prec = 64
                ctx.traps[Inexact] = True
                balance = state.day_start_balance + state.daily_pnl

            if not balance.is_finite():
                return None

            display_balance = float(balance)

            if not isfinite(display_balance):
                return None

            if Decimal(str(display_balance)) != balance:
                return None

            if Decimal(str(round(display_balance, 2))) != balance:
                return None

            symbol = position["symbol"]

            if self.portfolio.count() != 1:
                return None

            if self.portfolio.get(symbol) is not position:
                return None

            if store.load_latest(**scope) != state:
                return None

            if store.load_active_paper_position(**scope) is not None:
                return None

            previous_balance = self.portfolio.balance

            try:
                self.portfolio.balance = display_balance

                if Decimal(str(self.portfolio.get_balance())) != balance:
                    raise RuntimeError("BALANCE_RECONCILIATION_FAILED")

                self.portfolio.remove(symbol)

                if self.portfolio.count() != 0:
                    raise RuntimeError("PORTFOLIO_RECONCILIATION_FAILED")

                if store.load_latest(**scope) != state:
                    raise RuntimeError("ACCOUNTING_STATE_CHANGED")

                self.position_controller.reset()

                if self.has_position():
                    raise RuntimeError("POSITION_RELEASE_FAILED")

                return {
                    "identity": identity,
                    "balance": balance,
                    "accounting_revision": state.revision,
                    "status": "CLOSE_RECONCILED",
                }

            except Exception:
                self.portfolio.balance = previous_balance
                self.portfolio.positions[symbol] = position
                self.position_controller.position = position
                return None

        except (
            ArithmeticError, TypeError, ValueError,
            KeyError, AttributeError, RuntimeError,
        ):
            return None

    def update_persistent_protection(
        self, *, identity, current_price, evaluated_at,
    ):
        store = self.persistent_store

        try:
            previous = store.load_paper_protection(
                identity=identity,
            )

            position = self.get_position()

            if not position or position.get("paper_identity") != identity:
                return None

            if position.get("paper_protection") != previous:
                return None

            if evaluated_at <= previous["evaluated_at"]:
                return None

            if Decimal(str(position["stop_loss"])) != previous["stop_loss"]:
                return None

            if position["break_even"] != previous["break_even"]:
                return None

            proposal = self.assess_persistent_price(
                identity=identity,
                current_price=current_price,
                evaluated_at=evaluated_at,
            )

            if proposal is None:
                return None

            if store.load_paper_protection(identity=identity) != previous:
                return None

            if proposal["action"] != "UPDATE":
                return proposal

            protection = proposal["protection"]

            stop = float(protection["stop_loss"])

            if not isfinite(stop) or stop <= 0:
                return None

            if Decimal(str(stop)) != protection["stop_loss"]:
                return None

            saved = store.register_paper_protection(
                identity=identity,
                expected_sequence=previous["sequence"],
                expected_digest=previous["payload_digest"],
                evaluated_at=evaluated_at,
                stop_loss=protection["stop_loss"],
                break_even=protection["break_even"],
            )

            if store.load_paper_protection(identity=identity) != saved:
                return None

            if self.get_position() is not position:
                return None

            position["stop_loss"] = stop
            position["break_even"] = saved["break_even"]
            position["paper_protection"] = saved

            proposal["status"] = "PROTECTION_PERSISTED"
            proposal["protection_sequence"] = saved["sequence"]
            proposal["protection_digest"] = saved["payload_digest"]

            return proposal

        except (
            ArithmeticError, TypeError, ValueError,
            KeyError, AttributeError, RuntimeError,
        ):
            return None

    def assess_persistent_price(
        self, *, identity, current_price, evaluated_at,
    ):
        from copy import deepcopy
        from Core.paper_position_identity import PaperPositionIdentity
        from Database.trading_guard_state_store import TradingGuardStateStore

        store = self.persistent_store

        if self.mode != "PAPER":
            return None

        if not isinstance(store, TradingGuardStateStore):
            return None

        if not isinstance(identity, PaperPositionIdentity):
            return None

        if (
            not isinstance(current_price, Decimal)
            or not current_price.is_finite()
            or current_price <= 0
        ):
            return None

        if (
            not isinstance(evaluated_at, datetime)
            or evaluated_at.utcoffset() is None
        ):
            return None

        scope = {
            "account_scope_id": identity.account_scope_id,
            "server_id": identity.server_id,
        }

        try:
            position = self.get_position()

            if not position:
                return None

            if position.get("paper_identity") != identity:
                return None

            if position.get("paper_lifecycle") != "PERSISTENT_ACTIVE":
                return None

            if position.get("status") != "OPEN":
                return None

            history = store.verify_paper_history(**scope)

            if history["active_identity"] != identity:
                return None

            stored = store.load_active_paper_position(**scope)

            if stored is None or stored["identity"] != identity:
                return None

            if position.get("paper_payload_digest") != stored["payload_digest"]:
                return None

            if evaluated_at <= stored["opened_at"]:
                return None

            state = history["accounting_state"]

            if evaluated_at < state.observed_at:
                return None

            price = float(current_price)

            if not isfinite(price) or price <= 0:
                return None

            if Decimal(str(price)) != current_price:
                return None

            original = deepcopy(position)
            controller = deepcopy(self.position_controller)

            evaluated = controller.update(
                current_price=price,
                timestamp=evaluated_at,
            )

            if not isinstance(evaluated, dict):
                return None

            if self.get_position() != original:
                return None

            if store.verify_paper_history(**scope) != history:
                return None

            if store.load_active_paper_position(**scope) != stored:
                return None

            result = {
                "identity": identity,
                "evaluated_at": evaluated_at,
                "observed_price": current_price,
                "opening_digest": stored["payload_digest"],
                "accounting_revision": state.revision,
                "monetary_verified": False,
                "execution_authorized": False,
            }

            if evaluated.get("status") == "CLOSED":
                reason = evaluated.get("close_reason")

                if reason not in ("STOP LOSS", "TAKE PROFIT"):
                    return None

                result.update({
                    "action": "CLOSE_REQUEST",
                    "reason": reason,
                    "trigger_price": Decimal(str(evaluated["exit"])),
                    "exit_price": None,
                })

                return result

            if evaluated.get("status") != "OPEN":
                return None

            protection = {
                "stop_loss": Decimal(str(evaluated["stop_loss"])),
                "break_even": evaluated["break_even"],
            }

            changed = (
                evaluated["stop_loss"] != original["stop_loss"]
                or evaluated["break_even"] != original["break_even"]
            )

            result.update({
                "action": "UPDATE" if changed else "HOLD",
                "protection": protection,
            })

            return result

        except (
            ArithmeticError, TypeError, ValueError,
            KeyError, AttributeError, RuntimeError,
        ):
            return None

    def recover_persistent_account(
        self, *, account_scope_id, server_id, account_currency,
    ):
        from Database.trading_guard_state_store import TradingGuardStateStore
        from decimal import localcontext, Inexact

        store = self.persistent_store

        if self.mode != "PAPER":
            return None

        if not isinstance(store, TradingGuardStateStore):
            return None

        if self.has_position() or self.portfolio.count() != 0:
            return None

        scope = {
            "account_scope_id": account_scope_id,
            "server_id": server_id,
        }

        try:
            history = store.verify_paper_history(**scope)

            if history["status"] != "PAPER_HISTORY_VERIFIED":
                return None

            state = history["accounting_state"]

            if state.account_currency != account_currency:
                return None

            with localcontext() as ctx:
                ctx.prec = 64
                ctx.traps[Inexact] = True
                balance = state.day_start_balance + state.daily_pnl

            if not balance.is_finite():
                return None

            display_balance = float(balance)

            if not isfinite(display_balance):
                return None

            if Decimal(str(display_balance)) != balance:
                return None

            if Decimal(str(round(display_balance, 2))) != balance:
                return None

            identity = history["active_identity"]
            previous_balance = self.portfolio.balance

            try:
                self.portfolio.balance = display_balance

                if Decimal(str(self.get_balance())) != balance:
                    raise RuntimeError("RECOVERY_BALANCE_CONFLICT")

                position = None

                if identity is not None:
                    position = self.activate_persistent_position(
                        identity=identity
                    )

                    if position is None:
                        raise RuntimeError("RECOVERY_ACTIVATION_FAILED")

                if store.verify_paper_history(**scope) != history:
                    raise RuntimeError("RECOVERY_HISTORY_CHANGED")

                return {
                    "account_scope_id": account_scope_id,
                    "server_id": server_id,
                    "account_currency": account_currency,
                    "balance": balance,
                    "accounting_revision": state.revision,
                    "daily_pnl": state.daily_pnl,
                    "consecutive_losses": state.consecutive_losses,
                    "opening_count": history["opening_count"],
                    "closure_count": history["closure_count"],
                    "active_identity": identity,
                    "position": position,
                    "status": "PERSISTENT_ACCOUNT_RECOVERED",
                }

            except Exception:
                self.portfolio.balance = previous_balance
                self.portfolio.positions.clear()
                self.position_controller.reset()
                return None

        except (
            ArithmeticError, TypeError, ValueError,
            KeyError, AttributeError, RuntimeError,
        ):
            return None

    def assess_monetary_position(
        self, *, symbol, side, entry, stop_loss,
        instrument, estimated_cost_per_lot,
        cost_evidence, evaluated_at, conversions,
        day_start_equity, risk_per_trade_percent,
        daily_loss_percent, minimum_volume,
        maximum_volume, volume_step,
    ):
        """Return an offline sizing proposal, never an order authorization."""
        from Core.economic_model import EconomicModelV1
        from Config.settings import MAX_RISK, MAX_DAILY_LOSS_PERCENT

        if self.mode != "PAPER" or self.has_position():
            return None

        try:
            limits = (
                risk_per_trade_percent,
                daily_loss_percent,
                Decimal(str(MAX_RISK)),
                Decimal(str(MAX_DAILY_LOSS_PERCENT)),
            )

            if not all(
                isinstance(v, Decimal)
                and v.is_finite()
                and 0 < v <= 100
                for v in limits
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
                equity=Decimal(str(self.get_equity())),
                day_start_equity=day_start_equity,
                risk_per_trade_percent=min(limits[0], limits[2]),
                daily_loss_percent=min(limits[1], limits[3]),
                loss_per_lot=loss_per_lot,
                minimum_volume=minimum_volume,
                maximum_volume=maximum_volume,
                volume_step=volume_step,
            )

        except (ArithmeticError, TypeError, ValueError, AttributeError):
            return None

    def assess_ftmo_position(
        self, *, guard, ftmo_context, monetary_context,
    ):
        """Assess a paper FTMO proposal without opening a position."""
        from Core.trading_guard import TradingGuard
        from Core.ftmo_2_step_risk import FTMOPhase
        from Core.ftmo_news_session_guard import RestrictionAssessment

        def reject(reason):
            return None, RestrictionAssessment(True, reason)

        try:
            if self.mode != "PAPER" or self.has_position():
                return reject("PAPER_POSITION_UNAVAILABLE")

            if not isinstance(guard, TradingGuard):
                return reject("FTMO_GUARD_UNAVAILABLE")

            if not isinstance(ftmo_context, dict):
                return reject("FTMO_CONTEXT_UNAVAILABLE")

            if not isinstance(monetary_context, dict):
                return reject("MONETARY_CONTEXT_UNAVAILABLE")

            context = dict(ftmo_context)
            monetary = dict(monetary_context)

            if not isinstance(context["phase"], FTMOPhase):
                return reject("FTMO_PHASE_INVALID")

            if context["symbol"] != monetary["symbol"]:
                return reject("FTMO_SYMBOL_MISMATCH")

            if context["evaluated_at"] != monetary["evaluated_at"]:
                return reject("FTMO_TIME_MISMATCH")

            equity = Decimal(str(self.get_equity()))

            if not equity.is_finite() or equity <= 0:
                return reject("PAPER_EQUITY_INVALID")

            if not isinstance(context["equity"], Decimal):
                return reject("FTMO_EQUITY_INVALID")

            if context["equity"] != equity:
                return reject("FTMO_EQUITY_MISMATCH")

            day_start = monetary["day_start_equity"]

            if (
                not isinstance(day_start, Decimal)
                or not day_start.is_finite()
                or day_start <= 0
                or day_start != context["day_start_balance"]
            ):
                return reject("FTMO_DAY_START_MISMATCH")

            assessment = self.assess_monetary_position(**monetary)

            if assessment is None:
                return reject("MONETARY_ASSESSMENT_REJECTED")

            if Decimal(str(self.get_equity())) != equity:
                return reject("PAPER_EQUITY_CHANGED")

            context["estimated_loss"] = assessment.estimated_loss

            result = guard.assess_combined_ftmo_opening(**context)

            if result.blocked:
                return None, result

            return assessment, result

        except (ArithmeticError, TypeError, ValueError, KeyError, AttributeError):
            return reject("PAPER_FTMO_ASSESSMENT_ERROR")

    def assess_monetary_close(
        self, *, trade, instrument, costs, conversions,
        account_currency,
    ):
        """Evaluate a proposed paper settlement without mutating balances."""
        from Core.economic_model import (
            EconomicModelV1,
            EconomicTrade,
            InstrumentTerms,
            TradeCosts,
        )

        if self.mode != "PAPER":
            return None

        try:
            if not isinstance(trade, EconomicTrade):
                return None

            if not isinstance(instrument, InstrumentTerms):
                return None

            if not isinstance(costs, TradeCosts):
                return None

            if trade.quantity_unit != "lots":
                return None

            if instrument.quantity_unit != "lots":
                return None

            if not isinstance(account_currency, str):
                return None

            currency = account_currency.strip().upper()

            if not currency:
                return None

            if instrument.account_currency.strip().upper() != currency:
                return None

            result = EconomicModelV1().evaluate(
                trade=trade,
                instrument=instrument,
                costs=costs,
                conversions=conversions,
            )

            if result.validation_status != "VALIDATED":
                return None

            if not (
                result.gross_pnl_verified
                and result.costs_verified
                and result.net_pnl_verified
            ):
                return None

            if result.account_currency != currency:
                return None

            pnl = result.net_pnl_account_currency

            if not isinstance(pnl, Decimal) or not pnl.is_finite():
                return None

            return result

        except (ArithmeticError, TypeError, ValueError, AttributeError):
            return None


    def assess_persistent_ftmo_position(
        self, *, store, account_scope_id, server_id,
        account_currency, ftmo_context, monetary_context,
    ):
        """Assess a paper proposal against persistent risk state."""
        from datetime import datetime
        from zoneinfo import ZoneInfo
        from Core.trading_guard import TradingGuard
        from Core.ftmo_news_session_guard import RestrictionAssessment
        from Database.trading_guard_state_store import (
            TradingGuardStateStore,
            TradingGuardStoreError,
        )

        def reject(reason):
            return None, RestrictionAssessment(True, reason)

        try:
            if self.mode != "PAPER" or self.has_position():
                return reject("PAPER_POSITION_UNAVAILABLE")

            if not isinstance(store, TradingGuardStateStore):
                return reject("PERSISTENT_STORE_UNAVAILABLE")

            if not isinstance(ftmo_context, dict):
                return reject("FTMO_CONTEXT_UNAVAILABLE")

            if not isinstance(monetary_context, dict):
                return reject("MONETARY_CONTEXT_UNAVAILABLE")

            context = dict(ftmo_context)
            monetary = dict(monetary_context)

            state = store.load_latest(
                account_scope_id=account_scope_id,
                server_id=server_id,
            )

            if state.account_currency != account_currency:
                return reject("PERSISTENT_CURRENCY_MISMATCH")

            if monetary["instrument"].account_currency != account_currency:
                return reject("MONETARY_CURRENCY_MISMATCH")

            evaluated_at = context["evaluated_at"]

            if (
                not isinstance(evaluated_at, datetime)
                or evaluated_at.utcoffset() is None
            ):
                return reject("PERSISTENT_TIME_INVALID")

            if evaluated_at < state.observed_at:
                return reject("PERSISTENT_TIME_REGRESSION")

            day = evaluated_at.astimezone(
                ZoneInfo("Europe/Prague")
            ).date()

            if day != state.balance_day:
                return reject("PERSISTENT_ROLLOVER_REQUIRED")

            if context["balance_day"] != state.balance_day:
                return reject("PERSISTENT_DAY_MISMATCH")

            if context["day_start_balance"] != state.day_start_balance:
                return reject("PERSISTENT_DAY_BALANCE_MISMATCH")

            from decimal import localcontext, Inexact

            with localcontext() as ctx:
                ctx.prec = 64
                ctx.traps[Inexact] = True
                expected_balance = (
                    state.day_start_balance + state.daily_pnl
                )

            balance = Decimal(str(self.get_balance()))

            if (
                not balance.is_finite()
                or balance != expected_balance
            ):
                return reject("PERSISTENT_BALANCE_MISMATCH")

            guard = TradingGuard(state.day_start_balance)
            guard.current_day = state.balance_day
            guard.day_start_balance = state.day_start_balance
            guard.daily_pnl = state.daily_pnl
            guard.consecutive_losses = state.consecutive_losses

            assessment, result = self.assess_ftmo_position(
                guard=guard,
                ftmo_context=context,
                monetary_context=monetary,
            )

            if result.blocked:
                return None, result

            latest = store.load_latest(
                account_scope_id=account_scope_id,
                server_id=server_id,
            )

            if latest != state:
                return reject("PERSISTENT_STATE_CHANGED")

            if Decimal(str(self.get_balance())) != balance:
                return reject("PAPER_BALANCE_CHANGED")

            return assessment, result

        except TradingGuardStoreError:
            return reject("PERSISTENT_STATE_UNAVAILABLE")

        except (
            ArithmeticError, TypeError, ValueError,
            KeyError, AttributeError, RuntimeError,
        ):
            return reject("PERSISTENT_ASSESSMENT_ERROR")


    def reconcile_persistent_rollover(
        self, *, store, account_scope_id, server_id,
        account_currency, event,
    ):
        """Reconcile an offline paper accounting day."""
        from decimal import localcontext, Inexact
        from Core.trading_guard_rollover import DailyRolloverEvent
        from Database.trading_guard_state_store import (
            TradingGuardStateStore,
            TradingGuardStoreError,
        )

        try:
            if self.mode != "PAPER" or self.has_position():
                return None

            if not isinstance(store, TradingGuardStateStore):
                return None

            if not isinstance(event, DailyRolloverEvent):
                return None

            if (
                event.account_scope_id != account_scope_id
                or event.server_id != server_id
                or event.account_currency != account_currency
            ):
                return None

            state = store.load_latest(
                account_scope_id=account_scope_id,
                server_id=server_id,
            )

            if state.account_currency != account_currency:
                return None

            with localcontext() as ctx:
                ctx.prec = 64
                ctx.traps[Inexact] = True
                expected_balance = (
                    state.day_start_balance + state.daily_pnl
                )

            balance = Decimal(str(self.get_balance()))

            if (
                not balance.is_finite()
                or balance != expected_balance
                or balance != event.midnight_balance
            ):
                return None

            updated = store.register_daily_rollover(event)

            latest = store.load_latest(
                account_scope_id=account_scope_id,
                server_id=server_id,
            )

            if latest != updated:
                return None

            if latest.balance_day != event.balance_day:
                return None

            if latest.day_start_balance != balance:
                return None

            if latest.daily_pnl != Decimal("0"):
                return None

            if latest.consecutive_losses != state.consecutive_losses:
                return None

            if Decimal(str(self.get_balance())) != balance:
                return None

            return latest

        except (
            TradingGuardStoreError,
            ArithmeticError,
            TypeError,
            ValueError,
            AttributeError,
            RuntimeError,
        ):
            return None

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

        if self.persistent_store is not None:
            raise RuntimeError('PERSISTENT_LIFECYCLE_REQUIRED')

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

        if self.persistent_store is not None:
            raise RuntimeError('PERSISTENT_LIFECYCLE_REQUIRED')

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

        if self.persistent_store is not None:
            raise RuntimeError('PERSISTENT_LIFECYCLE_REQUIRED')

        self.position_controller.reset()
        self.portfolio.reset()
