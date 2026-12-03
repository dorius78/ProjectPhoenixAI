# Phoenix AI — Proposta di policy scientifica OOS

**Identificativo:** `PHX-OOS-SCI-001`  
**Versione proposta:** `0.2.0`  
**Stato:** `PARTIALLY_APPROVED` — approvazioni circoscritte, decisioni residue aperte  
**Checkpoint:** V10.5 G.3, 02/12/2026  
**Attivazione:** `STRATEGY_VALIDATION_POLICY=None`; promozione, esecuzione e release non autorizzate

Questa proposta completa la definizione tecnica avviata nel checkpoint G.2. Il titolare ha approvato esplicitamente solo le decisioni elencate nella sezione 13. I parametri non approvati restano irrisolti, non possono produrre `ACCEPTED` e non vengono trasferiti in configurazione. I risultati sintetici non contano come campione di mercato né possono autorizzare promozione reale.

## 1. Componenti esistenti da riutilizzare

| Componente | Già disponibile | Limite rispetto alla policy scientifica |
|---|---|---|
| `StrategyValidator` | Fail-closed se policy/criteri/contesto mancano; controlla metriche finite, split temporale, modalità OOS/WALK_FORWARD, unità drawdown, ledger per-trade e riconciliazione dei costi; confronta i criteri con la policy. | Non calcola inferenza statistica, baseline, correzioni per multiple testing o soglie per profilo. Profit factor `None` non è una metrica accettabile. Non autentica da solo la fonte storica. |
| `StrategyEvaluationProtocol` | Split cronologico UTC e warmup; strategia congelata con digest; selezione su slice separata; finestre walk-forward non sovrapposte; aggregazione con controlli d’integrità e monetari; continuità del capitale e del rischio giornaliero. | Non implementa la terza partizione di holdout finale intoccabile né il ciclo di consumo/invalida-holdout. |
| `assess_walk_forward_robustness()` | Descrive finestre profittevoli, finestra peggiore/migliore, dispersione, concentrazione, trade minimi e risultato senza la migliore; restituisce `MEASURED_NOT_APPROVED`. | Le misure sono descrittive, senza soglie approvate, inferenza o analisi di regime. |
| `EconomicModelV1` e adapter Backtest | Valuta PnL netto in valuta conto con termini strumento, conversioni e prove temporali per spread, commissioni, slippage e finanziamento; il ledger è riconciliato dal validatore. | `Evidence.verified` non equivale ad autenticazione indipendente della fonte. Non sono disponibili stress scenario predefiniti né autorità storica reale configurata. |
| Learning Engine | Richiede una validazione, salva eventi/versione, snapshot policy e fingerprint SHA-256; non ripristina strategie attive con fingerprint diverso o assente. | La policy è generica: mancano schema/versionamento approvati, profilo, manifesti dei dati, trial ledger e report statistico vincolati al fingerprint. Il default Core resta bloccato. |
| Rischio Phoenix/FTMO | Phoenix: rischio massimo per trade `1%`, limite giornaliero `3%`, stop dopo `4` perdite consecutive. FTMO 2-Step: loss giornaliera `5%`, loss totale `10%`; Challenge `10%` target e Verification `5%`, almeno 4 giorni di trading. | La validazione OOS deve riprodurre i gate applicabili e non sostituire né allentare i limiti runtime. Il profilo ordinario non ha una soglia generale di drawdown totale già approvata. |

Riferimenti di implementazione: `Core/strategy_validator.py`, `Core/strategy_evaluation_protocol.py`, `Core/economic_model.py`, `Core/backtest_engine.py`, `Core/learning_engine.py`, `Config/settings.py`, `Core/ftmo_2_step_risk.py` e [criteri FTMO 2-Step esistenti](V1_SCOPE_AND_ACCEPTANCE.md).

## 2. Profili proposti

Un profilo identifica una combinazione non aggregabile: `account_type / phase / broker+symbol / timeframe / account_currency / policy_version`. Ogni simbolo, timeframe, conto e fase FTMO ha una decisione distinta e un campione proprio.

| Famiglia | Universo iniziale proposto | Timeframe | Trattamento |
|---|---|---|---|
| FX major | EURUSD, GBPUSD, USDJPY | H1, H4, D1 | Profilo separato per ogni timeframe e valuta conto; sessioni/rollover e conversioni sono specifici del feed. |
| Metallo | XAUUSD | H1, H4, D1 | Profilo separato da FX; termini del contratto e costi specifici, nessuna sostituzione con `GC=F`. |
| Crypto | BTCUSD | H1, H4, D1 | Profilo separato; calendario UTC 24/7, weekend e spread/slippage propri. |
| Conti ordinari | Profili sopra | H1/H4/D1 | Sizing e valuta conto del broker devono essere dichiarati; mantenere i limiti Phoenix e il drawdown totale massimo approvato dell'8%. |
| FTMO 2-Step | Profili sopra | H1/H4/D1 | Sottoprofili distinti `CHALLENGE`, `VERIFICATION`, `ACCOUNT`; nessun pooling fra fasi o con conto ordinario. La fase/account type e le regole applicabili sono parte del contesto congelato. |

L'universo strumentale è quello MT5 già elencato in `Config/settings.py`. H1, H4 e D1 sono mantenuti come profili distinti, senza pooling di risultati; nessun timeframe o profilo dimostra da solo profondità, freschezza o autenticità dello storico. L'aggiunta o rimozione di asset, timeframe, broker o conto crea un nuovo profilo e una nuova famiglia di test multipli.

## 3. Baseline

1. **Baseline primaria comune:** nessuna operazione (`cash/no-trade`), rendimento netto pari a zero sullo stesso intervallo e nella stessa valuta conto. È riproducibile, non introduce una strategia implicita e rende interpretabile il test di rendimento netto positivo.
2. Confrontare candidato e baseline sugli stessi timestamp e capitale iniziale. Il report deve mostrare sia rendimento netto assoluto sia rendimento in eccesso rispetto alla baseline. Una baseline incompleta o non ricalcolabile rende il risultato insufficiente.
3. **Benchmark secondario facoltativo:** strategia passiva/deterministica adatta allo strumento, solo se è specificata prima del test, con esposizione/rischio comparabili, costi, conversioni e calendario identici. Non sostituisce la baseline primaria e non va scelta dopo aver visto l’holdout.
4. Gli obiettivi FTMO (10%/5% delle fasi) sono requisiti di fase, non benchmark statistici e non ragioni per aumentare il rischio. La probabilità di soddisfare gli obiettivi va riportata separatamente, con limiti FTMO/Phoenix applicati.

## 4. Disegno temporale e protezione dall’overfitting

- **Selezione:** dati cronologici disponibili fino a un cutoff dichiarato; Strategy Discovery e scelta dei parametri restano confinati a questa porzione. Registrare append-only ogni candidato, parametro, tentativo, metrica e scarto.
- **Validazione:** porzione successiva usata per fissare modello, baseline, costi e protocollo. Le decisioni prese qui non trasformano i dati in holdout.
- **Walk-forward:** riutilizzare le finestre esistenti: ogni selezione precede la rispettiva valutazione, parametri congelati per la finestra successiva, finestre di valutazione cronologiche e non sovrapposte, capitale e stato di rischio continui. Conservare tutti i risultati, compresi quelli non favorevoli.
- **Holdout finale:** riservare una coda cronologica unica, mai usata per tuning, baseline selection, soglie, scelta dell’asset o comunicazioni iterative sul modello. Suggerimento iniziale da deliberare: ultimo 20% del periodo utilizzabile e almeno 12 mesi, usando il vincolo più lungo; se non contiene il campione richiesto, esito `INSUFFICIENT`, non ridurre la soglia. Una sola valutazione confermativa. Dopo l’accesso, qualsiasi modifica di strategia o policy consuma il holdout e richiede un successivo periodo mai osservato.
- Pur con dati a barre passati al selettore, ogni decisione deve usare esclusivamente informazioni disponibili al timestamp simulato. Imporre warmup senza leakage, timestamp UTC, manifesti immutabili, cut-off esplicito, integrità e nessuna sovrapposizione. Eventi/costi non disponibili al momento non possono essere introdotti retroattivamente.
- La selezione ripetuta di più candidati produce data snooping. Usare il trial ledger completo per correggere le statistiche e non riportare il solo vincitore. Proposta inferenziale: test primario unilaterale sul rendimento netto in eccesso rispetto alla baseline, con family-wise error `5%` e correzione Holm su tutti i profili/candidati confermativi della stessa release. `5%` è un livello convenzionale, non una garanzia; rende esplicito un budget d’errore e impedisce di moltiplicare test nominali indipendenti.
- Come diagnostiche di selezione, calcolare Deflated Sharpe Ratio e Probability of Backtest Overfitting usando il numero completo di tentativi; non sostituiscono il holdout né trasformano dati di selezione in prova confermativa. Soglie DSR/PBO devono essere approvate insieme alla definizione esatta e al trial ledger.

## 5. Inferenza, campione e soglie proposte

Endpoint primario: differenza di rendimento giornaliero netto candidato meno baseline, in valuta conto e con allineamento temporale. Non trattare trade consecutivi o finestre dallo stesso percorso come osservazioni indipendenti.

| Voce | Raccomandazione iniziale da decidere | Motivazione / limite |
|---|---|---|
| Campione totale | Almeno **200 trade chiusi** validi per profilo e holdout | È un floor pratico per evitare conclusioni da pochi eventi, non una prova automatica di potenza o indipendenza. Se l’intervallo di confidenza resta inconcludente, classificare `INSUFFICIENT` anche con 200 trade. |
| Walk-forward | Almeno **5 finestre** non sovrapposte, **30 trade per finestra**; mantenere anche il floor complessivo di 200 | 5 finestre consentono un controllo minimo di stabilità; 30 trade evita finestre quasi vuote. L’eterogeneità temporale permane: le finestre non equivalgono a cinque esperimenti indipendenti. |
| Incertezza | **Approvato:** bootstrap a blocchi appaiato e confidenza **95%** | Mantiene pairing e dipendenze seriali. Block length, unità temporale, repliche e implementazione non sono approvati: non usare i precedenti esempi settimanali come default. |
| Multipli confronti | **Approvato:** Holm, errore familiare **5%** | Il perimetro della famiglia, trial ledger e procedura di calcolo devono essere specificati prima di un risultato valutativo. |
| Rendimento | Netto e superiore alla baseline; CI corretto sopra zero | Evita un target percentuale universale non giustificato e separa significatività pratica da un target prop-firm. L’ampiezza economica minima accettabile resta decisione del proprietario. |
| Profit factor | **Approvato per livelli:** ricerca **≥1,10**; candidato validazione **≥1,25**; preferenziale **≥1,50** | Livelli di classificazione, non prova d'accettazione. Nessun livello PF, anche 1,50, basta senza holdout indipendente, inferenza, costi verificati, rischio e gli altri gate. PF resta secondario e dipendente dalla distribuzione delle perdite. |
| Win rate | Riportare con intervallo di confidenza; confrontare con il pareggio calcolato dal payoff netto pre-dichiarato, non applicare una soglia fissa comune | Un 40% o 60% non è universalmente buono: dipende dal rapporto vincita/perdita e dai costi. `StrategyValidator` oggi lo tratta come criterio numerico obbligatorio; occorre decidere se sostituirlo con una regola derivata e documentata o mantenerlo solo descrittivo. |
| Stabilità | Suggerimento: almeno **4/5** finestre positive (80%) e rendimento netto aggregato positivo anche senza la migliore finestra | Riduce la dipendenza da un singolo periodo, ma con cinque finestre resta una guardrail descrittiva, non un test indipendente. La quota e la soglia devono essere deliberate. |

Un report deve includere stima puntuale, intervalli, numerosità, perdite/win, trade breakeven, finestra peggiore, rendimento senza la migliore finestra, concentrazione e risultati per regime. Una soglia numerica raggiunta non basta se l’inferenza, la provenienza o l’integrità falliscono.

## 6. Regimi e robustezza

- Congelare prima dell’holdout la definizione causalmente calcolabile dei regimi (ad esempio trend/range e volatilità bassa/alta, da dati disponibili al tempo). Non creare i regimi a posteriori per spiegare il vincitore.
- Separare i risultati per finestra e regime, non unire cross-asset o timeframe. Riportare quota finestre positive, dispersione, peggiore finestra, drawdown peggiore, concentrazione e profitto senza la migliore.
- Se un regime essenziale non compare o non raggiunge il campione prefissato, non estrapolare: `INSUFFICIENT` per quel profilo o limitare esplicitamente l’ambito, con approvazione separata. Il risultato aggregato non deve occultare violazioni di rischio in singoli regimi.
- Accettazione di robustezza candidata: regola `4/5` finestre e leave-best-out positive sopra; in nessuna finestra/regime sono ammessi dati non verificati, costi omessi o superamenti dei limiti applicabili. Deliberare cosa fare se un regime è avverso ma insufficiente.

## 7. Costi e stress test

Lo scenario base usa dati time-valid verificati per spread, commissioni, slippage d’entrata/uscita, swap/finanziamento e conversioni in valuta conto; il ledger deve riconciliarsi per trade e con il PnL netto. Una dichiarazione `costs_included=True` non prova che i costi siano stati applicati.

Proposta di stress, sempre sugli stessi segnali congelati:

1. **Base:** costo empirico documentato al timestamp.
2. **Stress ordinario:** spread, commissioni e finanziamento moltiplicati per **1,5x**; slippage per **2x**.
3. **Coda avversa:** slippage al percentile empirico **95** (se l’autorità dei dati consente la stima) e spread/finanziamento a condizioni avverse osservate e temporalmente coerenti; non sommare input incompatibili o duplicare lo spread.

Soglia di resilienza candidata: rendimento netto non negativo e PF almeno `1,00` nello stress ordinario; nessuna violazione dei limiti di rischio. `1,5x`/`2x` sono stress di sensibilità trasparenti, non stime di esecuzione garantite; devono essere confrontati con lo storico reale del broker prima dell’approvazione. La coda avversa è riportata anche se non supera un gate binario. Costi mancanti, non verificabili o non riconciliati rendono il risultato non valutabile.

Implementazione offline corrente: `Core/oos_economic_robustness.py` calcola separatamente baseline, costi `1,5x`, slippage `2x` e scenario combinato partendo sempre dal ledger validato originale. Spread e commissioni sono stressati a `1,5x`; i debiti di finanziamento sono stressati a `1,5x`, mentre i crediti restano al valore base. Questo trattamento dei crediti è esplicito nel fingerprint, ma non approvato dal proprietario: l'assessor restituisce `INSUFFICIENT` finché non viene deliberato. Ogni scenario conserva riconciliazione e digest per trade, profit factor e drawdown su saldo dei trade chiusi.

È uno stress contabile, non una nuova simulazione di esecuzione: non rivaluta segnali/selezione, quantità, sizing prospettico, slippage realizzato, PnL flottante o sequenza intrabar. Ricalcola le perdite giornaliere chiuse e le serie di perdite Phoenix; riusa il modello FTMO 2-Step esistente per misurare il buffer 80% su equity contabilizzata. Il per-trade stop-risk e il rischio intratrade restano non ricalcolati; senza una simulazione completa il gate di rischio resta `INSUFFICIENT`, mentre un superamento osservato resta `REJECTED`. L'origine sintetica non è promuovibile e una fonte storica priva di attestazione legata al fingerprint del walk-forward resta bloccata.

## 8. Drawdown, rischio e metriche indefinite

- Conservare il drawdown in valuta conto e normalizzarlo anche per capitale iniziale; distinguere drawdown osservato su equity bar-close/day-open da drawdown intratrade. Il primo non è una misura esatta dell’escursione intrabar. Non chiamare `VALIDATED` il drawdown intratrade quando la sorgente non lo supporta.
- Riprodurre il sizing/rischio Phoenix: massimo **1%** di rischio stimato per trade, arresto al **3%** di perdita giornaliera e dopo **4** perdite consecutive. Sul profilo FTMO applicare in aggiunta il limite FTMO: **5%** giornaliero (misurato secondo il suo saldo day-start/equity e timezone) e **10%** totale del capitale iniziale; valgono anche obiettivi e giorni delle fasi. Il vincolo Phoenix più restrittivo resta attivo. Un test non può aumentare rischio per raggiungere il target FTMO.
- **Approvato:** drawdown totale ordinario massimo **8%** del capitale iniziale. Il buffer di ricerca FTMO è **80% dei limiti applicabili**: la valutazione deve usare il limite effettivamente più restrittivo fra Phoenix e FTMO; per il limite FTMO totale 10%, il buffer corrisponde all'8% del capitale. Questi sono gate di ricerca, non modifiche dei limiti runtime.
- Un superamento/violazione del limite applicabile è `REJECTED`; raggiungere il limite non è un esito accettabile. Reportare il peggiore daily loss e massimo drawdown anche quando la strategia è fermata dal risk guard.
- **Nessun trade / campione sotto il floor / CI che attraversa zero:** `INSUFFICIENT`, non “pass” e non prova di perdita.
- **Profit factor:** se la somma delle perdite è zero, PF è indefinito (`null`), non infinito, non un numero arbitrariamente grande e non un PASS. Usare expectancy e intervalli come endpoint; PF indefinito insieme a campione insufficiente produce `INSUFFICIENT`. Se il campione è sufficiente ma la metrica richiesta resta indefinita, la policy deve stabilire una regola alternativa prima del test; in assenza di essa non accettare.
- Divisione per zero, NaN, infinito, mismatch valuta/unità, metriche o ledger non riconciliati: risultato `INVALID`/`REJECTED` e fail-closed. Nessun fallback a zero.

## 9. Verdetti

- **ACCEPTED (solo ricerca OOS):** provenienza/dati e split validi; holdout intatto; campione sufficiente; CI corretto supera la baseline; metriche economiche interpretabili; costi base/stress applicati; requisiti di finestre/regimi rispettati; nessuna violazione di rischio; fingerprint e approvazioni corrispondono. Non autorizza apprendimento operativo, esecuzione o release.
- **REJECTED:** evidenza di leakage/manipolazione, campi o ledger falsi/incoerenti, confronto netto significativamente negativo (limite superiore corretto sotto zero), fallimento di una soglia approvata, o violazione di un limite di rischio. Motivazioni dettagliate e report restano auditabili.
- **INSUFFICIENT:** campione/potenza insufficiente, intervallo che include zero, holdout o regime non abbastanza popolato, fonte non autenticata, costi non verificabili, PF indefinito senza regola approvata, o incertezza sulla misura del drawdown necessaria al profilo. Non equivale né a una promozione né a un rifiuto economico; richiede dati/decisioni aggiuntivi.

La fonte storica attuale non ha autorità autenticata configurata e le fixture sono sintetiche. Quindi oggi non esiste un risultato reale che possa ottenere `ACCEPTED`, indipendentemente da metriche o numero di test software.

## 10. Versione e fingerprint verificabile

La policy approvata deve essere un documento/dato immutabile e schema-validato con almeno: `policy_id`, `schema_version`, semver, stato, profilo, strumenti/timeframe/fase/valuta, finestre e split, baseline, endpoint, soglie, definizioni/regimi, campione e metodo statistico, universo di test multipli, costi/stress, limiti rischio, fonti/autorità, approvatore/data, data di efficacia e riferimento alla policy sostituita.

Serializzare in JSON canonico (chiavi ordinate, UTF-8, separatori stabili, numeri decimali canonici, rifiuto di NaN/Infinity) e calcolare SHA-256. Il report deve contenere fingerprint policy, digest dei manifesti dati, trial ledger, codice/configurazione, risultati e ledger economico. Ricalcolo indipendente dei digest deve coincidere; mancanza/mismatch blocca la decisione. Conservare payload policy e report insieme agli eventi Learning Engine.

SHA-256 rileva alterazioni rispetto al payload disponibile, ma non autentica la fonte dei prezzi né l’identità dell’approvatore. Firma/approvazione e provenienza della fonte richiedono evidenze autorevoli distinte; le attuali attestazioni offline non soddisfano quel requisito. Una modifica, anche di soglia, produce nuova versione e fingerprint e invalida ogni risultato ottenuto con la versione precedente.

## 11. Gap d’integrazione e passi di roadmap

Non duplicare walk-forward, validatore, modello economico o learning. Solo dopo le decisioni esplicite elencate sotto, estendere quei componenti per:

1. aggiungere schema policy versionato, resolver profilo account/asset/timeframe e stato tri-state `ACCEPTED/REJECTED/INSUFFICIENT`; rifiutare default o profili incompleti;
2. usare il motore offline di bootstrap/Holm aggiunto nel checkpoint V10.5; restano da aggiungere baseline ricalcolabile, ledger durevole dei tentativi e diagnostiche di overfitting (DSR/PBO), con report riproducibile;
3. introdurre lifecycle holdout monouso/hash-bound e risultati per regime, estendendo `StrategyEvaluationProtocol` senza indebolire le verifiche di finestre esistenti;
4. scenari contabili distinti implementati in `Core/oos_economic_robustness.py` riusando `EconomicModel`, ledger Backtest, `StrategyValidator` e walk-forward; resta da integrare la simulazione completa dell'esecuzione, l'autorità storica e il per-trade stop-risk;
5. aggiornare `StrategyValidator` per criteri statistici e gestione PF/win-rate concordata, mantenendo rischio/costi fail-closed;
6. legare schema, profilo, dataset, trial ledger e report al fingerprint consumato dal Learning Engine; mantenere la promozione disabilitata fino a gate/approvazione separati.

**Ordine previsto dalla roadmap esistente:** deliberare protocollo e valori; implementare le sole integrazioni sopra; aggiungere test mirati con fixture etichettate sintetiche; verificare i gate offline senza configurare policy; acquisire fonte storica indipendente e solo successivamente eseguire un OOS reale autorizzato; revisione/approvazione della policy; eventuale integrazione/promozione Learning in checkpoint separato. Non eseguire regressione generale, MT5 o trading per questo documento.

## 12. Decisioni residue al proprietario

Sono state approvate le decisioni puntuali registrate nella sezione 13. Restano aperti: baseline primaria/secondaria; date, durata e split esatto del holdout; endpoint/unità statistica; lunghezza e repliche bootstrap; seed per ciascun run; perimetro operativo della famiglia Holm; regole quantitative di stabilità tra finestre e regimi; soglia di PF stressata; win-rate/pareggio; autorità della fonte storica; responsabile e attestazione finale della policy. Il motore richiede i parametri run non deliberati esplicitamente e non attribuisce loro un default operativo. Non inferire l'approvazione di questi elementi dalle decisioni numeriche già date.

Fino alla chiusura di tali punti, ogni profilo resta parzialmente approvato e la valutazione completa deve restituire `INSUFFICIENT`. `STRATEGY_VALIDATION_POLICY` rimane `None`.

## 13. Approvazioni esplicite e stato d'implementazione — 2026-12-02

Il titolare ha approvato espressamente:

- policy versionata per profilo e minimi **200 trade**, **5 finestre**, **30 trade per finestra**;
- livelli PF **1,10 ricerca**, **1,25 candidato validazione**, **1,50 preferenziale**;
- bootstrap a blocchi, confidenza **95%**, correzione Holm **5%**;
- stress costi **1,5x** e slippage **2x**;
- mantenimento dei timeframe **H1, H4 e D1**, ciascuno con profilo e campione separato;
- drawdown totale ordinario massimo **8%**;
- buffer di ricerca FTMO **80% dei limiti applicabili**;
- holdout cronologico indipendente, monouso.

Non sono stati approvati altri elementi della sezione 12. In particolare non sono definiti baseline, durata/date del holdout, block length e repliche, regimi/soglie di robustezza, PF minimo nello stress, win-rate/pareggio, autorità storica o firma finale.

Implementato in `Core/scientific_validation_policy.py`: profilo (conto, fase FTMO, broker, simbolo, timeframe e valuta), contratto schema 1/versione `0.2.0`, parametri approvati immutabili, decisioni residue esplicite, parsing fail-closed, risoluzione esatta del profilo e fingerprint SHA-256 deterministico su JSON canonico. `assess_scientific_result()` riusa l'integrità quantitativa di `StrategyValidator` e le metriche di `assess_walk_forward_robustness()`; lega i conteggi statistici alle finestre walk-forward e verifica campione, policy, profilo e famiglia Holm. Il motore inferenziale è ora in `Core/oos_statistical_inference.py`; non sostituisce `EconomicModel` e consuma valori appaiati già prodotti e riconciliati a monte. Il profit factor non è sufficiente; evidenze sintetiche danno `INSUFFICIENT` e `promotion_authorized` resta sempre `False`. Non è stato aggiunto un registro durevole append-only dei tentativi né il lifecycle persistente dell'holdout.

La policy corrente è parziale: le decisioni residue impediscono `ACCEPTED`; non è collegata a `STRATEGY_VALIDATION_POLICY` e non abilita Learning o esecuzione. Il fingerprint rileva modifiche al payload rispetto a un digest atteso, ma non autentica identità o fonte. Non esiste un'autorità storica configurata né un lifecycle persistente per il holdout.

## 14. Implementazione inferenziale offline — 2026-12-02

`paired_block_bootstrap()` usa la statistica esplicitamente dichiarata `ARITHMETIC_MEAN_PAIRED_DIFFERENCE`, con differenze candidato-baseline appaiate e blocchi mobili non circolari, separati per finestra cronologica. `metric_id`, unità della metrica e unità delle osservazioni che definisce il block length sono campi obbligatori. Il numero di osservazioni appaiate non viene confuso con i trade: i gate approvati contano trade totali e trade per finestra, mentre il bootstrap opera sulle osservazioni metriche appaiate. Block length, repliche, seed, baseline, identificativi di tentativo e lista completa della famiglia devono essere forniti esplicitamente; non esistono default run-time per questi valori. La policy fingerprint, il profilo e il digest canonico del campione sono inclusi nel report.

Il limite inferiore unilaterale al 95% usa il quantile percentile nearest-rank dichiarato nel report. Il p-value unilaterale usa la distribuzione bootstrap centrata e correzione +1; `apply_holm_correction()` calcola p-value corretti step-down sull'intero insieme di `attempt_id` dichiarato, rifiuta endpoint/unità/baseline misti e produce un fingerprint famiglia. Il risultato traccia blocco, repliche, seed, tentativo, trial, campione, policy e confronti; `assess_scientific_result()` verifica gli hash e la coerenza dei conteggi con il walk-forward.

Limiti non chiusi: la famiglia è completa solo rispetto alla lista esplicita fornita dal chiamante (non esiste ancora un registro persistente che ne provi la completezza); il motore non deriva né autentica la serie metrica dai ledger economici e non sceglie baseline/endpoint. Un limite inferiore non positivo produce `INSUFFICIENT`; non viene inventato un limite superiore per dichiarare un fallimento significativo. DSR/PBO, autorità storica, holdout monouso durevole, parametri statistici approvati e decisioni residue della sezione 12 restano aperti. Nessuna approvazione aggiuntiva o attivazione operativa deriva da questa implementazione.

## 15. Robustezza economica OOS — integrazione contabile — 2026-12-02

`EconomicModelV1.reprice_accounting_costs()` applica i moltiplicatori ai componenti già riconciliati, senza rivalutare un'esecuzione. Il nuovo modulo verifica ogni risultato di finestra con `StrategyValidator`, usa i report prodotti da `BacktestEngine` e richiede un walk-forward integro. Baseline, stress costi, stress slippage e stress combinato ricalcolano PnL netto, profit factor, drawdown su trade chiusi, daily loss e serie di perdite. Il fingerprint lega output, profilo, policy, report walk-forward e righe sorgenti; l'attestazione di fonte deve riportare lo stesso fingerprint.

Phoenix: si applicano i limiti `1%` per stop-risk (non ricalcolato in questo stress), `3%` daily loss e stop a `4` perdite consecutive. Per ordinario si controlla anche il drawdown totale `8%`. FTMO: si riusa `assess_ftmo_2_step_loss()` per i limiti `5%` daily e `10%` totale e per il buffer approvato `80%`; la data giornaliera usa `Europe/Prague`. Tutte le verifiche di stress sono su trade chiusi: rischio flottante e simulazione completa non sono inclusi. Nessun superamento viene accettato come risultato; assenza di violazioni contabili non prova il rispetto intratrade.

Test mirati offline: 151 passed, exit 0. Le evidenze di test, inclusi tentativi falliti conservati, log separati, exit code e SHA-256 prima/dopo sono nel backup V10.5 OOS Economic Robustness del 2026-12-02. Fonte sintetica usata esclusivamente per test; `STRATEGY_VALIDATION_POLICY=None`, trattamento dei crediti non approvato, nessuna promozione o attivazione.


## V10.5 B.4.1 - Scientific decisions - 2026-12-03

Owner-approved research criteria:

- Primary baseline: CASH / NO TRADE.
- Optional secondary benchmark, preregistered.
- Primary endpoint: daily net return versus baseline.
- Final chronological holdout: last 20% of usable
  history, with a minimum duration of 12 months.
  Actual dates remain unresolved.
- At least 80% of evaluation windows profitable.
- Positive aggregate net result excluding the
  best-performing window.
- Stressed profit factor at least 1.00 and
  non-negative stressed net result.
- Win rate assessed against net payoff and costs,
  without a universal fixed percentage.
- Financing debits stressed by 1.5x.
- Financing credits reduced to zero under stress.
- Regime families: trend, range, high volatility,
  low volatility. Exact causal definitions pending.
- Bootstrap parameters determined using development
  data and frozen before validation.
- Historical evidence must be specific to the
  broker, instrument, account and relevant period.
- Source authentication and independent custody
  are required; SHA-256 alone is not authentication.

Previously approved thresholds remain unchanged.

G.4 durable scientific lifecycle is implemented
and has passed focused offline tests.

Remaining: exact statistical parameters, holdout
dates, causal regime definitions, historical source
authority, independent custody, authenticated
economic samples, complete execution and intratrade
risk simulation, and final policy attestation.

These decisions are approved for implementation.
They do not constitute final policy activation.

Documentation-only checkpoint. No tests repeated.
STRATEGY_VALIDATION_POLICY=None.
No promotion, MT5, trading, commit or push.
RELEASE AUTHORIZED: FALSE.

## V10.5 B.4.2 - Financing stress integration - 2026-12-03

Status: OFFLINE TARGETED VALIDATION PASS.

- Financing debits and credits are recorded separately.
- Individual financing postings retain monetary amounts.
- Ledger totals are reconciled against individual postings.
- Duplicate financing evidence and inconsistent totals are rejected.
- Baseline and slippage-only scenarios preserve financing.
- Cost stress and combined stress multiply debits by 1.5
  and eliminate financing credits.
- Economic stress protocol: PHX_OOS_ACCOUNTING_COST_STRESS_V2.
- Scientific policy version: 0.3.0.
- Previous policy version: 0.2.0.
- Targeted integrated tests: 233 passed in 33.88s.
- Exit code: 0.
- Source hashes, Git status and HEAD unchanged during tests.
- Test evidence: C:\PhoenixAI_SafeBackups\V105_B42G1_VALIDATION_20261203_094306_709295
- Earlier conflicting financing-credit treatment is superseded
  by the approved treatment recorded in B.4.1.
- External source authenticity and independent FX verification
  remain unvalidated.
- Remaining scientific policy decisions and historical validation
  remain open.
- No full regression performed at this checkpoint.
- STRATEGY_VALIDATION_POLICY remains None.
- DEMO execution and LIVE remain disabled.
- Release authorized: FALSE.
