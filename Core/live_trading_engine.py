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
from numbers import Integral

from Logs.logger import Logger
from Core.trading_guard import TradingGuard


class LiveTradingEngine:

    def __init__(
        self,
        candles,
        analysis,
        execution,
        position_controller,
        portfolio,
        backtest,
        database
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

        bridge = getattr(self.execution, "mt5", None)
        if bridge is None:
            bridge = self.execution

        if bridge is None:
            return None if phoenix_has_position else False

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
            local_position = self.position_controller.get_position()
            local_ticket = (
                local_position.get("mt5_ticket")
                if isinstance(local_position, dict)
                else None
            )
            observed_ticket = getattr(positions[0], "ticket", None)
            valid_local_ticket = (
                isinstance(local_ticket, Integral)
                and not isinstance(local_ticket, bool)
                and local_ticket > 0
            )
            valid_observed_ticket = (
                isinstance(observed_ticket, Integral)
                and not isinstance(observed_ticket, bool)
                and observed_ticket > 0
            )
            if not valid_local_ticket or not valid_observed_ticket:
                Logger.error(
                    "Conflitto sincronizzazione MT5: ticket locale o osservato "
                    "mancante/non valido; ciclo sospeso senza aggiornamenti."
                )
                return None
            if local_ticket != observed_ticket:
                Logger.error(
                    "Conflitto sincronizzazione MT5: ticket locale "
                    f"#{local_ticket} diverso dal ticket osservato "
                    f"#{observed_ticket}; ciclo sospeso senza aggiornamenti."
                )
                return None

        if not self._persist_mt5_snapshot(positions, status="fresh"):
            Logger.error(
                "Snapshot MT5 non persistito; sincronizzazione e nuovi ingressi sospesi."
            )
            return None


        # =================================
        # PHOENIX NON HA POSIZIONE
        # =================================

        if not positions:
            return False

        # =================================
        # POSIZIONE MT5 DA SINCRONIZZARE
        # =================================

        if phoenix_has_position:
            return False

        position = positions[0]

        symbol = str(
            getattr(
                position,
                "symbol",
                "BTCUSD"
            )
        )

        position_type = int(
            getattr(
                position,
                "type",
                -1
            )
        )

        if position_type == 0:
            side = "BUY"

        elif position_type == 1:
            side = "SELL"

        else:

            Logger.warning(
                "Tipo posizione MT5 non riconosciuto."
            )

            return None

        entry = float(
            getattr(
                position,
                "price_open",
                0.0
            )
        )

        stop_loss = float(
            getattr(
                position,
                "sl",
                0.0
            )
        )

        take_profit = float(
            getattr(
                position,
                "tp",
                0.0
            )
        )

        size = float(
            getattr(
                position,
                "volume",
                0.0
            )
        )

        current_price = float(
            getattr(
                position,
                "price_current",
                entry
            )
        )

        ticket = int(
            getattr(
                position,
                "ticket",
                0
            )
        )

        magic = int(
            getattr(
                position,
                "magic",
                0
            )
        )

        if (
            ticket <= 0
            or entry <= 0
            or size <= 0
        ):

            Logger.warning(
                "Posizione MT5 non valida per "
                "la sincronizzazione."
            )

            return None

        if (
            stop_loss <= 0
            or take_profit <= 0
        ):

            Logger.warning(
                "MT5: SL/TP non validi. "
                "Sincronizzazione ignorata."
            )

            return None

        opened = (
            self.position_controller.open_position(

                side=side,

                entry=entry,

                stop_loss=stop_loss,

                take_profit=take_profit,

                symbol=symbol,

                size=size

            )
        )

        if not opened:
            return None

        phoenix_position = (
            self.position_controller.get_position()
        )

        if phoenix_position is None:

            Logger.error(
                "Posizione Phoenix non disponibile "
                "dopo la sincronizzazione MT5."
            )

            return None

        phoenix_position["mt5_ticket"] = ticket

        phoenix_position["mt5_symbol"] = symbol

        phoenix_position["magic"] = magic

        phoenix_position["current_price"] = (
            current_price
        )

        phoenix_position["current_profit"] = float(
            getattr(
                position,
                "profit",
                0.0
            )
        )

        Logger.success(
            "Posizione MT5 sincronizzata con Phoenix: "
            f"{symbol} #{ticket} {side}"
        )

        return True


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

    def _open_position_from_order(
        self,
        order
    ):

        if order is None:

            return False

        if not order.get(
            "success",
            False
        ):

            return False

        # =================================
        # MT5 TICKET SAFETY GUARD
        # =================================
        bridge = getattr(getattr(self, "execution", None), "mt5", None)
        if bridge is not None:
            mt5_result = order.get("mt5", {})
            if not isinstance(mt5_result, dict):
                mt5_result = {}

            raw_ticket = mt5_result.get(
                "position_ticket",
                mt5_result.get("mt5_ticket", order.get("position_ticket", 0))
            )
            try:
                ticket = int(raw_ticket or 0)
            except (TypeError, ValueError, OverflowError):
                ticket = 0

            if ticket <= 0:
                Logger.error(
                    "MT5 ha segnalato un ordine senza ticket posizione "
                    "verificato. Registrazione Phoenix annullata; "
                    "serve riconciliazione con MT5."
                )
                return False

        # =================================
        # POSITION CONTROLLER
        # =================================

        opened = (
            self.position_controller.open_position(

                side=order["side"],

                entry=order["entry"],

                stop_loss=order["stop_loss"],

                take_profit=order["take_profit"],

                symbol=order["symbol"],

                size=order["size"]

            )
        )

        if not opened:

            Logger.warning(
                "Execution riuscita ma "
                "Position Controller non "
                "ha aperto la posizione."
            )

            return False

        # =================================
        # PORTFOLIO
        # =================================

        position = (
            self.position_controller.get_position()
        )

        if position is None:

            Logger.error(
                "Position Controller: posizione "
                "non disponibile dopo l'apertura."
            )

            return False

        # =================================
        # METADATI MT5
        # =================================

        mt5_result = order.get(
            "mt5",
            {}
        )

        if not isinstance(
            mt5_result,
            dict
        ):
            mt5_result = {}

        position["mt5_ticket"] = int(
            mt5_result.get("position_ticket", mt5_result.get("mt5_ticket", 0)) or 0
        )
        position["mt5_order_ticket"] = int(
            mt5_result.get(
                "order_ticket",
                mt5_result.get("mt5_order_ticket", order.get("order_ticket", 0))
            ) or 0
        )
        position["mt5_deal_ticket"] = int(
            mt5_result.get(
                "deal_ticket",
                mt5_result.get("mt5_deal_ticket", order.get("deal", 0))
            ) or 0
        )
        position["mt5_symbol"] = str(
            mt5_result.get("mt5_symbol", order.get("symbol", "")) or ""
        )
        position["mt5_volume"] = float(
            mt5_result.get("mt5_volume", order.get("mt5_volume", 0.0)) or 0.0
        )

        # =================================
        # MAGIC
        # =================================

        bridge = getattr(
            self.execution,
            "mt5",
            None
        )

        if bridge is not None:

            position["magic"] = int(
                getattr(
                    bridge,
                    "magic",
                    0
                )
                or 0
            )

        # =================================
        # PORTFOLIO
        # =================================

        self.portfolio.add(
            order["symbol"],
            position
        )

        Logger.success(
            "Posizione registrata "
            "nel Portfolio."
        )

        return True

    # =====================================
    # AVVIO
    # =====================================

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

                sync_result = self._sync_mt5_position()
                if sync_result is None:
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

                    order = (
                        self.execution.execute(
                            trade
                        )
                    )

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