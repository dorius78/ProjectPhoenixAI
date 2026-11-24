"""
========================================
PROJECT PHOENIX AI
MT5 Broker
Versione 1.0

Connettore verso un broker reale via MetaTrader 5. Espone lo
stesso "contratto" del simulatore (Execution/execution_engine.py):
execute(trade) -> ordine, close(posizione_chiusa) -> report.

Questo permette al resto della pipeline (Core System, Live Trading
Engine, Position Controller) di non accorgersi della differenza:
non gli importa se dietro c'e' la simulazione o un broker vero.

IMPORTANTE:
- Richiede il pacchetto "MetaTrader5" (pip install MetaTrader5),
  disponibile SOLO su Windows, e il terminale MT5 installato e
  gia' collegato almeno una volta allo stesso account.
- Va testato PRIMA da solo (vedi Tests/test_mt5_connection.py)
  su un conto DEMO, mai direttamente nel ciclo di trading
  automatico.
========================================
"""

from datetime import datetime
from dataclasses import dataclass
import math
from numbers import Integral, Real
from typing import Optional

from Logs.logger import Logger
from Execution.mt5_opening_authorization import OpeningDenied, dispatch_opening
from Config.settings import (
    MODE,
    MT5_DEMO_SERVER,
    MT5_DEMO_TRADING_ENABLED,
    SUPPORTED_MT5_SYMBOLS,
)

try:

    import MetaTrader5 as mt5

    MT5_DISPONIBILE = True

except ImportError:

    MT5_DISPONIBILE = False


def _finite_positive_number(value):
    """Return a finite positive numeric value without coercing strings."""
    if not isinstance(value, Real) or isinstance(value, bool):
        return None
    try:
        numeric = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return numeric if math.isfinite(numeric) and numeric > 0 else None

MT5_INITIALIZE_TIMEOUT_MS = 10_000


@dataclass(frozen=True)
class PositionResolution:
    """Internal result for resolving an executed deal to an open MT5 position."""

    status: str
    position_identifier: Optional[int] = None
    position_ticket: Optional[int] = None
    order_ticket: Optional[int] = None
    deal_ticket: Optional[int] = None
    reason: Optional[str] = None

    @property
    def resolved(self):
        return self.status == "RESOLVED"


def _positive_mt5_id(value):
    """Accept only positive integral MT5 identifiers; do not coerce strings/floats."""
    if not isinstance(value, Integral) or isinstance(value, bool):
        return None
    identifier = int(value)
    return identifier if identifier > 0 else None


def _nonnegative_mt5_id(value):
    """Accept integral MT5 fields such as magic, for which zero is valid."""
    if not isinstance(value, Integral) or isinstance(value, bool):
        return None
    identifier = int(value)
    return identifier if identifier >= 0 else None


class MT5Broker:

    def __init__(self, magic=260813, use_existing_terminal=False):

        if not MT5_DISPONIBILE:

            raise RuntimeError(
                "Il pacchetto 'MetaTrader5' non e' installato. "
                "Su Windows: pip install MetaTrader5"
            )

        self.use_existing_terminal = bool(use_existing_terminal)
        if self.use_existing_terminal:
            # Attach to the user's current terminal session without importing
            # or reading local credential files. The account is still checked
            # against the approved DEMO server after initialization.
            self.login = None
            self.password = None
            self.server = MT5_DEMO_SERVER
            self.path = None
            self.symbol_map = {}
        else:
            from Config.mt5_credentials import (
                MT5_LOGIN,
                MT5_PASSWORD,
                MT5_SERVER,
                MT5_PATH,
                SYMBOL_MAP
            )

            self.login = MT5_LOGIN
            self.password = MT5_PASSWORD
            self.server = MT5_SERVER
            self.path = MT5_PATH
            self.symbol_map = SYMBOL_MAP

        self.magic = int(magic)

        self.connected = False

        Logger.success("MT5 Broker V1 inizializzato.")

    # =====================================
    # CONNESSIONE
    # =====================================

    def _is_authorized_demo_account(self):
        """Autorizza esclusivamente il conto DEMO sul server configurato."""
        if str(MODE).upper() != "DEMO":
            return False

        account = mt5.account_info()
        if account is None:
            return False

        if str(getattr(account, "server", "")) != str(self.server):
            return False

        demo_mode = getattr(mt5, "ACCOUNT_TRADE_MODE_DEMO", None)
        if demo_mode is None:
            return False

        return getattr(account, "trade_mode", None) == demo_mode

    def connect(self):

        kwargs = {}

        if self.path:
            kwargs["path"] = self.path

        if self.login:
            kwargs["login"] = int(self.login)

        if self.password:
            kwargs["password"] = self.password

        if self.server and not self.use_existing_terminal:
            kwargs["server"] = self.server

        kwargs["timeout"] = MT5_INITIALIZE_TIMEOUT_MS
        try:
            initialized = mt5.initialize(**kwargs)
        except Exception as error:
            Logger.warning(
                "Connessione MT5 fallita durante l’inizializzazione: "
                f"{type(error).__name__}"
            )
            self.connected = False
            return False

        if not initialized:
            try:
                code = mt5.last_error()[0]
            except Exception:
                code = "UNKNOWN"

            Logger.warning(
                f"Connessione MT5 fallita: [{code}] "
                "inizializzazione non riuscita o timeout."
            )

            self.connected = False
            return False

        account = mt5.account_info()

        if account is None:

            Logger.warning(
                "Connesso al terminale MT5 ma nessun account attivo."
            )

            mt5.shutdown()

            return False

        if not self._is_authorized_demo_account():
            Logger.error(
                "Connessione operativa rifiutata: "
                "server o tipo di conto non autorizzato per DEMO."
            )
            mt5.shutdown()
            self.connected = False
            return False

        self.connected = True

        Logger.success(
            "Connessione MT5 verificata: conto DEMO sul server previsto."
        )

        return True

    def disconnect(self):

        if self.connected:

            mt5.shutdown()

            self.connected = False

            Logger.info("MT5 disconnesso.")

    def get_balance(self):

        if not self.connected:

            return None

        account = mt5.account_info()

        if account is None:

            return None

        return round(account.balance, 2)

    # =====================================
    # TRADUZIONE SIMBOLO E VOLUME
    # =====================================

    def _mt5_symbol(self, symbol):
        """Resolve an explicitly configured alias within the approved universe."""
        if not isinstance(symbol, str) or not symbol.strip():
            return None

        requested = symbol.strip().upper()
        allowed = {item.upper() for item in SUPPORTED_MT5_SYMBOLS}
        mapping = getattr(self, "symbol_map", None)
        if not isinstance(mapping, dict):
            mapping = {}

        for key, value in mapping.items():
            if isinstance(key, str) and key.strip().upper() == requested:
                if not isinstance(value, str) or not value.strip():
                    return None
                resolved = value.strip()
                return resolved if resolved.upper() in allowed else None

        # Canonical broker symbols are accepted because the 1.0 profile was
        # observed under these exact names. No arbitrary pass-through fallback.
        return requested if requested in allowed else None

    def _to_volume(self, mt5_symbol, size):

        import math
        from decimal import Decimal

        info = mt5.symbol_info(mt5_symbol)

        if info is None:
            Logger.warning(f"Simbolo {mt5_symbol} non trovato su MT5.")
            return None

        if not info.visible and not mt5.symbol_select(mt5_symbol, True):
            Logger.warning(f"Impossibile rendere visibile {mt5_symbol}.")
            return None

        try:
            size = float(size)
            contract_size = float(info.trade_contract_size or 0)
            step = float(info.volume_step or 0)
            minimum = float(info.volume_min or 0)
            maximum = float(info.volume_max or 0)

            if (not math.isfinite(size) or size <= 0
                    or contract_size <= 0 or step <= 0
                    or minimum <= 0 or maximum < minimum):
                return None

            requested = size / contract_size

            # Mai aumentare il volume per raggiungere il minimo MT5.
            steps = math.floor((requested + 1e-12) / step)
            volume = float(Decimal(str(steps)) * Decimal(str(step)))

            if volume < minimum or volume > maximum:
                Logger.warning(
                    f"Volume rifiutato per {mt5_symbol}: "
                    f"calcolato {volume}, minimo {minimum}, massimo {maximum}."
                )
                return None

            return volume

        except (TypeError, ValueError, OverflowError, ArithmeticError) as exc:
            Logger.warning(f"Calcolo volume non valido: {exc}")
            return None

    def _risk_to_volume(self, mt5_symbol, side, entry, stop_loss):
        """Size MT5 lots from the broker's account-currency stop estimate."""
        from decimal import Decimal, InvalidOperation, ROUND_FLOOR
        from Config.settings import MAX_RISK

        try:
            normalized_side = str(side).upper()
            if normalized_side not in {"BUY", "SELL"}:
                return None
            entry = float(entry)
            stop_loss = float(stop_loss)
            if (not math.isfinite(entry) or not math.isfinite(stop_loss)
                    or entry <= 0 or stop_loss <= 0
                    or (normalized_side == "BUY" and stop_loss >= entry)
                    or (normalized_side == "SELL" and stop_loss <= entry)):
                return None

            account = mt5.account_info()
            info = mt5.symbol_info(mt5_symbol)
            if account is None or info is None:
                return None
            if not info.visible and not mt5.symbol_select(mt5_symbol, True):
                return None

            balance = float(getattr(account, "balance", 0.0))
            risk_percent = float(MAX_RISK)
            step = float(getattr(info, "volume_step", 0.0) or 0.0)
            minimum = float(getattr(info, "volume_min", 0.0) or 0.0)
            maximum = float(getattr(info, "volume_max", 0.0) or 0.0)
            if not all(math.isfinite(value) and value > 0 for value in (
                balance, risk_percent, step, minimum, maximum
            )) or maximum < minimum:
                return None

            order_type = (
                mt5.ORDER_TYPE_BUY
                if normalized_side == "BUY"
                else mt5.ORDER_TYPE_SELL
            )
            one_lot_pnl = mt5.order_calc_profit(
                order_type, mt5_symbol, 1.0, entry, stop_loss
            )
            if one_lot_pnl is None:
                return None
            one_lot_pnl = float(one_lot_pnl)
            if not math.isfinite(one_lot_pnl) or one_lot_pnl >= 0:
                return None

            risk_budget = balance * risk_percent / 100.0
            raw_volume = risk_budget / abs(one_lot_pnl)
            if not math.isfinite(raw_volume) or raw_volume <= 0:
                return None

            step_decimal = Decimal(str(step))
            raw_decimal = Decimal(str(raw_volume))
            steps = (raw_decimal / step_decimal).to_integral_value(
                rounding=ROUND_FLOOR
            )
            volume = float(steps * step_decimal)
            if not math.isfinite(volume) or volume < minimum or volume > maximum:
                Logger.warning(
                    f"Volume MT5 rifiutato per {mt5_symbol}: "
                    "il budget di rischio non consente il lotto minimo "
                    "o supera il massimo broker."
                )
                return None

            rounded_pnl = mt5.order_calc_profit(
                order_type, mt5_symbol, volume, entry, stop_loss
            )
            if rounded_pnl is None:
                return None
            rounded_pnl = float(rounded_pnl)
            if (not math.isfinite(rounded_pnl) or rounded_pnl >= 0
                    or abs(rounded_pnl) > risk_budget + max(1e-8, risk_budget * 1e-9)):
                return None
            return volume
        except (AttributeError, TypeError, ValueError, OverflowError,
                ArithmeticError, InvalidOperation) as exc:
            Logger.warning(f"Sizing MT5 non verificabile: {type(exc).__name__}")
            return None

    def _validate_order_risk(self, symbol, side, volume, entry, stop_loss):

        import math
        from Config.settings import MAX_RISK

        account = mt5.account_info()
        if account is None:
            return False, "Impossibile leggere il conto MT5."

        try:
            balance = float(account.balance)
            risk_percent = float(MAX_RISK)
            volume = float(volume)
            entry = float(entry)
            stop_loss = float(stop_loss)

            values = (balance, risk_percent, volume, entry, stop_loss)
            if not all(math.isfinite(value) for value in values):
                return False, "Dati non finiti nel controllo rischio."

            if balance <= 0 or risk_percent <= 0 or volume <= 0:
                return False, "Saldo, rischio o volume non validi."

            side = str(side).upper()
            if side == "BUY":
                order_type = mt5.ORDER_TYPE_BUY
                if stop_loss >= entry:
                    return False, "Stop-loss BUY non valido."
            elif side == "SELL":
                order_type = mt5.ORDER_TYPE_SELL
                if stop_loss <= entry:
                    return False, "Stop-loss SELL non valido."
            else:
                return False, "Direzione ordine non valida."

            estimated_pnl = mt5.order_calc_profit(
                order_type, symbol, volume, entry, stop_loss
            )
            if estimated_pnl is None or not math.isfinite(float(estimated_pnl)):
                return False, "MT5 non ha potuto stimare la perdita allo stop-loss."

            estimated_loss = abs(float(estimated_pnl))
            risk_limit = balance * risk_percent / 100.0

            if estimated_loss > risk_limit + 1e-8:
                return False, (
                    f"Rischio stimato {estimated_loss:.2f} supera "
                    f"il limite {risk_limit:.2f} "
                    f"({risk_percent:.2f}% del saldo)."
                )

            return True, (
                f"Rischio stimato {estimated_loss:.2f}; "
                f"limite {risk_limit:.2f}."
            )

        except (TypeError, ValueError, ArithmeticError) as exc:
            return False, f"Errore nel controllo rischio: {exc}"


    # =====================================
    # INFORMAZIONI CONTO
    # =====================================

    def get_account_info(self):
        """
        Restituisce le informazioni del conto MT5
        attraverso il contratto pubblico del broker.
        """

        if not self.connected:
            return None

        return mt5.account_info()

    def get_current_price(self, symbol, side=None):
        """Return an executable side quote from the connected MT5 account."""
        import math

        if not self.connected:
            return None

        mt5_symbol = self._mt5_symbol(symbol)
        if mt5_symbol is None:
            return None

        try:
            tick = mt5.symbol_info_tick(mt5_symbol)
            if tick is None:
                return None
            bid = float(getattr(tick, "bid", 0.0))
            ask = float(getattr(tick, "ask", 0.0))
            if (
                not math.isfinite(bid)
                or not math.isfinite(ask)
                or bid <= 0
                or ask <= 0
                or ask < bid
            ):
                return None

            normalized_side = str(side or "").upper()
            if normalized_side == "BUY":
                return bid
            if normalized_side == "SELL":
                return ask
            return (bid + ask) / 2.0
        except Exception as error:
            Logger.warning(f"Lettura prezzo MT5 fallita per {mt5_symbol}: {error}")
            return None

    def get_position_risk(self, position):
        """Estimate account-currency loss from the current mark to the SL."""
        if not self.connected or position is None:
            return None
        try:
            symbol = self._mt5_symbol(str(getattr(position, "symbol", "")))
            side_type = int(getattr(position, "type"))
            order_type = {
                0: mt5.ORDER_TYPE_BUY,
                1: mt5.ORDER_TYPE_SELL,
            }.get(side_type)
            volume = float(getattr(position, "volume"))
            current_price = float(getattr(position, "price_current"))
            stop_loss = float(getattr(position, "sl"))
            values = (volume, current_price, stop_loss)
            if (
                symbol is None
                or order_type is None
                or not all(math.isfinite(value) and value > 0 for value in values)
            ):
                return None
            result = mt5.order_calc_profit(
                order_type,
                symbol,
                volume,
                current_price,
                stop_loss,
            )
            if result is None:
                return None
            result = float(result)
            if not math.isfinite(result):
                return None
            return round(max(0.0, -result), 2)
        except Exception as error:
            Logger.warning(f"Stima rischio posizione MT5 non disponibile: {error}")
            return None

    def get_position_exposure(self, position):
        """Return signed base/quote notionals using the broker contract spec."""
        if not self.connected or position is None:
            return None
        try:
            symbol = self._mt5_symbol(str(getattr(position, "symbol", "")))
            if symbol is None:
                return None
            info = mt5.symbol_info(symbol)
            if info is None:
                return None
            base_currency = str(getattr(info, "currency_base", "") or "").strip().upper()
            quote_currency = str(getattr(info, "currency_profit", "") or "").strip().upper()
            contract_size = float(getattr(info, "trade_contract_size", 0.0) or 0.0)
            tick_size = float(getattr(info, "trade_tick_size", 0.0) or 0.0)
            volume = float(getattr(position, "volume", 0.0) or 0.0)
            current_price = float(getattr(position, "price_current", 0.0) or 0.0)
            side_type = int(getattr(position, "type"))
            sign = {0: 1.0, 1: -1.0}.get(side_type)
            if (
                not base_currency
                or not quote_currency
                or sign is None
                or not all(math.isfinite(value) and value > 0
                           for value in (contract_size, tick_size, volume, current_price))
            ):
                return None
            base_amount = contract_size * volume
            quote_amount = base_amount * current_price
            if not math.isfinite(quote_amount):
                return None

            order_type = {
                0: mt5.ORDER_TYPE_BUY,
                1: mt5.ORDER_TYPE_SELL,
            }.get(side_type)
            probe_price = current_price + tick_size * sign
            account_exposure = None
            account_currency = None
            if order_type is not None and probe_price > 0:
                try:
                    tick_profit = mt5.order_calc_profit(
                        order_type,
                        symbol,
                        volume,
                        current_price,
                        probe_price,
                    )
                    account = mt5.account_info()
                    currency = str(
                        getattr(account, "currency", "") or ""
                    ).strip().upper()
                    if tick_profit is not None and currency:
                        tick_profit = float(tick_profit)
                        estimate = abs(tick_profit) / tick_size * current_price
                        if math.isfinite(estimate) and estimate > 0:
                            account_exposure = round(sign * estimate, 2)
                            account_currency = currency
                except Exception:
                    pass
            return {
                "base_currency": base_currency,
                "base_exposure": round(sign * base_amount, 8),
                "quote_currency": quote_currency,
                "quote_exposure": round(-sign * quote_amount, 8),
                "account_currency": account_currency,
                "account_exposure": account_exposure,
            }
        except Exception as error:
            Logger.warning(f"Esposizione posizione MT5 non disponibile: {error}")
            return None


    # =====================================
    # POSIZIONI PHOENIX
    # =====================================

    def get_phoenix_positions(self, symbol=None):
        """
        Restituisce esclusivamente le posizioni MT5
        appartenenti a PROJECT PHOENIX AI tramite magic number.
        """

        if not self.connected:
            return None

        mt5_symbol = None
        if symbol is not None:
            mt5_symbol = self._mt5_symbol(symbol)
            if mt5_symbol is None:
                return None

        try:
            positions = mt5.positions_get()
        except Exception as error:
            Logger.warning(f"Lettura posizioni MT5 fallita: {error}")
            return None

        # MT5 returns None on read failure and an empty sequence when
        # the account has no open positions. Keep those states distinct.
        if positions is None:
            return None

        result = []

        for position in positions:

            position_magic = int(
                getattr(
                    position,
                    "magic",
                    0
                )
            )

            if position_magic != self.magic:
                continue

            if (
                mt5_symbol is not None
                and position.symbol != mt5_symbol
            ):
                continue

            result.append(position)

        return result

    def _resolve_position_ticket(self, order_ticket, deal_ticket, symbol):
        """Resolve a live position using the documented order/deal/identifier chain.

        ``history_deals_get(ticket=...)`` filters by order ticket. The returned
        deal is therefore selected by its own deal ticket, then linked to an
        open position only through the exact ``position.identifier`` value.
        """
        valid_order_ticket = _positive_mt5_id(order_ticket)
        valid_deal_ticket = _positive_mt5_id(deal_ticket)
        if valid_order_ticket is None:
            return PositionResolution(
                "UNRESOLVED", order_ticket=None, deal_ticket=valid_deal_ticket,
                reason="INVALID_OR_MISSING_ORDER_TICKET",
            )
        if valid_deal_ticket is None:
            return PositionResolution(
                "UNRESOLVED", order_ticket=valid_order_ticket,
                reason="INVALID_OR_MISSING_DEAL_TICKET",
            )
        if not isinstance(symbol, str) or not symbol.strip():
            return PositionResolution(
                "UNRESOLVED", order_ticket=valid_order_ticket,
                deal_ticket=valid_deal_ticket, reason="INVALID_SYMBOL",
            )

        expected_magic = _nonnegative_mt5_id(getattr(self, "magic", None))
        if expected_magic is None:
            return PositionResolution(
                "UNRESOLVED", order_ticket=valid_order_ticket,
                deal_ticket=valid_deal_ticket, reason="INVALID_EXPECTED_MAGIC",
            )

        history_get = getattr(mt5, "history_deals_get", None)
        positions_get = getattr(mt5, "positions_get", None)
        if not callable(history_get) or not callable(positions_get):
            return PositionResolution(
                "UNRESOLVED", order_ticket=valid_order_ticket,
                deal_ticket=valid_deal_ticket, reason="MT5_HISTORY_API_UNAVAILABLE",
            )

        try:
            # Per MetaTrader5 Python API, ticket= is an ORDER ticket filter,
            # not a deal ticket filter.
            deals = history_get(ticket=valid_order_ticket)
        except Exception as error:
            Logger.warning(f"Lettura history deal MT5 fallita: {error}")
            return PositionResolution(
                "UNRESOLVED", order_ticket=valid_order_ticket,
                deal_ticket=valid_deal_ticket, reason="HISTORY_LOOKUP_FAILED",
            )
        if deals is None:
            return PositionResolution(
                "UNRESOLVED", order_ticket=valid_order_ticket,
                deal_ticket=valid_deal_ticket, reason="HISTORY_UNAVAILABLE",
            )
        if not isinstance(deals, (tuple, list)):
            return PositionResolution(
                "UNRESOLVED", order_ticket=valid_order_ticket,
                deal_ticket=valid_deal_ticket, reason="INVALID_HISTORY_RESPONSE",
            )
        if not deals:
            return PositionResolution(
                "UNRESOLVED", order_ticket=valid_order_ticket,
                deal_ticket=valid_deal_ticket, reason="HISTORY_EMPTY",
            )

        target_deals = []
        for deal in deals:
            row_order = _positive_mt5_id(getattr(deal, "order", None))
            row_deal = _positive_mt5_id(getattr(deal, "ticket", None))
            if row_order is None or row_deal is None:
                return PositionResolution(
                    "AMBIGUOUS", order_ticket=valid_order_ticket,
                    deal_ticket=valid_deal_ticket, reason="MALFORMED_HISTORY_DEAL",
                )
            if row_order != valid_order_ticket:
                return PositionResolution(
                    "AMBIGUOUS", order_ticket=valid_order_ticket,
                    deal_ticket=valid_deal_ticket, reason="HISTORY_ORDER_MISMATCH",
                )
            if row_deal == valid_deal_ticket:
                target_deals.append(deal)

        if not target_deals:
            return PositionResolution(
                "UNRESOLVED", order_ticket=valid_order_ticket,
                deal_ticket=valid_deal_ticket, reason="DEAL_NOT_FOUND_FOR_ORDER",
            )
        if len(target_deals) != 1:
            return PositionResolution(
                "AMBIGUOUS", order_ticket=valid_order_ticket,
                deal_ticket=valid_deal_ticket, reason="DUPLICATE_DEAL_TICKET",
            )

        deal = target_deals[0]
        deal_magic = _nonnegative_mt5_id(getattr(deal, "magic", None))
        deal_symbol = getattr(deal, "symbol", None)
        position_identifier = _positive_mt5_id(
            getattr(deal, "position_id", None)
        )
        if deal_magic != expected_magic or deal_symbol != symbol:
            return PositionResolution(
                "UNRESOLVED", order_ticket=valid_order_ticket,
                deal_ticket=valid_deal_ticket, reason="DEAL_IDENTITY_MISMATCH",
            )
        if position_identifier is None:
            return PositionResolution(
                "UNRESOLVED", order_ticket=valid_order_ticket,
                deal_ticket=valid_deal_ticket, reason="MISSING_POSITION_IDENTIFIER",
            )

        try:
            positions = positions_get()
        except Exception as error:
            Logger.warning(f"Lettura posizioni MT5 fallita: {error}")
            return PositionResolution(
                "UNRESOLVED", position_identifier=position_identifier,
                order_ticket=valid_order_ticket, deal_ticket=valid_deal_ticket,
                reason="POSITIONS_LOOKUP_FAILED",
            )
        if positions is None:
            return PositionResolution(
                "UNRESOLVED", position_identifier=position_identifier,
                order_ticket=valid_order_ticket, deal_ticket=valid_deal_ticket,
                reason="POSITIONS_UNAVAILABLE",
            )
        if not isinstance(positions, (tuple, list)):
            return PositionResolution(
                "UNRESOLVED", position_identifier=position_identifier,
                order_ticket=valid_order_ticket, deal_ticket=valid_deal_ticket,
                reason="INVALID_POSITIONS_RESPONSE",
            )

        identifier_matches = []
        for position in positions:
            identifier = _positive_mt5_id(getattr(position, "identifier", None))
            ticket = _positive_mt5_id(getattr(position, "ticket", None))
            position_magic = _nonnegative_mt5_id(
                getattr(position, "magic", None)
            )
            position_symbol = getattr(position, "symbol", None)
            if (identifier is None or ticket is None or position_magic is None
                    or not isinstance(position_symbol, str)
                    or not position_symbol.strip()):
                return PositionResolution(
                    "AMBIGUOUS", position_identifier=position_identifier,
                    order_ticket=valid_order_ticket, deal_ticket=valid_deal_ticket,
                    reason="MALFORMED_POSITION_RECORD",
                )
            if identifier == position_identifier:
                if position_magic != expected_magic or position_symbol != symbol:
                    return PositionResolution(
                        "AMBIGUOUS", position_identifier=position_identifier,
                        order_ticket=valid_order_ticket,
                        deal_ticket=valid_deal_ticket,
                        reason="POSITION_IDENTITY_MISMATCH",
                    )
                identifier_matches.append((identifier, ticket))

        if not identifier_matches:
            return PositionResolution(
                "UNRESOLVED", position_identifier=position_identifier,
                order_ticket=valid_order_ticket, deal_ticket=valid_deal_ticket,
                reason="OPEN_POSITION_NOT_FOUND",
            )
        if len(identifier_matches) != 1:
            return PositionResolution(
                "AMBIGUOUS", position_identifier=position_identifier,
                order_ticket=valid_order_ticket, deal_ticket=valid_deal_ticket,
                reason="DUPLICATE_POSITION_IDENTIFIER",
            )

        _, position_ticket = identifier_matches[0]
        return PositionResolution(
            "RESOLVED", position_identifier=position_identifier,
            position_ticket=position_ticket, order_ticket=valid_order_ticket,
            deal_ticket=valid_deal_ticket,
        )

    # =====================================
    # APERTURA ORDINE
    # =====================================

    def execute(self, trade, dry_run=False):
        result = self._execute_opening(trade, dry_run)
        return {
            "submission_status": "NOT_SENT",
            "position_identifier": None,
            "resolution_status": "UNRESOLVED",
            "resolution_reason": "ORDER_NOT_SENT",
            **result,
        }

    def _execute_opening(self, trade, dry_run):

        # =================================================
        # PHOENIX HARD SAFETY GATE
        # Only an explicit DEMO mode and enabled DEMO gate can proceed.
        # LIVE and unknown modes are always rejected.
        # =================================================

        if (str(MODE).upper() != "DEMO"
                or MT5_DEMO_TRADING_ENABLED is not True):
            Logger.warning(
                "PHOENIX SAFETY GATE: MODE DEMO e abilitazione esplicita "
                "MT5 DEMO richiesti. Ordine MT5 BLOCCATO."
            )

            return {
                "success": False,
                "executed": False,
                "dry_run": True,
                "reason": "PHOENIX DEMO SAFETY GATE",
                "message": "Ordine bloccato: MODE/gate MT5 DEMO non autorizzati"
            }

        # E76 SAFETY:
        # nessun ordine puo' essere inviato durante un dry-run.
        if dry_run:

            Logger.info(
                "MT5 DRY RUN: nessun ordine inviato."
            )

            return {
                "success": False,
                "executed": False,
                "dry_run": True,
                "reason": "DRY RUN attivo"
            }

        if not self.connected:

            Logger.warning("MT5 non connesso: impossibile eseguire.")

            return {"success": False, "reason": "MT5 non connesso"}

        symbol = self._mt5_symbol(trade.get("symbol"))
        if symbol is None:
            return {
                "success": False,
                "executed": False,
                "reason": "Simbolo non supportato dal profilo MT5 1.0",
            }

        # E76.1 - MARKET SESSION GUARD
        # Controlliamo che il simbolo sia effettivamente
        # negoziabile prima di costruire/inviare l'ordine.

        symbol_info = mt5.symbol_info(symbol)

        if symbol_info is None:

            Logger.warning(
                f"Simbolo MT5 non disponibile: {symbol}"
            )

            return {
                "success": False,
                "executed": False,
                "market_closed": True,
                "reason": "Simbolo MT5 non disponibile"
            }

        trade_mode = getattr(
            symbol_info,
            "trade_mode",
            None
        )

        if trade_mode == mt5.SYMBOL_TRADE_MODE_DISABLED:

            Logger.warning(
                f"Mercato non negoziabile: {symbol}"
            )

            return {
                "success": False,
                "executed": False,
                "market_closed": True,
                "reason": "Mercato non negoziabile"
            }

        # E76.1 - SESSIONE MT5
        # Se MT5 non fornisce Bid/Ask validi, non tentiamo
        # alcun order_send. Questo evita retry inutili quando
        # la sessione del mercato e' chiusa.

        tick = mt5.symbol_info_tick(symbol)

        if tick is None:

            Logger.warning(
                f"Sessione MT5 non disponibile per {symbol}."
            )

            return {
                "success": False,
                "executed": False,
                "market_closed": True,
                "reason": "Sessione MT5 non disponibile"
            }

        if tick.bid <= 0 or tick.ask <= 0:

            Logger.warning(
                f"Mercato non quotato per {symbol}."
            )

            return {
                "success": False,
                "executed": False,
                "market_closed": True,
                "reason": "Mercato non quotato"
            }

        # E76.2 - TICK FRESHNESS GUARD
        # Un Bid/Ask vecchio non significa che il mercato
        # sia realmente aperto. Prima di order_send()
        # richiediamo un tick recente.

        # E76.4 - MT5 CLOCK SAFE GUARD
        # Il timestamp del tick MT5 puo' non essere sincronizzato
        # con l'orologio Python del PC. Usiamo quindi il tempo
        # dell'ultimo tick e verifichiamo anche lo stato del terminale.

        terminal = mt5.terminal_info()

        if terminal is None:

            Logger.warning(
                "Terminale MT5 non disponibile."
            )

            return {
                "success": False,
                "executed": False,
                "market_closed": True,
                "reason": "Terminale MT5 non disponibile"
            }

        if not getattr(terminal, "connected", False):

            Logger.warning(
                "Terminale MT5 non connesso."
            )

            return {
                "success": False,
                "executed": False,
                "market_closed": True,
                "reason": "MT5 non connesso"
            }

        if not getattr(terminal, "trade_allowed", False):

            Logger.warning(
                f"Trading non consentito dal terminale MT5: {symbol}"
            )

            return {
                "success": False,
                "executed": False,
                "market_closed": True,
                "reason": "Trading MT5 non consentito"
            }

        side = trade["side"]

        order_type = mt5.ORDER_TYPE_BUY if side == "BUY" else mt5.ORDER_TYPE_SELL

        price = tick.ask if side == "BUY" else tick.bid

        volume = self._risk_to_volume(
            symbol,
            side,
            price,
            trade.get("stop_loss"),
        )
        if not volume or volume <= 0:
            return {"success": False, "reason": "Volume non valido"}

        risk_ok, risk_message = self._validate_order_risk(
            symbol=symbol,
            side=side,
            volume=volume,
            entry=price,
            stop_loss=float(trade["stop_loss"]),
        )

        if not risk_ok:
            Logger.warning("MT5: ordine rifiutato dal controllo rischio. " + risk_message)
            return {
                "success": False,
                "executed": False,
                "dry_run": False,
                "reason": risk_message,
            }

        Logger.info("MT5 controllo rischio superato: " + risk_message)


        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": volume,
            "type": order_type,
            "price": price,
            "sl": float(trade["stop_loss"]),
            "tp": float(trade["take_profit"]),
            "deviation": 20,
            "magic": self.magic,
            "comment": "Phoenix AI",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_IOC,
        }

        try:
            result = dispatch_opening(request, canonical_symbol=trade["symbol"], side=side)
            code = _positive_mt5_id(getattr(result, "retcode", None))
            raw_order = getattr(result, "order", None)
            raw_deal = getattr(result, "deal", None)
        except OpeningDenied as error:
            return {"success": False, "executed": False, "reason": str(error),
                    "message": str(error), "resolution_reason": str(error)}
        except Exception as error:
            Logger.warning(f"Esito invio apertura MT5 incerto: {type(error).__name__}")
            code, raw_order, raw_deal = None, None, None

        order_ticket = _positive_mt5_id(raw_order)
        deal_ticket = _positive_mt5_id(raw_deal)
        if code is None or code != mt5.TRADE_RETCODE_DONE:
            # A synchronous market-closed response with no order/deal has
            # a definite outcome. Other responses may describe partial fills,
            # accepted orders awaiting execution or a transport failure.
            rejected = code == 10018 and all(
                isinstance(value, Integral) and not isinstance(value, bool)
                and value == 0
                for value in (raw_order, raw_deal)
            )
            reason = "Market closed" if rejected else f"Esito apertura MT5 incerto [{code}]"
            Logger.warning(reason)
            return {
                "success": False,
                "executed": False,
                "submission_status": (
                    "DEFINITIVELY_REJECTED" if rejected else "SUBMISSION_UNKNOWN"
                ),
                "resolution_reason": (
                    "MARKET_CLOSED" if rejected else "SUBMISSION_OUTCOME_UNKNOWN"
                ),
                "reason": reason,
                "retcode": code,
                "order_ticket": order_ticket or 0,
                "deal_ticket": deal_ticket or 0,
                **({"market_closed": True} if rejected else {}),
            }

        try:
            resolution = self._resolve_position_ticket(order_ticket, deal_ticket, symbol)
            fill_price = _finite_positive_number(getattr(result, "price", None))
        except Exception as error:
            Logger.warning(f"Risoluzione apertura MT5 fallita: {type(error).__name__}")
            resolution = PositionResolution("UNRESOLVED", reason="POST_SEND_READ_FAILED")
            fill_price = None
        position_ticket = resolution.position_ticket if resolution.resolved else 0
        if not position_ticket:
            Logger.warning(f"Identita posizione MT5 non risolta ({resolution.reason}).")
        return {
            "success": bool(position_ticket) and fill_price is not None,
            "executed": True,
            "submission_status": "ACCEPTED",
            "symbol": trade["symbol"],
            "side": side,
            "entry": fill_price,
            "stop_loss": float(trade["stop_loss"]),
            "take_profit": float(trade["take_profit"]),
            "size": trade.get("size", 1.0),
            "position_ticket": position_ticket or 0,
            "position_identifier": resolution.position_identifier,
            "resolution_status": resolution.status,
            "resolution_reason": resolution.reason,
            "order_ticket": order_ticket or 0,
            "deal_ticket": deal_ticket or 0,
            "mt5_ticket": position_ticket or 0,
            "mt5_order_ticket": order_ticket or 0,
            "mt5_deal_ticket": deal_ticket or 0,
            "mt5_symbol": symbol,
            "mt5_volume": volume,
            "magic": self.magic,
        }

    # =====================================
    # CHIUSURA ORDINE
    # =====================================

    def close(self, closed_position, dry_run=False):

        # =================================================
        # PHOENIX HARD SAFETY GATE
        # Only an explicit DEMO mode and enabled DEMO gate can proceed.
        # LIVE and unknown modes are always rejected.
        # =================================================

        if (str(MODE).upper() != "DEMO"
                or MT5_DEMO_TRADING_ENABLED is not True):
            Logger.warning(
                "PHOENIX SAFETY GATE: MODE DEMO e abilitazione esplicita "
                "MT5 DEMO richiesti. Chiusura MT5 BLOCCATA."
            )

            return {
                "success": False,
                "executed": False,
                "dry_run": True,
                "message": "Chiusura bloccata: MODE/gate MT5 DEMO non autorizzati",
                "reason": "PHOENIX DEMO SAFETY GATE"
            }

        if dry_run:

            Logger.info(
                "MT5 DRY RUN: nessuna chiusura inviata."
            )

            return {
                "success": False,
                "executed": False,
                "dry_run": True,
                "message": "DRY RUN attivo",
                "symbol": closed_position.get("symbol"),
                "side": closed_position.get("side"),
                "entry": closed_position.get("entry"),
                "exit": closed_position.get("current_price"),
                "pnl": closed_position.get(
                    "current_profit",
                    0.0
                ),
                "reason": closed_position.get(
                    "close_reason",
                    "DRY_RUN"
                )
            }

        if not self.connected:

            Logger.warning("MT5 non connesso: impossibile chiudere.")

            return None

        mt5_symbol = self._mt5_symbol(closed_position.get("symbol"))
        if mt5_symbol is None:
            return {
                "success": False,
                "executed": False,
                "reason": "Simbolo non supportato dal profilo MT5 1.0",
            }

        requested_mt5_symbol = closed_position.get("mt5_symbol")
        if (requested_mt5_symbol is not None
                and (not isinstance(requested_mt5_symbol, str)
                     or requested_mt5_symbol.strip().upper() != mt5_symbol.upper())):
            return {
                "success": False,
                "executed": False,
                "reason": "Simbolo broker non corrispondente al mapping approvato",
            }

        try:
            positions = mt5.positions_get(symbol=mt5_symbol)
        except Exception as error:
            Logger.warning(f"Lettura posizione MT5 fallita: {error}")
            return {"success": False, "executed": False,
                    "reason": "Lettura posizione MT5 fallita"}

        if positions is None:
            Logger.warning("Chiusura MT5 non verificabile: lettura posizioni None.")
            return {"success": False, "executed": False,
                    "reason": "Stato posizione MT5 sconosciuto"}

        if not positions:
            Logger.warning(
                f"Chiusura MT5 non inviata: posizione assente su {mt5_symbol}."
            )
            return {"success": False, "executed": False,
                    "reason": "Posizione MT5 assente; chiusura non verificata"}

        # Chiusura sicura: usare esclusivamente il ticket Phoenix.
        requested_ticket = closed_position.get("mt5_ticket")

        if requested_ticket is None:
            Logger.warning(
                "Chiusura MT5 annullata: ticket Phoenix mancante."
            )
            return {
                "success": False,
                "executed": False,
                "reason": "Ticket MT5 Phoenix mancante",
                "mt5_symbol": mt5_symbol,
            }

        if (not isinstance(requested_ticket, Integral)
                or isinstance(requested_ticket, bool)
                or requested_ticket <= 0):
            Logger.warning(
                "Chiusura MT5 annullata: ticket Phoenix non valido."
            )
            return {
                "success": False,
                "executed": False,
                "reason": "Ticket MT5 Phoenix non valido",
                "mt5_symbol": mt5_symbol,
            }

        if not isinstance(positions, (list, tuple)):
            return {
                "success": False,
                "executed": False,
                "reason": "Elenco posizioni MT5 non valido",
                "mt5_ticket": requested_ticket,
            }

        observed_tickets = []
        for candidate in positions:
            candidate_ticket = getattr(candidate, "ticket", None)
            if (not isinstance(candidate_ticket, Integral)
                    or isinstance(candidate_ticket, bool)
                    or candidate_ticket <= 0):
                return {
                    "success": False,
                    "executed": False,
                    "reason": "Ticket MT5 mancante o non valido",
                    "mt5_ticket": requested_ticket,
                }
            observed_tickets.append(candidate_ticket)

        if len(set(observed_tickets)) != len(observed_tickets):
            return {
                "success": False,
                "executed": False,
                "reason": "Ticket MT5 duplicato o ambiguo",
                "mt5_ticket": requested_ticket,
            }

        matching_positions = [
            candidate for candidate in positions
            if candidate.ticket == requested_ticket
        ]

        if len(matching_positions) != 1:
            Logger.warning(
                "Chiusura MT5 annullata: il ticket Phoenix "
                f"#{requested_ticket} non identifica una posizione "
                f"univoca su {mt5_symbol}."
            )
            return {
                "success": False,
                "executed": False,
                "reason": "Posizione MT5 non corrispondente al ticket",
                "mt5_ticket": requested_ticket,
                "mt5_symbol": mt5_symbol,
            }

        position = matching_positions[0]

        position_magic = getattr(position, "magic", None)

        if (not isinstance(position_magic, Integral)
                or isinstance(position_magic, bool)
                or position_magic != self.magic):
            Logger.warning(
                "Chiusura MT5 annullata: magic number non "
                f"corrispondente per il ticket #{requested_ticket}."
            )
            return {
                "success": False,
                "executed": False,
                "reason": "Magic number non corrispondente",
                "mt5_ticket": requested_ticket,
                "mt5_symbol": mt5_symbol,
            }

        if getattr(position, "symbol", None) != mt5_symbol:
            Logger.warning(
                "Chiusura MT5 annullata: simbolo non corrispondente "
                f"per il ticket #{requested_ticket}."
            )
            return {
                "success": False,
                "executed": False,
                "reason": "Simbolo MT5 non corrispondente",
                "mt5_ticket": requested_ticket,
                "mt5_symbol": mt5_symbol,
            }

        try:
            tick = mt5.symbol_info_tick(mt5_symbol)
        except Exception as error:
            Logger.warning(f"Tick MT5 non disponibile per la chiusura: {error}")
            tick = None

        if tick is None:
            Logger.warning(
                f"Chiusura MT5 bloccata: tick non disponibile per {mt5_symbol}."
            )
            return {
                "success": False,
                "executed": False,
                "reason": "Prezzo MT5 non disponibile",
                "mt5_ticket": requested_ticket,
                "mt5_symbol": mt5_symbol,
            }

        position_type = getattr(position, "type", None)
        if (not isinstance(position_type, Integral)
                or isinstance(position_type, bool)):
            position_type = None
        if position_type == mt5.ORDER_TYPE_BUY:
            is_buy = True
            close_type = mt5.ORDER_TYPE_SELL
        elif position_type == mt5.ORDER_TYPE_SELL:
            is_buy = False
            close_type = mt5.ORDER_TYPE_BUY
        else:
            Logger.warning(
                f"Chiusura MT5 bloccata: tipo posizione non riconosciuto "
                f"per il ticket #{requested_ticket}."
            )
            return {
                "success": False,
                "executed": False,
                "reason": "Tipo posizione MT5 non riconosciuto",
                "mt5_ticket": requested_ticket,
                "mt5_symbol": mt5_symbol,
            }

        volume = _finite_positive_number(getattr(position, "volume", None))
        if volume is None:
            Logger.warning(
                f"Chiusura MT5 bloccata: volume non valido per il ticket "
                f"#{requested_ticket}."
            )
            return {
                "success": False,
                "executed": False,
                "reason": "Volume posizione MT5 non valido",
                "mt5_ticket": requested_ticket,
                "mt5_symbol": mt5_symbol,
            }

        price = tick.bid if is_buy else tick.ask

        price = _finite_positive_number(price)
        if price is None:
            Logger.warning(
                f"Chiusura MT5 bloccata: prezzo non valido per {mt5_symbol}."
            )
            return {
                "success": False,
                "executed": False,
                "reason": "Prezzo MT5 non valido",
                "mt5_ticket": requested_ticket,
                "mt5_symbol": mt5_symbol,
            }
        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": mt5_symbol,
            "volume": volume,
            "type": close_type,
            "position": requested_ticket,
            "price": price,
            "deviation": 20,
            "magic": self.magic,
            "comment": "Phoenix AI Close",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_IOC,
        }

        try:
            result = mt5.order_send(request)
        except Exception as error:
            Logger.warning(f"Invio chiusura MT5 fallito: {error}")
            return {"success": False, "executed": False,
                    "reason": "Invio chiusura MT5 fallito",
                    "mt5_ticket": requested_ticket}

        if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:

            code = result.retcode if result else None

            comment = result.comment if result else "nessuna risposta"

            Logger.warning(
                f"Chiusura MT5 fallita: [{code}] {comment}"
            )

            return None

        try:
            remaining = mt5.positions_get(symbol=mt5_symbol)
        except Exception as error:
            Logger.warning(f"Verifica chiusura MT5 fallita: {error}")
            remaining = None

        if remaining is None:
            return {"success": False, "executed": False,
                    "reason": "Chiusura inviata ma stato MT5 non verificabile",
                    "mt5_ticket": requested_ticket}

        if not isinstance(remaining, (list, tuple)):
            return {"success": False, "executed": False,
                    "reason": "Verifica post-chiusura MT5 ambigua",
                    "mt5_ticket": requested_ticket}
        remaining_tickets = []
        for item in remaining:
            item_ticket = getattr(item, "ticket", None)
            if (not isinstance(item_ticket, Integral)
                    or isinstance(item_ticket, bool)
                    or item_ticket <= 0):
                return {"success": False, "executed": False,
                        "reason": "Verifica post-chiusura MT5 incompleta",
                        "mt5_ticket": requested_ticket}
            remaining_tickets.append(item_ticket)
        if (len(set(remaining_tickets)) != len(remaining_tickets)
                or requested_ticket in remaining_tickets):
            return {"success": False, "executed": False,
                    "reason": "Ticket ancora aperto o stato post-chiusura ambiguo",
                    "mt5_ticket": requested_ticket}

        pnl = position.profit

        Logger.success(
            f"Posizione MT5 chiusa e verificata: {mt5_symbol} PnL {pnl:.2f}"
        )

        return {
            "success": True,
            "executed": True,
            "symbol": closed_position["symbol"],
            "side": closed_position["side"],
            "entry": closed_position["entry"],
            "exit": float(result.price),
            "pnl": float(pnl),
            "reason": closed_position["close_reason"],
            "close_time": datetime.now()
        }
