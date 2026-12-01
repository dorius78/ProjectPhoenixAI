# PROJECT PHOENIX AI — TEST REGISTRY

## ULTIMA VERIFICA — 20/11/2026

- Economic Model V1 isolato: `Tests/test_economic_model.py` → **24 passed in 0.51s**. Suite sicura `Tests` escludendo esplicitamente `Tests/test_mt5_connection.py` e `Tests/test_demo_safety_gate.py`: **387 passed, 3 warning Pandas in 61.01s**, nessuno skip. Nessuna connessione MT5 o ordine.
- Il test dell’economic model usa solo fixture sintetiche. Il componente non è integrato con backtest, execution o portfolio; non dimostra condizioni/costi reali TenTrade.
- Suite completa rieseguita sul worktree corrente nel venv lock indipendente Windows/Python 3.14.6: **365 passed, 3 warning Pandas in 72.50s**, nessuno skip. I warning provengono dallo smoke Streamlit.
- Test mirati close MT5 fail-closed, idempotenza DB, backtest, Core, selezione multi-mercato e validatore: **54 passed in 24.14s**. Sono inclusi nella suite completa.
- Test mirati analytics/backtest/dashboard/report: **21 passed, 3 warning in 41.28s**. I campi economici del backtest restano non disponibili (`None`) finché costi, unità e conversioni non sono verificati; le misure lorde sono separate con suffisso `before_costs`.
- Test provider MT5 aggiornati: **18 passed in 2.43s**. Il test copre anche lo snapshot corrente `symbol_info` in `DataFrame.attrs`, marcato `historical_terms_verified=False`.
- Bundle candidato corrente `.release_artifacts/phoenix-ai-0.0.1-candidate-sequential-scope-20261120.zip`: 128 file; SHA-256 `e50e0577928f59809ed1174358e97fee3fe716b67d561e71df6c278d38884b2c`. Manifest e hash verificati; esclusi segreti e stato locale; smoke sull'archivio esatto: HTTP 200 e CTRL+BREAK/exit 0.
- `compileall` mirato e `git diff --check`: PASS; restano warning Git di conversione LF/CRLF. Gate `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, EA `InpEnableTrading=false`; nessuna connessione MT5 né ordini in questa verifica.

## Verifica precedente — 19/11/2026

- Suite completa: **349 passed, 3 warning Pandas in 51.79s**, nessuno skip, con venv indipendente Windows/Python 3.14.6. Il test del launcher Windows è passato nella suite ripetuta e in esecuzione isolata dopo un timeout intermittente nella prima esecuzione completa.
- Test demo entrypoint e gate: **3 passed in 1.40s**. L'import dello script read-only non connette MT5; il gate chiuso blocca le API d'ordine.
- Test MT5 provider: **14 passed in 1.23s**. Lo spread storico in punti viene conservato, valori invalidi sono rifiutati e gli intervalli UTC passano a `copy_rates_range`; la verifica runtime dello storico è limitata dal timeout IPC.
- Test bundle rilascio: **5 passed in 3.23s**. Verificati allowlist/esclusioni, manifest SHA-256, gates DEMO/Python/EA, riproducibilità, rifiuto overwrite, archivio estratto, dashboard HTTP 200 e arresto pulito su fixture sintetiche.
- Bundle candidato 0.0.1: 128 file; SHA-256 `9ba4b30b1ca27a301252aa490850508717e120ce0cc5efdf7b0bf87cd1815295`; nessun dato operativo incluso.
- I warning restano deprecazioni Pandas nello smoke Streamlit. `git diff --check` PASS. Nessuna connessione MT5 o invio di ordini in questa verifica.

## PERSISTENZA LEARNING VERSIONATA — 19/11/2026

- `Tests/test_learning_engine_persistence.py` copre restore dopo riavvio con policy identica, rifiuto restore su policy diversa, rollback append-only, policy assente, serializzazione non finita, migrazione di tabella preesistente e rifiuto snapshot policy alterato.
- Test learning/Core mirati: **19 passed in 17.57s**. Suite completa: **330 passed, 3 warning Pandas in 53.44s** nel venv indipendente Python 3.14.6.
- L’integrazione Core abilita il database learning solo quando `STRATEGY_VALIDATION_POLICY` è configurata; il default `None` mantiene la promozione bloccata. Test su SQLite temporanei, nessun DB operativo modificato e nessun ordine MT5.

## SIZING MT5 IN VALUTA CONTO E PROVA DEMO — 19/11/2026

- `Tests/test_mt5_risk_gate.py` copre sizing da `order_calc_profit` per lotto, budget `MAX_RISK`, arrotondamento per difetto, lotto minimo sopra budget e stime broker mancanti/non finite/non negative.
- Test mirati sizing + allowlist: **32 passed in 0.38s**. Suite completa dopo la correzione: **322 passed, 3 warning Pandas in 20.34s** nel venv indipendente Python 3.14.6. `pip check`, compilazione dei moduli modificati e `git diff --check`: PASS.
- Prova DEMO autorizzata il 19/11: scelta autonoma USDJPY BUY, esecuzione MT5 confermata a 0,54 lotti, rischio stimato 104,48 contro il limite 104,71. Dopo alcuni cicli di gestione, il processo con gate temporaneo `True` è stato arrestato; la posizione è stata sincronizzata in un nuovo monitor avviato col gate predefinito `False`, che non può inviare ordini. Il file settings resta `False`; EA disabilitato.

## SUITE PORTABILE SENZA CREDENZIALI — 18/11/2026

- `Tests/test_demo_safety_gate.py` è stato convertito da script top-level a test pytest con `MT5Broker` finto; la raccolta non costruisce più un bridge reale né richiede `Config/mt5_credentials.py`.
- Suite completa nel worktree: **314 passed, 3 warning Pandas in 17.50s**. Suite completa nel bundle estratto privo di credenziali: **314 passed, 3 warning Pandas in 21.56s**.
- Nota correttiva: prima di questa modifica uno script manuale eseguito durante la raccolta importava il modulo credenziali in memoria; i valori non furono stampati e nessuna connessione/ordine fu eseguito. Il test ora passa in un ambiente dove il file non è presente.

## Esposizione runtime in valuta conto — 18/11/2026

- `Tests/test_runtime_position_snapshot.py`, `Tests/test_mt5_risk_gate.py`, `Tests/test_dashboard_data_service.py`, `Tests/test_dashboard_app_smoke.py`: **33 passed, 3 warning Pandas in 13.12s**.
- Suite completa: **314 passed, 3 warning Pandas in 17.50s**, senza skip.
- Copertura aggiunta: aggregazione di esposizione stimata solo per valuta conto omogenea e finita; dato infinito inserito direttamente nel DB viene rifiutato (N/D); AppTest verifica la metrica lordo/netto e l’etichetta di stima. Test offline con mock e DB temporanei; nessuna connessione o ordine MT5.

## COMPATIBILITÀ MIGRAZIONE PER ROLLBACK — 18/11/2026

- `Tests/test_database_idempotency.py` copre INSERT con la lista di colonne pre-V8 e `SELECT *` dopo l’aggiunta di `trade_id`; prefisso e posizioni dei campi storici restano invariati. Test DB/backup/restore mirati: **9 passed in 3.64s**.
- Probe manuale su DB temporaneo con `DatabaseManager` da `git show HEAD`: apertura schema V8, lettura record, insert legacy con `trade_id=NULL`, riapertura corrente e `integrity_check=ok` — PASS.
- Questa copertura verifica il contratto SQLite, non il rollback end-to-end di una precedente release.

## INSTALLAZIONE PULITA — 17/11/2026

- Venv da `requirements-test.txt`: installazione riuscita; `pip check` PASS; suite completa **284 passed, 1 skipped in 10.86s**. Lo skip è l’AppTest opzionale perché Streamlit non è nel profilo test.
- Venv separato da `requirements-dashboard.txt`: installazione riuscita; `pip check` PASS; import Pandas 3.1.0, Streamlit 1.66.1, ReportPDF e servizi dashboard PASS.
- I profili sono verificati separatamente; il profilo test e quello dashboard fissano versioni diverse di Pandas.
- Profilo unificato candidato release: `requirements-release.txt` combina core, dashboard e MT5; il profilo `requirements-test.txt` lo include e aggiunge pytest. Venv nuovo installato dal manifesto test: `pip check` PASS; suite `Tests` **285 passed, 2 warning Pandas in 12.97s**, senza skip.
- Riesecuzione completa nel venv candidato `.venv_release_candidate_20261117` il 17/11/2026: **285 passed, 2 warning Pandas in 62.30s**, senza skip (`--basetemp=.pytest-release-candidate-20261117 -p no:cacheprovider`).
- Report contestuali: test mirati **8 passed in 0.37s**; suite completa dopo il passaggio dei metadati da `PerformanceAnalytics`: **288 passed, 2 warning Pandas in 9.27s**.
- QA PDF A4 su fixture sintetica: Poppler renderizzato e revisione visiva senza tagli/sovrapposizioni; test mirati **17 passed in 1.40s**; suite completa **288 passed, 2 warning Pandas in 9.88s**.
- Regressione paginazione PDF: test mirato `test_report_pdf.py` **5 passed**; fixture di 3 pagine rivista visivamente dopo aver impedito la divisione dei gruppi wrapped; suite completa **289 passed, 2 warning Pandas in 13.49s**.
- Export PDF dashboard: fixture DB genera byte `%PDF` e conserva il contesto dell’archivio; LIVE/DEMO/mismatch bloccati. Test servizio e AppTest **6 passed, 2 warning in 4.38s**; suite completa aggiornata **294 passed, 2 warning Pandas in 8.86s**.
- Backup/restore integration: copia ripristinata sotto directory `clean-install/data`, letta dalla dashboard read-only; metriche e integrità verificate. Test mirati DB/restore/dashboard **13 passed in 3.54s**.
- Suite completa dopo l’integrazione restore: **295 passed, 2 warning Pandas in 10.58s**, senza skip.

## DATI MT5 DEMO — SOLA LETTURA — 18/11/2026

- `MT5Provider`: server e tipo conto DEMO verificati con gate trading `False`; saldo/login/password non letti né stampati.
- Primo campione H4 (5 giorni): EURUSD, GBPUSD, USDJPY e XAUUSD avevano 30 barre e tick fresco; BTCUSD era stale (~21 h 45 min) e restituito come non disponibile.
- Dopo verifica del timestamp grezzo e aggiornamento feed, ripetizione completa: tutti e cinque i simboli hanno 30 barre H4 valide fino al 18/11 06:00 UTC, 10 barre D1 fino al 17/11 22:00 UTC e tick disponibile. Nessun ordine inviato.

## CHECKPOINT PROVIDER MT5 — 17/11/2026

- `Tests/test_mt5_market_data_provider.py`: **10 passed in 1.21s**; include timestamp UTC fresco, interpretazione server fresca, tick stale e quote incrociate.
- Suite `Tests` in `.venv_dashboard` dopo correzioni dashboard/provider/equity: **285 passed, 2 warning Pandas in 13.84s**.
- Suite `Tests` in `.venv_release_check_20261105`: **284 passed, 1 skipped in 8.83s**.
- Verifiche eseguite con mock/local fixtures: nessuna connessione MT5 e nessun ordine.

## QA VISUALE DASHBOARD — 17/11/2026

- Browser locale su fixture SQLite isolate: BACKTEST e PAPER, runtime DEMO e avviso gate ordini disabilitato, storico operazioni e ricerca verificati visivamente.
- Rilevato filename troncato nella metrica “Archivio”; la UI ora mostra il profilo BACKTEST/PAPER e conserva il filename nella riga di contesto.
- La curva equity include il capitale iniziale per dare due punti anche con un solo trade; con archivio vuoto il grafico resta assente.
- Test servizio dati dashboard: **9 passed in 0.98s**; AppTest smoke: **1 passed, 2 warning Pandas in 4.18s**. Server e fixture locali fermati/rimossi dopo il controllo.

## TEST SUPERATI

| Test | Stato |
|---|---|
| E76 MT5 DEMO / DRY RUN | PASS |
| E76.2 Tick Freshness Guard | PASS |
| E76.5 Market Closed | PASS |
| E76.34 Autonomous MT5 Failover | PASS |
| E76.34.4 Opportunity Selection | PASS |
| E76.35 BTCUSD Guard Diagnostic | PASS |
| E76.36 MT5 validation | PASS |

## TEST DI SICUREZZA

| Test | Stato |
|---|---|
| DEMO blocks MT5 order | PASS (suite 02/11/2026) |
| DEMO blocks MT5 close | PASS (suite 02/11/2026) |
| MT5 execution requires DEMO plus explicit flag | PASS (mock, 38 targeted tests) |
| Regression suite (checkpoint 02/11/2026) | 246 passed, 1 skipped in 5.73s; raccolta completa, incluso lo script MT5 manuale non invocato da pytest |
| Report PDF structure / multipage / metadata | PASS — 4 test mirati |
| StrategyValidator criteria fail-closed | PASS — 6 test mirati |
| Dashboard data read-only / no LIVE mode | PASS — 6 test mirati |

## CHECKPOINT DASHBOARD — 05/11/2026

- Equity/drawdown e periodo ordinati per chiusura cronologica, ID stabile come spareggio.
- Test dashboard mirati: **9 passed, 1 skipped in 4.63s**.
- Test PDF/ReportService e propagazione metadati: **5 passed in 0.26s**.
- Test DB backup/restore e idempotenza: **6 passed in 3.21s**; `pip check` core e dashboard: PASS.
- Suite completa `Tests`: **248 passed, 1 skipped in 4.98s**.
- `compileall` mirato e `git diff --check`: PASS.
- Configurazione verificata `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`; nessuna connessione MT5 o ordine.

## CHECKPOINT MT5 DEMO — 05/11/2026

- Test mirati MT5/provider/chiusure/rischio/allowlist: **47 passed in 32.33s**.
- Suite completa `Tests`: **274 passed, 2 warning Pandas in 21.56s**; `--basetemp` nel workspace necessario per il limite di permessi su `%TEMP%`.
- Prova operativa: conto DEMO `TenTrade-Server`, permessi account e terminale attivi, EA disabilitato. Phoenix ha selezionato GBPUSD, poi ha rifiutato barre H4 future; processo fermato dopo tre cicli senza ordini. Verifica successiva: 0 posizioni, 0 ordini pendenti, 0 ordini negli ultimi 5 minuti. Questo è un esito bloccato dalla freschezza dati, non un test di esecuzione ordine passato.
- Gate salvato ancora `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`; l’abilitazione Python della prova era limitata al processo in memoria.

## CONVERSIONE ORARIO MT5 E PROVA DEMO — 05/11/2026

- Conversione da orario server `Europe/Nicosia` a UTC, incluse regole DST e rifiuto di orari ambigui/non validi; controllo del tick corrente prima di restituire lo storico.
- Test mirati provider/core: **13 passed**. Suite completa `Tests`: **275 passed, 2 warning Pandas in 20.80s**.
- Prova DEMO in corso: ordine BUY XAUUSD **0.02 lotti** confermato dal log; il processo sta monitorando la posizione. Gate su file ancora disabilitato, override limitato al processo DEMO.

## CHECKPOINT MAPPING DATI — 05/11/2026

- Provider Yahoo: mapping canonico per EURUSD, GBPUSD, USDJPY e BTCUSD verificato con test mock su prezzo e storico; XAUUSD rifiutato prima della chiamata provider.
- Test provider: **27 passed**. Suite completa aggiornata: **258 passed, 1 skipped in 6.79s**.
- I test mock non attestano disponibilità o continuità reale. Nessun dato di mercato è stato scaricato durante la verifica.

## CHECKPOINT MARKET SCANNER — 05/11/2026

- Watchlist allineata ai cinque simboli canonici approvati.
- Test mock: terminale scollegato non inizializzato; alias Yahoo fuori profilo rifiutati prima di query MT5; mercato con terminale già connesso verificato senza inizializzazione — PASS.
- Test scanner/provider: **34 passed**. Suite completa aggiornata: **261 passed, 1 skipped in 6.24s**.

## REGOLA

Un test precedente non viene considerato perso.
Ogni nuova modifica deve essere verificata contro i test già certificati.

## CHECKPOINT ROADMAP — 02/11/2026 (storico, prima del gate OOS corrente)

- Test mirati: `python -m pytest Tests/test_report_pdf.py Tests/test_strategy_validator.py Tests/test_core_strategy_validation.py Tests/test_core_strategy_discovery_validation.py Tests/test_strategy_discovery_validation.py Tests/test_core_learning_strategy.py Tests/test_core_learning_exposure.py Tests/test_core_learning_validated.py Tests/test_core_strategy_discovery_learning.py -q` — 20 passed.
- Suite completa: `python -m pytest Tests -q` — 179 passed in 3.20s.
- Dashboard/PDF: `python -m pytest Tests/test_dashboard_data_service.py Tests/test_report_pdf.py -q` — 10 passed.
- Nessuna connessione MT5 in esecuzione durante i test; nessun ordine inviato.

## E76.44 - PAPER TRADING END-TO-END
- Tests.test_end_to_end: PASS
- Analysis Engine: PASS
- Risk Manager: PASS
- Trade Builder: PASS
- Execution Engine Paper Trading: PASS
- Position Controller: PASS
- Break Even: PASS
- Take Profit: PASS
- Close/PnL: PASS (+200.00)
- MT5 order_send: NON UTILIZZATO
- LIVE: NON UTILIZZATO

## E76.45 - Paper Trading Lifecycle
- Paper Engine: PASS
- Position Open: PASS
- Price Update: PASS
- Break Even: PASS
- Trailing Stop: PASS
- Take Profit: PASS
- Position Close: PASS
- PnL: PASS (+200.00)
- Balance: PASS (10200.00)
- Portfolio Removal: PASS
- MT5 order_send: NON UTILIZZATO
- LIVE: NON UTILIZZATO

## E76.46 - Paper Decision Bridge Integration
- Default Symbol: PASS (BTC-USD)
- MT5 Historical Data: PASS
- Analysis Engine: PASS
- Signal Manager: PASS
- Risk Gate: PASS
- Trade Builder: PASS
- Paper Position: PASS
- run_once(): PASS
- Status: TRADE_OPENED
- MT5 order_send: NON UTILIZZATO
- LIVE: NON UTILIZZATO

## E76.47 - Paper Position Lifecycle Integration
- Existing Position Guard: PASS
- Second Position Prevention: PASS
- Price Update: PASS
- Break Even: PASS
- Trailing Stop: PASS
- Take Profit: PASS
- Position Close: PASS
- PnL: PASS (+200.00)
- Balance: PASS (10200.00)
- Portfolio Removal: PASS
- MT5 order_send: NON UTILIZZATO
- LIVE: NON UTILIZZATO

## E76.48 - Paper Autonomous Candle Guard
- Candle State: PASS
- Duplicate Candle Detection: PASS
- First run: PASS (TRADE_OPENED)
- Second run same candle: PASS (WAIT)
- Reason: PASS (Candle already processed)
- MT5 historical data: PASS
- Paper Trading: PASS
- MT5 order_send: NON UTILIZZATO
- LIVE: NON UTILIZZATO

## E76.49 - Paper Autonomous Loop
- run_loop(): PASS
- Continuous Loop: PASS
- run_once Integration: PASS
- Default Symbol: PASS (BTC-USD)
- Interval: PASS (1h)
- Delay: PASS (30s default)
- KeyboardInterrupt: PASS
- Exception Handling: PASS
- MT5 order_send: NON UTILIZZATO
- LIVE: NON UTILIZZATO

## E76.50 - Paper Loop Position Management
- Paper Loop Audit: PASS
- Position Open: PASS
- Price Update: PASS
- Break Even: PASS
- Take Profit: PASS
- Position Close: PASS
- PnL: PASS (+200.00)
- Balance: PASS (10200.00)
- Equity: PASS (10200.00)
- Final Position: PASS (False)
- Risk/Reward: PASS (2.0)
- MT5 order_send: NON UTILIZZATO
- LIVE: NON UTILIZZATO

## E76.51 - Paper Multi-Candle Continuity
- Candle State: PASS
- Same Candle Block: PASS
- New Candle Allowed: PASS
- Multi-Candle Continuity: PASS
- Paper Engine: PASS
- Position Controller: PASS
- MT5 order_send: NON UTILIZZATO
- LIVE: NON UTILIZZATO

## E76.54 - Paper Auto Take Profit
- Position Open: PASS
- Take Profit: PASS
- Position Close: PASS
- PnL: PASS (+200.00)
- Balance: PASS (10200.00)
- Portfolio Removal: PASS
- MT5 order_send: NON UTILIZZATO
- LIVE: NON UTILIZZATO


## E76.55 - Paper Auto Stop Loss
- Position Open: PASS
- Stop Loss: PASS
- Position Close: PASS
- PnL: PASS (-100.00)
- Balance: PASS (9900.00)
- Portfolio Removal: PASS
- MT5 order_send: NON UTILIZZATO
- LIVE: NON UTILIZZATO

## E76.59 - Paper Loop Live Price Management
- MT5 current price source: PASS
- Paper update_price: PASS
- BUY STOP LOSS: PASS
- SELL TAKE PROFIT: PASS
- Position auto-close: PASS
- Balance update: PASS
- Equity update: PASS
- MT5 order_send: NON UTILIZZATO
- LIVE: NON UTILIZZATO


## E76.60 - Paper Market Price vs Decision Price
- Closed candle decision source: PASS
- Current MT5 price source: PASS
- Decision/position price separation: PASS
- Paper position management: PASS
- Bid/Ask midpoint: PASS
- SL/TP price management: PASS
- Break Even / Trailing compatibility: PASS
- MT5 order_send: NON UTILIZZATO
- LIVE: NON UTILIZZATO


## E76.62 - Paper Autonomous Position Cycle
- Position open: PASS
- MT5 current price: PASS
- Price -> Paper Position: PASS
- update_price(): PASS
- STOP LOSS auto-close: PASS
- Position removed: PASS
- Balance: PASS (9900.0)
- Equity: PASS (9900.0)
- MT5 order_send: NON UTILIZZATO
- LIVE: NON UTILIZZATO


## E76.63 - Paper Price Failure Safety
- Price unavailable simulation: PASS
- PRICE RESULT = None: PASS
- Position remains OPEN: PASS
- Balance unchanged: PASS (10000.0)
- Equity unchanged: PASS (10000.0)
- Safety handling: PASS
- MT5 order_send: NON UTILIZZATO
- LIVE: NON UTILIZZATO


## E76.65 - Paper Closed Position Re-Entry
- Initial position open: PASS
- Automatic close: PASS
- Position cleared: PASS
- Balance after first trade: PASS (10200.0)
- New position after close: PASS
- SELL re-entry: PASS
- Final position status: OPEN
- Final balance: PASS (10200.0)
- Final equity: PASS (10200.0)
- MT5 order_send: NON UTILIZZATO
- LIVE: NON UTILIZZATO


## E76.66 - Paper Close to Re-Entry Cycle
- First BUY position: PASS
- TAKE PROFIT: PASS
- Position closed: PASS
- Position removed: PASS
- Balance after close: PASS (10200.0)
- SELL re-entry: PASS
- Position after re-entry: PASS
- Final balance: PASS (10200.0)
- Final equity: PASS (10200.0)
- MT5 order_send: NON UTILIZZATO
- LIVE: NON UTILIZZATO


## E76.63 - Paper Price Failure Safety
- Price unavailable simulation: PASS
- PRICE RESULT = None: PASS
- Position remains OPEN: PASS
- Balance unchanged: PASS (10000.0)
- Equity unchanged: PASS (10000.0)
- Safety handling: PASS
- MT5 order_send: NON UTILIZZATO
- LIVE: NON UTILIZZATO


## E76.67 - Paper Break Even and Trailing Stop
- BUY Break Even: PASS
- BUY Break Even stop: PASS (100000.0)
- BUY Trailing Stop: PASS
- BUY Trailing stop after 102000: PASS (101000.0)
- Position status: PASS (OPEN)
- MT5 order_send: NON UTILIZZATO
- LIVE: NON UTILIZZATO


## E76.68 - Paper SELL Break Even and Trailing Stop
- SELL Break Even: PASS
- SELL Break Even stop: PASS
- SELL Trailing Stop: PASS
- SELL trailing stop: PASS (99000.0)
- Position status: PASS (OPEN)
- Equity: PASS (10200.0)
- MT5 order_send: NON UTILIZZATO
- LIVE: NON UTILIZZATO


## E76.69 - Paper Trailing Stop Exit
- BUY Break Even: PASS
- BUY Trailing Stop: PASS (101000.0)
- Price reversal: PASS (100900.0)
- STOP LOSS auto-close: PASS
- Close reason: PASS (STOP LOSS)
- Position removed: PASS
- Balance: PASS (10100.0)
- Equity: PASS (10100.0)
- MT5 order_send: NON UTILIZZATO
- LIVE: NON UTILIZZATO


## E76.70.7 - PAPER DATABASE RECORD VERIFICATION
- RESULT: PASS
- Database: phoenix_paper.db
- Database exists: YES
- Total trades: 1
- Symbol: BTC-USD
- Side: BUY
- Entry: 100000.0
- Exit: 102000.0
- Stop Loss: 99000.0
- Take Profit: 102000.0
- Size: 0.1
- PnL: +200.0
- Status: CLOSED
- Reason: TAKE PROFIT
- ORDER_SEND: NO
- MT5 ORDER: NO
- LIVE: NO


## E76.70.8 - PAPER DECISION BRIDGE DATABASE E2E

**RESULT:** PASS

**Database:** `phoenix_paper.db`  
**Bridge Database:** `DatabaseManager`  
**Engine Database:** `True`  
**Mode:** `PAPER`

**Test trade:**
- Symbol: BTC-USD
- Side: BUY
- Entry: 100000.0
- Exit: 102000.0
- Size: 0.1
- PnL: 200.0
- Status: CLOSED
- Reason: TAKE PROFIT

**Database persistence:** VERIFIED

**Safety:**
- ORDER_SEND: NO
- MT5 ORDER: NO
- LIVE: NO


## E76.71 - PAPER TRADING FULL E2E VALIDATION

**RESULT:** PASS

**Initial balance:** 10000.0
**Final balance:** 10200.0
**PnL:** +200.0
**Database:** `phoenix_paper.db`
**Database persistence:** VERIFIED
**Git database tracking:** EXCLUDED (`*.db`)

**Validated flow:**

OPEN -> MONITOR -> BREAK EVEN / TRAILING -> TAKE PROFIT -> CLOSE -> BALANCE -> DATABASE

**Trade:**
- Symbol: BTC-USD
- Side: BUY
- Entry: 100000.0
- Exit: 102000.0
- Size: 0.1
- PnL: 200.0
- Status: CLOSED
- Reason: TAKE PROFIT

**Safety:**
- ORDER_SEND: NO
- MT5 ORDER: NO
- LIVE: NO


## E76.72 - MT5 DEMO HARD SAFETY GATE VALIDATION

**RESULT:** PASS

**MODE:** DEMO

**Validated protections:**
- MT5 opening order blocked
- MT5 closing order blocked
- executed: False
- dry_run: True
- PHOENIX DEMO SAFETY GATE: ACTIVE
- ORDER_SEND: NOT EXECUTED
- LIVE: NO

**Opening test result:**
Ordine bloccato: MODE=DEMO

**Closing test result:**
Chiusura bloccata: MODE=DEMO

**Safety conclusion:**

In MODE=DEMO, Phoenix cannot open or close MT5 positions through the broker order_send() path.


## E76.73 - ACTIVE TEST SUITE STABILIZATION

**RESULT:** PASS

**Validated:**
- pytest.ini presente nella root del progetto.
- Directory Archive/ esclusa dalla raccolta pytest.
- Tests/test_analysis.py aggiornato alle firme correnti.
- Test Analysis: 3/3 PASS.
- Suite attiva completa: 91/91 PASS.
- 0 failed.
- Nessuna modifica al codice di produzione.
- PHOENIX DEMO SAFETY GATE: ACTIVE.
- ORDER_SEND: NO.
- MT5 ORDER: NO.
- LIVE: NO.

**Conclusion:**

La suite attiva di PROJECT PHOENIX AI è completamente verde: 91/91 test PASS.
I test storici presenti in Archive/ rimangono preservati ma non vengono più raccolti dalla suite attiva.

## E76.74 - TRAILING STOP EXIT CLASSIFICATION FIX

**RESULT:** PASS

**Validated:**
- Corretto `Core/exit_manager.py` per la classificazione delle uscite Trailing Stop.
- Applicata la correzione sia BUY sia SELL.
- Preservata la logica di Break Even e Stop Loss.
- Test Exit Manager: 18/18 PASS.
- Test di regressione BUY Trailing Stop: PASS.
- Verifica SELL Trailing Stop: PASS.
- Suite attiva completa: 92/92 PASS.
- 0 failed.
- PHOENIX DEMO SAFETY GATE: ACTIVE.
- ORDER_SEND: NO.
- MT5 ORDER: NO.
- LIVE: NO.

**Conclusion:**

La classificazione delle uscite Trailing Stop � stata corretta e verificata su BUY e SELL.
La suite attiva di PROJECT PHOENIX AI � completamente verde: 92/92 test PASS.

## E76.75 - H4 TIMEFRAME CONSOLIDATION AND AUTONOMOUS MARKET SELECTION

**RESULT:** PASS

**Validated:**
- Timeframe operativo H4 consolidato nei flussi interessati.
- Selezione autonoma dello strumento di mercato verificata.
- Flusso multi-market verificato.
- Modalità DEMO e protezioni di sicurezza preservate.
- Nessun ordine LIVE eseguito.

## E76.76 - PHOENIXAI V3.21 MT5 NATIVE SOURCE

**RESULT:** PASS

**Validated:**
- Sorgente nativa MT5 `PhoenixAI_v3_21.mq5` aggiunta al progetto.
- Versione EA: 3.21.
- BUY/SELL, SL/TP, Break Even e Trailing Stop verificati.
- Risk management e margin gate verificati.
- Compilazione MetaEditor: 0 errori, 0 warning.
- Nessun ordine LIVE eseguito.

## E76.77 - MT5 ORDERCHECK VALIDATION FIX

**RESULT:** PASS

**Validated:**
- Corretta la verifica del risultato `OrderCheck()`.
- `check.retcode == 0` riconosciuto correttamente come esito positivo del controllo.
- EA PhoenixAI v3.21 ricompilato: 0 errori, 0 warning.
- Strategy Tester EURUSD H4, real ticks, 01/01/2026–10/09/2026: PASS.
- Aperture BUY/SELL verificate.
- SL/TP verificati.
- Break Even verificato.
- Trailing Stop verificato.
- Chiusure automatiche verificate.
- 215 operazioni di trading / 430 deal.
- Chiusura di fine test distinta dalle chiusure autonome dell'EA.
- Risultato economico negativo del test separato dalla validazione tecnica.
- Nessun ordine LIVE.
- MT5 Demo/Tester utilizzato.

**Conclusion:**

Il ciclo tecnico nativo MT5 `Signal -> Risk -> OrderCheck -> Order -> Position Management -> Exit` è stato verificato con esito PASS.

## E76.78 - HIGHER TIMEFRAME ORDERING VALIDATION

**RESULT:** PASS

**Validated:**
- Controllo dell'ordine dei timeframe aggiunto nel native EA PhoenixAI v3.21.
- PeriodSeconds() utilizzato per verificare che il Higher Timeframe sia superiore al Main Timeframe.
- Configurazione H4 + H1 rifiutata correttamente.
- Configurazione H4 + D1 accettata correttamente.
- MetaEditor: 0 errori, 0 warning.
- Nessun ordine LIVE eseguito.

**Conclusion:**

Il controllo dell'ordine dei timeframe � stato validato correttamente.

## E76.79 - SET HIGHER TIMEFRAME TO D1

**RESULT:** PASS

**Validated:**
- Higher Timeframe predefinito del native EA PhoenixAI v3.21 modificato da H1 a D1.
- Main Timeframe: H4.
- Higher Timeframe: D1.
- Higher Timeframe Confirmation: ON.
- Higher TF Weight: 10.
- EA avviato correttamente su EURUSD H4.
- Conferma MTF H4 -> D1 verificata nel log MT5.
- Decision Engine operativo.
- HTF_BEARISH=YES e CONFIRMATION=YES osservati durante il test.
- Trading disattivato durante la validazione.
- Nessun ordine reale inviato.

**Conclusion:**

La configurazione PhoenixAI v3.21 H4 -> D1 � stata validata direttamente su MT5 con esito PASS.


## E71.1 - Backtest Engine Consolidation
- Test: python -m pytest .\Tests\test_backtest.py -q
- Risultato: 1 passed.
- Verifica: run_backtest() e get_results() presenti una sola volta.
- py_compile: PASS.
- Esito: PASS.


## E71.2 - Smart Money Swing Confirmation Test
- Test: python -m pytest .\Tests\test_smart_money_structure.py -q
- Risultato: 1 passed.
- Verificato che lo swing diventa disponibile solo dopo le candele di conferma richieste.
- Test combinati backtest + analysis + Smart Money: 5 passed.
- Esito: PASS.

## E71.3 - PhoenixAI v3.21 MT5 Compilation
- Versione sorgente: 3.21.
- Decision Engine: v3.21.
- Compilazione MetaEditor: 0 errors, 0 warnings.
- EX5 rigenerato e verificato su MT5.
- Esito: PASS.

## E71.4 - MT5 DEMO Autonomous Trading Initial Validation
- Ambiente: PepperstoneUK-Demo.
- Simbolo: EURUSD H4.
- Higher Timeframe: D1.
- Trading automatico DEMO attivato con Risk 1%, RR 2.0 e MaxPositions 1.
- Decisione SELL confermata da D1.
- OrderCheck: OK.
- Ordine SELL eseguito correttamente sul conto DEMO con SL e TP.
- Trade Transaction ricevuta con Magic Number 260813.
- Position Controller operativo; successiva chiusura della posizione osservata.
- Nessun passaggio LIVE eseguito.
- Esito: PASS per la validazione iniziale del ciclo automatico DEMO.

## E71.5 - Phoenix Brain Parameter Centralization
- Test: python -m pytest .\Tests\test_phoenix_parameters.py .\Tests\test_analysis.py .\Tests\test_signal.py .\Tests\test_backtest.py .\Tests\test_smart_money_structure.py -q
- Risultato: 21 passed.
- Phoenix Brain parameters import: PASS.
- Phoenix Brain behavioral test: PASS.
- py_compile: PASS.
- git diff --check: PASS.
- Esito: PASS.

## REVISIONE CORRENTE — GATE OOS / LEARNING / BACKUP

- Test mirati policy/learning/backup/discovery: 24 passed in 3.62s (prima dei test dashboard aggiuntivi).
- Test service/dashboard: 8 passed, 1 skipped; l’AppTest è saltato perché Streamlit non è installato nell’interprete pytest.
- Smoke AppTest eseguito direttamente con Streamlit nell’ambiente dashboard: BACKTEST/PAPER, PDF control, zero eccezioni e handle DB rilasciati — PASS.
- Suite completa: 189 passed, 1 skipped in 29.12s. `Tests/test_mt5_connection.py` incluso come modulo; pytest non esegue il blocco `if __name__ == "__main__"`, quindi non apre MT5. Lo skip AppTest dipende da Streamlit assente nell’interprete pytest.
- `compileall` e `git diff --check`: PASS (Git mostra soltanto avvisi LF/CRLF).

## BACKUP / RESTORE SQLITE — VERIFICHE

- Round-trip DB temporaneo con verifica dati ripristinati: PASS in prova diretta e pytest.
- Rifiuto overwrite con contenuto destinazione intatto: PASS in prova diretta e pytest.
- Rifiuto sorgente corrotta senza destinazione pubblicata: PASS in prova diretta e pytest.

## DASHBOARD SQLITE HANDLES

- Servizio storico e servizio ricerca: handle read-only rilasciati, rinomina DB temporaneo possibile dopo la query — PASS.
- AppTest diretto su ambiente Streamlit: BACKTEST, PAPER e download PDF — PASS; nessuna modalità LIVE.

## AMBIENTI E CONFIGURAZIONE

- `pip check` nell’ambiente core/test e nell’ambiente dashboard esistente: PASS.
- Versioni top-level richieste presenti nei rispettivi ambienti; installazione pulita/rete non verificata.
- `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, `STRATEGY_VALIDATION_POLICY=None`: PASS.

## BOOTSTRAP PULITO OFFLINE

- Tentativo in venv temporaneo con `pip install --no-index -r requirements-test.txt`: FAIL/INCOMPLETO per assenza in cache del wheel `pandas==3.0.5`. Il venv temporaneo è stato rimosso. Nessuna rete usata; installazione pulita online non verificata.

## MIGRAZIONE DB LEGACY

- Schema V5 senza colonne aggiunte dalle migrazioni V6–V8: record storico conservato con `trade_id=NULL`, colonne migrate, nuovi ID idempotenti — PASS.
- Test DB mirati migration/idempotency/backup: 6 passed in 2.03s.
- Suite completa successiva: 190 passed, 1 skipped in 4.91s; nessuna connessione MT5.

## PROFILO ASSET E MAPPING MT5

- Allowlist canonica 1.0: cinque strumenti approvati; alias possono risolversi solo verso elementi dell’allowlist.
- 27 test mock per mapping, rifiuto simboli sconosciuti, query filtrate, chiusure e volume MT5 arrotondato per difetto. Nessuna connessione reale.
- Suite completa dopo la modifica: 200 passed, 1 skipped in 4.93s.

## GATE RISCHIO PER ASSET

- `order_calc_profit` mock per i cinque asset approvati; limite di rischio, account assente, stime None e non finite: coperti.
- Test mirati rischio/mapping/chiusure: 34 passed in 0.47s, senza connessione.
- Suite completa prima dell’ultimo gate: 210 passed, 1 skipped in 5.00s.

## GATE ESPLICITO EA — CHECKPOINT 02/11/2026

- Apertura e chiusura MT5 richiedono sia `MODE=DEMO` sia `MT5_DEMO_TRADING_ENABLED is True`; la configurazione corrente resta con il flag `False`.
- Test mock verificano che modalità LIVE venga rifiutata anche con flag true e che non venga inviato alcun ordine: inclusi nei 38 test MT5 mirati.
- Suite completa `Tests`: 211 passed, 1 skipped in 6.19s. `compileall` e `git diff --check`: PASS. Nessuna connessione MT5 o ordine.
- QA PDF campione: esportato, renderizzato con Poppler e ispezionato visivamente; intestazione, contesto e metriche risultano leggibili. Dati fittizi, nessuna validazione economica.
- Provider Yahoo: 17 casi unitari su quote non finite/non positive e timestamp/OHLCV anomali rifiutati; payload simulati, nessuna chiamata esterna.
- Test mirati provider/mercato/backtest: 24 passed. Suite aggiornata: 228 passed, 1 skipped in 4.89s; `compileall` e `git diff --check` PASS.
- Unità del drawdown backtest: export `max_drawdown_unit=account_currency`; validatore rifiuta unità assente/diversa rispetto alla policy. Test mirati backtest/validazione/learning: 23 passed.
- Suite completa aggiornata: 229 passed, 1 skipped in 5.04s. Policy promozione ancora disabilitata (`None`).
- Strategy Discovery: allowlist numerica e validazione atomica impediscono mutazioni di mode, flag MT5, limiti di rischio, costi, policy e capitale; test mirati 34 passed.
- Suite completa dopo il gate Strategy Discovery: 245 passed, 1 skipped in 5.14s. Modalità DEMO e flag EA verificati invariati.
- Installazione pulita in venv temporaneo non completata: pip non ha ricevuto candidati per `pandas==3.0.5`; il venv è stato rimosso e i test non sono stati lanciati in quell’ambiente. Nessun risultato clean-install attribuito.
- Sezione dashboard di ricerca storica: AppTest diretto su fixture temporanee verifica BACKTEST, simboli/pattern, PDF e PAPER — PASS. La verifica visuale browser è stata interrotta perché l’URL della finestra non era determinabile con sufficiente sicurezza.
- Suite completa dopo l’integrazione ricerca dashboard: 245 passed, 1 skipped in 19.56s.
- Ranking Strategy Discovery ora scarta metriche mancanti/non numeriche/non finite o booleane; test mirati discovery/safety/validation: 35 passed.
- Suite completa aggiornata: 246 passed, 1 skipped in 5.73s.
# REGRESSIONE TICKET BROKER DIRETTO — 17/11/2026

- Copertura del risultato MT5 top-level quando `MT5Broker` è passato direttamente al live engine; ticket `0` o mancante resta rifiutato.
- Test mirati chiusure: **17 passed**. Suite completa: **277 passed, 2 warning Pandas in 130.61s**. Solo mock, nessuna connessione o ordine MT5.
- Ambiente isolato creato dai manifesti di test: suite completa **276 passed, 1 skipped in 14.63s** (skip AppTest opzionale perché Streamlit non è incluso); `pip check`: PASS.
- Configurazione letta via import: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`. `git diff --check`: PASS con soli avvisi di conversione LF/CRLF.

## CHIAREZZA FRESCHEZZA DASHBOARD — 17/11/2026

- AppTest verifica la label dell’ultima chiusura registrata e che la UI dichiari refresh su aggiornamento/rerun con cache massima di 30 secondi, senza promettere aggiornamento automatico.
- Smoke mirato: **1 passed, 2 warning Pandas in 21.57s**. Suite completa successiva: **277 passed, 2 warning Pandas in 11.77s**.

## IDEMPOTENZA DB — ERRORI DI VINCOLO — 17/11/2026

- `save_trade` non usa più `INSERT OR IGNORE`: un duplicato sul `trade_id` resta idempotente; un altro vincolo violato viene propagato e non mascherato come duplicato.
- Test DB mirati: **4 passed**. Suite dashboard: **278 passed, 2 warning Pandas in 19.97s**. Ultima suite isolata da `requirements-test.txt`: **277 passed, 1 skipped in 18.24s** (AppTest opzionale saltato perché Streamlit non è incluso). `pip check`: PASS.
- Gate riletto: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`; nessuna connessione o ordine MT5.

## TIMEOUT CONNESSIONE MT5 PROVIDER — 17/11/2026

- `MT5Provider.connect()` passa `timeout=10000` a `mt5.initialize`, cattura eccezioni e non marca il provider inizializzato quando il terminale va in timeout.
- Test MT5Provider mock: **8 passed**. Suite dashboard: **280 passed, 2 warning Pandas in 20.11s**. Suite isolata `requirements-test.txt`: **279 passed, 1 skipped in 6.38s** (AppTest non installato); `pip check`: PASS.
- Verifiche reali read-only limitate: con gate DEMO disabilitato, `initialize(timeout=10000)` ha restituito `False` con `(-10005, IPC timeout)` sia con sia senza percorso terminale esplicito; nessun dato di conto o barra è stato richiesto dopo il timeout. Nessun ordine.

## TIMEOUT CONNESSIONE MT5 BROKER — 17/11/2026

- `MT5Broker.connect()` usa `initialize(timeout=10000)`; in modalità terminale esistente mantiene l’attach senza credenziali e senza parametro server. Errori di inizializzazione/timeout falliscono chiusi e non lasciano `connected=True`.
- Test broker/provider mirati: **17 passed**. Suite dashboard: **282 passed, 2 warning Pandas in 8.87s**; suite isolata: **281 passed, 1 skipped in 5.60s** (AppTest senza Streamlit).
- Connessione read-only al broker tentata su richiesta utente: `False`, errore `(-10005, IPC timeout)` dopo 10s; nessuna query account o posizioni, nessun ordine. Gate `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False` invariato.

## EXPORT CONTESTO REPORT — 18/11/2026

- `ReportExporter.export_pdf` e `export_all` inoltrano ora `metadata` a PDF; il parametro opzionale preserva la compatibilità delle chiamate legacy.
- Test mirati exporter/service: **4 passed**.
- Suite completa: **298 passed, 2 warning Pandas in 15.09s**, senza skip, usando un `--basetemp` dedicato nel workspace. Il tentativo iniziale sul `%TEMP%` di sistema non riusciva a creare fixture per `PermissionError`; non viene conteggiato come esito valido della suite.
- `git diff --check`: PASS con avvisi LF/CRLF. Gate DEMO verificati e nessuna attività MT5.

## ANALYTICS DB E REPORT END-TO-END — 18/11/2026

- Errore individuato dal test end-to-end: indici analytics non corrispondevano allo schema corrente e allo schema legacy migrato, causando P&L/periodi non affidabili nel report.
- `DatabaseManager.load_trades()` restituisce ora una proiezione canonica esplicita; moduli analytics usano gli indici corrispondenti e MarketResearch allinea la descrizione SQL alla proiezione.
- PDF end-to-end verificato su SQLite fixture: profitto lordo 25, perdita lorda 10, ROI 0,15%, equity 10015, drawdown 10; periodo e universo corrispondono ai record; modalità/limiti assenti sono dichiarati. Record legacy migrato verificato sulla stessa proiezione.
- Test mirati DB/analytics/report/ricerca: **19 passed in 4.79s**. Suite completa: **299 passed, 2 warning Pandas in 11.65s**, senza skip.
- Gate DEMO disabilitati verificati; solo fixture SQLite, nessuna connessione o ordine MT5.

## SNAPSHOT POSIZIONI RUNTIME MT5 — 18/11/2026

- Aggiunte tabelle DB runtime e API atomica per snapshot Phoenix MT5. Snapshot valido sostituisce l’insieme; letture incerte preservano l’ultimo stato e lo marcano incerto; record invalidi non sovrascrivono lo stato confermato.
- LiveTradingEngine persiste le posizioni restituite dal broker Phoenix; fallimento di persistenza blocca il ciclo. MT5Broker calcola il rischio residuo verso SL in valuta conto via `order_calc_profit` se tutti i dati sono validi. Chiusura confermata marca il set incerto fino al prossimo snapshot completo.
- Dashboard legge il file runtime in sola lettura e mostra posizioni solo come correnti con snapshot fresco; stato assente/incerto/scaduto viene presentato come N/D e non come conto flat. Esposizione lorda resta N/D.
- Test mirati DB/snapshot/dashboard/broker/chiusure: **43 passed**. Suite completa `Tests`: **305 passed, 2 warning Pandas in 14.97s**, nessuno skip. Solo test locali/mock; nessuna connessione o ordine MT5.
- Gate DEMO ed EA verificati disabilitati. Stato effettivo broker dopo un avvio operativo non verificato in questa attività.

## RISCONTRO MT5 READ-ONLY — 18/11/2026

- Sessione verificata DEMO tramite MT5Provider; query posizioni valida. Una posizione con magic Phoenix è stata osservata; il rischio residuo allo stop è risultato disponibile da `order_calc_profit`.
- Snapshot inserito solo in un DB temporaneo e letto dal servizio dashboard: `fresh`, 1 posizione, rischio disponibile. Database operativo non modificato; nessun dato di conto, ticket o dettaglio economico esposto.
- Nessun ordine/chiusura invocati. Riscontro puntuale read-only, non avvio persistente del LiveTradingEngine né garanzia feed.

## MONITOR DEMO READ-ONLY IN ESECUZIONE — 18/11/2026

- Processo `CoreSystem().run_live_trading("EURUSD")` con terminale MT5 esistente, PID **5196**, avviato alle 09:23:30 Europe/Rome dopo verifica DEMO. Avvio via runner temporaneo nel checkpoint, senza credenziali.
- Confermati almeno due snapshot separati da circa 30 secondi, entrambi aggiornati: dashboard `load_runtime_positions()` ha restituito `fresh`, 1 posizione Phoenix, rischio disponibile. `stderr.log` era vuoto al controllo 09:25:56. Processo ancora presente al controllo.
- `MODE=DEMO`, gate Python `False`, EA `InpEnableTrading=false`; nessun ordine aperto o chiuso da questo avvio. L’evidenza attesta il monitoraggio puntuale in corso, non continuità futura o QA visuale browser.

## ESPOSIZIONE PER VALUTA — 18/11/2026

- MT5Broker calcola l’esposizione firmata per valuta base e valuta profitto dal contratto broker; DB persiste i campi nello snapshot. Dashboard aggrega lordo/netto per valuta, senza sommare valute diverse o simulare una conversione in valuta conto. Schema runtime precedente resta leggibile con esposizione N/D.
- Test mirati: **46 passed, 2 warning Pandas**. Suite completa: **308 passed, 2 warning Pandas in 15.94s**, senza skip.
- Verifica MT5 DEMO read-only dopo riavvio monitor PID **1548**: snapshot fresco con 1 posizione, rischio ed esposizione disponibili su due valute; SL e TP presenti nel precedente riscontro broker. Nessun ordine inviato; gate Python e EA disabilitati.

## FAIL-CLOSED DASHBOARD RUNTIME — 18/11/2026

- Snapshot fresco vuoto distinto da stato indisponibile: zero posizioni è dichiarato solo quando il broker ha fornito un insieme vuoto fresco. Se una posizione manca dati rischio/esposizione, gli aggregati corrispondenti restano N/D.
- Test mirati snapshot/dashboard **17 passed, 2 warning Pandas**; suite completa **310 passed, 2 warning Pandas in 15.71s**, senza skip.
- Test temporanei/mock; processo DEMO e gate chiusi invariati.


## REGISTRO STRATEGY DISCOVERY — 19/11/2026

- Tests/test_strategy_discovery_persistence.py verifica snapshot JSON, rifiuto payload non finiti/non serializzabili, restore dopo riapertura DB, rollback append-only e integrazione Core con parametri ripristinati e gate invariati.
- Test mirati: **35 passed in 21.87s**. Suite completa: **335 passed, 3 warning Pandas in 82.64s**; ambiente .venv_lock_independent_20261119, Python 3.14.6.
- Le run sono archiviate nel DB BACKTEST e non abilitano learning/promozione; STRATEGY_VALIDATION_POLICY=None resta invariata.


## LIFECYCLE LAUNCHER DASHBOARD — 19/11/2026

- `Tests/test_dashboard_launcher.py` avvia il launcher in processo separato, verifica HTTP 200, invia CTRL+BREAK e richiede exit code 0 con `Stopping...`; usa solo DB sintetici in `tmp_path`.
- Launcher + smoke dashboard: **3 passed, 3 warning Pandas**. Suite completa: **336 passed, 3 warning Pandas in 64.52s** nel venv lock Python 3.14.6.


- Prova manuale da PTY PowerShell: Ctrl+C non ha chiuso il listener. Il processo venv temporaneo è stato terminato esplicitamente e HTTP è poi risultato chiuso. CTRL+BREAK nel test automatico termina con exit 0; il percorso host Ctrl+C resta FAIL/da correggere.


## LINK EXPORT PDF IN APPTEST — 19/11/2026

- Lo smoke dashboard controlla label, endpoint media mock e suffisso .pdf del st.download_button generato dall’app.
- Mirati AppTest: **2 passed, 3 warning Pandas in 5.80s**; suite completa: **336 passed, 3 warning Pandas in 60.51s**. Il download browser reale resta non verificato.


## IMPORT PATH E DOWNLOAD BROWSER — 19/11/2026

- Il launcher aggiunge la root progetto a sys.path; verificato da directory temporanea. Browser staging ha renderizzato la dashboard e scaricato phoenix_backtest_report.pdf.
- Test mirati: 4 passed, 3 warning Pandas in 19.77s. Suite completa: 337 passed, 3 warning Pandas in 64.11s.


## RECOVERY STAGING END-TO-END — 19/11/2026

- Test integra backup/restore, integrity check e launcher dashboard in directory candidata; health HTTP, import path e shutdown CTRL+BREAK verificati.
- Recovery + lifecycle: 4 passed in 9.81s. Suite completa: 338 passed, 3 warning Pandas in 69.22s.

## SUITE COMPLETA DI RIPRESA — 19/11/2026

- `pytest Tests -q -p no:cacheprovider --basetemp .pytest-final-resume-20261119`: **338 passed, 3 warning in 107.18s**, nessuno skip (venv lock indipendente, Python 3.14.6). Warning Pandas deprecations nello smoke Streamlit.
- `compileall`, `pip check` e `git diff --check`: PASS; solo warning Git LF/CRLF. Gate confermati DEMO, Python `False`, EA default `false`.
- Include i test selezione/terminal bridge/gate; nessun test automatico ha inviato ordini.

## Recovery e lifecycle staging — riesecuzione 19/11/2026

- `Tests/test_database_restore_dashboard_integration.py`, `Tests/test_dashboard_launcher.py`, `Tests/test_database_backup.py`: **7 passed in 8.03s**. Backup/restore, integrity e launcher loopback con CTRL+BREAK verificati su fixture e directory temporanee. Il cutover/rollback sul servizio target resta non verificato.

## REGRESSIONE GATE CHIUSO — 19/11/2026

- `Tests/test_demo_safety_gate.py` verifica ora che `MT5Broker.execute()` con gate `False` restituisca il rifiuto di sicurezza prima di ogni chiamata API MT5. Mirati rischio/chiusure/gate: **41 passed in 0.59s**.
- Suite completa: **339 passed, 3 warning in 54.33s**, nessuno skip. Warning: deprecazioni Pandas nello smoke Streamlit. Nessuna connessione MT5 o ordine durante i test.

## RIESCUZIONE SU RICHIESTA — 19/11/2026

- Suite completa checkout corrente: **339 passed, 3 warning in 56.37s**, nessuno skip. `compileall`, `pip check`, `git diff --check` PASS; gates DEMO/Python false/EA false confermati.

## BUNDLE CANDIDATO ISOLATO — 19/11/2026

- Restore/launcher mirati: **4 passed in 9.01s**. Il test avvia `run_dashboard.py` da copia isolata dei pacchetti, senza `mt5_credentials.py`/backup, usa DB sintetico e verifica health HTTP 200, CTRL+BREAK e exit code 0.
- Suite completa: **339 passed, 3 warning in 62.64s**, nessuno skip. Dipendenze provenienti dal venv candidato già installato; cutover/rollback target restano separati.

---

## FTMO NEWS & SESSION GUARD V1 - 24/11/2026

Stato: OFFLINE PASS

### File interessati
- Core/ftmo_news_session_guard.py
- Tests/test_ftmo_news_session_guard.py

### Test dedicati
- FTMO News & Session Guard V1: 26 passed.
- FTMO 2-Step Risk: 49 passed.
- Totale test mirati: 75 passed in 23.72s.

### Copertura verificata
- Finestra restrittiva news.
- Limiti temporali della finestra.
- Strumenti interessati e non interessati.
- Calendario non verificato.
- Copertura temporale insufficiente.
- Eventi e timestamp invalidi.
- Distinzione delle fasi FTMO.
- Interruzioni di mercato superiori a 2 ore.
- Buffer preventivo prima della chiusura.
- Mercato chiuso.
- Orari di sessione invalidi.
- Schedule non verificato.
- release_authorized sempre False.

### Regressione generale offline
- 1188 passed.
- 0 failed.
- 0 errors.
- 3 warnings Pandas/Streamlit.
- Durata: 567.19s.
- Python 3.14.6.
- Ambiente: .venv_lock_independent_20261119.
- Pytest 9.1.1.
- Directory temporanea esterna al progetto.
- Prima esecuzione non valida per problemi ambientali
  e timeout; successiva regressione completata con PASS.
- Nessuna protezione rimossa per superare i test.

### Test esplicitamente esclusi
- Tests/test_mt5_connection.py
- Tests/test_demo_safety_gate.py

### Verifiche supplementari
- py_compile: exit code 0.
- git diff --check: exit code 0.
- MODE = DEMO.
- MT5_DEMO_TRADING_ENABLED = False.
- InpEnableTrading = false nel sorgente EA.
- MAX_RISK = 1.0.
- MAX_DAILY_LOSS_PERCENT = 3.0.
- MAX_CONSECUTIVE_LOSSES = 4.

### Sicurezza e limitazioni
- Nessuna connessione MT5 durante questa validazione.
- Nessun ordine inviato.
- Nessuna autorizzazione operativa.
- Nessuna integrazione nel percorso Live.
- Calendario e sessioni non ancora autenticati.
- Gap trading e gestione preventiva delle posizioni
  ancora da implementare.
- Conformita FTMO operativa completa non validata.

### Riferimenti Git
- Branch: fix/mt5-sync-safety-20261031.
- HEAD: 38d9eac.
- Nessun commit e nessun push.

---

## CHECKPOINT 2026-11-24 - FINAL OFFLINE CONSOLIDATION

- Branch: fix/mt5-sync-safety-20261031
- Base HEAD: 38d9eac
- File preparati nello staging: 128
- Validazione sintattica Python: 404 file PASS
- Controllo credenziale storica: 520 file, zero corrispondenze
- Diff check staging: PASS
- Prima regressione finale: 1186 passed, 2 failed per timeout.
- Ripetizione mirata: 2 passed in 7.28s.
- Regressione conclusiva: 1188 passed, 3 warnings in 383.98s.
- Exit code pytest: 0.
- Modulo MT5 Opening Integration eseguito con precedenza.
- Nessuna modifica ai timeout o alle asserzioni.
- Causa dei timeout intermittenti non definitivamente identificata.
- Esclusi test_mt5_connection.py e test_demo_safety_gate.py.
- MODE=DEMO.
- MT5_DEMO_TRADING_ENABLED=False.
- EA InpEnableTrading=false.
- LIVE e DEMO automatico non autorizzati.
- Nessuna autorizzazione operativa deriva dai test.
- Push sospeso in attesa di verifica revoca credenziale storica.
- Prossimo passo: backup finale e autorizzazione commit locale.
- Successiva fase tecnica: autenticazione broker e integrazione FTMO secondo roadmap.


## V10.4.8 - Offline Broker Evidence Consolidation
Date: 2026-11-25
Branch: fix/mt5-sync-safety-20261031
Base commit: f202891

### Implemented modules
- Core/mt5_broker_signed_payload.py
- Core/mt5_broker_signature_verifier.py
- Core/mt5_broker_trust_registry.py
- Core/mt5_broker_signature_assessment.py
- Core/mt5_broker_challenge_binding.py
- Core/mt5_broker_evidence_pipeline.py
- Database/mt5_broker_challenge_store.py

Seven corresponding test modules were added.

### Technical achievements
- Deterministic canonical evidence payload.
- Ed25519 signature verification.
- Declared key registry with validity and revocation checks.
- Evidence freshness and session identity binding.
- Random challenge nonce with 60-second lifetime.
- Evidence content digest verification.
- Persistent SQLite nonce and reference consumption.
- Transactional replay rejection and concurrency tests.
- SQLite schema version 2.
- Explicit replacement rejection triggers.
- Four additional replacement protection test cases.

### Dependency validation
- Windows / Python 3.14.6.
- Independent virtual environment.
- cryptography==50.0.2.
- 51 pinned packages.
- Dependency comparison: zero differences.
- pip check: no broken requirements.
- Official test dependency lock updated.

### Validation evidence
- Full offline regression before schema hardening:
  1488 passed, 3 warnings, 450.69 seconds.
- Targeted regression after schema hardening:
  128 passed, 23.74 seconds.
- Full regression of the final hardened state remains pending.
- Expected final test count: 1492, not yet certified.
- The earlier temporary-directory failure was resolved
  without weakening production safety checks.
- Prohibited MT5 connection and demo safety tests excluded.

### Safety state
- MODE = DEMO.
- MT5_DEMO_TRADING_ENABLED = False.
- EA InpEnableTrading = false.
- MAX_RISK = 1.0.
- MAX_DAILY_LOSS_PERCENT = 3.0.
- MAX_CONSECUTIVE_LOSSES = 4.
- STRATEGY_VALIDATION_POLICY = None.
- broker_verified = False.
- release_authorized = False.
- No operational broker authentication established.
- No automated trading authorization.
- No MT5 connection or real credentials used.

### Remaining limitations
- Independent authoritative broker identity is unresolved.
- Declared keys do not establish broker authority.
- Trusted external time is not established.
- Complete archive rollback or replacement is not detected
  by an independent continuity anchor.
- Schema version 1 archives are not automatically migrated.
- Direct storage access does not verify signatures.
- Synthetic evidence must never authorize trading.
- No push until historical credential revocation is verified.

### Evidence hashes
Full regression log SHA256:
CD58E248BABDC00E1DF420035108E673F99ED28347D0C22622E627D965814615

Full regression XML SHA256:
76B919C4975D9CC95A8FCE3B800B1113442A5E86FDEA4FF0F29737C001298778

Targeted regression log SHA256:
26BBB843DC2012F784BFD75D713B8207CA30006B94A125CAB27163034A6124FC

Official dependency lock SHA256:
97A8BE79E7D2BB7F8961D1F42B48B8887D45103E338C7127E26B466F23DB66CE


## V10.4.8 - Final Offline Regression PASS

Date: 2026-11-25
Base commit: f202891

- Final hardened-state regression: 1492 passed.
- Failures: 0.
- Errors: 0.
- Skipped: 0.
- Warnings: 3, non-blocking Streamlit/Pandas deprecations.
- Duration: 463.97 seconds.
- JUnit XML duration: 463.829 seconds.
- Test files: 101.
- Python: 3.14.6.
- Independent environment: PASS.
- Safety flags: PASS.
- Dependency validation: PASS.
- Git diff check: PASS.

Regression evidence:

Log SHA256:
D973FB864F681CBEE3B1414A8BD3CB8C8C62783FA23C265A3EEC201715A205B9

XML SHA256:
ABA4E6BB69A13A6E3115D30849BC5928EC12F01A1472BC31C1056418AC5624E9

The final regression supersedes the earlier pending
regression status for V10.4.8.

Broker authority remains unverified.
Independent archive continuity remains unresolved.
LIVE and automated DEMO remain disabled.
Trading release is not authorized.

Next: verified backup and authorized local Git commit.
Remote push remains blocked pending credential revocation.


---

## V10.4.9 - INTERMEDIATE CHECKPOINT B.38

Date: 2026-11-25

### Consolidated targeted validation

- Result: 398 passed
- Failed: 0
- Duration: 93.37 seconds
- Base HEAD: 50f14fb
- Python: 3.14.6
- pytest: 9.1.1

Validation environment:

C:\PhoenixAI_SafeBackups\V10.4.8_validation_20261124_222747_809\venv

### Test groups

| Group | Passed |
|---|---:|
| Trading Guard, FTMO and ordinary account risk | 158 |
| Persistent risk state | 37 |
| SQLite state archive | 37 |
| Deterministic accounting | 40 |
| Close event persistence | 22 |
| Close event history integrity | 11 |
| Daily rollover contract | 60 |
| SQLite V3 rollover persistence | 33 |
| TOTAL | 398 |

### Consolidation suite

- Tests/test_trading_guard.py
- Tests/test_trading_guard_ftmo.py
- Tests/test_ftmo_2_step_risk.py
- Tests/test_ftmo_news_session_guard.py
- Tests/test_ordinary_account_risk.py
- Tests/test_trading_guard_state.py
- Tests/test_trading_guard_state_store.py
- Tests/test_trading_guard_accounting.py
- Tests/test_trading_guard_close_events.py
- Tests/test_trading_guard_rollover.py
- Tests/test_trading_guard_rollover_store.py

### Intermediate gates

- B.34: 130 passed in 23.76 seconds.
- B.35: syntax and import PASS.
- B.36: 163 passed in 34.64 seconds.
- B.37: 398 passed in 93.37 seconds.
- B.38: backup verification 12/12, manifest PASS.

The above runs overlap and must not be added together.

The previous V10.4.8 full regression remains 1492 passed.
The V10.4.9 full regression has not yet been executed.

All new persistence tests use temporary databases and synthetic data.
No real broker authentication or trading authorization is established.

Forbidden connection and demo safety gate tests were not executed.

Git diff --check passed for tracked modifications.
Untracked files require final staging or separate whitespace validation.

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

### Recorded offline test evidence

| Suite | Passed |
|---|---:|
| Monetary risk contract | 34 |
| Paper monetary sizing | 20 |
| FTMO news and session policy | 153 |
| Paper FTMO integration | 25 |
| Monetary close assessment | 35 |
| Initial persistent FTMO assessment | 21 |
| Persistent rollover | 20 |
| Paper position identity | 14 |
| E.6.3 targeted regression | 169 |
| E.6.5 Bridge interface tests | 16 |

### Latest regression evidence

E.6.3:

- Tests/test_paper_ordinary_account.py
- Tests/test_paper_persistent_ftmo.py
- Tests/test_paper_dynamic_protection.py
- Tests/test_paper_atomic_close.py

Result: 169 passed in 85.02 seconds.

E.6.5:

- Tests/test_paper_persistent_bridge.py

Result: 16 passed in 1.55 seconds.

Latest two separate suites: 185 passed.

Earlier suites may overlap later regression coverage.
Do not sum all historical counts as unique tests.

Bridge interface tests use mocked dependencies.
End-to-end Bridge validation remains pending.

Full offline regression: NOT EXECUTED.
Broker authority: NOT VERIFIED.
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

### Final regression evidence

- Previous V10.4.8 regression: 1492 passed.
- Current V10.4.9 regression: 2191 passed.
- Difference in reported test totals: 699.
- Tests/test_paper_bridge_end_to_end.py: 10 scenarios.
- BUY/SELL profit, loss and break-even settlement.
- Daily rollover, invalid balance, active position and interruption.
- Evidence is based on the observed terminal result.
- Synthetic fixtures do not establish broker authority.
- Operational trading tests remain excluded.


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

## V10.5.G.1 FINAL OFFLINE REGRESSION - 2026-12-01

- Command:
  `python -m pytest -q Tests --ignore=Tests/test_mt5_connection.py --ignore=Tests/test_demo_safety_gate.py`
- Result: 2306 passed, 0 failed, 0 skipped, 0 pytest warnings.
- Pytest duration: 620.61 seconds (10:20); EXIT_CODE=0.
- Full stdout/stderr and verification report:
  `C:\PhoenixAI_SafeBackups\V105_G1_FINAL_20261201_203741.txt`
- Excluded: `Tests/test_mt5_connection.py` and
  `Tests/test_demo_safety_gate.py`. No MT5 connection was initiated.
- HEAD before/after: unchanged at
  `5a17d7566ce42caea7c931e55867ca35d95aea1e`.
- Source hashes before/after:
  - `Core/isolated_research_analysis.py`:
    `F4D51B797215BF6EC9EBFA97D2F0F7CBBC58B9CF3AF5E16797552DC470C34696`
  - `Tests/test_isolated_research_analysis.py`:
    `3068D2C1AD5F3D47F037DE0A91E6646BC7375DB8B1FB026E48E2D1C41A859A9C`
- G.1 `git diff --check`: exit 0; only line-ending conversion notices.

## F.5.7.B AND F.5.8 TARGETED VALIDATION

- F.5.7.B adds positive three-window isolated walk-forward coverage,
  including cutoff boundaries, capital carry-forward, validated economic
  results and research-only authorization flags.
- F.5.8 targeted module result: 19 passed in 10.73 seconds.
- IPC timeout paths track daemon threads by connection/operation, report
  residual activity, retain unresolved connections and reject reuse.
- Process cleanup uses bounded joins after terminate/kill; a surviving
  process is reported and its reference retained. The survivor test uses a
  simulated process.
- Limitation: Python cannot forcibly stop a thread blocked in native/IPC
  work. Tests do not establish scientific validity or operational readiness.
- MODE=DEMO; MT5_DEMO_TRADING_ENABLED=False;
  STRATEGY_VALIDATION_POLICY=None. Execution and promotion remain FALSE.
- RELEASE AUTHORIZED: FALSE.
