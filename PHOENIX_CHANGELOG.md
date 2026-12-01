# PROJECT PHOENIX AI — CHANGELOG

## 2026-08-29

### Safety Gate E76.34.x

**Problema rilevato**

Durante il test autonomo DEMO il percorso Live Trading ha raggiunto MT5
con `dry_run=False`, causando un ordine reale BTCUSD SELL 0.45.

**Correzione**

- `ExecutionEngine`: MODE=DEMO forza `mt5_dry_run=True`.
- `MT5Broker.execute()`: MODE=DEMO blocca qualsiasi apertura MT5.
- `MT5Broker.close()`: MODE=DEMO blocca qualsiasi chiusura MT5.
- Creati backup pre-modifica.
- Aggiunto sistema di test di sicurezza.

**Regola permanente**

`MODE=DEMO` deve sempre impedire qualsiasi `mt5.order_send()`.


## E76.41 - Position Sizing Mathematical Audit
- Confermata formula corretta basata su MT5 tick_size e tick_value.
- Rischio target: account_balance * MAX_RISK / 100.
- Il Core RiskPositionSize attuale usa solo stop_distance e non conosce le specifiche dello strumento.
- MT5 Broker possiede gia' le specifiche necessarie: tick_size, tick_value, contract_size, volume_min, volume_max, volume_step.
- Decisione: mantenere il Core broker-agnostic e implementare il calcolo volume reale nel layer MT5.
- Test E76.41 completato senza order_send, senza ordini e senza modifiche MT5.


## E76.41 - Position Sizing CLOSED
- Audit completato.
- Nessuna modifica al sizing applicata.
- Confermato che RiskPositionSize produce UNITS, non lotti MT5.
- Confermato che MT5Broker._to_volume() converte correttamente UNITS -> LOTS tramite trade_contract_size.
- GBPUSD 76213.55 units = 0.76 MT5 lots.
- EURUSD 100000 units = 1.00 MT5 lot.
- BTCUSD 0.10 units = 0.10 MT5 lots.
- Nessun order_send durante i test.
- E76.41 CHIUSO: nessuna correzione necessaria.


## E76.44 - Paper Trading End-to-End VERIFIED
- Test Tests.test_end_to_end superato.
- Pipeline verificata: Analysis -> Signal -> Risk -> Trade Builder -> Execution -> Paper Trading -> Position Controller -> Break Even -> Take Profit -> Close.
- PnL test verificato: +200.00.
- Nessun order_send.
- Nessun ordine MT5.
- Nessun LIVE.
- Nessuna modifica ai moduli necessaria.


## E76.45 - Paper Trading Lifecycle VERIFIED
- PaperTradingEngine inizializzato correttamente.
- Balance iniziale: 10000.00.
- Apertura BUY BTC-USD: entry 100000.00, size 0.10.
- Break Even attivato.
- Trailing Stop aggiornato a 100500.00.
- Take Profit raggiunto a 102000.00.
- Posizione chiusa correttamente.
- PnL finale: +200.00.
- Balance finale: 10200.00.
- Posizione rimossa dal Portfolio.
- Nessun order_send.
- Nessun ordine MT5.
- Nessun LIVE.
- E76.45 PAPER TRADING LIFECYCLE SUPERATO.

## E76.46 - Paper Decision Bridge Symbol Fix
- Individuato errore: run_once() utilizzava symbol=None come default.
- Correzione applicata: PaperDecisionBridge usa Config.settings.SYMBOL come default.
- SYMBOL configurato: BTC-USD.
- py_compile superato.
- Paper Decision Bridge run_once() verificato con dati reali BTC-USD.
- Analysis Engine: PASS.
- Signal Manager: PASS.
- Risk Gate: PASS.
- Trade Builder: PASS.
- Paper Position: PASS.
- Status: TRADE_OPENED.
- Nessun order_send.
- Nessun ordine MT5.
- Nessun LIVE.
- E76.46 SUPERATO.

## E76.47 - Paper Position Lifecycle Integration
- Verificata gestione posizione Paper gi� esistente.
- Posizione BUY BTC-USD aperta correttamente.
- Nuovo run_once() con posizione gi� presente: nessuna seconda posizione aperta.
- Price Update: PASS.
- Break Even: PASS.
- Trailing Stop: PASS.
- Take Profit: PASS.
- Position Close: PASS.
- PnL finale: +200.00.
- Balance finale: 10200.00.
- Posizione rimossa correttamente dal Portfolio.
- Nessun order_send.
- Nessun ordine MT5.
- Nessun LIVE.
- Git verificato pulito.
- E76.47 SUPERATO.

## E76.48 - Paper Autonomous Candle Guard
- Aggiunto last_processed_candle al PaperDecisionBridge.
- Implementato Candle Duplicate Guard.
- La stessa candela chiusa non viene rielaborata.
- Prima run reale BTC-USD: TRADE_OPENED.
- Seconda run sulla stessa candela: WAIT.
- Reason: Candle already processed.
- MT5 historical data: PASS.
- Paper Trading: PASS.
- Nessun order_send.
- Nessun ordine MT5.
- Nessun LIVE.
- E76.48 SUPERATO.

## E76.49 - Paper Autonomous Loop
- Implementato run_loop() nel PaperDecisionBridge.
- Loop continuo PAPER con run_once().
- Configurazione predefinita: BTC-USD / 1h / delay 30 secondi.
- Candle Duplicate Guard mantenuto.
- Gestione KeyboardInterrupt verificata.
- Gestione eccezioni verificata.
- Test E76.49.8: PASS.
- Nessun order_send.
- Nessun ordine MT5.
- Nessun LIVE.
- E76.49 SUPERATO.

## E76.50 - Paper Loop Position Management
- Audit Paper Loop: PASS.
- Paper Position Lifecycle: PASS.
- Position Open: PASS.
- Price Update: PASS.
- Break Even: PASS.
- Take Profit: PASS.
- Position Close: PASS.
- PnL finale: +200.00.
- Balance finale: 10200.00.
- Equity finale: 10200.00.
- Position state finale: False.
- Risk/Reward: 2.0.
- Nessun order_send.
- Nessun ordine MT5.
- Nessun LIVE.
- E76.50 SUPERATO.

## E76.51 - Paper Multi-Candle Continuity
- Verificato Candle Duplicate Guard.
- Stessa candela: correttamente bloccata.
- Nuova candela: correttamente consentita.
- Multi-Candle Continuity: PASS.
- Paper Engine: PASS.
- Position Controller: PASS.
- Nessun order_send.
- Nessun ordine MT5.
- Nessun LIVE.
- E76.51 SUPERATO.

## E76.54 - Paper Auto Take Profit
- Auto Take Profit: PASS.
- BUY BTC-USD 100000 -> 102000.
- PnL: +200.00.
- Balance finale: 10200.00.
- Position Close: PASS.
- Portfolio Removal: PASS.
- Nessun order_send.
- Nessun ordine MT5.
- Nessun LIVE.
- E76.54 SUPERATO.


## E76.55 - Paper Auto Stop Loss
- Auto Stop Loss: PASS.
- BUY BTC-USD 100000 -> 99000.
- PnL: -100.00.
- Balance finale: 9900.00.
- Position Close: PASS.
- Portfolio Removal: PASS.
- Nessun order_send.
- Nessun ordine MT5.
- Nessun LIVE.
- E76.55 SUPERATO.

## E76.59 - Paper Loop Live Price Management
- Paper Loop collegato al prezzo corrente MT5 tramite MT5Provider.get_price().
- update_price() collegato alla gestione della posizione PAPER.
- Prezzo corrente Bid/Ask midpoint utilizzato dal provider.
- E76.59.8: prezzo MT5 -> Paper Position: PASS.
- E76.59.8: STOP LOSS automatico: PASS.
- E76.59.9: TAKE PROFIT automatico: PASS.
- Paper balance/equity aggiornati correttamente.
- MT5 order_send: NON UTILIZZATO.
- LIVE: NON UTILIZZATO.


## E76.60 - Paper Market Price vs Decision Price
- Decision engine mantiene la valutazione sulla candela chiusa.
- Paper Loop utilizza MT5Provider.get_price() per il prezzo corrente.
- Gestione posizione PAPER separata dalla decisione di mercato.
- Prezzo corrente MT5 ottenuto tramite Bid/Ask midpoint.
- SL/TP/Break Even/Trailing ricevono il prezzo corrente.
- E76.60 audit: PASS.
- MT5 order_send: NON UTILIZZATO.
- LIVE: NON UTILIZZATO.


## E76.62 - Paper Autonomous Position Cycle
- MT5 current price -> Paper Position: PASS
- Paper update_price(): PASS
- Automatic STOP LOSS: PASS
- Position auto-close: PASS
- Balance update: PASS
- Equity update: PASS
- Real MT5 price used: PASS
- MT5 order_send: NON UTILIZZATO
- LIVE: NON UTILIZZATO


## E76.63 - Paper Price Failure Safety
- MT5 price unavailable handling: PASS
- Paper position preserved when price unavailable: PASS
- Balance preserved: PASS (10000.0)
- Equity preserved: PASS (10000.0)
- No crash on missing price: PASS
- MT5 order_send: NON UTILIZZATO
- LIVE: NON UTILIZZATO


## E76.65 - Paper Closed Position Re-Entry
- First BUY position: PASS
- TAKE PROFIT close: PASS
- Position removal: PASS
- Balance update: PASS (10200.0)
- Re-entry after closed position: PASS
- Second SELL position: PASS
- Duplicate entry protection preserved: PASS
- MT5 order_send: NON UTILIZZATO
- LIVE: NON UTILIZZATO


## E76.66 - Paper Close to Re-Entry Cycle
- BUY position open: PASS
- TAKE PROFIT automatic close: PASS
- Position removal after close: PASS
- Balance update: PASS (10200.0)
- SELL re-entry after close: PASS
- New position active: PASS
- Final equity: PASS (10200.0)
- Paper close -> re-entry cycle: PASS
- MT5 order_send: NON UTILIZZATO
- LIVE: NON UTILIZZATO


## E76.63 - Paper Price Failure Safety
- MT5 price unavailable handling: PASS
- Paper position preserved when price unavailable: PASS
- Balance preserved: PASS (10000.0)
- Equity preserved: PASS (10000.0)
- No crash on missing price: PASS
- MT5 order_send: NON UTILIZZATO
- LIVE: NON UTILIZZATO


## E76.67 - Paper Break Even and Trailing Stop
- Break Even BUY: PASS
- Break Even activation: PASS
- BUY stop moved to entry: PASS
- BUY Trailing Stop: PASS
- Trailing stop moved from 100000.0 to 101000.0: PASS
- Position remained OPEN: PASS
- MT5 order_send: NON UTILIZZATO
- LIVE: NON UTILIZZATO


## E76.68 - Paper SELL Break Even and Trailing Stop
- SELL Break Even: PASS
- SELL Break Even activation: PASS
- SELL stop moved to entry: PASS
- SELL Trailing Stop: PASS
- SELL trailing stop moved to 99000.0: PASS
- Position remained OPEN: PASS
- Equity updated correctly: PASS (10200.0)
- MT5 order_send: NON UTILIZZATO
- LIVE: NON UTILIZZATO


## E76.69 - Paper Trailing Stop Exit
- BUY Break Even: PASS
- BUY Trailing Stop activation: PASS
- Trailing Stop reversal detection: PASS
- Automatic STOP LOSS close: PASS
- Position auto-close: PASS
- Position removed from portfolio: PASS
- Balance after close: PASS (10100.0)
- Equity after close: PASS (10100.0)
- MT5 order_send: NON UTILIZZATO
- LIVE: NON UTILIZZATO


## E76.70 - Paper Trading Database Integration
- PaperTradingEngine reso compatibile con DatabaseManager tramite dependency injection.
- Implementato collegamento del Paper Trading al database dedicato phoenix_paper.db.
- Verificata chiusura Paper con TAKE PROFIT.
- Verificato salvataggio reale del trade nella tabella 	rades.
- Test E76.70.7: 1 trade registrato correttamente.
- Record verificato: BTC-USD / BUY / entry 100000 / exit 102000 / PnL +200 / CLOSED / TAKE PROFIT.
- Nessun ORDER_SEND.
- Nessun ordine MT5.
- Nessun LIVE.


## E76.70.8 - Paper Decision Bridge Database E2E

- PaperDecisionBridge collegato a `DatabaseManager("phoenix_paper.db")`.
- PaperTradingEngine riceve il database tramite dependency injection.
- Test E2E eseguito con apertura BUY e chiusura TAKE PROFIT.
- Verificata persistenza reale del trade nella tabella `trades`.
- Record verificato: BTC-USD / BUY / entry 100000 / exit 102000 / size 0.1 / PnL +200 / CLOSED / TAKE PROFIT.
- Nessun `ORDER_SEND`.
- Nessun ordine MT5.
- Nessun trading LIVE.
- RISULTATO: PASS.


## E76.71 - Paper Trading Full E2E Validation

- Audit iniziale del PaperDecisionBridge completato con esito PASS.
- Verificato collegamento `PaperDecisionBridge -> PaperTradingEngine -> phoenix_paper.db`.
- Verificato ciclo completo: OPEN -> MONITOR -> BREAK EVEN / TRAILING -> TAKE PROFIT -> CLOSE -> BALANCE -> DATABASE.
- Saldo iniziale: 10000.0.
- Saldo finale: 10200.0.
- PnL test: +200.0.
- Persistenza database verificata.
- `phoenix_paper.db` correttamente escluso da Git tramite `.gitignore`.
- Nessun `ORDER_SEND`.
- Nessun ordine MT5.
- Nessun trading LIVE.
- RISULTATO: PASS.


## E76.72 - MT5 DEMO Hard Safety Gate Validation

- Implementato/verificato Hard Safety Gate Phoenix sul percorso di apertura MT5.
- Implementato/verificato Hard Safety Gate Phoenix sul percorso di chiusura MT5.
- Con MODE=DEMO, gli ordini MT5 vengono bloccati prima di order_send().
- Test apertura MT5: PASS.
- Test chiusura MT5: PASS.
- executed=False.
- dry_run=True.
- Nessun ORDER_SEND.
- Nessun ordine MT5.
- Nessun trading LIVE.
- RISULTATO: PASS.


## E76.73 - Active Test Suite Stabilization

- Aggiunto pytest.ini nella root del progetto.
- Esclusa la directory Archive/ dalla raccolta automatica di pytest.
- Aggiornato Tests/test_analysis.py alle firme correnti di Risk Manager e Phoenix Brain.
- Test Analysis: 3/3 PASS.
- Suite attiva completa: 91/91 PASS.
- Risultato finale: 91 passed, 0 failed.
- Nessuna modifica al codice di produzione.
- Hard Safety Gate MT5 invariato e attivo.
- Nessun ordine MT5 inviato.
- Nessun trading LIVE.

- RISULTATO: PASS.

## E76.74 - TRAILING STOP EXIT CLASSIFICATION FIX

- Corretto `Core/exit_manager.py` per classificare correttamente le uscite generate da Trailing Stop.
- Il controllo del Trailing Stop ora utilizza lo snapshot `evaluated_trailing_stop` prima della valutazione generica dello Stop Loss.
- Applicata la correzione sia al lato BUY sia al lato SELL.
- Preservata la logica esistente di Break Even e Stop Loss.
- Aggiunto test di regressione per la classificazione `TRAILING STOP` BUY.
- Verifica manuale della classificazione `TRAILING STOP` SELL: PASS.
- Exit Manager: 18/18 PASS.
- Suite attiva completa: 92/92 PASS.
- 0 failed.
- PHOENIX DEMO SAFETY GATE: ACTIVE.
- ORDER_SEND: NO.
- MT5 ORDER: NO.
- LIVE: NO.

- RISULTATO: PASS.

## E76.75 - H4 TIMEFRAME CONSOLIDATION AND AUTONOMOUS MARKET SELECTION

- Consolidato il timeframe operativo H4 nei flussi interessati.
- Consolidata la selezione autonoma dello strumento di mercato.
- Verificata la compatibilità del flusso multi-market con la logica autonoma.
- Preservata la modalità DEMO e la protezione contro ordini LIVE non autorizzati.
- Suite attiva: PASS.
- Nessun ordine LIVE eseguito.

- RISULTATO: PASS.

## E76.76 - PHOENIXAI V3.21 MT5 NATIVE SOURCE

- Aggiunta al progetto la sorgente nativa MT5 `PhoenixAI_v3_21.mq5`.
- Versione EA: 3.21.
- Verificata la struttura nativa di esecuzione MT5.
- Verificata la gestione BUY/SELL, SL/TP, Break Even e Trailing Stop.
- Verificata la gestione del rischio, del margine e dei limiti operativi.
- Sorgente compilata in MetaEditor: 0 errori, 0 warning.
- Nessun ordine LIVE eseguito.

- RISULTATO: PASS.

## E76.77 - MT5 ORDERCHECK VALIDATION FIX

- Identificato un errore nella validazione del risultato di `OrderCheck()`.
- La logica precedente richiedeva erroneamente `TRADE_RETCODE_DONE`.
- Corretta la verifica: `OrderCheck()` viene considerato riuscito quando `check.retcode == 0`.
- `PhoenixAI_v3_21.mq5` ricompilato in MetaEditor: 0 errori, 0 warning.
- Sorgente corretto sincronizzato anche nella directory nativa MT5.
- Strategy Tester EURUSD H4, real ticks, 01/01/2026–10/09/2026: esecuzione ordini verificata.
- Aperture BUY/SELL verificate.
- Stop Loss e Take Profit verificati.
- Break Even verificato.
- Trailing Stop verificato.
- Chiusure automatiche tramite Stop Loss / Take Profit verificate.
- Chiusura per fine test distinta correttamente dalle chiusure autonome dell'EA.
- Strategy Tester: 215 operazioni di trading / 430 deal.
- Risultato tecnico del ciclo operativo: PASS.
- Il risultato economico negativo del test non viene considerato un malfunzionamento tecnico.
- Nessun ordine su conto LIVE.
- Test MT5 eseguito in ambiente Demo/Tester.

- RISULTATO: PASS.

## E76.78 - HIGHER TIMEFRAME ORDERING VALIDATION

**RESULT:** PASS

**Validated:**
- Aggiunto controllo di validit� dell'ordine dei timeframe nel native EA PhoenixAI v3.21.
- PeriodSeconds() utilizzato per verificare che il Higher Timeframe sia realmente superiore al Main Timeframe.
- Configurazione non valida H4 + H1 correttamente rifiutata.
- Configurazione H4 + D1 correttamente accettata.
- MetaEditor: 0 errori, 0 warning.
- Nessun ordine LIVE eseguito.

**Conclusion:**

Il controllo semantico del Higher Timeframe � stato aggiunto e validato.
PhoenixAI non accetta pi� una configurazione nella quale il timeframe dichiarato come superiore � uguale o inferiore al Main Timeframe.

## E76.79 - SET HIGHER TIMEFRAME TO D1

**RESULT:** PASS

**Validated:**
- Higher Timeframe predefinito del native EA PhoenixAI v3.21 impostato da H1 a D1.
- Main Timeframe operativo: H4.
- Higher Timeframe operativo: D1.
- Higher Timeframe Confirmation: ON.
- Higher TF Weight: 10.
- EA avviato correttamente su EURUSD H4.
- Decision Engine operativo con conferma D1.
- Trading mantenuto disattivato durante la validazione.
- Nessun ordine reale inviato.

**Conclusion:**

La configurazione nativa PhoenixAI v3.21 � ora coerente per il flusso H4 -> D1 e il controllo Higher Timeframe risulta operativo.


## E71.1 - Consolidamento Backtest Engine
- Rimossa la duplicazione accidentale dei metodi run_backtest() e get_results() in Core/backtest_engine.py.
- Mantenuta una sola implementazione dei due metodi.
- Test di regressione: python -m pytest .\Tests\test_backtest.py -q -> 1 passed.
- Compilazione Python: PASS.

## E71.2 - Smart Money Swing Confirmation
- Test di conferma temporale degli swing: PASS.
- Test combinati backtest, analysis e Smart Money: 5 passed.

## E71.3 - PhoenixAI v3.21
- Corretta etichetta interna del Decision Engine.
- Compilazione MetaEditor: 0 errors, 0 warnings.
- Versione v3.21 verificata nel Journal MT5.

## E71.4 - MT5 DEMO Autonomous Trading
- PepperstoneUK-Demo, EURUSD H4, conferma D1.
- Ordine SELL automatico eseguito con SL e TP.
- OrderCheck, OrderSend e Trade Transaction: PASS.
- Monitoraggio posizione e chiusura osservati.
- Nessuna operazione LIVE.
- Validazione iniziale DEMO: PASS.
## E71.5 - Phoenix Brain Parameter Centralization
- Centralizzati in Config/settings.py i pesi del Phoenix Brain.
- Centralizzate le soglie di decisione, conflitto e confidence.
- Integrati i parametri in Core/phoenix_brain.py e Core/phoenix_brain_logic.py.
- Aggiunto Tests/test_phoenix_parameters.py.
- Test comportamentale Phoenix Brain: PASS.
- Suite di regressione: 21 passed.
- py_compile: PASS.
- git diff --check: PASS.
- Nessuna modifica al percorso LIVE.

## V10.4.9 - END DAY CHECKPOINT - 2026-11-29

Branch: fix/mt5-sync-safety-20261031
HEAD: 50f14fb

COMPLETED OFFLINE:
- Internal per-trade risk cap.
- Day-start balance consistency.
- Monetary risk contract: 34 tests PASS.
- Paper monetary sizing: 20 tests PASS.
- FTMO and Phoenix news policy: 153 tests PASS.
- Phoenix news window: 15 minutes before and after.
- FTMO assessment integration: 25 tests PASS.
- Monetary close assessment implemented.
- Economic Model original preserved.

PENDING:
- Monetary close functional validation.
- PSReadLine interrupted test creation or execution.
- Verify monetary close test file before continuing.
- Operational Paper Trading integration.
- Persistent accounting integration.
- Full offline regression.
- Final Git checkpoint and secure GitHub push.

BACKUP:
C:\PhoenixAI_SafeBackups\V10.4.9_END_DAY_20261129_231414_752

548 files verified.

NEXT CHECKPOINT:
V10.4.9 MONETARY CLOSE VALIDATION.

RELEASE AUTHORIZED: FALSE
LIVE AUTHORIZED: FALSE
AUTOMATIC TRADING AUTHORIZED: FALSE



---

## V10.4.9 - CHECKPOINT E.6.5 - 2026-11-30

### Added

- Verified monetary risk and settlement assessments.
- Persistent FTMO Paper Trading integration.
- Persistent daily rollover reconciliation.
- Unique paper position identity.
- SQLite V4 atomic paper lifecycle.
- SQLite V5 dynamic protection history.
- Persistent break-even and trailing stop.
- Account and position restart recovery.
- Monetary settlement and portfolio reconciliation.
- Persistent Paper Decision Bridge interfaces.
- Account identity isolation.
- Legacy execution path guards.
- Dedicated persistent lifecycle and Bridge tests.

### Validation

- E.6.3 targeted regression: 169 passed.
- E.6.5 Bridge interface tests: 16 passed.
- Intermediate backup: 538 files verified by SHA256.

### Pending

- End-to-end persistent Bridge validation.
- Autonomous offline decision cycle integration.
- Full offline regression.
- Final documentation and backup.
- Authorized local Git checkpoint.

No MT5 trading activation.
No Git commit or push performed.
RELEASE AUTHORIZED: FALSE.

## V10.4.9 - FINAL OFFLINE VALIDATION - 2026-11-30

- Full offline regression: 2191 passed, zero failures.
- Duration: 672.34 seconds.
- Pytest exit code: 0.
- Bridge end-to-end lifecycle: 6/6 passed.
- Integrated daily rollover: 4/4 passed.
- MT5 connection and demo safety gate tests excluded.
- MODE: DEMO.
- MT5_DEMO_TRADING_ENABLED: False.
- RELEASE AUTHORIZED: FALSE.
- Regression report file verified: YES.

### Changes since E.6.5

- Added Tests/test_paper_bridge_end_to_end.py.
- Added six persistent Bridge lifecycle scenarios.
- Added four integrated daily rollover scenarios.
- Completed full offline regression.
- No production source changes after checkpoint 1a40b6f.
- Existing official roadmap and historical records preserved.
- Final backup and local Git checkpoint pending.


## V10.5 - END DAY B.3.1 - 2026-11-30

- V10.4.9 final local commit: df71ba4.
- Previous offline regression: 2191 passed.
- V10.5 Quantitative Strategy Validation approved.
- A.1-A.3 architecture and dependency analysis completed.
- B.1 backtest history replacement isolation implemented.
- B.2 separate monetary net_metrics implemented.
- B.1/B.2 syntax and diff checks passed.
- Functional regression for V10.5 remains pending.
- B.3.1 sizing dependencies identified.
- Next checkpoint: B.3.2 sizing source analysis.
- Inspect risk_position_size.py, risk_manager.py,
  trade_builder.py and analysis_engine.py.
- Reuse Economic Model V1 and existing monetary risk sizing.
- Integrate net capital without mixing monetary and legacy units.
- Initial capital currency must be explicitly verified.
- Closed-trade drawdown is not intratrade equity drawdown.
- OOS policy, historical costs and promotion gates remain open.
- No MT5 connection or order authorized.
- LIVE and automatic DEMO remain unauthorized.
- Release authorized: FALSE.
- V10.5 functional validation: PENDING.


## V10.5 - CHECKPOINT F.5.5 - 2026-11-30

Official project: C:/ProjectPhoenixAI
Branch: fix/mt5-sync-safety-20261031
Base commit: df71ba4 (V10.4.9 FINAL).

### Completed offline development

- A: architecture and dependency analysis.
- B: quantitative backtest, monetary position sizing,
  net capital compounding and separate net metrics.
- C: independent economic ledger reconciliation,
  quantitative integrity gate and promotion blocking.
- D: chronological IS/OOS separation, warmup,
  frozen strategy parameters and OOS evaluation.
- E: walk-forward windows, capital continuity,
  aggregate metrics and robustness measurements.
- F.1-F.4: parameter dependency analysis and
  isolated Phoenix Brain research worker.
- F.5.1-F.5.5: permanent worker tests, Analysis
  Engine initialization, research session and
  walk-forward research integration implemented.

### Verification

- Previous V10.4.9 full regression: 2191 passed.
- Current targeted regression: 118 passed in 4.91s.
- F.5.4 real Analysis Engine preliminary session:
  missing monetary inputs rejected, zero closed trades.
- F.5.5 direct execution blocked.
- F.5.5 syntax and diff checks passed.
- F.5.5 backup verified:
  C:/PhoenixAI_SafeBackups/V105_F55_20261130_224647_814578

### Roadmap alignment

- Official phase 2: quantitative validation in progress.
- Official phase 3: platform integration incomplete.
- Official phase 4: controlled learning incomplete.
- Official phase 5: final release pending.
- V10.5: 5 of 7 functional work packages completed
  at offline scope (71.4 percent by package count).
- No project-wide completion percentage asserted.

### Remaining limitations and gates

- Validate integrated real Analysis Engine walk-forward.
- Implement supported isolated session launch interface.
- Verify effective parameter application.
- Resolve fixed indicator and ATR parameter bindings.
- Preserve daily risk continuity across windows.
- Validate overnight equity, intratrade drawdown
  and realistic historical execution assumptions.
- Obtain authoritative historical monetary evidence.
- Approve OOS policy and economic acceptance criteria.
- Verify Learning Engine integration and promotion gate.
- Execute full V10.5 offline regression.
- Complete operational MT5 and FTMO validation.
- Complete autonomous persistent paper decision cycle.
- Complete dashboard state and risk integration.
- Complete operational recovery and release rollback.
- Resolve credential and GitHub push safety gates.

### Safety and consolidation

- MODE: DEMO.
- MT5_DEMO_TRADING_ENABLED: False.
- STRATEGY_VALIDATION_POLICY: None.
- No MT5 connection or order authorized.
- Execution and promotion authorization: FALSE.
- Release authorization: FALSE.
- V10.5 final validation: PENDING.
- Development paused for checkpoint consolidation.
- Next development checkpoint: V10.5.F.5.6.
- Full checkpoint backup and local commit pending.
- Preserve existing roadmap and single Phoenix Brain.
- Institutional, quantitative and predictive research
  remains within the existing project architecture.
- Binance remains initially read-only.

## V10.5 - CHECKPOINT F.5.7.A - 2026-11-30

- Previous local checkpoint: 03f3329.
- Isolated Analysis Engine implemented using spawn.
- Phoenix Brain parameters isolated from parent settings.
- Walk-forward worker lifecycle integrated.
- Existing Phoenix Brain and Backtest Engine reused.
- Isolated Analysis Engine tests: 7 passed.
- Integrated fail-closed Walk-forward: PASS.
- Latest targeted suite: 8 passed in 6.36 seconds.
- Worker cleanup: PASS.
- Missing monetary evidence correctly blocks validation.
- Previous V10.5 targeted suite: 118 passed.
- Full V10.5 regression remains pending.
- Positive multi-window economic validation remains pending.
- Worker timeout and failure handling require further validation.
- No strategy promotion authorized.
- Preserve the official roadmap and existing architecture.
- V10.5 macro phases A-E completed at functional offline scope.
- Phase F in progress; phase G pending.
- Next checkpoint: F.5.7.B positive integrated Walk-forward.
- MODE: DEMO.
- Automatic DEMO and LIVE trading remain unauthorized.
- GitHub push remains blocked pending credential verification.
- RELEASE AUTHORIZED: FALSE.

## V10.5 - F.5.7.B / F.5.8 / G.1 FINAL / G.2 - 2026-12-01

- Added positive synthetic three-window isolated walk-forward validation,
  covering selection boundaries, capital carry-forward and economic checks.
- Hardened IPC timeout and cleanup reporting. Residual IPC threads and
  connections are retained and reported; affected analysis instances cannot
  be reused. Processes surviving kill are retained and reported.
- F.5.8 targeted suite: 19 passed in 10.73 seconds.
- G.1 offline regression: 2306 passed, 0 failed, 0 skipped, 0 pytest
  warnings; 620.61 seconds; EXIT_CODE=0.
- Regression excluded the MT5 connection and demo safety-gate test modules.
  No MT5 connection or trading activation took place.
- HEAD remained `5a17d7566ce42caea7c931e55867ca35d95aea1e`; source hashes
  were unchanged across the regression. Report:
  `C:\PhoenixAI_SafeBackups\V105_G1_FINAL_20261201_203741.txt`.
- Remaining work includes monetary evidence/OOS criteria, Learning Engine
  integration, operational MT5/FTMO, paper-cycle, dashboard/risk,
  recovery/rollback and credential/push gates.
- Offline regression does not imply scientific validation or operational
  authorization. MODE=DEMO; MT5_DEMO_TRADING_ENABLED=False;
  STRATEGY_VALIDATION_POLICY=None.
- Execution authorization: FALSE. Promotion authorization: FALSE.
- RELEASE AUTHORIZED: FALSE.
