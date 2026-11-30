"""
========================================
PROJECT PHOENIX AI
Core System
Versione 19.0
========================================
"""

from Logs.logger import Logger
from uuid import uuid4

from Data.market_data import MarketData
from Data.candle_manager import CandleManager
from Data.market_provider import MarketProvider

from Database.database_manager import DatabaseManager

from Core.analysis_engine import AnalysisEngine
from Core.backtest_engine import BacktestEngine
from Core.backtest_economic_adapter import BacktestEconomicAdapter
from Core.strategy_discovery import StrategyDiscovery
from Core.strategy_validator import StrategyValidator
from Core.learning_engine import LearningEngine
from Core.research_aggregator import ResearchAggregator
from Core.market_regime_analysis import MarketRegimeAnalysis
from Core.pattern_analysis import PatternAnalysis
from Core.market_research import MarketResearch
from Core.position_controller import PositionController
from Core.portfolio_manager import PortfolioManager
from Core.market_scanner import MarketScanner
from Core.live_trading_engine import LiveTradingEngine
from Core.performance_analytics import PerformanceAnalytics

from Execution.execution_engine import ExecutionEngine
from Config import settings
from Config.settings import (
    INTERVAL,
    MODE,
    MT5_DEMO_SERVER,
    SUPPORTED_MT5_SYMBOLS,
    LIVE_DATABASE,
    BACKTEST_DATABASE
)


class CoreSystem:

    def __init__(self):

        Logger.success("Core System V19 inizializzato.")

        self.market = MarketData()

        self.candles = CandleManager()

        self.analysis = AnalysisEngine()

        self.position_controller = PositionController()

        self.portfolio = PortfolioManager()

        # =================================================
        # EXECUTION ROUTING
        # =================================================
        # Paper Trading rimane il default.
        # Il broker MT5 viene attivato esclusivamente
        # dal percorso Live Trading.
        self.execution = ExecutionEngine()

        self.backtest = BacktestEngine()
        self.backtest_economic_adapter = BacktestEconomicAdapter()
        self.strategy_discovery = StrategyDiscovery()
        self.strategy_validator = StrategyValidator()
        self.market_research = MarketResearch()
        self.pattern_analysis = PatternAnalysis()
        self.market_regime_analysis = MarketRegimeAnalysis()
        self.research_aggregator = ResearchAggregator()

        self.live_database = DatabaseManager(
            LIVE_DATABASE
        )

        self.backtest_database = DatabaseManager(
            BACKTEST_DATABASE
        )

        approved_learning_policy = settings.STRATEGY_VALIDATION_POLICY
        learning_database = (
            self.live_database
            if approved_learning_policy is not None
            else None
        )
        self.learning_engine = LearningEngine(
            learning_database,
            policy=approved_learning_policy,
        )

        # =====================================
        # DATABASE SEPARATI
        # =====================================

        # Database storico phoenix_ai.db:
        # NON viene utilizzato dal sistema operativo.
        #
        # LIVE:
        # utilizzato esclusivamente dal Live Trading.
        #
        # BACKTEST:
        # utilizzato esclusivamente dal Backtest.

        self.database = self.live_database

        self.live_performance = PerformanceAnalytics(
            self.live_database
        )

        self.backtest_performance = PerformanceAnalytics(
            self.backtest_database
        )

        # Compatibilita' con il codice esistente:
        # Performance Analytics predefinito = LIVE.
        self.performance = self.live_performance

        self.scanner = MarketScanner()

        self.scanner.load_default()

        self.live_engine = LiveTradingEngine(

            self.candles,

            self.analysis,

            self.execution,

            self.position_controller,

            self.portfolio,

            self.backtest,

            self.database

        )



    # =====================================
    # FACTORY EXECUTION LIVE / DEMO
    # =====================================

    def create_live_execution(self):
        """
        Crea un ExecutionEngine configurato per il
        percorso MT5. Il conto Demo/Live viene
        determinato dalle credenziali e dalla
        configurazione MT5.
        """

        return ExecutionEngine(
            symbol="BTCUSD",
            magic=260813,
            mt5_enabled=True,
            mt5_dry_run=False
        )

    # =====================================
    # AVVIO
    # =====================================

    def start(self):

        self.run_live()

    # =====================================
    # SCANNER
    # =====================================

    def run_live(self):

        Logger.section("PROJECT PHOENIX AI")

        Logger.info("Modalità LIVE SCANNER")

        self.market.load_markets()

        self.scanner.reset()

        symbols = self.scanner.get_symbols()

        Logger.info(

            f"Scanner: {len(symbols)} strumenti"

        )

        best_result = None

        for symbol in symbols:

            Logger.info(f"Analisi {symbol}")

            data = self.candles.get_candles(

                symbol,

                period="3mo",

                interval=INTERVAL

            )

            if data is None or len(data) == 0:

                continue

            current_price = float(

                data["Close"].iloc[-1]

            )

            result = self.analysis.analyze(

                data,

                current_price,

                symbol,

                account_balance=self.portfolio.get_balance()

            )

            decision = result["decision"]

            self.scanner.add_result(

                symbol,

                decision["action"],

                decision["score"],

                decision["confidence"]

            )

            if (

                best_result is None

                or decision["score"]

                > best_result["decision"]["score"]

            ):

                best_result = result

        self.scanner.report()

        if best_result is None:

            Logger.warning(

                "Nessun mercato disponibile."

            )

            return

        Logger.section(
            "MIGLIOR SEGNALE"
        )

        self.print_result(
            best_result
        )

        # Lo Scanner Multi Market e' pensato per segnalare, non per
        # operare: mostra solo la classifica e il miglior segnale.
        # Prima apriva davvero una posizione (paper trading) che pero'
        # non veniva mai monitorata ne' chiusa (lo scanner e' un
        # comando "one-shot", non un ciclo continuo come il Live
        # Trading), restando orfana in memoria fino alla chiusura del
        # programma. Se vuoi operare su un segnale trovato qui, usa
        # il Live Trading (opzione 2) sul simbolo scelto.

        Logger.section("DATABASE")

        Logger.info(
            f"Trade salvati : {self.database.count()}"
        )

        Logger.success(
            "Core System completato."
        )

    # =====================================
    # AUTO MARKET SELECTION
    # =====================================

    def select_best_market(self):

        # E69: esegue la scansione autonoma dei mercati
        # utilizzando la pipeline di analisi già esistente.
        self.scanner.reset()

        symbols = self.scanner.get_symbols()

        # Restrict autonomous selection to the approved canonical universe;
        # do not load local credential files to obtain symbol mappings.
        mt5_symbols = [
            symbol
            for symbol in symbols
            if symbol in SUPPORTED_MT5_SYMBOLS
        ]

        Logger.info(
            f"Mercati compatibili MT5: {len(mt5_symbols)}"
        )

        for symbol in mt5_symbols:

            try:

                data = self.candles.get_candles(
                    symbol,
                    period="3mo",
                    interval=INTERVAL
                )

                if data is None or len(data) == 0:
                    continue

                current_price = float(
                    data["Close"].iloc[-1]
                )

                result = self.analysis.analyze(
                    data,
                    current_price,
                    symbol,
                    account_balance=self.portfolio.get_balance()
                )

                decision = result.get("decision", {})

                action = decision.get("action")
                score = decision.get("score", 0)
                confidence = decision.get("confidence", 0)

                self.scanner.add_result(
                    symbol,
                    action,
                    score,
                    confidence
                )

            except Exception as error:

                Logger.warning(
                    f"Analisi autonoma fallita per {symbol}: {error}"
                )

        best = self.scanner.get_best_opportunity()

        if best is None:

            Logger.warning(
                "Nessuna opportunita' valida trovata."
            )

            return None

        symbol = best.get("symbol")

        Logger.success(
            f"Mercato selezionato automaticamente: {symbol}"
        )

        return symbol

    # =====================================
    # LIVE TRADING
    # =====================================

    def run_live_trading(self, symbol=None):

        Logger.section("LIVE TRADING")

        # E69: selezione autonoma del miglior mercato.
        # Se il simbolo non viene fornito, Phoenix lo seleziona
        # automaticamente tramite Market Scanner.
        if not symbol and str(MODE).upper() != "DEMO":
            symbol = self.select_best_market()

            if not symbol:
                Logger.warning(
                    "Nessuna opportunita' valida trovata. "
                    "Live Trading annullato."
                )
                return

            Logger.success(
                f"Mercato selezionato autonomamente: {symbol}"
            )

        self.market.load_markets()

        if MODE == "DEMO":

            self._run_demo_trading_broker(symbol)

        elif MODE == "LIVE":

            self._run_live_trading_broker(symbol)

        else:

            self.live_engine.start(
                symbol=symbol,
                interval=INTERVAL,
                delay=30
            )

    def _run_demo_trading_broker(self, symbol):

        from Execution.mt5_broker import MT5Broker

        Logger.warning(
            "MODE = DEMO: avvio MT5 DEMO. "
            "Nessun conto reale autorizzato."
        )

        broker = MT5Broker(use_existing_terminal=True)

        if not broker.connect():

            Logger.warning(
                "Connessione MT5 Demo fallita. Trading annullato."
            )

            return

        try:

            account = broker.get_account_info()

            if account is None:

                Logger.warning(
                    "Impossibile verificare il conto MT5. "
                    "Trading DEMO BLOCCATO."
                )

                return

            server = str(
                getattr(account, "server", "")
            ).strip()

            import MetaTrader5 as mt5

            trade_mode = getattr(account, "trade_mode", None)
            demo_mode = getattr(mt5, "ACCOUNT_TRADE_MODE_DEMO", None)

            if demo_mode is None or trade_mode != demo_mode:
                Logger.warning(
                    "CONTO MT5 NON VERIFICATO COME DEMO. "
                    "TRADING BLOCCATO."
                )
                return

            if server.casefold() != MT5_DEMO_SERVER.casefold():
                Logger.warning(
                    f"SERVER MT5 NON AUTORIZZATO: {server}. "
                    "TRADING BLOCCATO."
                )
                return

            Logger.success(
                f"Conto MT5 DEMO verificato: server {server}"
            )

            # Use the same verified DEMO feed for scanning and position
            # management that the broker will use for execution.
            mt5_market_provider = MarketProvider(use_mt5=True)
            if not mt5_market_provider.connect():
                Logger.warning(
                    "Provider dati MT5 non verificato sul conto DEMO. "
                    "Trading annullato."
                )
                return
            self.market.provider = mt5_market_provider
            self.candles.provider = mt5_market_provider

            if not symbol:
                symbol = self.select_best_market()
                if not symbol:
                    Logger.warning(
                        "Nessuna opportunita' valida trovata dopo "
                        "la verifica DEMO. Trading annullato."
                    )
                    return
                Logger.success(
                    f"Mercato selezionato autonomamente: {symbol}"
                )

            demo_engine = LiveTradingEngine(
                self.candles,
                self.analysis,
                broker,
                self.position_controller,
                self.portfolio,
                self.backtest,
                self.database,
                symbol_selector=self.select_best_market,
            )

            demo_engine.start(
                symbol=symbol,
                interval=INTERVAL,
                delay=30
            )

        finally:

            broker.disconnect()


    def _run_live_trading_broker(self, symbol):

        live_execution = self.create_live_execution()
        self.live_engine.execution = live_execution
        # MODE == "LIVE" in Config/settings.py: usa un broker vero
        # (MT5) invece della simulazione. Import qui, non in cima al
        # file, cosi' chi usa solo la simulazione non ha bisogno del
        # pacchetto MetaTrader5 installato (funziona solo su Windows).
        from Execution.mt5_broker import MT5Broker

        Logger.warning(
            "MODE = LIVE: questo ciclo apre e chiude posizioni REALI "
            "tramite MT5 (conto demo o reale a seconda delle "
            "credenziali in Config/mt5_credentials.py)."
        )

        conferma = input(
            "Digita CONFERMO per avviare il trading automatico "
            "tramite broker reale: "
        ).strip()

        if conferma.upper() != "CONFERMO":

            Logger.info("Avvio annullato dall'utente.")

            return

        broker = MT5Broker()

        if not broker.connect():

            Logger.warning(
                "Connessione al broker fallita. Live Trading annullato."
            )

            return

        live_engine = LiveTradingEngine(
            self.candles,
            self.analysis,
            broker,
            self.position_controller,
            self.portfolio,
            self.backtest,
            self.database
        )

        try:

            live_engine.start(
                symbol=symbol,
                interval=INTERVAL,
                delay=30
            )

        finally:

            broker.disconnect()

    # =====================================
    # PERFORMANCE
    # =====================================

    def run_performance(self):

        self.performance.report()

    # =====================================
    # BACKTEST
    # =====================================


    def run_quantitative_backtest(
        self, *, data, symbol,
        initial_capital, account_currency,
        sizing_provider, economic_inputs_provider,
    ):
        """Run an isolated offline quantitative simulation."""
        from Core.backtest_engine import BacktestEngine

        engine = BacktestEngine()

        return engine.run_quantitative_backtest(
            data=data,
            symbol=symbol,
            analysis=self.analysis,
            initial_capital=initial_capital,
            account_currency=account_currency,
            sizing_provider=sizing_provider,
            economic_inputs_provider=economic_inputs_provider,
        )

    def run_backtest(
        self,
        symbol="BTC-USD",
        period="3mo",
        interval=INTERVAL,
        start_utc=None,
        end_utc=None,
        use_mt5=False,
    ):

        Logger.section("BACKTEST")

        Logger.info(f"Backtest {symbol} ({period} - {interval})")

        if (start_utc is None) != (end_utc is None):
            raise ValueError("start_utc and end_utc must be supplied together")

        data_provider = MarketProvider(use_mt5=True) if use_mt5 else None
        data_kwargs = {"period": period, "interval": interval}
        if data_provider is not None:
            data_kwargs["provider"] = data_provider
        if start_utc is not None:
            data_kwargs["start_utc"] = start_utc
            data_kwargs["end_utc"] = end_utc

        try:
            data = self.candles.get_backtest_data(symbol, **data_kwargs)
        finally:
            if data_provider is not None:
                data_provider.disconnect()

        if data is None or len(data) < 100:
            Logger.warning("Dati insufficienti per il backtest (servono almeno 100 candele).")
            return

        # Stato pulito ad ogni backtest: nessuna posizione residua
        # da una precedente esecuzione (Live Trading o backtest),
        # e saldo che riparte dal capitale iniziale di Config.
        self.position_controller = PositionController()
        self.portfolio.reset()
        self.backtest.reset()

        total_bars = len(data)

        # Le prime candele servono solo a "riscaldare" gli indicatori
        # (EMA/ADX/ecc. richiedono uno storico minimo per essere
        # affidabili): non generiamo trade prima di questo punto.
        start = 100

        for i in range(start, total_bars):

            window = data.iloc[:i + 1]
            current_candle = window.iloc[-1]

            current_price = float(current_candle["Close"])
            candle_high = float(current_candle["High"])
            candle_low = float(current_candle["Low"])
            candle_time = window.index[-1]

            if self.position_controller.has_position():

                closed = self.position_controller.update(
                    current_price,
                    candle_time,
                    high=candle_high,
                    low=candle_low
                )

                if closed is not None and closed["status"] == "CLOSED":

                    report = self.execution.close(closed)

                    duration = (report["close_time"] - closed["open_time"]).total_seconds()

                    # =====================================
                    # RISULTATO TRADE
                    # =====================================

                    if report["pnl"] > 0:
                        result = "WIN"
                    elif report["pnl"] < 0:
                        result = "LOSS"
                    else:
                        result = "BREAKEVEN"

                    # =====================================
                    # RISK / REWARD
                    # =====================================
                    # Il rischio deve essere quello iniziale
                    # del trade, non lo Stop Loss eventualmente
                    # modificato da Break Even / Trailing Stop.

                    initial_stop = closed.get(
                        "initial_stop_loss",
                        closed["stop_loss"]
                    )

                    risk = abs(
                        closed["entry"] - initial_stop
                    )

                    reward = abs(
                        report["exit"] - closed["entry"]
                    )

                    rr = round(
                        reward / risk,
                        2
                    ) if risk > 0 else 0

                    trade = {
                        "symbol": report["symbol"],
                        "side": report["side"],
                        "entry": report["entry"],
                        "exit": report["exit"],
                        "stop_loss": closed["stop_loss"],
                        "initial_stop_loss": closed["initial_stop_loss"],
                        "take_profit": closed["take_profit"],
                        "size": closed["size"],
                        "pnl": report["pnl"],
                        "status": "CLOSED",
                        "reason": report["reason"],
                        "open_time": closed["open_time"],
                        "close_time": report["close_time"],
                        "duration": duration,
                        "result": result,
                        "risk_reward": rr,
                        "regime": closed.get("regime", {})
                    }

                    self.backtest_database.save_trade(trade)
                    self.backtest.add_trade(trade)
                    economic_adapter = getattr(
                        self,
                        "backtest_economic_adapter",
                        None,
                    ) or BacktestEconomicAdapter()
                    trade_index = len(self.backtest.history) - 1
                    economic_evaluation = economic_adapter.evaluate_trade(trade)
                    self.backtest.record_economic_evaluation(
                        trade_index,
                        economic_evaluation,
                    )
                    self.portfolio.update_balance(report["pnl"])
                    self.portfolio.remove(report["symbol"])

            if not self.position_controller.has_position():

                result_analysis = self.analysis.analyze(
                    window,
                    current_price,
                    symbol,
                    account_balance=self.portfolio.get_balance()
                )
                signal = result_analysis["signal"]
                trade = result_analysis["trade"]

                if trade is not None and signal["valid"]:

                    order = self.execution.execute(trade)

                    if order["success"]:

                        opened = self.position_controller.open_position(
                            side=order["side"],
                            entry=order["entry"],
                            stop_loss=order["stop_loss"],
                            take_profit=order["take_profit"],
                            symbol=order["symbol"],
                            size=order["size"],
                            timestamp=candle_time
                        )

                        if opened:

                            position = self.position_controller.get_position()
                            if position is not None:
                                position["market_context"] = {
                                    "analysis": result_analysis.get("analysis", {}),
                                    "indicators": result_analysis.get("indicators", {}),
                                    "risk": result_analysis.get("risk", {}),
                                    "decision": result_analysis.get("decision", {}),
                                    "signal": result_analysis.get("signal", {}),
                                    "supervision": result_analysis.get("supervision", {})
                                }
                                position["regime"] = result_analysis.get("regime", {})

                            self.portfolio.add(
                                order["symbol"],
                                self.position_controller.get_position()
                            )

        # =====================================
        # POSIZIONE APERTA ALLA FINE DEL DATASET
        # =====================================

        final_position = (
            self.position_controller.get_position()
        )

        self.backtest.set_open_trade(
            final_position
        )

        self.backtest.set_total_bars(
            total_bars - start
        )

        stats = self.print_backtest()

        Logger.section("DATABASE")

        Logger.info(
            f"Trade salvati nel Backtest DB : "
            f"{self.backtest_database.count()}"
        )
        return stats

    # =====================================
    # RISULTATI
    # =====================================

    def print_result(

        self,

        result

    ):

        Logger.section("RISULTATI")

        decision = result["decision"]

        signal = result["signal"]

        trade = result["trade"]

        print()

        print("Decisione :", decision["action"])

        print("Segnale   :", signal["signal"])

        print()

        print("Score     :", decision["score"])

        print("Confidence:", decision["confidence"])

        print()

        print(

            "Validazione:",

            "SI" if signal["valid"] else "NO"

        )

        print()

        if decision["reasons"]:

            print("Motivazioni:")

            for reason in decision["reasons"]:

                print(" -", reason)

            print()

        if trade:

            print("Symbol     :", trade["symbol"])

            print("Entry      :", trade["entry"])

            print("Stop Loss  :", trade["stop_loss"])

            print("Take Profit:", trade["take_profit"])

            print()

    # =====================================
    # BACKTEST REPORT
    # =====================================

    def print_backtest(self):

        Logger.section("BACKTEST")

        stats = self.backtest.run()

        print()

        for key, value in stats.items():

            print(f"{key:15}: {value}")

        return stats

    # =====================================
    # STRATEGY DISCOVERY / AI OPTIMIZATION
    # =====================================

    def run_research(self):
        """
        E76.104 - Ricerca aggregata sui risultati del Backtest.
        """
        # SQLite restituisce normalmente tuple. PatternAnalysis e
        # MarketRegimeAnalysis, invece, elaborano dizionari: convertiamo
        # le righe usando i nomi effettivi delle colonne del database.
        self.backtest_database.cursor.execute(
            "SELECT * FROM trades LIMIT 0"
        )
        columns = [
            description[0]
            for description in self.backtest_database.cursor.description
        ]

        raw_trades = self.backtest_database.load_trades()
        trades = []

        for trade in raw_trades:
            if isinstance(trade, dict):
                trades.append(trade)
            elif (
                isinstance(trade, (tuple, list))
                and len(trade) == len(columns)
            ):
                trades.append(dict(zip(columns, trade)))

        market_research = self.market_research.analyze(
            self.backtest_database
        )
        pattern_analysis = self.pattern_analysis.analyze(trades)
        market_regime_analysis = self.market_regime_analysis.analyze(trades)

        return self.research_aggregator.analyze(
            market_research,
            pattern_analysis,
            market_regime_analysis
        )

    def get_learned_strategies(self):
        """Restituisce le strategie apprese in sola lettura."""
        return self.learning_engine.get_learned_strategies()

    def get_learning_history(self):
        """Restituisce la cronologia del Learning Engine in sola lettura."""
        return self.learning_engine.get_learning_history()

    def validate_strategy_result(self, result, criteria):
        return self.strategy_validator.validate(
            result,
            criteria
        )

    def learn_strategy_result(self, strategy, result, criteria):
        validation = self.validate_strategy_result(result, criteria)
        learning = self.learning_engine.learn(
            strategy,
            validation,
            policy=self.strategy_validator.approved_policy,
        )
        return {
            "validation": validation,
            "learning": learning
        }

    def validate_strategy_discovery_results(self, results, criteria):
        """
        E76.105 - Valida i risultati prodotti da Strategy Discovery.
        """
        if not isinstance(results, list):
            return []

        validated = []

        for item in results:
            if not isinstance(item, dict):
                continue

            strategy = item.get("strategy", {})
            result = item.get("result", {})
            validation = self.validate_strategy_result(result, criteria)

            validated.append({
                "strategy": strategy,
                "result": result,
                "validation": validation,
                "criteria": criteria
            })

        return validated

    def learn_validated_strategies(self, validated_results):
        """
        E76.106 - Invia al Learning Engine solo strategie validate.
        """
        if not isinstance(validated_results, list):
            return []

        learned = []

        for item in validated_results:
            if not isinstance(item, dict):
                continue

            strategy = item.get("strategy", {})
            result = item.get("result", {})
            criteria = item.get("criteria")

            # Never trust a caller-supplied {valid: True} flag. Re-run the
            # result through this CoreSystem's currently approved policy.
            validation = self.validate_strategy_result(result, criteria)
            if validation.get("valid") is not True:
                continue

            learning = self.learning_engine.learn(
                strategy,
                validation,
                policy=self.strategy_validator.approved_policy,
            )

            learned.append({
                "strategy": strategy,
                "result": result,
                "validation": validation,
                "learning": learning
            })

        return learned

    def process_strategy_discovery_results(self, results, criteria):
        """
        E76.108 - Collega Strategy Discovery, Validation e Learning.
        """
        validated = self.validate_strategy_discovery_results(
            results,
            criteria
        )

        learned = self.learn_validated_strategies(
            validated
        )

        return {
            "results": results if isinstance(results, list) else [],
            "validated": validated,
            "learned": learned
        }

    def run_strategy_discovery(
        self,
        parameter_space,
        symbol="BTC-USD",
        period="3mo",
        interval=INTERVAL,
        metric="net_profit"
    ):

        Logger.section("STRATEGY DISCOVERY")

        # Reject attempts to tune runtime/security settings before allocating
        # databases or mutating the shared settings module.
        self.strategy_discovery.validate_parameter_space(parameter_space)

        candidates = self.strategy_discovery.generate_candidates(
            parameter_space
        )

        if not candidates:

            Logger.warning(
                "Nessun candidato disponibile per Strategy Discovery."
            )

            return []

        parameter_keys = list(parameter_space.keys())

        original_parameters = {
            key: getattr(settings, key)
            for key in parameter_keys
        }

        original_backtest_database = self.backtest_database
        results = []

        try:

            for index, candidate in enumerate(candidates, start=1):

                Logger.info(
                    f"Valutazione candidato {index}/{len(candidates)}: "
                    f"{candidate}"
                )

                discovery_database = DatabaseManager(':memory:')

                try:

                    self.backtest_database = discovery_database

                    self.strategy_discovery.apply_parameters(
                        candidate
                    )

                    stats = self.run_backtest(
                        symbol=symbol,
                        period=period,
                        interval=interval
                    )

                    if not isinstance(stats, dict):

                        stats = {
                            metric: 0
                        }

                    results.append(
                        self.strategy_discovery.evaluate_candidate(
                            candidate,
                            lambda _: stats
                        )
                    )

                finally:

                    self.strategy_discovery.restore_parameters(
                        original_parameters
                    )

                    self.backtest_database = original_backtest_database
                    discovery_database.connection.close()

        finally:

            self.strategy_discovery.restore_parameters(
                original_parameters
            )

            self.backtest_database = original_backtest_database

        ranked = self.strategy_discovery.rank_candidates(
            results,
            metric=metric
        )

        run_id = str(uuid4())
        for item in ranked:
            item["discovery_run_id"] = run_id
        # Discovery artifacts are persisted only in the BACKTEST database. They
        # never update active settings or enable LearningEngine promotion.
        self.backtest_database.save_strategy_discovery_run(run_id, ranked)

        return ranked

    def load_strategy_discovery_runs(self, include_rolled_back=False):
        return self.backtest_database.load_strategy_discovery_runs(
            include_rolled_back=include_rolled_back
        )

    def rollback_strategy_discovery_run(self, run_id, reason="Manual rollback"):
        return self.backtest_database.rollback_strategy_discovery_run(
            run_id, reason=reason
        )
