# Phoenix AI 1.0 Stable — perimetro e criteri di accettazione

**Stato:** bozza operativa, non approvata<br>
**Data:** 02/11/2026<br>
**Riferimenti:** [roadmap ufficiale](Docs/Docs/03_ROADMAP.md), [piano di completamento](ROADMAP_COMPLETION_PLAN.md)

Questo documento rende verificabile il perimetro della versione 1.0 senza sostituire la roadmap storica. Le scelte ancora aperte sono indicate esplicitamente. Il superamento dei test tecnici non dimostra redditività e non abilita il trading LIVE.

## Confine operativo e sicurezza

- Le prove di sviluppo e regressione usano simulatori, fixture e database temporanei.
- La modalità di configurazione resta `DEMO`; `MT5_DEMO_TRADING_ENABLED` resta `False` e il trading EA resta disabilitato.
- Nessun criterio di questo documento autorizza connessioni o invio di ordini MT5. Un'eventuale validazione forward DEMO richiede una decisione e una sessione separate.
- La dashboard 1.0 è di sola lettura. Non contiene comandi di apertura/chiusura, avvio o promozione di strategie.
- LIVE può essere considerato solo dopo il superamento dei criteri di rilascio e un'approvazione separata. Il rilascio 1.0 non lo attiva automaticamente.

## Prova forward DEMO — 05/11/2026

L’utente ha autorizzato una prova operativa separata dalla release 1.0. Con conto `TenTrade-Server` verificato DEMO e gate Python abilitato soltanto in memoria, Phoenix ha inviato un ordine BUY XAUUSD da 0.02 lotti. Il processo è rimasto attivo per monitorare la posizione e i log hanno confermato l’attivazione del break even. Il gate persistente `MT5_DEMO_TRADING_ENABLED=False` e il default EA `InpEnableTrading=False` sono rimasti invariati. Questo forward test non prova redditività e non autorizza LIVE.

## Prova automatica DEMO — 19/11/2026

Su richiesta dell’utente, Phoenix si è collegato al terminale già autenticato, ha verificato il conto DEMO `TenTrade-Server`, selezionato autonomamente USDJPY e BUY, calcolato 0,54 lotti dal rischio stimato dal broker (104,48 contro budget 104,71, pari all’1%) e ricevuto conferma MT5 dell’esecuzione a 159,376. Il primo tentativo era stato rifiutato per sizing non valido; il sizing è stato corretto per usare `order_calc_profit` in valuta conto e il prezzo corrente bid/ask, con test mock fail-closed. Il processo con gate DEMO temporaneamente abilitato è stato poi arrestato. La posizione aperta è stata sincronizzata in un nuovo processo DEMO con gate trading `False`, che resta in sola lettura e non può aprire o chiudere ordini. Il file di configurazione resta `False` e l’EA resta disabilitato. Questa prova non certifica redditività né autorizza LIVE.

## Riesecuzione a gate chiuso — 19/11/2026

Dal successivo checkpoint, rispettando il vincolo di non inviare ordini, `CoreSystem.run_live_trading()` è stato eseguito contro il terminale DEMO senza fornire un simbolo. Il broker ha verificato il conto, lo scanner ha scelto il mercato e `LiveTradingEngine` ha completato due cicli fino allo stop temporaneo. I database erano temporanei. La regressione automatizzata dimostra che con il gate `False` `MT5Broker.execute()` rifiuta prima di qualunque chiamata API MT5. Configurazione e default EA restano disabilitati. Suite completa corrente: **349 passed, 3 warning Pandas, nessuno skip**. Questa prova attesta avvio, selezione e monitoraggio; non l’esecuzione di ordini.

## Perimetro proposto

**Decisione utente 20/11/2026 — selezione autonoma:** una sola posizione attiva alla volta; dopo ogni chiusura confermata Phoenix deve analizzare di nuovo l’universo approvato e selezionare il simbolo migliore per il trade successivo. Non si richiede l’apertura simultanea di più posizioni. Se MT5 espone più posizioni Phoenix inattese, il motore single-position deve sospendere nuovi ingressi e richiedere riconciliazione.

| Area roadmap | Requisito 1.0 proposto | Criterio verificabile | Stato / decisioni |
|---|---|---|---|
| Dati e multi-asset | Universo iniziale piccolo, versionato e supportato end-to-end da provider dati, simboli broker, precisione, sizing e backtest. L’eventuale gestione contemporanea di più posizioni deve avere un limite di rischio aggregato esplicito. | Per ogni simbolo approvato: dati validi, mapping esplicito, test di precisione/sizing, backtest e paper isolati; simboli non supportati rifiutati senza fallback ambiguo. Per la gestione simultanea: selezione per simbolo, stato/chiusure indipendenti, limite aggregato verificato e test di concorrenza sul DB. | Profilo iniziale approvato: BTCUSD, EURUSD, GBPUSD, USDJPY, XAUUSD; H4 operativo principale e D1 contesto. Allowlist MT5 1.0 e test mock mapping/sizing/risk gate completati. Verifica read-only MT5 DEMO 18/11: tutti e cinque i simboli hanno restituito 30 barre H4 valide (ultima 06:00 UTC), 10 barre D1 valide (ultima 17/11 22:00 UTC) e tick disponibile. Un primo controllo aveva rifiutato BTCUSD per storico stale; il successivo controllo timestamp grezzi e la ripetizione completa hanno confermato il feed fresco, mentre il rifiuto fail-closed resta attivo per dati obsoleti. Qualità e continuità restano osservazioni puntuali, non garanzia permanente. Yahoo mappa BTCUSD→BTC-USD, EURUSD→EURUSD=X, GBPUSD→GBPUSD=X e USDJPY→JPY=X; XAUUSD canonico è rifiutato su Yahoo, GC=F non è usato come sostituto. **Gap runtime:** una sola posizione è intenzionale per decisione utente; `LiveTradingEngine` ora richiede nuova selezione autonoma dopo ogni chiusura confermata, con candela tracciata per simbolo e rifiuto fail-closed di più posizioni MT5 inattese. Copertura mock mirata e suite completa passate il 20/11. Nessun forward test eseguito; gate DEMO ed EA restano disabilitati.
| Broker | In 1.0 è supportato un solo adapter broker: MT5 sul profilo DEMO approvato. Paper è una simulazione interna e non un broker. Il supporto multi-broker è rinviato a una versione successiva. | Adapter MT5 coperto da test isolati su routing, rischio, invio/riscontro e chiusura fail-closed; Paper resta isolato. Nessun percorso LIVE abilitato. | Decisione utente 02/11/2026: nessun secondo broker in 1.0. MT5 è l’unico broker; i test automatici usano mock; la prova DEMO autorizzata del 19/11 è documentata sopra. Nessun segreto va aggiunto al repository. |
| Modalità | Backtest e Paper per sviluppo; DEMO come gate operativo disabilitato finché non autorizzato; LIVE fuori dal percorso normale. | Configurazioni verificate e test che dimostrano assenza di invio ordini nei percorsi bloccati. La UI non presenta LIVE come ambiente selezionabile; resta di sola lettura. | Configurazione DEMO e gate MT5 disabilitato verificati. `execute()` e `close()` richiedono sia `MODE=DEMO` sia `MT5_DEMO_TRADING_ENABLED=True`; test mock verificano il blocco fuori DEMO. Configurazione corrente: `MT5_DEMO_TRADING_ENABLED=False`. Il valore storico `terminal_info.trade_allowed=False` del 02/11 non è assunto come stato corrente; il broker ha confermato un ordine DEMO autorizzato il 19/11. Dashboard locale mostra BACKTEST/PAPER e non presenta LIVE come selezione. |
| Dashboard professionale | Vista sola lettura di modalità e stato sistema, posizioni aperte, esposizione/rischio e limiti, operazioni chiuse, metriche, ricerca e report. Dati e stato devono indicare fonte e ultimo aggiornamento. | Verifica UI per stati vuoto, disponibile, obsoleto e database mancante; nessun dato sintetico presentato come live; verifica apertura DB read-only e nessuna modifica DB dalla dashboard. | Prototipo aggiornato: archivi BACKTEST/PAPER, runtime DEMO/gate MT5, report PDF, equity teorica e rischio indisponibile marcati. Ricerca storica integrata con comando esplicito e query read-only; AppTest copre BACKTEST/PAPER e ricerca. Il servizio genera PDF effettivo dal DB fixture e rifiuta LIVE/DEMO o mismatch; test mirati passati. Suite completa dopo il fix fail-closed del gate (19/11): 339 passati, 3 warning Pandas, nessuno skip. Snapshot runtime persistente Phoenix MT5 implementato e coperto da test mock; rischio residuo in valuta conto quando stimato dal broker, esposizione per valuta nativa e stima lorda/netta in valuta conto dal profitto per tick. Totali in valuta conto solo con snapshot completo, valuta omogenea e importi finiti; altrimenti N/D. QA visuale browser su fixture locali completata il 17/11 senza connessioni MT5; il monitor DEMO del 19/11 sincronizza la posizione USDJPY con gate trading False e non può aprire o chiudere ordini. Il processo era attivo al controllo 00:28; la continuità oltre questa osservazione puntuale resta da riconfermare. |
| Report PDF | PDF effettivo, leggibile e riproducibile, con periodo, modalità, universo, metriche e limiti del report. | File identificabile come PDF, contenuto e impaginazione verificati, nessun dato o risultato inventato quando manca una fonte. | Generatore multi-pagina e metadati Dashboard/PerformanceAnalytics verificati. QA visuale 18/11 su fixture A4 singola e sintetica da 3 pagine; corretta una continuazione orfana. Export dashboard da DB fixture verificato nei byte PDF, inclusi periodo, universo, metriche e modalità BACKTEST; LIVE/DEMO e mismatch rifiutati. Modalità e limiti non presenti nei dati restano dichiarati indisponibili. Suite completa dopo il fix fail-closed del gate (19/11): 339 passati, 3 warning Pandas, nessuno skip. Report end-to-end PerformanceAnalytics verificato su fixture SQLite. Download browser completato su staging con database sintetico; la QA visuale dei PDF locali è stata completata. |
| Database e journal | Migrazioni compatibili, identità/idempotenza dei trade, esportazione e procedura testata di backup/ripristino. | Test su DB nuovo e legacy, reinvio della stessa chiusura, backup e restore su copia temporanea con conteggi/hash confrontati. | Idempotenza `trade_id` aggiunta localmente. Helper SQLite di backup/ripristino implementato con controllo integrità e rifiuto overwrite; round-trip, destinazione preesistente e sorgente corrotta verificati. Test d’integrazione aggiunto: backup ripristinato in `clean-install/data`, dashboard lo apre read-only e metriche/integrità coincidono (**13 test mirati passati**). Migrazione da schema V5 preserva i record; test DB mirati idempotenza/backup/restore (**9 passati**) verificano anche l’INSERT legacy e l’ordine delle prime 18 colonne dopo V8. Probe con il `DatabaseManager` del commit base su DB V8 temporaneo: lettura e insert legacy PASS, riapertura corrente e `integrity_check=ok`; il rollback del processo applicativo completo resta da provare. Il cutover dell’applicazione e il restore di un archivio operativo reale restano da validare. |
| Validazione e learning | Richiedere tutti i criteri economici concordati prima di approvare una strategia; conservare la sequenza ricerca → validazione → approvazione → apprendimento. I risultati appresi non modificano autonomamente il percorso operativo. | Criteri mancanti, metriche mancanti/non numeriche o valori non finiti devono produrre INVALID. Una strategia non passa alla fase successiva se il protocollo OOS/costi/slippage non è approvato. | `StrategyValidator` richiede i cinque criteri, metriche finite, soglie coincidenti con `STRATEGY_VALIDATION_POLICY` e contesto OOS/walk-forward con split temporale, costi, slippage e baseline. Il backtest dichiara il drawdown in valuta conto e il validatore rifiuta unità assenti o diverse dalla policy. La policy è `None` per default e il learning rivalida i risultati; promozione bloccata finché il protocollo non viene approvato e configurato. Persistenza learning append-only con versione evento, snapshot policy e fingerprint, rollback/revoca dopo riavvio verificati su DB temporaneo. Core la attiva solo con policy OOS approvata; `STRATEGY_VALIDATION_POLICY=None` mantiene promozione learning e scrittura learning disabilitate. Le run Strategy Discovery sono archiviate append-only nel DB BACKTEST e supportano restore/revoca persistente dopo riavvio senza applicare parametri. |
| ML / ottimizzazione | Ricerca non operativa fino a validazione temporale fuori campione, baseline, costi/slippage, soglie approvate e rollback. | Nessun leakage temporale; confronto ripetibile con baseline; promozione bloccata se mancano criteri o approvazione. | Strategy Discovery modifica solo parametri strategici allowlisted; rifiuta gate runtime, rischio, costi e policy, valida lo spazio prima della mutazione e ripristina i valori dopo ogni candidato. Ranking scarta metriche mancanti o non finite. Metodo/soglie economiche ancora da approvare prima delle prove; la persistenza append-only delle run Strategy Discovery nel DB BACKTEST, restore dopo riavvio e revoca persistente sono verificati su DB temporanei; i risultati non modificano i parametri attivi e non aggirano la policy OOS, ancora da approvare. |
| Installazione e recupero | Guida per recupero DB senza segreti; installazione pulita, dipendenze, log e arresto sicuro da verificare. | Ripristinare su percorso nuovo, verificare integrità e avvio su ambiente isolato. | Procedura backup/restore verificata su DB temporanei; `requirements-release.txt` combina core/dashboard/MT5 e `requirements-test.txt` aggiunge pytest. Installazione pulita del profilo combinato, `pip check` e suite completa (285 passati, 2 warning nella verifica iniziale) verificati. Nel checkpoint 19/11 `pip check` e suite completa dopo persistenza learning versionata (330 passati, 3 warning in 53.44s) era PASS al checkpoint precedente; il lock da 50 distribuzioni è stato installato in un venv indipendente e confrontato esattamente con `pip freeze`. Smoke della dashboard estratta in staging con archivi sintetici: HTTP 200. Il Ctrl+C del wrapper PowerShell non ha terminato il processo in due run; entrambi hanno restituito HTTP 200 e il processo è stato fermato esplicitamente. Separatamente, il percorso `Server.stop()` del bootstrap Streamlit ha chiuso runtime e bootstrap con exit 0 dopo HTTP 200. Suite più recente dopo la regressione gate fail-closed (19/11): **339 passed, 3 warning in 62.64s**, nessuno skip. Il launcher dedicato è verificato su staging con HTTP 200 e CTRL+BREAK fino a exit 0; CTRL+BREAK è il comando documentato di arresto Windows. Backup restore launcher verificato in staging isolato; deploy/cutover e rollback del servizio nell host target restano da validare.

Runbook operativo di staging/cutover/rollback: [RELEASE_DEPLOYMENT_ROLLBACK.md](RELEASE_DEPLOYMENT_ROLLBACK.md). Il documento distingue le prove locali dal cutover e dal rollback applicativo ancora da verificare.

Verifica successiva 19/11/2026: lock installato in un venv indipendente nuovo; confronto esatto `pip freeze` (50 distribuzioni), `pip check` PASS, dashboard staging e download PDF browser verificati. Suite completa più recente, inclusi test bundle, intervallo UTC/spread provider, sicurezza import e launcher: **349 passed, 3 warning in 51.79s**, nessuno skip. Restano da validare il cutover/rollback end-to-end nell'ambiente target e il protocollo economico OOS approvato.

## Criteri di rilascio

La 1.0 è candidata al rilascio solo quando:

1. ogni area obbligatoria della tabella ha evidenza di test o documentazione riproducibile;
2. l'universo e gli adapter supportati sono elencati per nome/versione e verificati end-to-end;
3. suite completa, contratti adapter, migrazioni, backup/restore, dashboard e report passano in ambiente isolato;
4. i criteri economici sono fissati prima dei backtest di valutazione e includono costi/slippage, split temporale, drawdown massimo, campione minimo e baseline;
5. le limitazioni residue sono pubblicate e il gate operativo resta separato dal rilascio.

## Osservazioni MT5 DEMO — 02/11/2026

Connessione completata tramite il broker configurato; il controllo applicativo ha verificato un conto DEMO sul server `TenTrade-Server`. `terminal_info.trade_allowed` ha restituito `False`. La connessione è stata chiusa al termine delle letture. Non sono stati chiamati metodi di invio ordini e non sono stati letti o riportati saldo, login o password.

I simboli canonici esatti sono presenti; il terminale espone anche varianti con suffissi `.ecn` e `.cnt` (XAUUSD ha inoltre varianti `7d`). Per evitare mapping ambiguo la proposta usa i nomi canonici senza suffisso. Una richiesta di due barre ha restituito dati per ciascuno dei timeframe seguenti: M5, M15, M30, H1, H4 e D1. Questa prova non attesta profondità, continuità o qualità dello storico.

| Simbolo | Cifre | Tick size | Tick value restituito | Contract size | Volume minimo / step |
|---|---:|---:|---:|---:|---:|
| EURUSD | 5 | 0.00001 | 1.0 | 100000 | 0.01 / 0.01 |
| GBPUSD | 5 | 0.00001 | 1.0 | 100000 | 0.01 / 0.01 |
| USDJPY | 3 | 0.001 | 0.6343567622 | 100000 | 0.01 / 0.01 |
| XAUUSD | 2 | 0.01 | 1.0 | 100 | 0.01 / 0.01 |
| BTCUSD | 2 | 0.01 | 0.01 | 1 | 0.01 / 0.01 |

I valori sono una fotografia del terminale e vanno riacquisiti nei test di sizing; tick value e condizioni possono variare per conto e strumento. La proposta per il profilo iniziale è usare H4 come timeframe operativo principale (coerente con `Config/settings.py`) e D1 come contesto opzionale. La scelta è stata approvata dall’utente il 02/11/2026.

### Rilevazione DEMO read-only — 17/11/2026

Su autorizzazione dell’utente è stata aperta e chiusa una connessione read-only al terminale esistente: conto riconosciuto DEMO, terminale connesso, `terminal.trade_allowed=False` e gate applicativo `MT5_DEMO_TRADING_ENABLED=False`. Non sono state interrogate posizioni, né letti saldo/login/password, né invocati metodi di trading. `symbol_info` e tre barre H4 erano disponibili per tutti i cinque simboli. Gli epoch grezzi più recenti erano 17/11 12:00 UTC per EURUSD/BTCUSD, 05/11 20:00 UTC per GBPUSD/USDJPY e 06/11 12:00 UTC per XAUUSD. La freschezza/interpretazione fuso non è certificata; GBPUSD, USDJPY e XAUUSD risultavano arretrati. Un successivo tentativo tramite `MT5Provider` non ha dato esito entro 30 secondi ed è stato interrotto; nessuna validazione end-to-end viene attribuita.

### Metriche economiche da fissare prima della validazione

Non sono impostati valori numerici in questa bozza perché definiscono il rischio accettabile e il metodo di valutazione. Prima della fase 2 il responsabile del progetto deve fissare: intervallo storico e split in-sample/validation/out-of-sample o walk-forward, costi e slippage per asset/broker, drawdown massimo, numero minimo di trade, metriche minime e baseline. I dati out-of-sample non possono essere usati per scegliere i parametri.

#### Scheda di decisione per il protocollo OOS

Questa scheda descrive i valori da approvare. Le fixture in `Tests/strategy_validation_fixtures.py` servono solo ai test e non costituiscono impostazioni economiche approvate.

| Campo | Decisione richiesta | Regola di validazione |
|---|---|---|
| Modalità | `OUT_OF_SAMPLE` oppure `WALK_FORWARD` | Il validatore accetta solo una di queste modalità. |
| Periodo dati | Data di cut-off della selezione, inizio e fine valutazione | Date ISO; `selection_cutoff < evaluation_start <= evaluation_end`. |
| Universo | Simboli e timeframe inclusi nella prova | Usare il profilo approvato solo per fonti e mapping esplicitamente verificati; XAUUSD è ammesso dal feed MT5 osservato, previa verifica end-to-end di dati, contratto e costi. Non sostituirlo con il future Yahoo `GC=F`. |
| Costi | Modello e valori per simbolo/broker | Devono includere commissioni e altri costi effettivamente applicabili. |
| Slippage | Modello e valori per simbolo/broker | Deve essere incluso e riproducibile. |
| Baseline | Strategia di confronto e regola per calcolarla | Nome non vuoto nel contesto di validazione; dati e periodo devono coincidere con la prova. |
| Soglie | `min_net_profit`, `min_win_rate`, `min_profit_factor`, `max_drawdown`, `min_trades` | Valori finiti approvati; drawdown in valuta conto. |
| Approvazione | Responsabile e data della decisione | Solo dopo l’approvazione la policy potrà essere trasferita in `STRATEGY_VALIDATION_POLICY`. |

**Stato:** valori economici non ancora scelti. La promozione resta disabilitata; questa scheda non avvia backtest valutativi né modifica la configurazione.

**Verifica tecnica 19/11/2026:** audit del percorso `CoreSystem.run_backtest()` → `ExecutionEngine` → `ExecutionReport` ha rilevato che il PnL simulato deriva dal movimento del prezzo moltiplicato per la size; non è stato trovato un modello applicato di spread, commissione e slippage. `RiskPositionSize` usa inoltre una formula generica per unità, mentre il sizing MT5 applica contratto e conversione in valuta conto separatamente. `StrategyValidator` controlla le dichiarazioni `costs_included`/`slippage_included` e i nomi dei modelli nel contesto, ma non verifica che i costi siano stati effettivamente applicati al PnL. Non eseguire backtest OOS valutativi né abilitare la promozione finché PnL/sizing, conversioni e modello dei costi non siano implementati per simbolo e coperti da test.

Lettura MT5 DEMO in sola lettura 19/11: terminale connesso e server `TenTrade-Server` verificato DEMO. Specifiche correnti lette per EURUSD, GBPUSD, USDJPY, XAUUSD e BTCUSD; spread istantanei rispettivamente **9, 14, 8, 25 e 1.473 punti**. Il campo commissione non è esposto da `symbol_info`; questi spread sono una fotografia, non una serie storica. Una richiesta limitata di tick storici EURUSD (02/01/2025 UTC) è rimasta bloccata nell'IPC MT5 anche con timeout impostato ed è stata interrotta; nessun dato storico spread è attribuito. Nessun ordine inviato.

La [pagina ufficiale di confronto conti TenTrade](https://tentrade.com/en/trade/brokerage-accounts/online-trading/) consultata il 20/11/2026 distingue più profili: PRO pubblica commissione zero e spread da 1,1 pip; ECN pubblica 3 USD per lotto per lato e spread da 0 pip; sono inoltre elencati Cent, Swap Free e Dynamic Leverage. Sono condizioni promozionali “da”, non serie storiche per simbolo e non identificano il profilo del conto DEMO. L'utente ha dichiarato di non conoscere il profilo conto. La commissione e il modello di finanziamento rimangono pertanto non determinati; non usare questi valori pubblici come storico OOS.

## Decisioni richieste per chiudere la Fase 1

Il profilo asset/timeframe è stato approvato dall'utente il 02/11/2026. L'utente ha deciso il 02/11/2026 di non includere un secondo broker in 1.0. Resta una decisione aperta:

1. **Protocollo economico:** fissare i valori e i periodi richiesti nella sezione precedente. Non saranno stimati dai risultati osservati.

Il perimetro broker della 1.0 è così fissato a un solo adapter MT5, senza secondo broker. La Fase 1 resta aperta per il protocollo quantitativo OOS e la traduzione dei requisiti approvati in test di accettazione. Il presente documento non approva soglie economiche non ancora concordate.

### Aggiornamento analytics e report — 18/11/2026

Un test end-to-end con fixture SQLite ha rilevato e corretto un disallineamento tra l’ordine fisico delle colonne e gli indici usati da PerformanceAnalytics. `DatabaseManager.load_trades()` restituisce ora una proiezione canonica esplicita anche per gli archivi legacy migrati. L’export PDF verifica valori derivati dai record e indica come non disponibili modalità e limiti assenti dal DB. Test mirati DB/analytics/report/ricerca: 19 passati; suite completa: 299 passati, 2 warning Pandas, nessuno skip. Nessuna connessione MT5 o ordine.

### Stato dashboard runtime posizioni — 18/11/2026

Implementato lo snapshot persistente read-only delle posizioni Phoenix restituite dal bridge MT5. La freschezza è limitata nel tempo; stati assenti, incerti o scaduti risultano N/D, non flat. Il rischio residuo è calcolato in valuta conto solo con una stima broker valida; l’esposizione lorda non è ancora disponibile. Test locali/mock: 43 mirati e suite completa 305 passati, 2 warning Pandas. Non è stata eseguita una nuova connessione MT5; validazione con runtime DEMO attivo e QA browser restano aperte.

### Riscontro runtime MT5 — 18/11/2026

Collegamento DEMO read-only verificato: una posizione Phoenix è risultata aperta e il rischio residuo allo stop era stimabile. La pipeline DB/dashboard è stata provata su un DB temporaneo; nessuna scrittura al DB runtime, nessun ordine o chiusura. La verifica non lascia il programma operativo in background.

### Monitor DEMO read-only — 18/11/2026 09:25 Europe/Rome

Il ciclo `CoreSystem().run_live_trading("EURUSD")` è stato avviato dal terminale MT5 esistente (PID 5196). Due snapshot persistiti nel database runtime, a circa 30 secondi di distanza, sono risultati freschi: una posizione Phoenix e rischio residuo disponibile. Gate Python `False` e EA disabilitato; nessun ordine inviato. Il processo era ancora attivo al controllo; questa evidenza è puntuale e non certifica continuità futura né la QA visuale browser.

### Esposizione per valuta e monitor aggiornato — 18/11/2026

Ora la dashboard può mostrare esposizione lorda e netta per valuta, dai dati contrattuali broker; le valute non vengono sommate senza un cambio account verificato. I test mirati (46) e la suite completa (308, 2 warning Pandas) passano. Monitor DEMO riavviato con PID 1548: snapshot live fresco con una posizione e rischio/esposizione disponibili; gate di trading disabilitati.

### Stati vuoto e parziale snapshot — 18/11/2026

Verificati fail-closed: solo snapshot fresco vuoto dichiara zero posizioni; aggregati rischio/esposizione incompleti restano N/D. Test mirati: 17 passati; suite completa: 310 passati, 2 warning Pandas, nessuno skip.

Riesecuzione operativa read-only 19/11: il percorso DEMO automatico è stato tenuto attivo per due cicli completi con selezione autonoma; database temporanei e gate chiusi. Avvio, monitoraggio e arresto controllato PASS; esecuzione ordini non provata.

## FTMO 2-Step Standard — Accettazione offline

Riferimenti consultati il 23/11/2026. Ambito CFD, fasi Challenge, Verification e FTMO Account Standard. Il profilo va riconfermato contro i termini del conto prima di qualsiasi futura qualificazione.

- **Equity e soglie.** Usare saldo, P&L aperto, swap e commissioni, conteggiati una sola volta. Limite giornaliero = saldo alle 00:00 CE(S)T meno 5% del capitale simulato iniziale. Il primo giorno si usa il capitale iniziale come saldo di riferimento. Limite totale = 90% del capitale iniziale. Sotto una soglia si registra una violazione. A soglia esatta il margine è zero e Phoenix blocca nuove aperture. [Obiettivi FTMO](https://ftmo.com/en/trading-objectives/)
- **Avanzamento.** Challenge 10% e Verification 5%, con posizioni chiuse e almeno quattro giorni distinti con un'apertura in ciascuna fase. FTMO Account senza target e senza minimo di giorni. [Obiettivi FTMO](https://ftmo.com/en/trading-objectives/)
- **News e sessioni di mercato.** Sul conto Standard dopo la valutazione, considerare la finestra ±2 minuti sulle news e sugli strumenti indicati, anche per SL, TP e ordini pendenti. Le posizioni devono essere chiuse prima delle pause di mercato superiori a due ore. Applicare le restrizioni per fase e mantenere la verifica separata delle pratiche vietate. [News](https://ftmo.com/en/faq/can-i-trade-news/) · [Pause di mercato](https://ftmo.com/en/faq/can-i-hold-positions-overnight-or-over-the-weekend/) · [Pratiche vietate](https://ftmo.com/en/forbidden-trading-practices/)

| Scenario sintetico | Esito atteso |
|---|---|
| Capitale 100.000, primo giorno | Soglie 95.000 e 90.000. |
| Capitale 100.000, saldo a mezzanotte 102.000, equity 98.000 | Soglie 97.000 e 90.000. Margini 1.000 e 8.000. |
| Equity 97.000 oppure 96.999,99 con soglia giornaliera 97.000 | Al limite, zero margine e blocco di nuove aperture. Sotto, violazione giornaliera. |
| Saldo a mezzanotte 93.000 ed equity 89.999,99 | Soglia giornaliera 88.000. Violazione del limite totale 90.000. |
| Posizione aperta al cambio giorno, con P&L flottante, swap e commissioni | Ricalcolare la soglia dal saldo della nuova giornata. Confrontarla con l'equity completa. Verificare cambio giorno sia in inverno sia in estate. |
| Challenge a 110.000 o Verification a 105.000 con tre giorni di apertura oppure una posizione ancora aperta | Avanzamento non maturato. Ripetere con posizioni chiuse e quattro giorni di apertura per verificare il passaggio. |
| Più aperture nello stesso giorno o sola chiusura il giorno dopo | Contare il giorno dell'apertura una volta sola. |
| News selezionata a T su uno strumento interessato | Su FTMO Account Standard verificare interno, estremi e punti esterni alla finestra T ± 2 min, includendo SL, TP e pendenti. Verificare anche strumento non interessato e Challenge/Verification. |
| Pausa di mercato di 2 ore oppure superiore a 2 ore | La regola di detenzione scatta solo sopra le 2 ore per FTMO Account Standard. Verificare festività e calendario per simbolo. |
| Equity o saldo di riferimento assenti, dati obsoleti o calendario richiesto indisponibile | NO TRADE per nuove aperture, con motivazione registrata. |
| Candidato auto-learning con modifica a soglie, calendario o gate | Rifiutare la modifica del profilo. Conservare il motivo della proposta respinta. |

### Bozza operativa per il protocollo fuori campione

- **Metodo proposto.** `OUT_OF_SAMPLE` come prima prova, con selezione conclusa prima della finestra di verifica. Congelare candidato, baseline, profilo e policy prima di aprire la finestra di valutazione.
- **Baseline proposta.** Configurazione strategica corrente congelata prima della selezione. Usare gli stessi simboli, dati, finestre, costi, modello di slippage e profilo di conto del candidato. Salvare identificativi e versioni per ripetere il confronto.
- **Verdetto.** Registrare separatamente profitto netto, win rate, profit factor, drawdown in valuta conto, numero di trade e violazioni del profilo. Il limite contrattuale della prop firm non definisce da solo la soglia economica interna di approvazione.
- **Da approvare prima delle prove.** Date e copertura dati per simbolo, commissioni, spread, swap, slippage e cinque soglie economiche della scheda OOS. Usare fixture sintetiche per verificare il calcolo. Mantenere disattivata la promozione fino all'approvazione della policy.
