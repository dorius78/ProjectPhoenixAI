"""
========================================
PROJECT PHOENIX AI
Live Trading Engine
Versione 5.3
========================================

Responsabilità:

- Ciclo continuo di Live Trading
- Analisi mercato
- Trading Guard
- Apertura posizione
- Gestione posizione
- Chiusura posizione
- Database
- Backtest
- Portfolio
- Paper Trading
- Compatibilità MT5
- Aggiornamento prezzo corrente
- Sincronizzazione posizione
- Protezione contro registrazioni
  di chiusure non eseguite
- Evita download storico durante
  la gestione di una posizione aperta

FASE 1
TRADE LIFECYCLE DEFINITIVO

Analysis
    ↓
Signal
    ↓
Risk
    ↓
Trade
    ↓
Execution
    ↓
Position
    ↓
Exit
    ↓
Execution Close
    ↓
Database
    ↓
Backtest
    ↓
Portfolio
    ↓
Trading Guard
"""

import time
from datetime import datetime, timezone
from math import isfinite
from numbers import Integral, Real

from Logs.logger import Logger
from Core.trading_guard import TradingGuard
from Core.mt5_account_context import MT5AccountContext
from Core.mt5_position_identity import MT5PositionIdentity
from Database.mt5_opening_intent_store import MT5OpeningIntentStore


class LiveTradingEngine:

    def __init__(
        self,
        candles,
        analysis,
        execution,
        position_controller,
        portfolio,
        backtest,
        database,
        *,
        verified_mt5_opening_context=None,
        mt5_opening_continuity_verified=False,
        mt5_opening_store=None,
    ):

        Logger.success(
            "Live Trading Engine V5.3 inizializzato."
        )

        self.candles = candles
        self.analysis = analysis
        self.execution = execution
        self.position_controller = position_controller
        self.portfolio = portfolio
        self.backtest = backtest
        self.database = database
        # A trusted caller must verify both continuity and the active account.
        # There is deliberately no production continuity or account provider.
        self._verified_mt5_opening_context = verified_mt5_opening_context
        self._mt5_opening_continuity_verified = mt5_opening_continuity_verified is True
        self._mt5_opening_pending = False
        self._mt5_opening_store = mt5_opening_store
        self._mt5_opening_scope = None

        self.guard = TradingGuard(
            self.portfolio.get_balance()
        )

    # =====================================
    # SINCRONIZZAZIONE POSIZIONE MT5
    # =====================================

    def _persist_mt5_snapshot(self, positions, status="fresh"):
        persist = getattr(
            getattr(self, "database", None),
            "save_mt5_position_snapshot",
            None,
        )
        if not callable(persist):
            return True

        if positions is None:
            normalized = None
        else:
            normalized = []
            bridge = getattr(getattr(self, "execution", None), "mt5", None)
            if bridge is None:
                bridge = getattr(self, "execution", None)
            risk_estimator = getattr(bridge, "get_position_risk", None)
            exposure_estimator = getattr(bridge, "get_position_exposure", None)
            for position in positions:
                try:
                    position_type = int(getattr(position, "type"))
                    side = {0: "BUY", 1: "SELL"}.get(position_type)
                    try:
                        current_risk = (
                            risk_estimator(position)
                            if callable(risk_estimator)
                            else None
                        )
                    except Exception:
                        current_risk = None
                    try:
                        exposure = (
                            exposure_estimator(position)
                            if callable(exposure_estimator)
                            else None
                        )
                    except Exception:
                        exposure = None
                    snapshot_position = {
                        "ticket": getattr(position, "ticket"),
                        "symbol": getattr(position, "symbol"),
                        "side": side,
                        "entry": getattr(position, "price_open"),
                        "stop_loss": getattr(position, "sl", None),
                        "take_profit": getattr(position, "tp", None),
                        "volume": getattr(position, "volume"),
                        "current_price": getattr(position, "price_current"),
                        "profit": getattr(position, "profit"),
                        "current_risk": current_risk,
                        "magic": getattr(position, "magic"),
                    }
                    if isinstance(exposure, dict):
                        snapshot_position.update(exposure)
                    normalized.append(snapshot_position)
                except (AttributeError, TypeError, ValueError, OverflowError) as error:
                    Logger.warning(
                        f"Snapshot MT5 non persistito: posizione incompleta ({error})."
                    )
                    return False

        try:
            return persist(
                normalized,
                status=status,
                observed_at=datetime.now(timezone.utc).isoformat(),
            ) is True
        except Exception as error:
            Logger.error(f"Snapshot MT5 non persistito: {error}")
            return False

    def _pending_close_state(self):
        getter = getattr(self.position_controller, "get_position", None)
        position = getter() if callable(getter) else None
        if not isinstance(position, dict):
            return None
        if position.get("status") != "CLOSE_PENDING":
            return None
        return position.get("close_state") or "CLOSE_STATE_MISSING"

    def _sync_mt5_position(self):

        # =================================
        # POSIZIONE PHOENIX GIA APERTA
        # =================================
        #
        # In questo caso controlliamo anche
        # se la posizione MT5 è ancora presente.
        #
        # Se la lettura MT5 è incerta o il ticket
        # non è presente, non dichiarare la chiusura
        # senza conferma indipendente.
        #

        phoenix_has_position = (
            self.position_controller.has_position()
        )

        bridge = self._mt5_opening_bridge()
        if bridge is None:
            return None if phoenix_has_position else False
        if getattr(self, "_mt5_opening_pending", False):
            return None

        identity = None
        if phoenix_has_position:
            local_position = self.position_controller.get_position()
            if isinstance(local_position, dict):
                identity = local_position.get("mt5_identity")
        context_before = None
        if isinstance(identity, MT5PositionIdentity) and isinstance(local_position.get("symbol"), str):
            context_before = self._read_mt5_opening_context(bridge, local_position["symbol"])

        get_positions = getattr(
            bridge,
            "get_phoenix_positions",
            None
        )

        if not callable(get_positions):
            return None if phoenix_has_position else False

        try:
            positions = get_positions()

        except Exception as error:

            self._persist_mt5_snapshot(None, status="uncertain")

            Logger.warning(
                "Sincronizzazione MT5 fallita: "
                f"{error}"
            )

            return None

        try:
            multiple_positions = len(positions) > 1
        except (TypeError, OverflowError):
            self._persist_mt5_snapshot(None, status="uncertain")
            Logger.warning(
                "Sincronizzazione MT5 incerta: elenco posizioni non valido."
            )
            return None
        if multiple_positions:
            if not phoenix_has_position:
                self._persist_mt5_snapshot(positions, status="uncertain")
            Logger.error(
                "Più posizioni Phoenix presenti; il motore single-position "
                "non le gestisce. Nessuna posizione locale viene sostituita; "
                "nuovi ingressi sospesi."
            )
            return None

        if positions is None:
            self._persist_mt5_snapshot(None, status="uncertain")
            Logger.warning("Sincronizzazione MT5 incerta: posizioni non disponibili.")
            return None

        if not isinstance(positions, (list, tuple)):
            self._persist_mt5_snapshot(None, status="uncertain")
            Logger.warning("Sincronizzazione MT5 incerta: formato posizioni non valido.")
            return None

        # =================================
        # POSIZIONE MT5 SCOMPARSA
        # =================================

        if phoenix_has_position and not positions:
            self._persist_mt5_snapshot(None, status="uncertain")
            # An empty snapshot alone cannot prove an external close.
            # Keep local state intact and stop this cycle fail-closed.
            Logger.warning(
                "MT5 non mostra la posizione Phoenix; chiusura non confermata. "
                "Mantengo lo stato locale e sospendo il ciclo."
            )
            return None

        if phoenix_has_position:
            local_ticket = local_position.get("mt5_ticket") if isinstance(local_position, dict) else None
            if (
                context_before is None
                or self._read_mt5_opening_context(bridge, local_position["symbol"]) != context_before
                or not self._matches_mt5_position(identity, positions[0])
                or not isinstance(local_ticket, Integral)
                or isinstance(local_ticket, bool)
                or local_ticket != identity.position_ticket
            ):
                Logger.error("Identita MT5 locale o osservata non verificabile; ciclo sospeso.")
                return None
            try:
                context_before.require_matching_identity(identity)
            except (TypeError, ValueError):
                Logger.error("Contesto MT5 divergente; ciclo sospeso.")
                return None

        if not self._persist_mt5_snapshot(positions, status="fresh"):
            Logger.error("Snapshot MT5 non persistito; ciclo sospeso.")
            return None

        if positions and not phoenix_has_position:
            Logger.error("Posizione MT5 senza identita locale correlata; adozione sospesa.")
            return None
        return False

    # =====================================
    # PREZZO CORRENTE
    # =====================================

    def _get_current_price(
        self,
        symbol,
        data=None
    ):

        # =================================
        # METODO 1
        # =================================

        try:

            method = getattr(
                self.candles,
                "get_current_price",
                None
            )

            if callable(method):

                value = method(symbol)

                if value is not None:

                    value = float(value)

                    if value > 0:

                        return value

        except Exception as error:

            Logger.warning(
                "get_current_price non disponibile: "
                f"{error}"
            )

        # =================================
        # METODO 2
        # =================================

        try:

            value = getattr(
                self.candles,
                "current_price",
                None
            )

            if callable(value):

                value = value(symbol)

            if value is not None:

                value = float(value)

                if value > 0:

                    return value

        except Exception:

            pass

        # =================================
        # FALLBACK CANDLE
        # =================================

        if data is not None:

            try:

                value = float(
                    data["Close"].iloc[-1]
                )

                if value > 0:

                    return value

            except Exception as error:

                Logger.error(
                    "Impossibile determinare "
                    f"il prezzo di {symbol}: {error}"
                )

        return None

    # =====================================
    # COSTRUZIONE TRADE DATABASE
    # =====================================

    def _build_closed_trade(
        self,
        closed,
        report
    ):

        if closed is None:

            return None

        # =================================
        # DATI BASE
        # =================================

        symbol = report.get(
            "symbol",
            closed.get("symbol")
        )

        side = report.get(
            "side",
            closed.get("side")
        )

        entry = float(
            report.get(
                "entry",
                closed.get("entry", 0.0)
            )
        )

        exit_price = float(
            report.get(
                "exit",
                closed.get(
                    "current_price",
                    entry
                )
            )
        )

        pnl = float(
            report.get(
                "pnl",
                closed.get(
                    "current_profit",
                    0.0
                )
            )
        )

        # =================================
        # TEMPI
        # =================================

        open_time = closed.get(
            "open_time"
        )

        close_time = report.get(
            "close_time",
            closed.get("close_time")
        )

        duration = 0.0

        if (
            open_time is not None
            and close_time is not None
        ):

            try:

                duration = (
                    close_time - open_time
                ).total_seconds()

            except Exception:

                duration = 0.0

        # =================================
        # RISULTATO
        # =================================

        if pnl > 0:

            result = "WIN"

        elif pnl < 0:

            result = "LOSS"

        else:

            result = "BREAKEVEN"

        # =================================
        # RISK
        # =================================

        risk = abs(

            float(
                closed.get(
                    "entry",
                    0.0
                )
            )

            -

            float(
                closed.get(
                    "initial_stop_loss",
                    0.0
                )
            )

        )

        # =================================
        # REWARD
        # =================================

        reward = abs(

            exit_price
            -
            entry

        )

        # =================================
        # RISK / REWARD
        # =================================

        if risk > 0:

            risk_reward = round(
                reward / risk,
                2
            )

        else:

            risk_reward = 0.0

        # =================================
        # TRADE ID
        # =================================

        trade_id = (
            closed.get("trade_id")
            or closed.get("mt5_ticket")
            or report.get("trade_id")
            or report.get("mt5_ticket")
        )

        if trade_id is None:

            trade_id = (
                f"{symbol}|"
                f"{side}|"
                f"{open_time}"
            )

        trade_id = str(trade_id)

        # =================================
        # TRADE FINALE
        # =================================

        return {

            "trade_id":
                trade_id,

            # =================================
            # METADATI MT5
            # =================================

            "mt5_ticket":
                closed.get(
                    "mt5_ticket",
                    report.get(
                        "mt5_ticket",
                        0
                    )
                ),

            "mt5_symbol":
                closed.get(
                    "mt5_symbol",
                    report.get(
                        "mt5_symbol",
                        symbol
                    )
                ),

            "magic":
                closed.get(
                    "magic",
                    report.get(
                        "magic",
                        0
                    )
                ),

            "mt5_order_ticket":
                closed.get(
                    "mt5_order_ticket",
                    report.get(
                        "order_ticket",
                        0
                    )
                ),

            "mt5_deal_ticket":
                closed.get(
                    "mt5_deal_ticket",
                    report.get(
                        "deal_ticket",
                        0
                    )
                ),

            "symbol":
                symbol,

            "side":
                side,

            "entry":
                entry,

            "exit":
                exit_price,

            "stop_loss":
                float(
                    closed.get(
                        "stop_loss",
                        closed.get(
                            "initial_stop_loss",
                            0.0
                        )
                    )
                ),

            "take_profit":
                float(
                    closed.get(
                        "take_profit",
                        0.0
                    )
                ),

            "pnl":
                pnl,

            "status":
                "CLOSED",

            "reason":
                report.get(
                    "reason",
                    closed.get(
                        "close_reason",
                        "UNKNOWN"
                    )
                ),

            "open_time":
                open_time,

            "close_time":
                close_time,

            "duration":
                duration,

            "result":
                result,

            "risk_reward":
                risk_reward

        }

    # =====================================
    # PROCESSAMENTO CHIUSURA
    # =====================================

    def _process_closed_position(
        self,
        closed
    ):

        if closed is None:

            return False

        if closed.get("status") != "CLOSED":

            return False

        # =================================
        # IDEMPOTENCY CHECK
        # =================================
        #
        # Ogni trade chiuso deve essere
        # processato una sola volta.
        #
        # Prima di qualsiasi execution.close()
        # verifichiamo se il trade e gia
        # presente nel Database.
        #

        trade_id = (
            closed.get("trade_id")
            or closed.get("mt5_ticket")
        )

        if trade_id is not None:

            if self.database.has_trade(
                trade_id
            ):

                Logger.info(
                    "TRADE GIA PROCESSATO: "
                    f"{trade_id}. "
                    "Nessuna nuova chiusura."
                )

                return False

        # =================================
        # CLOSE ROUTING
        # =================================
        #
        # Se MT5 ha gia chiuso la posizione
        # esternamente, NON dobbiamo chiamare
        # execution.close().
        #
        # La chiusura e gia avvenuta sul broker.
        # Phoenix deve solamente registrare
        # l'evento.
        #

        external_mt5_close = (
            closed.get("close_reason")
            == "MT5 EXTERNAL CLOSE"
        )

        if external_mt5_close:

            report = {

                "success": True,

                "executed": True,

                "dry_run": False,

                "message":
                    "Chiusura MT5 gia confermata",

                "symbol":
                    closed.get("symbol"),

                "side":
                    closed.get("side"),

                "entry":
                    closed.get("entry", 0.0),

                "exit":
                    closed.get(
                        "current_price",
                        closed.get(
                            "entry",
                            0.0
                        )
                    ),

                "pnl":
                    closed.get(
                        "current_profit",
                        0.0
                    ),

                "close_time":
                    closed.get("close_time"),

                "reason":
                    "MT5 EXTERNAL CLOSE",

                "mt5_ticket":
                    closed.get(
                        "mt5_ticket",
                        0
                    ),

                "trade_id":
                    closed.get(
                        "trade_id"
                    )

            }

            Logger.info(
                "MT5 EXTERNAL CLOSE: "
                "nessuna nuova esecuzione richiesta."
            )

        else:

            # =================================
            # EXECUTION CLOSE
            # =================================

            report = self.execution.close(
                closed
            )

        # =================================
        # VERIFICA ESECUZIONE
        # =================================

        execution_success = report.get(
            "success",
            True
        )

        dry_run = report.get(
            "dry_run",
            False
        )

        # =================================
        # CHIUSURA NON CONFERMATA
        # =================================

        if not execution_success:

            # DRY RUN non è una chiusura reale.

            if dry_run:

                Logger.warning(
                    "Chiusura in MT5 DRY RUN: "
                    "trade NON registrato come "
                    "chiuso nel database."
                )

            else:

                Logger.error(
                    "CHIUSURA NON CONFERMATA: "
                    "trade NON registrato."
                )

            return False

        # =================================
        # TRADE DATABASE
        # =================================

        trade = self._build_closed_trade(
            closed,
            report
        )

        if trade is None:

            Logger.error(
                "Impossibile costruire "
                "il trade chiuso."
            )

            return False

        # =================================
        # DATABASE
        # =================================

        self.database.save_trade(
            trade
        )

        # =================================
        # BACKTEST
        # =================================

        self.backtest.add_trade(
            trade
        )

        # =================================
        # PORTFOLIO
        # =================================

        self.portfolio.update_balance(
            trade["pnl"]
        )

        # =================================
        # TRADING GUARD
        # =================================

        self.guard.register_trade(
            trade["pnl"],
            self.portfolio.get_balance()
        )

        # =================================
        # RIMOZIONE PORTFOLIO
        # =================================

        self.portfolio.remove(
            trade["symbol"]
        )

        # =================================
        # RESET POSITION CONTROLLER
        # =================================
        #
        # Normal close confermata:
        # la posizione Phoenix non deve
        # rimanere nello stato OPEN.
        #

        self.position_controller.reset()

        # =================================
        # REPORT
        # =================================

        Logger.success(

            f"Trade chiuso #{trade['symbol']} "
            f"| {trade['reason']} "
            f"| {trade['result']} "
            f"| PnL {trade['pnl']:.2f}"

        )

        Logger.success(
            "Trade registrato in Database."
        )

        return True

    # =====================================
    # APERTURA POSIZIONE
    # =====================================

    def _mt5_opening_bridge(self):
        bridge = getattr(self.execution, "mt5", None)
        if bridge is None and callable(getattr(self.execution, "get_phoenix_positions", None)):
            bridge = self.execution
        return bridge

    def _read_mt5_opening_context(self, bridge, symbol):
        # This callback is an integration boundary, not an authentication
        # mechanism. In particular a synthetic binding cannot supply it in production.
        provider = getattr(self, "_verified_mt5_opening_context", None)
        if not callable(provider):
            return None
        try:
            context = provider(bridge, symbol)
        except Exception as error:
            Logger.warning(f"Contesto apertura MT5 non disponibile: {type(error).__name__}")
            return None
        magic = getattr(bridge, "magic", None)
        if (
            isinstance(context, MT5AccountContext) and context.phoenix_symbol == symbol
            and isinstance(magic, Integral) and not isinstance(magic, bool)
            and context.magic == magic
        ):
            return context
        return None

    @staticmethod
    def _matches_mt5_position(identity, position):
        for field, expected in (
            ("identifier", identity.position_identifier),
            ("ticket", identity.position_ticket),
            ("magic", identity.magic),
        ):
            observed = getattr(position, field, None)
            if not isinstance(observed, Integral) or isinstance(observed, bool) or observed != expected:
                return False
        return getattr(position, "symbol", None) == identity.symbol

    def _mt5_opening_ready(self):
        store = getattr(self, "_mt5_opening_store", None)
        if getattr(self, "_mt5_opening_pending", False) or not isinstance(store, MT5OpeningIntentStore):
            return False
        try:
            active = store.recover()
        except Exception as error:
            Logger.warning(f"Archivio aperture MT5 non verificabile: {type(error).__name__}")
            return False
        return active is None and getattr(self, "_mt5_opening_continuity_verified", False)

    @staticmethod
    def _opening_outcome(order):
        if not isinstance(order, dict):
            return "SUBMISSION_UNKNOWN", {}
        status = order.get("submission_status")
        if status not in ("ACCEPTED", "SUBMISSION_UNKNOWN", "NOT_SENT", "DEFINITIVELY_REJECTED"):
            return "SUBMISSION_UNKNOWN", {}
        broker = order.get("mt5", order)
        if broker is None and status == "NOT_SENT":
            return status, {}
        if not isinstance(broker, dict) or broker.get("submission_status") != status:
            return "SUBMISSION_UNKNOWN", {}
        tickets = {}
        for field in ("order_ticket", "deal_ticket", "position_ticket", "position_identifier"):
            value = broker.get(field)
            if isinstance(value, Integral) and not isinstance(value, bool) and value > 0:
                tickets[field] = value
            elif status in ("NOT_SENT", "DEFINITIVELY_REJECTED") and value is not None and (
                not isinstance(value, Integral) or isinstance(value, bool) or value != 0
            ):
                return "SUBMISSION_UNKNOWN", {}
        if status in ("NOT_SENT", "DEFINITIVELY_REJECTED") and tickets:
            return "SUBMISSION_UNKNOWN", tickets
        return status, tickets

    def _submit_mt5_opening(self, trade, bridge):
        if (
            self.position_controller.has_position()
            or not self._mt5_opening_ready()
        ):
            return False

        symbol = trade.get("symbol")
        context = self._read_mt5_opening_context(bridge, symbol)
        if context is None:
            return False
        scope = (context.account_scope_id, context.server_id)
        if self._mt5_opening_scope not in (None, scope):
            return False
        self._mt5_opening_scope = scope

        positions = bridge.get_phoenix_positions()
        if not isinstance(positions, (list, tuple)) or positions:
            return False
        if self._read_mt5_opening_context(bridge, symbol) != context:
            return False

        # Only the caller that commits a new reservation may dispatch.
        # Reopening an existing reservation never grants permission to send.
        self._mt5_opening_pending = True
        store = self._mt5_opening_store
        try:
            intent_id = store.prepare(context)
            if self._read_mt5_opening_context(bridge, symbol) != context:
                return False
            try:
                order = self.execution.execute(trade)
            except Exception as error:
                Logger.warning(f"Esito apertura MT5 incerto: {type(error).__name__}")
                order = None

            status, tickets = (
                self._opening_outcome(order)
                if self._read_mt5_opening_context(bridge, symbol) == context
                else ("SUBMISSION_UNKNOWN", {})
            )
            store.record_outcome(intent_id, status, **tickets)
            if status in ("NOT_SENT", "DEFINITIVELY_REJECTED"):
                self._mt5_opening_pending = False
                return False
            if status == "ACCEPTED" and self._open_position_from_order(order, context):
                self._mt5_opening_pending = False
                return True
        except Exception as error:
            Logger.error(f"Apertura MT5 da riconciliare: {type(error).__name__}")
        return False

    def _open_position_from_order(self, order, mt5_context=None):
        if not isinstance(order, dict) or order.get("success") is not True:
            return False

        bridge = self._mt5_opening_bridge()
        position_metadata = {
            "mt5_ticket": 0, "mt5_order_ticket": 0, "mt5_deal_ticket": 0,
            "mt5_symbol": order["symbol"], "mt5_volume": 0.0,
        }
        values = order
        if bridge is not None:
            if not isinstance(mt5_context, MT5AccountContext):
                return False
            values = order if bridge is self.execution else order.get("mt5")
            if (
                not isinstance(values, dict)
                or values.get("submission_status") != "ACCEPTED"
                or values.get("resolution_status") != "RESOLVED"
                or values.get("symbol") != mt5_context.phoenix_symbol
                or order.get("symbol") != mt5_context.phoenix_symbol
            ):
                return False
            try:
                identity = MT5PositionIdentity(
                    account_scope_id=mt5_context.account_scope_id,
                    server_id=mt5_context.server_id,
                    position_identifier=values.get("position_identifier"),
                    position_ticket=values.get("position_ticket"),
                    order_ticket=values.get("order_ticket"),
                    deal_ticket=values.get("deal_ticket"),
                    symbol=values.get("mt5_symbol"),
                    magic=values.get("magic"),
                    resolver_status=values["resolution_status"],
                    resolver_reason=values.get("resolution_reason"),
                )
                mt5_context.require_matching_identity(identity)
            except (TypeError, ValueError):
                return False
            for alias, ticket in (
                ("mt5_ticket", identity.position_ticket),
                ("mt5_order_ticket", identity.order_ticket),
                ("mt5_deal_ticket", identity.deal_ticket),
            ):
                aliased = values.get(alias, ticket)
                if (
                    ticket is None or not isinstance(aliased, Integral)
                    or isinstance(aliased, bool) or aliased != ticket
                ):
                    return False

            for field in ("entry", "stop_loss", "take_profit", "size", "mt5_volume"):
                value = values.get(field)
                if not isinstance(value, Real) or isinstance(value, bool) or not isfinite(value) or value <= 0:
                    return False
            if values.get("side") not in ("BUY", "SELL"):
                return False
            phoenix_symbol = mt5_context.phoenix_symbol
            if self._read_mt5_opening_context(bridge, phoenix_symbol) != mt5_context:
                return False
            positions = bridge.get_phoenix_positions()
            if (
                not isinstance(positions, (list, tuple)) or len(positions) != 1
                or not self._matches_mt5_position(identity, positions[0])
                or self._read_mt5_opening_context(bridge, phoenix_symbol) != mt5_context
            ):
                return False

            position_metadata = {
                "mt5_identity": identity,
                "mt5_position_identifier": identity.position_identifier,
                "mt5_ticket": identity.position_ticket,
                "mt5_order_ticket": identity.order_ticket,
                "mt5_deal_ticket": identity.deal_ticket,
                "mt5_symbol": identity.symbol,
                "mt5_volume": float(values["mt5_volume"]),
                "magic": identity.magic,
            }

        if not self.position_controller.open_position(
            side=values["side"],
            entry=values["entry"],
            stop_loss=values["stop_loss"],
            take_profit=values["take_profit"],
            symbol=order["symbol"],
            size=values["size"],
        ):
            return False
        position = self.position_controller.get_position()
        if position is None:
            return False

        position.update(position_metadata)
        self.portfolio.add(order["symbol"], position)
        Logger.success("Posizione registrata nel Portfolio.")
        return True

    def start(
        self,
        symbol,
        interval="1h",
        delay=30
    ):

        Logger.section(
            "LIVE TRADING ENGINE"
        )

        Logger.info(
            f"Monitoraggio {symbol}"
        )

        while True:

            try:

                # =================================
                # SINCRONIZZAZIONE MT5
                # =================================

                mt5_bridge = self._mt5_opening_bridge()
                # Keep position snapshots available for diagnostics, including
                # when a durable opening prevents new entries.
                opening_blocked = (
                    mt5_bridge is not None and not self.position_controller.has_position()
                    and not self._mt5_opening_ready()
                )
                sync_result = self._sync_mt5_position()
                if sync_result is None or opening_blocked:
                    if opening_blocked:
                        Logger.warning("Ingressi MT5 sospesi: apertura o continuita da verificare.")
                    time.sleep(delay)
                    continue

                if self._pending_close_state() is not None:
                    Logger.warning(
                        "Chiusura pendente/non riconciliata: gestione e nuovi "
                        "ingressi sospesi."
                    )
                    time.sleep(delay)
                    continue

                # =================================
                # POSIZIONE APERTA
                # =================================

                if self.position_controller.has_position():

                    price = self._get_current_price(
                        symbol
                    )

                    if price is None:

                        Logger.warning(
                            f"Prezzo {symbol} "
                            "non disponibile."
                        )

                        time.sleep(delay)

                        continue

                    position_before = (
                        self.position_controller.get_position()
                    )

                    if position_before is not None:

                        Logger.info(
                            f"Gestione posizione "
                            f"{symbol} @ {price:.6f}"
                        )

                    # =================================
                    # UPDATE POSITION
                    # =================================

                    closed = (
                        self.position_controller.update(
                            price
                        )
                    )

                    # =================================
                    # POSIZIONE ANCORA APERTA
                    # =================================

                    if (
                        closed is None
                        and
                        self.position_controller.has_position()
                    ):

                        current_position = (
                            self.position_controller.get_position()
                        )

                        self.portfolio.update(
                            symbol,
                            current_position
                        )

                    # =================================
                    # POSIZIONE CHIUSA
                    # =================================

                    if (
                        closed is not None
                        and
                        closed.get("status") == "CLOSED"
                    ):

                        self._process_closed_position(
                            closed
                        )

                    time.sleep(
                        delay
                    )

                    continue

                # =================================
                # NESSUNA POSIZIONE
                # =================================

                data = self.candles.get_candles(

                    symbol,

                    period="5d",

                    interval=interval

                )

                if (
                    data is None
                    or len(data) == 0
                ):

                    Logger.warning(
                        "Nessun dato mercato disponibile."
                    )

                    time.sleep(
                        delay
                    )

                    continue

                # =================================
                # PREZZO
                # =================================

                price = self._get_current_price(
                    symbol,
                    data
                )

                if price is None:

                    Logger.warning(
                        f"Prezzo {symbol} "
                        "non disponibile."
                    )

                    time.sleep(
                        delay
                    )

                    continue

                # =================================
                # TRADING GUARD
                # =================================

                can_trade, reason = (
                    self.guard.can_trade(
                        self.portfolio.get_balance()
                    )
                )

                if not can_trade:

                    Logger.warning(
                        "Live Trading fermato "
                        "dal Trading Guard: "
                        f"{reason}"
                    )

                    break

                # =================================
                # ANALISI
                # =================================

                result = self.analysis.analyze(

                    data,

                    price,

                    symbol,

                    account_balance=(

                        self.portfolio.get_balance()

                    )

                )

                signal = result["signal"]

                trade = result["trade"]

                # =================================
                # TRADE VALIDO
                # =================================

                if (
                    trade is not None
                    and
                    signal.get("valid", False)
                ):

                    if mt5_bridge is not None:
                        self._submit_mt5_opening(trade, mt5_bridge)
                        time.sleep(delay)
                        continue

                    order = self.execution.execute(trade)

                    # =================================
                    # ORDINE NON ESEGUITO
                    # =================================

                    if not order.get(
                        "success",
                        False
                    ):

                        if order.get(
                            "dry_run",
                            False
                        ):

                            Logger.info(
                                "MT5 DRY RUN: "
                                "nessuna posizione "
                                "aperta nel Core."
                            )

                        else:

                            Logger.warning(
                                "Ordine non eseguito: "
                                f"{order.get('message', '')}"
                            )

                    # =================================
                    # ORDINE ESEGUITO
                    # =================================

                    else:

                        self._open_position_from_order(
                            order
                        )

                # =================================
                # ATTESA
                # =================================

                time.sleep(
                    delay
                )

            # =================================
            # INTERRUZIONE MANUALE
            # =================================

            except KeyboardInterrupt:

                Logger.warning(
                    "Live Trading interrotto manualmente."
                )

                break

            # =================================
            # ERRORE
            # =================================

            except Exception as error:

                Logger.error(
                    f"Live Trading Error: {error}"
                )

                time.sleep(
                    delay
                )