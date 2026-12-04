# ============================================================
# PROJECT PHOENIX AI
# PHOENIX MASTER STATE
# ============================================================

Versione documento: 1.0
Data: 02/12/2026

## CHECKPOINT CORRENTE — 02/12/2026

### V10.5 G.4 — lifecycle scientifico durevole

- Il registro SQLite append-only sigilla la famiglia Holm prima dei tentativi, conserva anche esiti falliti/interrotti e consuma l'holdout una sola volta prima di caricare o valutare i dati. Replay, concorrenza, integrità e crash recovery sono coperti da test offline sintetici.
- Test lifecycle finali: **22 passed**. Codice offline: **PASS**; validazione scientifica reale: **INCOMPLETE** per autorità/custodia della fonte, decisioni policy residue, integrazione dei campioni economici e rischio esecuzione completo.
- `STRATEGY_VALIDATION_POLICY=None`. Nessuna connessione MT5, promozione, trading, regressione generale, commit, push o rilascio. RELEASE AUTHORIZED: FALSE.

### V10 Step 17 — Identità e continuità degli archivi sintetici — 21/11/2026

- L'archivio attestazioni assegna un UUID al momento della creazione esplicita e lo include nella radice della catena insieme al binding. Un riferimento conservato separatamente contiene UUID, conteggio e hash del prefisso verificato. Un'estensione valida mantiene il prefisso atteso.
- La verifica restituisce `SAME_ARCHIVE_VERIFIED` rispetto al riferimento fornito, `REPLACEMENT_DETECTED` per un UUID o prefisso storico diverso in un archivio internamente integro e `CONTINUITY_UNVERIFIABLE` per riferimento assente, binding discordante, file mancante, schema incompatibile o integrità non verificabile.
- L'archivio degli intenti conserva il riferimento separatamente e lo aggiorna dopo un append confermato o una riconciliazione verificabile. L'append e l'osservazione verificano il prefisso nello stesso snapshot usato per l'operazione. Il replay con riferimento atteso blocca la lettura di storie discordanti. Gli schemi sintetici precedenti richiedono una procedura esplicita di migrazione o acquisizione del riferimento. Nessuna migrazione automatica.
- I test rilevano una sostituzione vuota o popolata allo stesso percorso, una storia divergente a parità di UUID e lunghezza e un ripristino precedente a revoca o sostituzione già incluse nel riferimento. Due file sostituiti o ripristinati insieme possono concordare localmente. Per rilevarlo serve un riferimento recente conservato fuori da entrambi. Il prefisso noto non copre eventi successivi al suo salvataggio. I commit restano indipendenti e gli hash verificano la coerenza locale.
- 94 test mirati superati in 87,93 s. Suite offline con 841 test superati in 385,15 s e 3 avvisi Pandas. Esclusi `Tests/test_mt5_connection.py` e `Tests/test_demo_safety_gate.py`. Compilazione, controllo diff e whitespace superati.
- Gate verificati con `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, `STRATEGY_VALIDATION_POLICY=None` e `InpEnableTrading=false`. Provisioning, autenticazione broker, integrazione Live, history reale e recovery operativo restano aperti. La contabilizzazione Live resta invariata. Prima di integrare il controllo nel V10 operativo servono una fonte indipendente per il riferimento, politiche di aggiornamento e backup e una procedura esplicita di recupero degli archivi precedenti.

### V10 Step 16 — Recupero dell'esito di riconciliazione dopo crash — 21/11/2026

- I test Windows `spawn` interrompono il processo prima e dopo la lettura, dopo l'osservazione dell'archivio attestazioni, durante l'UPDATE, dopo l'UPDATE prima del commit e dopo il commit prima della risposta. La riapertura verifica UUID, payload e digest. Prima del commit resta lo stato precedente. Dopo il commit resta l'esito salvato.
- Il ricalcolo in sola lettura sull'archivio attestazioni copre `VERIFIED_REGISTERED`, `NOT_REGISTERED`, `PAYLOAD_CONFLICT` e `HISTORY_UNVERIFIABLE`. Il replay conserva eventi, hash, revoche e sostituzioni. Una riconciliazione identica evita la riscrittura dell'intento.
- Corretto l'aggiornamento degli esiti conclusivi. Se una nuova osservazione diverge da `VERIFIED_REGISTERED` o `PAYLOAD_CONFLICT`, `reconcile()` solleva `EventIntentError` e conserva il risultato precedente come dato storico. `NOT_REGISTERED` e `HISTORY_UNVERIFIABLE` possono evolvere con una nuova osservazione. Nessun esito di riconciliazione abilita un append.
- Due riconciliatori concorrenti concordano sullo stesso intento. Prima del commit di un writer l'evento resta assente nello snapshot. Dopo il commit la riconciliazione lo verifica. Un lock oltre il timeout produce `SQLITE_BUSY` senza persistere un successo. I due database conservano transazioni indipendenti.
- 81 test mirati superati in 78,07 s. Suite offline con 828 test superati in 301,96 s e 3 avvisi Pandas. Esclusi `Tests/test_mt5_connection.py` e `Tests/test_demo_safety_gate.py`. Compilazione, controllo diff e whitespace superati.
- Gate confermati con `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, `STRATEGY_VALIDATION_POLICY=None` e `InpEnableTrading=false`. Provisioning reale, autenticazione broker, propagazione Live, history reale e recovery operativo restano aperti. La contabilizzazione Live resta invariata. Prossimo intervento minimo proposto. Definire come l'archivio sintetico distingue una nuova istanza del database attestazioni da una riapertura allo stesso percorso.

### V10 Step 15 — Intento durevole e riconciliazione dopo riavvio — 21/11/2026

- Aggiunti `Database/mt5_session_event_intent_store.py` e `Tests/test_mt5_session_event_intent_store.py`. `intent_archive` vincola il DB sintetico al percorso e al binding dell'archivio attestazioni. `event_intents` conserva UUID originale, payload canonico completo, stato e hash locale. Nel payload restano scope, server, sessione, tipo, timestamp UTC ed eventuale successore.
- `prepare()` conferma l'intento in SQLite con `synchronous=FULL`. La ripetizione identica restituisce la stessa riga. Un ID con payload discordante viene respinto. I trigger proteggono ID e payload da modifica, cancellazione e sostituzione. Lo stato viene aggiornato insieme al suo hash.
- `submit_prepared()` richiede un intento confermato e registra `SUBMISSION_UNKNOWN` prima dell'append esplicito. Dopo il riavvio `reconcile()` verifica l'intento, recupera il payload originale e usa `reconcile_event()` dello Step 14 in sola lettura. Registra `VERIFIED_REGISTERED`, `NOT_REGISTERED`, `PAYLOAD_CONFLICT` o `HISTORY_UNVERIFIABLE`. Nessun esito di riconciliazione riabilita l'append tramite `submit_prepared()`.
- Le prove Windows `spawn` coprono rollback dell'intento, crash dopo il suo commit, prima dell'append, durante il rollback dell'evento e dopo il commit dell'evento senza risposta. Due preparazioni con lo stesso UUID lasciano una sola riga. Payload o stati discordanti bloccano il percorso.
- 67 test mirati superati in 53,43 s. Suite offline con 814 test superati in 264,25 s e 3 avvisi Pandas, esclusi `Tests/test_mt5_connection.py` e `Tests/test_demo_safety_gate.py`. Compilazione, controllo diff e whitespace superati. Gate confermati con `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, `STRATEGY_VALIDATION_POLICY=None` e `InpEnableTrading=false`.
- I due archivi hanno commit indipendenti. Gli hash locali verificano la coerenza interna. Provisioning, autenticazione broker, propagazione Live, acquisizione della history reale e recovery operativo restano aperti. La contabilizzazione Live resta invariata. Prossimo intervento minimo proposto. Provare la perdita del processo mentre registra l'esito della riconciliazione e verificarne il ricalcolo dopo riapertura.

### V10 Step 14 — Riconciliazione offline del commit senza risposta — 21/11/2026

- `MT5SessionAttestationStore.reconcile_event()` usa l'UUID originale dell'attestazione come event ID e confronta il payload canonico completo, incluso l'eventuale successore, dopo avere verificato schema, binding, sequenza, hash e riepilogo nello stesso snapshot SQLite.
- Risposta persa significa esito sconosciuto fino alla riconciliazione. Gli esiti della lettura sono `VERIFIED_REGISTERED`, `NOT_REGISTERED`, `PAYLOAD_CONFLICT` e `HISTORY_UNVERIFIABLE`. L'assenza vale per lo snapshot verificato. L'append continua a rifiutare gli ID duplicati. La riconciliazione non riscrive eventi, genera ID o avvia retry.
- Le prove Windows `spawn` confermano che revoca e sostituzione sopravvivono a un commit seguito da uscita senza risposta. Un rollback permette di ripresentare lo stesso ID. Due richieste concorrenti con lo stesso ID registrano un solo evento. Un lock o una storia corrotta impediscono di dichiarare l'assenza. Hash, riepilogo e stato di replay sono verificati dopo la riapertura.
- 71 test mirati superati in 43,49 s. Suite offline con 798 test superati in 269,76 s e 3 avvisi Pandas, esclusi `Tests/test_mt5_connection.py` e `Tests/test_demo_safety_gate.py`. Compilazione, controllo diff e whitespace superati. I test della risposta persa gestiscono sia EOF sia la pipe chiusa segnalata da Windows.
- Il risultato riguarda la storia sintetica locale. Provisioning, autenticazione broker, integrazione Live, history reale e recovery operativo restano aperti. Contabilizzazione Live invariata. Gate confermati con `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, `STRATEGY_VALIDATION_POLICY=None` e `InpEnableTrading=false`.
- Prossimo intervento minimo proposto. Verificare il recupero quando anche il chiamante si riavvia e deve ritrovare l'ID originale e il payload senza rigenerarli.

### V10 Step 13 — Crash di processo e replay SQLite concorrente — 21/11/2026

- Esteso `Tests/test_mt5_session_attestation_store.py` con sette casi multiprocesso Windows `spawn`, sincronizzati tramite pipe con timeout. L'iniezione dei guasti opera sulla connessione del solo processo di test e usa il percorso reale di append.
- Crash prima dell'INSERT, dopo l'INSERT e dopo l'UPDATE di `history_head` prima del commit. In tutti e tre i casi la riapertura ritrova solo la storia precedente. Un nuovo append confermato conserva sequenza, conteggio, hash e binding.
- In modalità SQLite `DELETE` con `busy_timeout=5000` ms, il replay durante una scrittura aperta legge la storia confermata. Dopo il commit e la riapertura rileva revoca o sostituzione. Due writer concorrenti registrano entrambi gli eventi in sequenza. Con un lock esclusivo oltre il timeout il writer restituisce `SQLITE_BUSY` e il replay restituisce `INCONSISTENT`. Alla riapertura la storia confermata resta integra.
- 66 test mirati superati in 40,05 s. Suite offline con 793 test superati in 217,71 s e 3 avvisi Pandas, esclusi `Tests/test_mt5_connection.py` e `Tests/test_demo_safety_gate.py`. `compileall`, `git diff --check` e controllo whitespace superati. Nessuna correzione al codice di produzione.
- Le prove coprono crash di processo e contesa su SQLite sintetico. Resistenza a perdita di alimentazione, crash hardware e riscrittura integrale dell'archivio non verificate. Restano aperti provisioning, autenticazione broker, propagazione Live, history reale, recovery operativo e contabilizzazione atomica Live.
- Gate confermati con `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, `STRATEGY_VALIDATION_POLICY=None` e `InpEnableTrading=false`. Prossimo intervento minimo proposto. Verificare offline la gestione di un commit riuscito quando il processo termina prima di comunicarne l'esito.

### V10 Step 12 — Storia persistente delle attestazioni sintetiche — 21/11/2026

- Archivio SQLite temporaneo dedicato a un binding Step 10. `session_events` conserva gli eventi sintetici in ordine di inserimento, con UUID univoci, timestamp UTC, eventuale sessione successiva e hash concatenati. `history_head` conserva binding, conteggio e hash finale. Una transazione registra insieme evento e riepilogo. I trigger bloccano UPDATE, DELETE e REPLACE degli eventi.
- Il replay controlla schema, binding, sequenza, hash e riepilogo prima di applicare le regole Step 11. I test confermano il blocco dopo riapertura per revoca e sostituzione, anche in presenza di attestazioni successive. Corruzione e troncamento rilevabili bloccano il replay.
- Gli hash descrivono coerenza interna. La completezza rispetto a eventi esterni e la resistenza alla riscrittura integrale dell'archivio non sono dimostrate. Provisioning reale, autenticazione broker, propagazione Live, history reale e recovery operativo restano aperti. La contabilizzazione Live resta invariata.
- 59 test mirati superati. Suite offline con 786 test superati e 3 avvisi Pandas, esclusi `Tests/test_mt5_connection.py` e `Tests/test_demo_safety_gate.py`. Compilazione, `git diff --check` e whitespace superati. Gate confermati con `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, `STRATEGY_VALIDATION_POLICY=None` e `InpEnableTrading=false`.
- Prossimo intervento minimo proposto. Verificare offline con processi separati l'interruzione durante l'append e il replay concorrente.

### V10 Step 11 — Attestazione offline della sessione — 21/11/2026

- `Core/mt5_session_attestation.py` valuta fixture immutabili con origine esplicita `SYNTHETIC_FIXTURE` rispetto al binding Step 10 e al contesto Step 9. Solo `SYNTHETIC_MATCH` indica coerenza strutturale. La verifica broker resta `NOT_VERIFIED`.
- Tempi UTC espliciti, acquisizione già avvenuta e intervallo [valid_from, valid_until). Assenza, mismatch, duplicati e conflitti bloccano il controllo. Revoca e sostituzione prevalgono sulle dichiarazioni successive nella storia fornita. Il chiamante deve fornire l'intera storia del binding a ogni valutazione.
- Test mirati 69 passati in 0,79 s. Suite offline 769 passati in 125,57 s con 3 avvisi Pandas, esclusi `Tests/test_mt5_connection.py` e `Tests/test_demo_safety_gate.py`. Compilazione e controllo diff superati. Gate DEMO e trading EA disabilitati.
- Restano aperti attestazione broker reale, provisioning, propagazione Live, acquisizione della history reale e recovery operativo. La contabilizzazione Live resta invariata. Prossimo passo proposto: verificare offline la conservazione di revoche e sostituzioni dopo riapertura di un archivio sintetico.

### Journal MT5 V10 — Step 10 binding sintetico scope e sessione — 21/11/2026

- Aggiunti `Core/mt5_account_scope_binding.py` e `Tests/test_mt5_account_scope_binding.py`. Il binding immutabile usa il contesto Step 9 e un UUID canonico non nullo di sessione attesa fornito esplicitamente. Scope e identificativo di sessione sono campi distinti, senza generazione automatica o fallback.
- Il controllo confronta esattamente scope, server e session ID. Una modalità dichiarata dal contesto deve essere presente e coincidere nella sessione sintetica. Se il contesto non dichiara una modalità, il confronto non la richiede e non la verifica. Sessioni mancanti, oggetti estranei al contratto o dati incompleti o discordanti producono `BLOCKED` con codici diagnostici. I campi malformati sono respinti alla costruzione.
- `SYNTHETIC_MATCH` attesta coerenza strutturale dei dati dichiarati e mantiene `broker_session_verification=NOT_VERIFIED`. La serializzazione usa campi espliciti. Nessun workflow o stato protetto è prodotto dal binding.
- Test mirati **114 passati in 19.34 s**. Suite offline **747 passati in 146.58 s**, con 3 avvisi Pandas ed esclusione di `Tests/test_mt5_connection.py` e `Tests/test_demo_safety_gate.py`. `compileall`, `git diff --check` e whitespace sui file nuovi superati.
- Gate verificati con `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, `STRATEGY_VALIDATION_POLICY=None` e `InpEnableTrading=false`. Nessuna connessione MT5 o invio ordini. Restano aperti provisioning reale, autenticazione broker, propagazione Live, acquisizione della history reale e recovery operativo. La contabilizzazione Live resta invariata.
- Prossimo intervento minimo proposto: specificare e provare offline quali attestazioni indipendenti servono per associare uno scope assegnato a una sessione e come rilevare cambi o scadenze di sessione.

### Journal MT5 V10 — Step 9 contesto conto offline — 21/11/2026

- Aggiunti `Core/mt5_account_context.py` e `Tests/test_mt5_account_context.py`. Il contesto immutabile richiede UUID canonico non nullo fornito dal chiamante, server, simbolo Phoenix, simbolo broker e magic intero non negativo. Riusa i validatori dello Step 7 e conserva entrambi i simboli esattamente come forniti.
- `require_matching_identity()` blocca identità incomplete o ambigue e divergenze su scope, server, simbolo broker o magic. Solo dopo il confronto `to_journal_identity()` prepara i campi tramite lo Step 8, mantenendo la chiave V10 scope/server/position identifier. La serializzazione espone solo i campi del contratto e gli stati di verifica.
- Lo scope ha validità strutturale. Provisioning reale e autenticazione della sessione broker restano da implementare. Netting o hedging sono dichiarazioni facoltative e non verificate. Propagazione Live, acquisizione della history reale e recovery operativo restano aperti. Workflow operativi e contabilizzazione Live non modificati.
- Test mirati **138 passati in 18.65 s**. Suite offline **727 passati in 121.44 s**, con 3 avvisi Pandas ed esclusione esplicita di `Tests/test_mt5_connection.py` e `Tests/test_demo_safety_gate.py`. `compileall`, `git diff --check` e controllo whitespace sui nuovi file superati.
- Verificati `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, `STRATEGY_VALIDATION_POLICY=None` e `InpEnableTrading=false`. Nessuna connessione MT5 o invio ordini. Prossimo intervento minimo proposto: definire e testare offline il contratto di provisioning esplicito e di associazione dello scope a una sessione broker, usando sessioni sintetiche.

### Journal MT5 V10 — Step 8 adattatore offline identità e journal — 21/11/2026

- Aggiunti `Core/mt5_identity_journal_adapter.py` e `Tests/test_mt5_identity_journal_adapter.py`. `to_journal_identity()` accetta un'identità Step 7 completa e il simbolo Phoenix esplicito. Valida i due simboli come token V10 e conserva il simbolo MT5 esatto in `broker_symbol`. L'associazione tra i simboli è fornita dal chiamante.
- L'output contiene solo i campi d'identità di `create_workflow()`. La chiave rimane scope, server e position identifier. Gli ID diventano stringhe decimali esatte, i ticket facoltativi assenti restano `None` e magic rimane un intero rappresentabile nella colonna SQLite. Volume iniziale e timestamp di creazione restano input separati.
- La prova con journal V10 in memoria ha verificato persistenza esatta, compatibilità della chiave con il verificatore Step 3 e stati `OPEN`, `NOT_READY`, `NOT_VALIDATED`, con evento `SYNTHETIC_UNVERIFIED`. L'adattatore effettua solo la conversione e non attesta autenticità o esistenza della posizione.
- Test mirati **111 passati in 21.71 s**. Suite offline **700 passati in 119.94 s**, con 3 avvisi Pandas ed esclusione esplicita di `Tests/test_mt5_connection.py` e `Tests/test_demo_safety_gate.py`. `compileall`, `git diff --check` e controllo whitespace dei file nuovi superati.
- Verificati `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, `STRATEGY_VALIDATION_POLICY=None` e `InpEnableTrading=false`. Nessuna connessione MT5, ordine o modifica all'esecuzione e alla contabilizzazione Live.
- Restano aperti provisioning dello scope del conto, propagazione dell'identità a Live, acquisizione e autenticazione della history reale e recovery operativo. Prossimo intervento minimo proposto: definire come un contesto esplicito e verificabile fornirà scope, server e simbolo Phoenix, con prove offline su dati assenti o discordanti.

### Journal MT5 V10 — Step 7 contratto identità posizione — 21/11/2026

- Creati `Core/mt5_position_identity.py` e `Tests/test_mt5_position_identity.py`. `MT5PositionIdentity` è un dataclass frozen con validazione offline, serializzazione allowlisted e stati strutturali `COMPLETE`, `INCOMPLETE`, `AMBIGUOUS`. COMPLETE significa soltanto che i campi richiesti sono presenti/validi; non autentica la fonte né prova l'esistenza della posizione.
- La chiave stabile è la tupla `(account_scope_id, server_id, position_identifier)`. Scope deve essere un UUID canonico non-zero fornito dal chiamante; server e simbolo sono safe token espliciti; `position_identifier`, `position_ticket`, `order_ticket` e `deal_ticket` sono ID positivi distinti. Per completezza operativa sono richiesti position identifier, position ticket, scope, server, symbol e magic intero non-negativo. Order/deal ticket sono facoltativi. Nessun ID mancante viene generato o derivato; symbol non è una chiave e i numeri uguali non implicano equivalenza tra domini.
- `from_resolution()` adatta per protocollo di attributi l'esito Step 6 senza importare `MT5Broker`; richiede al chiamante scope/server/symbol/magic e non promuove `UNRESOLVED` o `AMBIGUOUS`. Il payload serializzato contiene solo una allowlist di campi identità, stato e reason code; non prevede credenziali/login/numero conto.
- Compatibilità: scope/server/position identifier corrispondono alla chiave V10 e il verificatore/adattatore offline rappresentano separatamente i quattro ID. Il modello usa ID Python interi mentre journal/verifier possono ricevere ID testuali canonici: una conversione esplicita servirà nel futuro adattatore. Il journal distingue inoltre `symbol` canonico e `broker_symbol`; questo modello conserva solo il simbolo MT5 esatto e non deduce l'alias canonico. Il modello richiede position ticket e magic per essere COMPLETE, benché il journal li ammetta opzionali.
- Il Live attuale salva ticket posizione, order/deal ticket, simbolo MT5, volume e magic, ma non `position_identifier`, `account_scope_id` o `server_id`. Il nuovo modulo non è importato dal Live e non integra journal, macchina a stati, verifier o adapter.
- Test mirati modello + resolver Step 6: **64 passed in 0.84s**. Suite sicura `Tests`, esclusi esplicitamente `Tests/test_mt5_connection.py` e `Tests/test_demo_safety_gate.py`: **678 passed, 3 warning Pandas in 121.92s**. `compileall`, `git diff --check` e controllo whitespace dei due file nuovi: PASS; gli avvisi Git sono conversioni LF/CRLF su file già modificati.
- Gate verificati: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, `STRATEGY_VALIDATION_POLICY=None`, EA `InpEnableTrading=false`. Test solo offline con fixture; nessuna connessione/interrogazione MT5 e nessun ordine; nessuno staging, commit o push.
- Restano fuori: provisioning runtime di account scope, propagazione del modello/position identifier nel percorso Live, acquisizione e autenticazione history reale, recovery operativo V10 e contabilizzazione Live. Prossimo passo minimo: preparare un adattatore di sola trasformazione e testato che unisca risultato resolver e contesto esplicito, mantenendo il Live invariato.

### Journal MT5 V10 — Step 6 resolver identità posizione — 21/11/2026

- Corretto `MT5Broker._resolve_position_ticket()` in `Execution/mt5_broker.py`: la history è richiesta con `history_deals_get(ticket=order_ticket)` (il filtro documentato usa l’order ticket), poi viene selezionato il deal tramite il suo deal ticket. La posizione è associata esclusivamente tramite uguaglianza esatta `deal.position_id == position.identifier`; il `position.ticket` corrente viene restituito separatamente e può differire dall'identificatore stabile.
- Introdotto un risultato interno strutturato con stato, motivo e domini separati per order ticket, deal ticket, position identifier e position ticket. Ticket mancanti/invalidi, history `None`/vuota, deal assente o duplicato, risposta malformata, magic/simbolo incoerenti, identifier assente, posizione mancante/duplicata o record ambiguo producono `UNRESOLVED`/`AMBIGUOUS`. Non sono usati fallback per simbolo o position ticket; non ci sono retry.
- Il formato pubblico di `MT5Broker.execute()` non è stato ampliato: mantiene le chiavi esistenti e lascia `position_ticket=0` se il resolver non trova un’identità sicura. Nessuna modifica a `LiveTradingEngine`, `PositionController`, DB o journal V10; il position identifier non è ancora propagato allo stato Live.
- Test mock mirati (resolver, close safety e risk gate): **92 passed in 0.97s**. Suite sicura `Tests`, con esclusione esplicita di `Tests/test_mt5_connection.py` e `Tests/test_demo_safety_gate.py`: **634 passed, 3 warning Pandas in 125.05s**. Una prima esecuzione aveva collocato i temporanei fuori dalla radice consentita dal journal; rieseguita con `TEMP`/`TMP` isolati, la suite è passata. `compileall` mirato e `git diff --check`: PASS; restano avvisi Git LF/CRLF su file locali preesistenti.
- Gate riletti: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, `STRATEGY_VALIDATION_POLICY=None`, `InpEnableTrading=false`. Nessuna connessione MT5, nessun ordine, nessuno staging, commit o push.
- Limiti: il risultato positivo del broker può ancora convivere con `position_ticket=0` se la risoluzione fallisce; il contratto esistente di `execute()` non è stato cambiato per questa fase. Non sono implementati acquisizione reale e verifica della completezza history, propagazione Live di `position_identifier`, integrazione/recovery con journal V10 o contabilizzazione atomica. Il fix prova solo il resolver con mock offline.

### Journal MT5 V10 — adattatore offline history/posizioni — 21/11/2026

- Aggiunti `Core/mt5_history_evidence_adapter.py` e `Tests/test_mt5_history_evidence_adapter.py`. L'adapter accetta solo snapshot espliciti di fixture sintetiche e li converte nel contratto `CloseEvidence` / `DealEvidence` del verificatore Step 3; non apre file, database o connessioni e non importa MT5, broker, Live, journal o macchina a stati.
- Normalizza separatamente `ticket` deal, `order`, `position_id` e `position_ticket`; richiede chiavi di posizione esatte, scope/server coerenti, timestamp UTC e copertura history dichiarata. Volumi numerici sono convertiti con `Decimal(str(value))`; `time`/`time_msc` incoerenti, ticket attesi malformati, duplicati divergenti, semantiche non supportate e volumi invalidi restano fail-closed. `request_id` non viene inventato.
- La corrispondenza delle posizioni usa `identifier`, mai il solo simbolo. Una posizione assente non genera residuo zero e mantiene l'esito adapter incompleto; anche `CONSISTENT_FULL` del verificatore resta una coerenza strutturale di input sintetico, non prova broker.
- Gli hash SHA-256 generati dall'adapter sono digest locali del contenuto, non autenticazione. Ogni risultato conserva `NOT_AUTHENTICATED_OFFLINE`, `broker_close_verified=False`, `accounting_committable=False` e `economic_validated=False`; non è collegato alla macchina a stati, al journal o all'operatività.
- Test mirati adapter + verificatore Step 3: **73 passed in 0.64s**. Suite sicura `Tests`: **617 passed, 3 warning Pandas in 130.89s**, esclusi esplicitamente `Tests/test_mt5_connection.py` e `Tests/test_demo_safety_gate.py`. `compileall` e `git diff --check`: PASS; Git mostra avvisi LF/CRLF su file preesistenti.
- Gate verificati: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, `STRATEGY_VALIDATION_POLICY=None`, EA `InpEnableTrading=false`. Nessuna connessione MT5, nessun ordine, nessuno staging/commit/push. Restano aperti acquisizione e autenticazione history reale, propagazione operativa degli identificativi, recovery e accounting Live e PnL realizzato verificato.

### Journal MT5 V10 — verificatore offline delle evidenze deal — 21/11/2026

- Aggiunti `Core/mt5_deal_evidence_verifier.py` e `Tests/test_mt5_deal_evidence_verifier.py`. Il verificatore è puro/offline: accetta record forniti esplicitamente, non importa MT5/broker/Live/database e non modifica il journal o la macchina a stati.
- Verifica `close_id` rispetto a `account_scope_id`, `server_id` e `position_identifier`; confronta separatamente position ticket e order ticket dichiarati, richiede deal ticket univoci e non usa simbolo o altri ticket come fallback. `request_id` non esiste nel contratto delle righe deal V10 e viene marcato `NOT_REPRESENTED_IN_V10_DEAL_HISTORY`, senza associarlo a un deal.
- Somma i volumi con `Decimal`; deduplica deal identici per ticket, segnala duplicati divergenti e confronta volume chiuso/residuo dichiarati con quelli ricostruiti. Accetta per il calcolo strutturale solo semantica `OUT`; `IN`, `INOUT`, reversal e altre semantiche restano non supportate. Esiti: `INCOMPLETE_EVIDENCE`, `CONSISTENT_PARTIAL`, `CONSISTENT_FULL`, `CONFLICTING_EVIDENCE`, `UNSUPPORTED_DEAL_SEMANTICS`.
- Ogni risultato mantiene `source_authenticity=NOT_AUTHENTICATED_OFFLINE`, `broker_close_verified=False`, `accounting_committable=False`, `economic_validated=False`. Hash, retcode positivo, ticket assente e fixture sintetiche non promuovono stati e non provano autenticità broker.
- Test mirati del verificatore: **37 passed in 0.45s**. Suite sicura: **581 passed, 3 warning Pandas in 120.60s**, esclusi `Tests/test_mt5_connection.py` e `Tests/test_demo_safety_gate.py`. `compileall`, `git diff --check` e controllo whitespace dei nuovi file: PASS.
- Restano non implementati: acquisizione history MT5 reale, autenticazione/provenienza broker, propagazione operativa di `position_identifier`, integrazione con Live, contabilizzazione reale, PnL realizzato verificato e recovery operativo. Nessun collegamento MT5 né ordine; gate DEMO/LIVE invariati e disabilitati.

### Journal MT5 V10 — macchina a stati offline — 21/11/2026

- Aggiunto `Core/mt5_close_state_machine.py`, wrapper offline del repository SQLite V10. Usa solo `MT5CloseJournal`, senza importare MT5, broker, `LiveTradingEngine`, `CoreSystem`, Portfolio o TradingGuard. Espone lettura degli assi separati e transizioni di intent, dispatch, invio incerto, acknowledgment, riconciliazione e revisione manuale.
- Le transizioni vengono persistite tramite `append_transition()` con revisione attesa, idempotenza e aggiornamento atomico evento/proiezione. Replay identici non duplicano eventi; duplicati divergenti, revisioni obsolete e mismatch di account/server generano un evento persistente di revisione manuale usando l'identità già registrata. Lo stato incerto sopravvive alla riapertura del DB e non esiste API di retry automatico.
- Retcode positivo è registrabile solo come acknowledgment e non conferma la chiusura. Assenza ticket senza deal resta in `RECONCILIATION_REQUIRED`; deal sintetici non autorizzano chiusura parziale/completa. `PARTIALLY_CLOSED`, `BROKER_CLOSED_VERIFIED`, `ACCOUNTING COMMITTED` ed `ECONOMIC VALIDATED` sono irraggiungibili con le API di questa fase.
- Test mirati journal/macchina: **68 passed in 31.52s**. Suite sicura `Tests`, esclusi `Tests/test_mt5_connection.py` e `Tests/test_demo_safety_gate.py`: **544 passed, 3 warning Pandas in 151.41s**. `compileall` mirato e `git diff --check`: PASS.
- Restano non implementati: provisioning reale dello scope account, propagazione operativa del `position_identifier`, acquisizione/verifica deal MT5, intent durevole nel motore Live, accounting atomico Live, PnL realizzato verificato e recovery operativo dopo riavvio. Tutti i test sono sintetici/offline; nessun DB operativo è stato migrato.
- Gate verificati chiusi. Nessuna connessione MT5 o ordine; nessuno staging, commit o push.

### Journal MT5 V10 — schema e persistenza isolata — 21/11/2026

- `Database/mt5_close_journal.py` evolve il journal V9 a V10 con migrazione additiva e transazionale. Dati V9, identificativi e hash storici sono preservati; gli stati legacy `PENDING`, `ACCOUNTED` e `ACCOUNTING_UNCERTAIN` sono conservati nel campo storico e mappati in `accounting_status=NOT_READY`. Gli stati legacy `BROKER_CLOSED_VERIFIED`, `ACCOUNTING_READY` e `ACCOUNTED` richiedono revisione manuale, senza attribuire prove mancanti.
- La proiezione distingue `workflow_state`, `accounting_status` (`NOT_READY/READY/COMMITTED`) ed `economic_validation` (`NOT_VALIDATED/VALIDATED`). Gli eventi hanno asse, revisione attesa/risultante e collegamento all'hash precedente. `append_transition()` inserisce evento e aggiorna la proiezione nella stessa transazione; le API V9 compatibili instradano solo transizioni workflow conservative e non possono confermare una chiusura o promuovere contabilizzazione/validazione.
- Test journal V10: **45 passed in 20.70s**. Suite sicura `Tests`, escludendo esplicitamente `Tests/test_mt5_connection.py` e `Tests/test_demo_safety_gate.py`: **521 passed, 3 warning Pandas in 118.91s**. `Tests/test_release_bundle.py::test_real_release_bundle_runs_dashboard_from_extracted_copy`: **1 passed in 3.42s**. `compileall` mirato e `git diff --check`: PASS; restano avvisi Git LF/CRLF sui file modificati preesistenti.
- Gate verificati: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, `STRATEGY_VALIDATION_POLICY=None`, EA `InpEnableTrading=false`. Nessuna connessione MT5 o ordine. Nessuno staging, commit o push.
- Restano non implementati: verificatore di deal broker reali, transizione a `BROKER_CLOSED_VERIFIED`, macchina a stati dedicata, integrazione Live, accounting `COMMITTED`, validazione economica `VALIDATED` e recupero operativo dopo riavvio. I test usano solo database temporanei sintetici; la migrazione non è stata eseguita su database operativi.

### Coerenza dei crediti di finanziamento — 20/11/2026

- Verificata e corretta l'incompatibilità tra `EconomicModelV1` e `StrategyValidator`: il modello rappresenta il finanziamento come importo firmato (debito positivo, credito negativo) e lo sottrae dal lordo; il validatore respingeva invece tutti i costi negativi.
- Il validatore ora richiede stato `VALIDATED`, importi finiti, provenienza verificata e non vuota per le evidenze di spread, commissione, slippage e finanziamento; mantiene spread, commissioni e slippage non negativi. Un finanziamento negativo è accettato solo con evidenza `verified=True`, fonte e riferimento presenti, e con la riconciliazione `net = gross - costi` invariata. Nessun gate OOS o comportamento di trading è stato modificato.
- Test mirati di validazione/learning/discovery: **28 passed in 9.36s**. Suite sicura: **443 passed, 3 warning Pandas in 98.91s**, escludendo `Tests/test_mt5_connection.py` e `Tests/test_demo_safety_gate.py`. `compileall` mirato e `git diff --check`: PASS.
- Gate ricontrollati: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, `STRATEGY_VALIDATION_POLICY=None`, EA `InpEnableTrading=false`. Nessuna connessione MT5, nessun ordine, nessuno staging/commit/push.

### Stato corrente verificato — 19/11/2026

- Configurazione: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, default EA `InpEnableTrading=false`. Nessun processo Python Phoenix era attivo al controllo; il terminale MT5 era aperto. Nessun ordine inviato in questo checkpoint.
- Suite completa più recente dal venv lock indipendente: **357 passed, 3 warning in 59.90s**, nessuno skip. I warning sono deprecazioni Pandas nello smoke Streamlit. Test mirati OOS/backtest/learning **29 passed in 20.62s**, routing storico UTC **47 passed in 2.90s** e provider MT5 **16 passed in 2.94s**. `compileall` sui quindici file interessati e `git diff --check`: PASS; restano avvisi Git LF/CRLF. `pip check` PASS al controllo precedente.
- `run_phoenix_live_demo.py` ora non si collega a MT5 durante l’import, disconnette il bridge anche dopo errori di lettura e dichiara il saldo sintetico usato nella simulazione. Questo script è read-only e non abilita né invia ordini.
- Prova MT5 DEMO read-only 19/11: `CoreSystem.run_live_trading()` senza simbolo ha verificato la sessione, selezionato il mercato e mantenuto `LiveTradingEngine` per due cicli, con DB temporanei. Gate chiusi; nessun ordine autorizzato. La precedente selezione isolata aveva scelto USDJPY (`STRONG BUY`, score 100) su saldo fixture, non sizing reale.
- Backup/restore, integrità e launcher dashboard staging: **7 passed in 8.03s**. La regressione gate chiuso verifica rifiuto prima di ogni chiamata MT5; mirati rischio/chiusure/gate **41 passed in 0.59s**. Cutover e rollback nel servizio host target restano non verificati.
- La roadmap 1.0 non è chiusa: protocollo/soglie OOS e target di deploy/rollback richiedono ancora decisioni esplicite. La policy OOS resta `None`; promozione strategie disabilitata.
- Audit OOS 19/11: il PnL backtest usa movimento prezzo × size senza costi espliciti; `RiskPositionSize` è generico e non converte contratti/valute, mentre sizing MT5 li applica separatamente. Il validatore verifica le dichiarazioni dei costi, non la loro applicazione effettiva. PnL/sizing, conversioni e costi vanno implementati per simbolo e testati prima della valutazione.
- MT5 DEMO read-only 19/11: server demo verificato; spread istantanei in punti EURUSD 9, GBPUSD 14, USDJPY 8, XAUUSD 25, BTCUSD 1473. `symbol_info` non espone commissioni. Probe tick storico EURUSD 02/01/2025 UTC bloccato nell'IPC anche con timeout e interrotto; nessun dato storico costi confermato, nessun ordine.
- `MT5Provider` conserva ora `SpreadPoints` dalle barre MT5 e rifiuta spread mancanti/non finiti/negativi quando il campo è presente. Questo dato non è ancora applicato al PnL e non sostituisce il modello costi né la verifica dello storico OOS.
- `MT5Provider.get_historical_data()` supporta intervalli espliciti UTC tramite `copy_rates_range`, preserva `SpreadPoints` e interpreta gli epoch delle barre come UTC secondo la documentazione MQL5; nessun tick corrente è richiesto per leggere barre storiche. Test provider **16 passed**; verifica DEMO read-only del 20/11 riuscita su 45 giorni H4 EURUSD: 199 barre UTC e spread valido.
- Builder sorgente allowlist in `Scripts/build_release_bundle.py`: bundle candidato Phoenix **0.0.1**, 128 file, SHA-256 `9ba4b30b1ca27a301252aa490850508717e120ce0cc5efdf7b0bf87cd1815295`, salvato in `.release_artifacts/phoenix-ai-0.0.1-candidate-final.zip`. Test su copia estratta: dashboard HTTP 200 e stop CTRL+BREAK/exit 0 con DB sintetici; credenziali operative, database, log e backup esclusi. Non è un rilascio 1.0 né un cutover.
- Modifiche locali e file untracked sono preservati; nessun commit o push.

### Regressione fail-closed della prova economica OOS — 19/11/2026

- `BacktestEngine.run()` espone ora `economic_validation` con stato `NOT_VALIDATED`, PnL lordo e registro costi vuoto: il percorso attuale non applica costi/slippage verificati e non deve sembrare un risultato netto.
- `StrategyValidator` richiede evidenza per trade di PnL lordo, spread, commissioni, slippage, finanziamento e PnL netto; riconcilia la somma con `net_profit` e confronta i nomi modello con la policy. Dichiarare i costi solo nel contesto OOS non basta.
- Un test Core che prima accettava risultati OOS senza registro ora verifica il rifiuto e la persistenza dell'evento `REJECTED`. Fixture con ledger sintetico sono esclusivamente test del validatore, non dati economici del broker.
- Test mirati iniziali: **20 passed in 44.66s**. Suite completa intermedia: **351 passed, 3 warning in 163.97s**, nessuno skip. `compileall` e `git diff --check`: PASS; restano solo avvisi Git LF/CRLF.
- Nessuna connessione MT5 o ordine in queste verifiche. La configurazione resta `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, EA disabilitato. Il modello costi integrato, sizing economico per asset e approvazione del protocollo OOS restano necessari prima della valutazione/promozione.

### Riconciliazione del registro OOS — 20/11/2026

- Il controllo del registro economico ora riconcilia anche il PnL lordo per trade con `gross_profit - gross_loss`, oltre alla riconciliazione del PnL netto con `net_profit`.
- Test di regressione per registro lordo incoerente aggiunto; il Core continua a rifiutare e registrare come `REJECTED` risultati privi di ledger. Il profilo conto TenTrade e i parametri OOS sono stati richiesti il 20/11; l'utente non li conosce. Non sono state inserite soglie o condizioni broker stimate e la promozione resta bloccata.
- Suite completa finale: **352 passed, 3 warning in 60.16s**, nessuno skip; test mirati OOS/backtest/learning: **29 passed in 20.62s**; test bundle/avvio staging: **5 passed in 4.07s**. `compileall` sugli otto file interessati e `git diff --check`: PASS.
- Creato bundle aggiornato `.release_artifacts/phoenix-ai-0.0.1-candidate-oos-guard-20261120.zip`, 128 sorgenti, SHA-256 `5ee961435a83a12db3bf6df9d95976b7d17761ad1d170b664135b263aec5100f`. Archivio verificato (129 entry incl. manifest), hash sorgenti e CRC validi; nessun DB, log, backup o file credenziali operativo incluso. Lo smoke ha estratto il candidato, ottenuto HTTP 200 e arresto CTRL+BREAK con exit 0.
- Riletti i gate: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, `STRATEGY_VALIDATION_POLICY=None`, EA `InpEnableTrading=false`. Nessuna connessione MT5 né ordine durante il lavoro.
- Il ledger operativo e il modello economico per asset restano da implementare con un profilo broker/costi e periodi OOS approvati; il cutover/rollback sul target resta non verificato.

### Routing del backtest su intervalli UTC — 20/11/2026

- `CoreSystem.run_backtest()` ora accetta un intervallo UTC esplicito e l'opzione `use_mt5`; il feed MT5 viene creato solo su richiesta e disconnesso in un `finally` subito dopo lo scaricamento. Il flusso predefinito resta invariato.
- `CandleManager` e `MarketProvider` inoltrano le date al provider selezionato. Il fallback MT5 che non supporta intervalli espliciti viene rifiutato. Yahoo usa confini timezone-aware, normalizza l'indice in UTC e filtra `[start_utc, end_utc)`; MT5 applica lo stesso confine e conserva `SpreadPoints`.
- Test mock del Core/provider/Yahoo/MT5 per intervalli e cleanup: **47 passed in 2.90s**. Suite completa dopo la correzione UTC: **357 passed, 3 warning in 59.90s**, nessuno skip. Test provider MT5: **16 passed in 2.94s**. `compileall` e `git diff --check`: PASS.
- Verifica MT5 DEMO read-only 20/11 con `copy_rates_range`: EURUSD H4 su 45 giorni ha restituito **199 barre**, da `2026-10-06T00:00:00Z` a `2026-11-19T20:00:00Z`; `SpreadPoints` presente, finito e non negativo. Il provider ha chiuso la connessione. Nessun dato account/credenziale è stato stampato, nessun ordine o chiusura chiamati.
- Eseguito poi `CoreSystem.run_backtest(symbol="EURUSD", interval="4h", start_utc=..., end_utc=..., use_mt5=True)` sugli stessi dati, con database LIVE/BACKTEST nuovi e temporanei. Risultato meccanico: **26 trade chiusi, 1 aperto a fine campione**, stato economico `NOT_VALIDATED`. DB chiusi e staging temporaneo rimosso. Prova reale di fetch→backtest, non valutazione OOS né prova di redditività; nessun invio ordini.
- La verifica reale ha corretto l'interpretazione degli epoch: i valori grezzi MT5 rientravano nel range richiesto in UTC, mentre la conversione server-wall li traslava di 3 ore e causava il rifiuto. Il provider converte ora le barre storiche direttamente da epoch UTC; i tick live mantengono il loro controllo temporale dedicato. Riferimenti: [MQL5 copy_rates_range](https://www.mql5.com/en/docs/python_metatrader5/mt5copyratesrange_py) e [MqlRates](https://www.mql5.com/en/docs/constants/structures/mqlrates).
- Nuovo candidato sorgente 0.0.1: `.release_artifacts/phoenix-ai-0.0.1-candidate-oos-utc-fix-20261120.zip`, 128 sorgenti, SHA-256 `94f8212c02b65f6f799957fd3bf9de6dde80bb60657b0b51366c40069c234eab`. Manifest, hash dei sorgenti, CRC e assenza di segreti/DB/log/backup verificati. Lo smoke staging è nella suite passata; nessun collegamento MT5 reale è stato usato dallo smoke.

### Snapshot specifiche strumenti DEMO — 20/11/2026

- Lettura sola lettura di `symbol_info` sul terminale `TenTrade-Server`, whitelist Phoenix; connessione disconnessa nel `finally`. Campi stampati: digits, point, contract size, valute base/profit, tick size e tick value; nessun saldo, login o ordine interrogato.
- EURUSD: point/tick 0.00001, contratto 100000, profit USD; GBPUSD: 0.00001, 100000, USD; USDJPY: 0.001, 100000, JPY; XAUUSD: 0.01, 100, USD; BTCUSD: 0.01, 1, USD. Tutti i cinque strumenti hanno restituito specifiche. Tick value USDJPY osservato 0.6262289744; gli altri rispettivamente 1, 1, 1, 0.01.
- Verificato anche il feed H4 `copy_rates_range` su 45 giorni per i cinque simboli: EURUSD 199, GBPUSD 198, USDJPY 199, XAUUSD 197 e BTCUSD 269 barre; `SpreadPoints` finito e non negativo in tutte le serie. Backtest Core/Paper con DB temporanei: EURUSD 26, GBPUSD 32, USDJPY 22, XAUUSD 29 e BTCUSD 59 trade chiusi, con una posizione aperta a fine campione per ciascun simbolo. Tutti hanno terminato senza errore ma con `economic_validation=NOT_VALIDATED`; DB rimossi dopo chiusura. Nessun ordine inviato.
- È una fotografia delle specifiche DEMO alla data di lettura, non una policy storica; contratto e tick value vanno riacquisiti per le prove, e il tipo conto/commissioni, slippage e finanziamento restano da confermare.
- Yahoo non fornisce `SpreadPoints`; il backtest MT5 esplicito ora può ottenere lo spread storico, ma non lo applica ancora al PnL. Commissioni, slippage, finanziamento, conversioni e sizing economico per asset restano aperti; non è stata eseguita una prova storica MT5 reale né approvato un protocollo OOS.

### Metadati strumenti nel provider storico — 20/11/2026

- `MT5Provider.get_historical_data()` conserva in `DataFrame.attrs["mt5_instrument_metadata"]` le specifiche correnti restituite da `symbol_info` (chart mode Bid/Last, point, contratto, valute e tick size/value), con timestamp UTC di acquisizione e `historical_terms_verified=False`. Questi dati non vengono presentati come condizioni contrattuali storiche; se `symbol_info` manca, le barre restano disponibili ma senza metadati.
- Test mirati `Tests/test_mt5_market_data_provider.py`: **18 passed in 2.43s**. Suite completa: **359 passed, 3 warning in 73.97s**, nessuno skip. `compileall` dei due file modificati e `git diff --check`: PASS; restano avvisi Git di conversione LF/CRLF.
- Gate ricontrollati dopo i test: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, `STRATEGY_VALIDATION_POLICY=None`, EA `InpEnableTrading=false`. Le verifiche di questa modifica usano mock e non si collegano a MT5 né inviano ordini. Il modello costi storico resta non validato.
- Bundle sorgente candidato aggiornato `.release_artifacts/phoenix-ai-0.0.1-candidate-mt5-metadata-20261120.zip`: 128 file sorgente, SHA-256 `1c684b532bcc39bbc526cc1f09f90abfbcd21524901ab29aba9689837c9857f4`. Manifest e hash sorgenti verificati; archivio (129 entry) privo di credenziali operative, database, log e backup. Rimane un candidato 0.0.1, non un rilascio/cutover 1.0.

### PnL storico dichiarato fail-closed — 20/11/2026

- `BacktestEngine.run()` non espone più PnL, ROI, profit factor, drawdown, equity o win rate lordo nei campi economici netti: i campi restano `None` fino all'applicazione verificata dei costi. Le misure aritmetiche restano sotto chiavi `*_before_costs`; l'unità drawdown è `unverified_pnl_units`, non valuta conto.
- Dashboard e PDF chiamano il valore archiviato “PnL registrato (costi non verificati)”. Il dato DB resta invariato; non viene presentato come profitto netto.
- Test mirati analytics/backtest/dashboard/report: **21 passed, 3 warning in 41.28s**. Suite completa: **359 passed, 3 warning in 100.42s**, nessuno skip. `compileall` sui file toccati e `git diff --check`: PASS; restano avvisi Git LF/CRLF.
- Aggiornati anche i report PerformanceAnalytics: PnL netto non viene dichiarato senza costi verificati; le statistiche storiche sono espresse come PnL registrato. Bundle `.release_artifacts/phoenix-ai-0.0.1-candidate-pnl-labels-20261120.zip`: 128 sorgenti, SHA-256 `456659692a6aadcdc84f2e21e9de78a8f5eef1bb9f772d00a9ef674322e05e0f`. Manifest/hash, gate DEMO, esclusione di stato locale/credenziali e smoke dell'archivio esatto verificati: dashboard HTTP 200 e CTRL+BREAK/exit 0.
- Le condizioni pubbliche TenTrade distinguono più profili (PRO senza commissione, ECN con commissione per lotto, oltre ad altri); la pagina non identifica il conto DEMO né dà costi storici per simbolo. L'utente non conosce profilo o parametri OOS; non sono state inventate soglie. Fonte ufficiale consultata il 20/11: [confronto conti](https://tentrade.com/en/trade/brokerage-accounts/online-trading/). Nessuna connessione MT5 o ordine durante queste modifiche.

### Selezione sequenziale autonoma per mercato — 20/11/2026

- Decisione utente: un trade alla volta; Phoenix deve riselezionare autonomamente il simbolo per il trade successivo. `CoreSystem` passa ora `select_best_market` al motore DEMO; `LiveTradingEngine` richiama il selettore solo dopo chiusura confermata e registrata. Il timestamp di candela viene tracciato per simbolo, così i timeframe allineati non sopprimono l'analisi sul nuovo simbolo e la stessa candela non viene rieseguita.
- Se MT5 restituisce più posizioni Phoenix inattese, la sincronizzazione lascia il motore in sospensione invece di gestire solo la prima. Se lo scanner fallisce o restituisce un simbolo fuori allowlist, il prossimo ingresso resta sospeso.
- Test mirati di selezione, sincronizzazione, sicurezza DEMO e chiusure: **37 passed in 2.53s**. Suite completa: **365 passed, 3 warning in 71.82s**, nessuno skip. `compileall` mirato e `git diff --check`: PASS; gli avvisi Git sono solo LF/CRLF.
- Bundle `.release_artifacts/phoenix-ai-0.0.1-candidate-sequential-scope-20261120.zip`: 128 file sorgente, SHA-256 `e50e0577928f59809ed1174358e97fee3fe716b67d561e71df6c278d38884b2c`. Manifest/hash, esclusioni, gate DEMO, perimetro selezione sequenziale e smoke esatto (HTTP 200, CTRL+BREAK/exit 0) verificati.
- Gate persistenti invariati: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, `STRATEGY_VALIDATION_POLICY=None`, EA `InpEnableTrading=false`. Nessuna connessione MT5 o ordine. Questo run mock/staging non è una prova forward.

### Riesecuzione regressioni sul worktree corrente — 20/11/2026

- Test mirati close MT5 fail-closed, idempotenza DB, backtest, integrazione Core, selezione multi-mercato e validatore: **54 passed in 24.14s**.
- Suite completa `Tests` dal venv lock indipendente: **365 passed, 3 warning Pandas in 72.50s**, nessuno skip. Il set verificato include i test mirati sopra.
- `compileall` sui file Core/Execution/Database/test interessati e `git diff --check`: PASS; restano solo avvisi Git di conversione LF/CRLF.
- Gate riletti: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, `STRATEGY_VALIDATION_POLICY=None`, EA `InpEnableTrading=false`. Nessuna connessione MT5 o ordine durante questa riesecuzione.

### Economic Model V1 isolato — 20/11/2026

- Aggiunti `Core/economic_model.py` e `Tests/test_economic_model.py`. `EconomicModelV1` valuta un trade chiuso senza accesso a broker, portfolio o DB; non è ancora integrato in `BacktestEngine`, `CoreSystem`, `Execution` o `PortfolioManager`.
- Il contratto separa PnL aritmetico (`price_unit*quantity_unit`), PnL lordo in valuta profitto e conto, spread, commissione, slippage, finanziamento firmato e PnL netto. Usa `Decimal` senza arrotondamento; il risultato serializzabile converte gli importi in stringhe.
- Parametri monetari richiedono evidenza verificata con fonte, riferimento e validità temporale. Le conversioni sono dirette, per valuta e timestamp; non si inferiscono inverse o cross-rate. Prezzi d’ingresso/uscita devono essere mid per l’addebito spread definito dal modello. Dati mancanti/non verificati danno `NOT_VALIDATED` e importi non disponibili `None`; lo zero è ammesso solo come posting esplicito con evidenza.
- Formule e convenzioni sono documentate nel modulo e incluse nell’output; le fixture sono sintetiche e non rappresentano il broker TenTrade. Il flag `Evidence.verified` dipende dal chiamante e la sorgente non è autenticata dal modulo.
- Test dedicati: **24 passed in 0.51s**. Suite `Tests` sicura, con esclusione esplicita di `test_mt5_connection.py` e `test_demo_safety_gate.py`: **387 passed, 3 warning in 61.01s**, nessuno skip. `compileall` mirato e `git diff --check`: PASS.
- Nessuna integrazione operativa, connessione MT5 o ordine. Gate invariati: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, EA `InpEnableTrading=false`. Costi e dati TenTrade reali non verificati; il modello non abilita valutazioni OOS né promozione.

### Nota di continuità — 17/11/2026

- L’handle del processo Phoenix DEMO avviato il 05/11 non esiste più. Il 17/11 è stata eseguita una sola connessione MT5 in sola lettura, autorizzata dall’utente; nessuna funzione d’ordine è stata chiamata e lo stato delle posizioni non è stato interrogato.
- Configurazione riletta localmente: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`; default EA `InpEnableTrading=False`. Nessun nuovo ordine o commit/push.
- QA visuale dashboard 17/11/2026: verificati archivio BACKTEST e PAPER, banner `Runtime Phoenix: DEMO`, avviso ordini disabilitati, tabella operazioni e ricerca storica su due DB fixture locali; server e fixture poi fermati/rimossi. La QA ha rilevato il filename troncato nella metrica “Archivio”; la metrica ora mostra il profilo selezionato, mentre il filename resta nella riga di contesto.
- La curva equity ora include il capitale iniziale come punto zero quando esistono trade; con archivio vuoto resta senza grafico. Test dati dashboard: **9 passed in 0.98s**; AppTest smoke: **1 passed, 2 warning Pandas in 4.18s**.
- Suite completa dopo le correzioni UI/provider/equity: **285 passed, 2 warning Pandas in 13.84s** nell’ambiente dashboard; **284 passed, 1 skipped in 8.83s** nell’ambiente isolato. Test broker/provider mirati: **17 passed**; DB mirati: **4 passed**.
- Installazione pulita 17/11/2026: venv nuovo da `requirements-test.txt` installato con dipendenze risolte; `pip check` PASS e suite `Tests`: **284 passed, 1 skipped in 10.86s** (AppTest opzionale saltato perché Streamlit non è incluso nel profilo test). Venv dashboard nuovo da `requirements-dashboard.txt`: `pip check` PASS; import di `pandas 3.1.0`, `streamlit 1.66.1`, ReportPDF e servizi dashboard PASS. L’AppTest visivo resta coperto separatamente nell’ambiente dashboard completo; nessun MT5 collegato.
- Profilo combinato candidato 1.0 aggiunto tramite `requirements-release.txt`; `requirements-test.txt` eredita ora le stesse dipendenze runtime più pytest. Installazione pulita del profilo test runtime 1.0: `pip check` PASS; suite completa **285 passed, 2 warning Pandas in 12.97s**. Nessuna connessione MT5 o ordine.
- `pip check` nell’ambiente isolato e `git diff --check`: PASS. Il worktree resta intenzionalmente sporco con modifiche locali e file untracked preservati.
- Riesecuzione suite completa 17/11/2026 dal venv candidato combinato `.venv_release_candidate_20261117`: **285 passed, 2 warning Pandas in 62.30s**, senza skip. Invocazione con basetemp locale e cache pytest disabilitata; nessuna connessione MT5 o ordine.
- PerformanceAnalytics passa ora al PDF metadati dal database senza inferenze: universo osservato e periodo soltanto se i timestamp sono validi e coerenti (timestamp con fuso normalizzati in UTC); modalità e limiti non memorizzati sono marcati indisponibili. Test report mirati **8 passed in 0.37s**; suite completa aggiornata **288 passed, 2 warning Pandas in 9.27s**.
- QA PDF 18/11/2026: pagina A4 singola generata da fixture sintetica e renderizzata con Poppler; contenuto e spaziatura leggibili, senza tagli o sovrapposizioni. Test PDF/report/dashboard mirati **17 passed in 1.40s**; suite completa **288 passed, 2 warning Pandas in 9.88s**. Rimangono da verificare impaginazione multi-pagina/casi lunghi e gli altri percorsi di export. File di anteprima temporanei rimossi.
- QA multipagina 18/11/2026: fixture sintetica renderizzata su 3 pagine; individuato un campo lungo spezzato tra pagine e continuazione orfana. `ReportPDF` ora mantiene insieme i gruppi wrapped finché rientrano nel limite pagina; test regressione aggiunto. Revisione delle tre pagine dopo la correzione: contenuto leggibile, nessun taglio/sovrapposizione né continuazione orfana. Test mirato PDF **5 passed**; suite completa aggiornata **289 passed, 2 warning Pandas in 13.49s**. Nessuna connessione MT5 o ordine.
- Report dashboard 18/11/2026: estratta la generazione in `Dashboard/report_service.py`; richiede archivio BACKTEST/PAPER coerente e produce PDF con periodo, universo e metriche dal DB fixture. LIVE, DEMO e mismatch sono rifiutati. Test mirati servizio/AppTest **6 passed, 2 warning in 4.38s**; suite completa **294 passed, 2 warning Pandas in 8.86s**.
- Backup/restore su percorso d’installazione pulito 18/11/2026: aggiunto test d’integrazione che ripristina in `clean-install/data`, apre la copia dalla dashboard read-only e confronta metriche e integrità SQLite. Test DB/restore/dashboard mirati **13 passed in 3.54s**. Il cutover reale e il restore di database operativo restano non verificati.
- Suite completa dopo il test restore/dashboard: **295 passed, 2 warning Pandas in 10.58s** nell’ambiente `.venv_release_candidate_20261117`; `--basetemp=.pytest-restore-full-repeat-20261118 -p no:cacheprovider`.
- Snapshot dati MT5 read-only 18/11/2026 tramite `MT5Provider`: il gate ha verificato server e tipo conto DEMO, senza leggere o stampare saldo, login o password; trading gate `False`. EURUSD/GBPUSD/USDJPY/XAUUSD hanno ciascuno 30 barre H4 fresche fino alle 06:00 UTC e tick disponibile. BTCUSD ha tick disponibile ma storico H4 obsoleto di circa 21 h 45 min, quindi il provider lo ha rifiutato. Tutti e cinque i simboli hanno 10 barre D1 valide fino al 17/11 22:00 UTC. Nessun ordine inviato.
- Ripetizione MT5 read-only 18/11: timestamp grezzi di BTCUSD risultavano correnti; nuovo passaggio completo con `MT5Provider` ha restituito per tutti e cinque i simboli H4 **30 barre fino alle 06:00 UTC**, D1 **10 barre fino al 17/11 22:00 UTC** e tick disponibile. Il primo rifiuto BTC H4 per stale era transitorio; la protezione fail-closed ha respinto quel campione e accettato quello aggiornato. Nessun ordine.
- Esecuzione monitor DEMO 18/11/2026: `CoreSystem.run_live_trading("EURUSD")` avviato dal profilo release in directory runtime isolata; connesso al conto DEMO verificato `TenTrade-Server`. Il ciclo ha sincronizzato una posizione SELL EURUSD già presente e ha continuato a monitorarla per almeno tre cicli; il gate ordini era `False`. Nessun ordine inviato. Processo lasciato attivo su richiesta dell’utente; stato dell’operazione preesistente non modificato intenzionalmente.
- Aggiornamento tecnico 17/11/2026: `LiveTradingEngine._open_position_from_order` gestisce sia il risultato MT5 annidato sia quello top-level del broker diretto; ticket `0` o mancante è rifiutato prima di registrare la posizione. Test mirati chiusure: **17 passed**; suite completa dopo questa correzione: **277 passed, 2 warning Pandas in 130.61s**. Suite successive sono riportate qui sopra. Nessuna connessione MT5 o ordine durante i test.
- `DatabaseManager.save_trade` ignora solo il duplicato idempotente sullo stesso `trade_id`; altri errori di integrità vengono propagati. Test DB **4 passed**; suite dashboard **278 passed, 2 warning in 19.97s**; ultima suite isolata **277 passed, 1 skipped in 18.24s**.
- Snapshot MT5 read-only: connessione terminale e conto DEMO confermati; `terminal.trade_allowed=False`, gate applicativo `False`. `symbol_info` presente e tre barre H4 restituite per tutti i cinque simboli. Contract size osservati: FX 100000, XAUUSD 100, BTCUSD 1. Gli epoch grezzi delle barre più recenti erano 17/11 12:00 UTC per EURUSD/BTCUSD, 05/11 20:00 UTC per GBPUSD/USDJPY e 06/11 12:00 UTC per XAUUSD; il timestamp/offset resta da riconciliare, mentre gli ultimi tre simboli risultano chiaramente arretrati. Nessun saldo, login o password letto.
- Una successiva prova `MT5Provider.get_historical_data` non ha restituito esito entro 30 secondi; il processo Python avviato per tale prova è stato fermato. Nessun risultato end-to-end del provider viene dichiarato.
- `MT5Provider.connect()` ora chiama `initialize(timeout=10000)` e rifiuta fail-closed eccezioni/timeout. Test mock: **8 passed**. Due verifiche reali limitate, con e senza percorso terminale esplicito, hanno restituito `False` con `(-10005, IPC timeout)`; il provider è rimasto non inizializzato e non sono state richieste informazioni di conto o barre. Nessun collegamento dati end-to-end è validato.
- `MT5Broker.connect()` usa anch’esso `timeout=10000`; in modalità terminale esistente inoltra solo il timeout, senza login/password/server. Test broker/provider: **17 passed**. Verifica reale autorizzata read-only: il broker ha restituito `False` dopo 10s con `(-10005, IPC timeout)`, senza interrogare l’account; nessun ordine. Il gate applicativo è rimasto `False`.
- Aggiornamento provider dati 17/11/2026: la risoluzione del timestamp usa un tick fresco per scegliere in modo univoco tra epoch UTC e orario server `Europe/Nicosia`; timestamp ambiguo/non fresco viene rifiutato. Le quote bid/ask incrociate (`ask < bid`) sono ora rifiutate senza fallback al solo bid. Test mirati `test_mt5_market_data_provider.py`: **10 passed in 1.21s**. `git diff --check`: PASS. Configurazione riletta: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, default EA `InpEnableTrading=false`. Nessuna connessione MT5 né ordine durante queste verifiche.

- Branch `fix/mt5-sync-safety-20261031`, HEAD `031b01d`; working tree resta intenzionalmente non pulito con modifiche locali e file untracked preservati. Nessun reset, pulizia, commit o push.
- Correzione dashboard: curva equity, drawdown massimo, periodo e data più recente seguono `close_time` crescente con `id` come spareggio, invece dell’ordine di inserimento. Aggiunto test di regressione con ID fuori sequenza.
- Test mirati dashboard (dati, smoke AppTest, ricerca): **9 passed, 1 skipped in 4.63s**. Test PDF/ReportService, incluso il passaggio dei metadati fino all’export PDF: **5 passed in 0.26s**. Suite completa `Tests` prima del mapping provider: **248 passed, 1 skipped in 4.98s**; suite aggiornata dopo il mapping: **258 passed, 1 skipped in 6.79s**.
- `YFinanceProvider` traduce EURUSD→EURUSD=X, GBPUSD→GBPUSD=X, USDJPY→JPY=X e BTCUSD→BTC-USD; test mock quote/storico e rifiuto XAUUSD senza chiamata Yahoo: **27 passed**. Non è stata verificata la disponibilità dati end-to-end. XAUUSD resta bloccato sul provider Yahoo finché non viene approvata una fonte spot compatibile; `GC=F` è future COMEX e non è usato come sostituto.
- Market Scanner ora usa solo `SUPPORTED_MT5_SYMBOLS` e non inizializza MT5 se il terminale è disconnesso; simboli fuori profilo sono rifiutati prima delle query. Test mirati scanner/provider: **34 passed**. La selezione di opportunità richiede una sessione MT5 già connessa; nessuna connessione è stata eseguita qui.
- Test DB mirati backup/restore e idempotenza: **6 passed in 3.21s**. `pip check` negli ambienti core e dashboard esistenti: PASS (nessun requisito rotto); l’installazione pulita da rete resta non verificata.
- `compileall` mirato su Dashboard, moduli report e test interessati: PASS. `git diff --check`: PASS; Git ha mostrato solo avvisi di conversione LF/CRLF su file preesistenti modificati.
- Import di configurazione verificato: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`. Nessun collegamento MT5 e nessun ordine in questa sessione.
- Suite completa più recente `Tests`: **261 passed, 1 skipped in 6.24s**. Restano aperti: protocollo economico OOS da approvare (policy promozione non attivata), fonte dati XAUUSD spot e disponibilità/continuità reali degli altri ticker, orchestrazione autorizzata del controllo MT5, QA visuale browser, installazione pulita e validazione end-to-end di rilascio.
- Aggiornamento verificato 05/11/2026: corretto `minutes_map` mancante nel controllo freschezza `Data/mt5_provider.py`; test MT5 mirati **47 passed in 32.33s**. Suite completa `Tests`: **274 passed, 2 warning Pandas in 21.56s**, eseguita con directory temporanea nel workspace per i limiti di accesso a `%TEMP%`.
- Preflight read-only e prova applicativa DEMO: terminale collegato a `TenTrade-Server`, conto DEMO, permessi account/terminale abilitati; EA resta `InpEnableTrading=False`. Phoenix è stato avviato con il gate Python abilitato solo in memoria; il file di configurazione è rimasto `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`.
- Phoenix ha selezionato GBPUSD, ma ha rifiutato le successive barre H4 come future rispetto all’orologio UTC del computer; il tick MT5 osservato risultava anch’esso futuro. Dopo tre cicli il processo è stato fermato senza invio di ordini. Controllo finale: zero posizioni, zero ordini pendenti e zero ordini nella cronologia degli ultimi 5 minuti. Il broker risultava autorizzare il trading; l’esito non conferma un blocco del broker. La discrepanza degli orari MT5/UTC resta da diagnosticare senza spostare i timestamp alla cieca.
- Verifica documentale: la guida ufficiale Python MT5 dichiara UTC per i tempi dei dati ricevuti; i documenti TenTrade reperiti specificano GMT+3 per rollover del programma funded, non per il server del conto DEMO `TenTrade-Server`. Non è quindi stato fissato alcun offset per questo conto.
- Aggiornamento successivo 05/11/2026: lo screenshot MT5 mostra Market Watch alle 21:55 mentre l’UTC del computer era circa 19:56. Configurato `Europe/Nicosia` come fuso del server, con conversione DST e rifiuto di orari ambigui, più controllo freschezza tick; test mirati provider/core **13 passed**, suite completa aggiornata **275 passed, 2 warning Pandas in 20.80s**.
- Prova DEMO storica del 05/11 su `TenTrade-Server`: selezionato XAUUSD e ordine BUY **0.02 lotti** confermato dai log di quella sessione; il processo non è più attivo. Nessuna nuova connessione è stata effettuata e lo stato broker attuale non è verificato. Il gate persistente resta `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, default EA `InpEnableTrading=False`.

Questo documento Ã¨ la memoria principale del progetto.
Deve essere mantenuto aggiornato durante tutto lo sviluppo.

## PUNTO DI LETTURA PRECEDENTE - 02/11/2026

- Branch: `fix/mt5-sync-safety-20261031`; HEAD: `031b01d`.
- Working tree non pulito: sono presenti modifiche locali e file untracked, conservati senza reset o pulizia. README d’avvio e manifesti delle dipendenze dirette aggiunti; clean install da rete ancora non verificata.
- Suite attuale verificata il 02/11/2026 con l’interprete Python 3.14 esplicito → **246 passed, 1 skipped in 5.73s**. Raccolta completa, incluso lo script MT5 manuale sotto main guard, senza chiamare `main()` o connettere. Test MT5 mock mirati (allowlist, mapping, sizing, rischio, chiusure e gate modalità): **38 passed**; validazione provider/dati/mercato/backtest mirata: **24 passed**; validazione drawdown/backtest/learning mirata: **23 passed**; Strategy Discovery/safety/ranking mirata: **35 passed**; test DB mirati (migrazione legacy, idempotenza, backup/restore): 6 passed. Test servizi dashboard/ricerca: 8 passed, 1 skipped; AppTest diretto su DB temporanei verifica ricerca storica e PDF in BACKTEST e archivio PAPER: PASS.
- Modalità vincolata: DEMO; `MT5_DEMO_TRADING_ENABLED=False`; trading EA disabilitato. Nessuna autorizzazione LIVE.
- Verifica MT5 read-only 02/11/2026: DEMO `TenTrade-Server`, `trade_allowed=False`; simboli canonici e timeframe osservati nella bozza 1.0.
- Roadmap storica: `Docs/Docs/Docs/03_ROADMAP.md`.
- Piano operativo: `Docs/ROADMAP_COMPLETION_PLAN.md`.
- Registro test: `PHOENIX_TEST_REGISTRY.md`; audit storico: `PHOENIX_COMPLETE_AUDIT.txt` e archivio `Archive/E27_E40_HISTORICAL_20260826_223518/`.
- Perimetro 1.0: bozza operativa in `Docs/V1_SCOPE_AND_ACCEPTANCE.md`.
- Stato roadmap: Fase 0 completata; Fase 1 in consolidamento. Profilo iniziale 1.0 approvato: EURUSD, GBPUSD, USDJPY, XAUUSD, BTCUSD; H4 principale e D1 contesto. L’utente ha deciso di non includere un secondo broker in 1.0; il multi-broker è rinviato.
- Gate strategia corrente: `STRATEGY_VALIDATION_POLICY=None`, promozione bloccata per default; il learning rivalida ogni risultato. Prossimo passo: approvare il protocollo economico; il test MT5 interattivo resta da eseguire solo in una sessione autorizzata esplicitamente.
- `execute()` e `close()` richiedono ora contemporaneamente `MODE=DEMO` e `MT5_DEMO_TRADING_ENABLED is True`; la configurazione effettiva ha flag `False`. Test mock confermano il rifiuto anche con modalità LIVE e flag true. `git diff --check` e `compileall` PASS.
- Prova clean install in venv temporaneo: incompleta; l’indice pacchetti non ha fornito candidati per `pandas==3.0.5`. L’ambiente temporaneo è stato rimosso; pytest non è stato eseguito in quel venv. Suite verificata con l’interprete già installato, conteggio in questo checkpoint.
- Dashboard: sezione di ricerca storica integrata con avvio esplicito, solo lettura. AppTest su DB fixture: BACKTEST, ricerca per simbolo/pattern, PDF e PAPER — PASS; server e fixture rimossi dopo il controllo. QA visuale browser non completata perché Computer Use non ha potuto verificare l’URL della finestra con sicurezza.
- PDF campione con valori fittizi renderizzato e ispezionato visivamente: testo, contesto e metriche leggibili; questa verifica riguarda solo il layout, non i risultati. QA visuale browser della dashboard ancora aperta.
- `YFinanceProvider` rifiuta prezzi correnti non finiti/non positivi da storico e `fast_info`; lo storico rifiuta indice non ordinato/duplicato/NaT, OHLC non finito/non positivo/incoerente e volumi negativi. Test provider simulati: 17 casi; dati Yahoo reali per il profilo restano non verificati.
- `BacktestEngine` dichiara `max_drawdown_unit=account_currency`; `StrategyValidator` esige che risultato e policy coincidano su questa unità. Test mirati backtest/validazione/learning: 23 passed; la policy effettiva resta `None`.
- Strategy Discovery applica solo parametri strategici in allowlist, con validazione atomica; mode, gate MT5, limiti rischio, costi e policy OOS non sono modificabili dalla ricerca. Test mirati discovery/safety: 34 passed.
- Ranking Strategy Discovery esclude candidati con metrica assente, non numerica, booleana o non finita. Test mirati discovery/validazione/safety: 35 passed.

Questo riepilogo fotografa il punto di lettura attuale. Gli aggiornamenti
successivi nel documento conservano la cronologia e possono descrivere
stati precedenti.

============================================================
1. IDENTITÃ€ DEL PROGETTO
============================================================

Nome:
PROJECT PHOENIX AI

Obiettivo:

Costruire un sistema di trading autonomo capace di:

- acquisire dati di mercato;
- analizzare dati attuali e storici;
- analizzare piÃ¹ strumenti e timeframe;
- utilizzare indicatori tecnici;
- analizzare Market Structure;
- analizzare Smart Money;
- valutare trend, momentum, volatilitÃ  e volume;
- individuare opportunitÃ ;
- prendere decisioni autonomamente;
- valutare il rischio;
- decidere se operare oppure non operare;
- costruire il trade;
- controllare l'operazione prima dell'esecuzione;
- eseguire tramite simulazione, DEMO e successivamente MT5;
- monitorare le posizioni;
- gestire SL, TP, break-even e trailing;
- chiudere le operazioni;
- registrare ogni operazione;
- analizzare le performance;
- studiare gli storici;
- ricercare pattern e condizioni di mercato;
- validare le strategie;
- migliorare progressivamente il sistema attraverso ricerca,
  test e validazione.

Phoenix AI deve diventare un sistema autonomo.

NON deve essere un semplice generatore di segnali BUY/SELL.

============================================================
2. FILOSOFIA DEL SISTEMA
============================================================

Regola 1:

MAI prendere una decisione senza dati.

Regola 2:

MAI eseguire un'operazione senza controllo del rischio.

Regola 3:

MAI superare i limiti di sicurezza.

Regola 4:

MAI considerare una strategia valida soltanto perchÃ© ha
funzionato sul passato.

Regola 5:

Ogni strategia o modifica importante deve essere testata
e validata prima dell'utilizzo operativo.

Regola 6:

Meglio NON operare che eseguire un'operazione non sufficientemente
valida o non controllata.

Regola 7:

Non creare moduli duplicati se una funzione equivalente esiste giÃ .

============================================================
3. CARTELLA PRINCIPALE DEL PROGETTO
============================================================

Cartella principale di lavoro:

C:\ProjectPhoenixAI

Questa Ã¨ la cartella principale da utilizzare per lo sviluppo.

La vecchia copia OneDrive/GitHub non deve essere utilizzata
per lo sviluppo quotidiano.

GitHub Ã¨ il sistema di versionamento e backup del codice.

Repository:

ProjectPhoenixAI

Branch principale:

main

============================================================
4. STATO GIT
============================================================

Ultimo commit importante verificato:

6ae57df

Messaggio:

Project Phoenix AI - MT5 and Trading Guard

Stato verificato:

Your branch is up to date with 'origin/main'.

nothing to commit, working tree clean

Il progetto deve essere salvato su GitHub dopo ogni fase
importante e dopo modifiche verificate.

============================================================
5. SICUREZZA CREDENZIALI
============================================================

ATTENZIONE:

Le credenziali reali MT5 NON devono essere inserite nel repository
GitHub.

File protetto:

Config/mt5_credentials.py

Il file Ã¨ escluso tramite .gitignore.

Nel repository deve essere presente soltanto:

Config/mt5_credentials.example.py

Le password reali non devono essere inserite in questo documento.

============================================================
6. ARCHITETTURA ATTUALE
============================================================

Struttura concettuale:

MARKET DATA
    |
    v
ANALYSIS
    |
    v
SMART MONEY
    |
    v
PHOENIX BRAIN
    |
    v
SIGNAL MANAGER
    |
    v
RISK MANAGER
    |
    v
TRADING GUARD
    |
    v
TRADE MANAGER
    |
    v
EXECUTION
    |
    v
POSITION MANAGEMENT
    |
    v
DATABASE
    |
    v
PERFORMANCE ANALYTICS
    |
    v
LEARNING / RESEARCH

============================================================
7. MODULI GIÃ€ PRESENTI
============================================================

CORE

- Core System
- Market Data Manager
- Candle Manager
- Analysis Engine
- Indicator Manager
- Market Analyzer
- Smart Money
- Phoenix Brain
- Phoenix Brain Logic
- Signal Manager
- Risk Manager
- Trade Manager
- Position Controller
- Portfolio Manager
- Backtest Engine
- Database Manager
- Performance Analytics
- Market Scanner
- Live Trading Engine
- Trading Guard

INDICATORI

- EMA
- SMA
- RSI
- MACD
- ATR
- ADX
- Bollinger Bands

SMART MONEY

- Smart Money Structure
- Smart Money FVG
- Smart Money Order Blocks
- Smart Money Liquidity

RISK

- Risk Manager
- Risk Limits
- Risk Position Size
- Risk Drawdown
- Trading Guard

TRADE

- Trade Builder
- Trade Report
- Trade Manager

EXECUTION

- Execution Engine
- Execution Validator
- Execution Builder
- Execution Report
- MT5 Broker (preparazione)

PERFORMANCE

- Equity Curve
- Risk Statistics
- Trade Statistics
- Monthly Statistics
- Symbol Statistics
- Timeframe Statistics
- Sharpe Ratio
- Sortino Ratio
- Calmar Ratio
- Recovery Factor
- Ulcer Index
- Omega Ratio
- Profit to Drawdown
- Kelly Criterion
- Payoff Ratio
- Win Loss Ratio

REPORTING

- Performance Report
- Report Statistics
- Report Service
- Report Factory
- Report Exporter
- Report CSV
- Report JSON
- Report HTML
- Report PDF
- Report Formats

TEST / MT5

- Tests/find_symbol.py
- Tests/test_mt5_connection.py
- find_symbol.py
- Execution/mt5_broker.py

============================================================
8. MARKET DATA
============================================================

Provider attualmente presente:

Yahoo Finance

Il sistema deve essere progettato per poter integrare
successivamente altre fonti dati.

Obiettivo finale:

- dati real-time;
- dati storici;
- OHLCV;
- timestamp;
- simbolo;
- timeframe;
- aggiornamento automatico;
- storico esteso;
- gestione di piÃ¹ mercati.

============================================================
9. ANALISI TECNICA
============================================================

Phoenix utilizza:

- EMA
- SMA
- RSI
- MACD
- ATR
- ADX
- Bollinger Bands
- trend
- momentum
- volume
- volatilitÃ

L'analisi deve essere combinata.

NON utilizzare un singolo indicatore come decisione autonoma
di acquisto o vendita.

============================================================
10. SMART MONEY
============================================================

Phoenix deve analizzare:

- Break of Structure (BOS)
- Change of Character (CHoCH)
- Fair Value Gap (FVG)
- Order Block
- Liquidity Sweep

Questi elementi devono contribuire alla valutazione
complessiva del mercato.

============================================================
11. PHOENIX BRAIN
============================================================

Phoenix Brain Ã¨ il motore decisionale.

Input:

- trend
- EMA
- MACD
- RSI
- ADX
- volume
- Smart Money
- altri dati disponibili
- rischio

Output:

- action
- score
- confidence
- strength
- risk
- reasons
- warnings

Azioni:

- STRONG BUY
- BUY
- HOLD
- SELL
- STRONG SELL

Il Brain attuale Ã¨ un sistema decisionale deterministico.

NON deve essere considerato ancora un sistema completo
di Machine Learning.

============================================================
12. RISK MANAGER
============================================================

Il Risk Manager deve controllare:

- livello di rischio;
- rischio per operazione;
- position size;
- ATR;
- Stop Loss;
- Take Profit;
- Risk/Reward;
- drawdown;
- limiti operativi.

Il rischio deve avere prioritÃ  sulla decisione di trading.

============================================================
13. TRADING GUARD
============================================================

Trading Guard protegge il sistema.

Controlla almeno:

- perdita giornaliera;
- perdite consecutive;
- reset giornaliero;
- possibilitÃ  di continuare a operare.

Se viene raggiunto un limite:

TRADING BLOCCATO.

Il Trading Guard deve essere integrato nel flusso operativo
prima dell'esecuzione.

============================================================
14. TRADE MANAGER
============================================================

Il Trade Manager costruisce il trade.

Informazioni principali:

- symbol
- signal
- side
- entry
- stop_loss
- take_profit
- ATR
- risk_reward

Il trade deve essere costruito soltanto dopo che la decisione
Ã¨ stata verificata.

============================================================
15. EXECUTION ENGINE
============================================================

Execution Engine comprende:

- Execution Validator
- Execution Builder
- Execution Report

Prima dell'esecuzione deve verificare:

- trade valido;
- segnale valido;
- side valido;
- entry;
- stop loss;
- take profit;
- risk/reward;
- condizioni di sicurezza.

Un errore deve portare a:

NESSUNA ESECUZIONE.

============================================================
16. POSITION MANAGEMENT
============================================================

QUESTA AREA NON Ãˆ ANCORA COMPLETATA.

Deve essere completata con:

- Position Manager
- Position Monitor
- Exit Manager

Il ciclo completo deve diventare:

ENTRY
  |
  v
OPEN
  |
  v
MONITOR
  |
  +--> BREAK EVEN
  |
  +--> TRAILING STOP
  |
  +--> TAKE PROFIT
  |
  +--> STOP LOSS
  |
  +--> ALTRA USCITA VALIDA
  |
  v
CLOSE

============================================================
17. TRADE JOURNAL
============================================================

DA COMPLETARE.

Ogni operazione deve essere registrata con informazioni
sufficienti per poterla analizzare successivamente.

Dati desiderati:

- timestamp;
- symbol;
- timeframe;
- signal;
- side;
- score;
- confidence;
- entry;
- stop loss;
- take profit;
- exit;
- PnL;
- rischio;
- durata;
- motivo ingresso;
- motivo uscita;
- condizioni di mercato;
- risultato.

============================================================
18. DATABASE
============================================================

Database Manager giÃ  presente.

Il database deve diventare la memoria operativa del sistema.

Deve permettere di conservare:

- operazioni;
- risultati;
- performance;
- condizioni di mercato;
- segnali;
- decisioni;
- statistiche.

============================================================
19. PERFORMANCE ANALYTICS
============================================================

Sistema giÃ  molto avanzato.

Metriche presenti:

- Equity Curve
- Win Rate
- Win/Loss Ratio
- Profit Factor
- Sharpe Ratio
- Sortino Ratio
- Calmar Ratio
- Recovery Factor
- Ulcer Index
- Omega Ratio
- Profit/Drawdown
- Kelly Criterion
- Payoff Ratio
- Gross Profit
- Gross Loss
- Net Profit
- Best Trade
- Worst Trade
- Average Trade
- Average Win
- Average Loss
- Expectancy
- ROI
- Drawdown
- Win Streak
- Loss Streak
- Monthly Performance
- Symbol Performance
- Timeframe Performance

Questa area deve essere mantenuta e migliorata senza
creare duplicati.

============================================================
20. REPORTING
============================================================

Formati presenti:

- CSV
- JSON
- HTML
- PDF

Il reporting deve permettere di analizzare il comportamento
del sistema in modo chiaro.

============================================================
21. MARKET SCANNER
============================================================

Market Scanner presente.

Watchlist attuale verificata:

12 strumenti.

Obiettivo finale:

Phoenix deve poter:

- analizzare piÃ¹ strumenti;
- confrontarli;
- assegnare score;
- valutare confidence;
- valutare rischio;
- classificare opportunitÃ ;
- scegliere autonomamente le migliori opportunitÃ .

============================================================
22. BACKTEST
============================================================

Backtest Engine presente.

Il backtest finale deve riprodurre il piÃ¹ possibile
l'intero processo operativo:

DATI STORICI
    |
    v
ANALISI
    |
    v
SMART MONEY
    |
    v
PHOENIX BRAIN
    |
    v
RISK
    |
    v
TRADING GUARD
    |
    v
TRADE
    |
    v
EXECUTION SIMULATA
    |
    v
POSITION MANAGEMENT
    |
    v
CLOSE
    |
    v
DATABASE
    |
    v
PERFORMANCE

============================================================
23. PAPER TRADING
============================================================

DA SVILUPPARE.

Phoenix deve poter lavorare su dati di mercato aggiornati
senza utilizzare denaro reale.

Obiettivo:

PAPER TRADING COMPLETAMENTE AUTONOMO.

============================================================
24. MT5
============================================================

Preparazione MT5 giÃ  presente.

File:

Execution/mt5_broker.py

Configurazione:

Config/mt5_credentials.example.py

Le credenziali reali sono escluse da GitHub.

Obiettivo:

- connessione MT5;
- controllo simboli;
- verifica account;
- esecuzione ordini;
- gestione posizioni;
- verifica ordini;
- gestione errori.

Prima del LIVE devono essere completati:

- Position Management;
- Exit Management;
- Trade Journal;
- Paper Trading;
- test DEMO;
- test di sicurezza;
- test di errore;
- validazione completa.

============================================================
25. AUTONOMIA
============================================================

OBIETTIVO FINALE.

Phoenix deve poter operare autonomamente.

Flusso:

DATI
  |
  v
ANALISI
  |
  v
RICERCA OPPORTUNITÃ€
  |
  v
CLASSIFICAZIONE MERCATO
  |
  v
PHOENIX BRAIN
  |
  v
DECISIONE
  |
  v
RISK MANAGER
  |
  v
TRADING GUARD
  |
  v
TRADE MANAGER
  |
  v
EXECUTION
  |
  v
POSITION MANAGEMENT
  |
  v
CLOSE
  |
  v
DATABASE
  |
  v
PERFORMANCE
  |
  v
RESEARCH / LEARNING

Phoenix deve poter decidere anche:

NON OPERARE.

============================================================
26. HISTORICAL MARKET RESEARCH
============================================================

QUESTA Ãˆ UNA DELLE GRANDI FASI FUTURE.

Phoenix deve utilizzare lo storico Yahoo Finance e,
successivamente, altre fonti.

Obiettivo:

non utilizzare lo storico soltanto per il backtest.

Phoenix deve STUDIARE lo storico.

Deve analizzare:

- trend;
- volatilitÃ ;
- volume;
- indicatori;
- market structure;
- Smart Money;
- pattern;
- comportamenti ricorrenti;
- condizioni favorevoli;
- condizioni sfavorevoli;
- performance per timeframe;
- performance per simbolo;
- performance per regime di mercato;
- risultati delle strategie.

Pipeline:

HISTORICAL DATA
    |
    v
HISTORICAL DATABASE
    |
    v
MARKET RESEARCH ENGINE
    |
    v
PATTERN ANALYSIS
    |
    v
MARKET REGIME ANALYSIS
    |
    v
STRATEGY TEST
    |
    v
VALIDATION
    |
    v
PAPER TRADING

============================================================
27. STRATEGY DISCOVERY
============================================================

DA SVILUPPARE.

Phoenix deve poter studiare quali combinazioni di condizioni
hanno prodotto risultati storicamente favorevoli.

NON bisogna semplicemente cercare la strategia con il profitto
piÃ¹ alto sul passato.

Devono essere utilizzati:

- backtest;
- out-of-sample test;
- walk-forward test;
- paper trading;
- controlli di robustezza.

============================================================
28. LEARNING ENGINE
============================================================

DA SVILUPPARE.

Il sistema dovrÃ  poter analizzare i risultati delle operazioni
e identificare:

- condizioni favorevoli;
- condizioni sfavorevoli;
- errori ricorrenti;
- mercati piÃ¹ adatti;
- timeframe piÃ¹ adatti;
- strategie piÃ¹ robuste.

Il Learning Engine NON deve modificare liberamente il sistema
e mandare immediatamente ordini reali.

Ogni modifica deve essere:

RICERCATA
  |
  v
TESTATA
  |
  v
VALIDATA
  |
  v
APPROVATA
  |
  v
UTILIZZATA

============================================================
29. MACHINE LEARNING
============================================================

DA SVILUPPARE PIÃ™ AVANTI.

Il Machine Learning non Ã¨ il prossimo passo.

Prima devono essere completati:

- dati;
- storico;
- database;
- backtest;
- position management;
- journal;
- paper trading;
- validazione.

Solo dopo si valuteranno:

- pattern recognition;
- regime detection;
- strategy optimization;
- machine learning.

============================================================
30. SUPERVISOR / DEVIL'S ADVOCATE
============================================================

DA SVILUPPARE.

Prima di un'operazione Phoenix deve poter avere un controllo
indipendente che cerchi motivi per NON eseguire il trade.

Esempio:

PHOENIX BRAIN:
"BUY"

SUPERVISOR:
"Quali sono i motivi per NON entrare?"

Controlli possibili:

- volatilitÃ ;
- spread;
- liquiditÃ ;
- drawdown;
- correlazioni;
- mercato laterale;
- eventi importanti;
- rischio portafoglio;
- qualitÃ  del segnale.

Obiettivo:

ridurre le decisioni deboli.

============================================================
31. MULTI-MARKET
============================================================

Phoenix deve poter confrontare:

- Forex;
- Crypto;
- Gold;
- Silver;
- altri strumenti disponibili.

Non deve necessariamente operare su tutti.

Deve scegliere le opportunitÃ  migliori in rapporto al rischio
complessivo.

============================================================
32. MODALITÃ€ OPERATIVE
============================================================

MODALITÃ€ 1:

Scanner Multi Market

MODALITÃ€ 2:

Live Trading

MODALITÃ€ 3:

Backtest

MODALITÃ€ 4:

Database Trade

MODALITÃ€ 5:

Performance Analytics

In futuro aggiungere/modificare le modalitÃ  soltanto se
necessario all'architettura definitiva.

============================================================
33. LIVELLI OPERATIVI
============================================================

LIVELLO 1:

DEMO / SIMULAZIONE

LIVELLO 2:

BACKTEST

LIVELLO 3:

PAPER TRADING

LIVELLO 4:

MT5 DEMO

LIVELLO 5:

LIVE

Il LIVE Ã¨ l'ultimo livello.

============================================================
34. STATO ATTUALE
============================================================

CORE                         COMPLETATO BASE
MARKET DATA                  COMPLETATO BASE
YAHOO FINANCE                COMPLETATO BASE
INDICATORS                   COMPLETATO
MARKET ANALYSIS              COMPLETATO BASE
SMART MONEY                  COMPLETATO BASE
PHOENIX BRAIN                COMPLETATO BASE
SIGNAL MANAGER               COMPLETATO BASE
RISK MANAGER                 COMPLETATO BASE
TRADING GUARD                COMPLETATO V1
TRADE MANAGER                COMPLETATO BASE
EXECUTION                    COMPLETATO BASE
PERFORMANCE ANALYTICS        AVANZATO
REPORTING                    COMPLETATO BASE
MARKET SCANNER               COMPLETATO BASE
BACKTEST                     PRESENTE
POSITION MANAGEMENT          INCOMPLETO
EXIT MANAGEMENT              DA COMPLETARE
TRADE JOURNAL                DA COMPLETARE
PAPER TRADING                DA SVILUPPARE
HISTORICAL RESEARCH          DA SVILUPPARE
STRATEGY DISCOVERY           DA SVILUPPARE
SUPERVISOR                   DA SVILUPPARE
LEARNING ENGINE              DA SVILUPPARE
MACHINE LEARNING             FUTURO
MT5 DEMO                     DA VALIDARE
MT5 LIVE                     FUTURO

============================================================
35. PROSSIMO OBIETTIVO UFFICIALE
============================================================

NON passare subito al Machine Learning.

NON aggiungere moduli casuali.

NON modificare moduli giÃ  funzionanti senza necessitÃ .

PROSSIMO OBIETTIVO:

FASE 2 - PAPER TRADING.

La FASE 1 - TRADE LIFECYCLE e stata completata
e validata con 48 test PASS.

Ordine successivo:

1. Paper Trading Engine
2. Portfolio / Balance Tracking
3. Trade Journal
4. Paper Trading Safety Controls
5. Paper Trading End-to-End Validation
4. Break Even
5. Trailing Stop
6. Stop Loss
7. Take Profit
8. Chiusura posizione
9. Trade Journal
10. Integrazione Database
11. Test completo

Flusso da ottenere:

SIGNAL
  |
  v
RISK
  |
  v
GUARD
  |
  v
TRADE
  |
  v
EXECUTION
  |
  v
POSITION OPEN
  |
  v
POSITION MONITOR
  |
  v
EXIT LOGIC
  |
  v
POSITION CLOSED
  |
  v
DATABASE
  |
  v
PERFORMANCE

============================================================
36. ROADMAP DEFINITIVA
============================================================

FASE 1
Trade Lifecycle
Position + Exit + Journal

FASE 2
Paper Trading

FASE 3
Historical Market Research

FASE 4
Autonomous Market Scanner

FASE 5
Autonomous Decision Engine

FASE 6
Supervisor / Devil's Advocate

FASE 7
Strategy Discovery

FASE 8
MT5 DEMO

FASE 9
Learning Engine

FASE 10
Machine Learning / Optimization

FASE 11
MT5 LIVE

============================================================
37. REGOLE DI SVILUPPO
============================================================

Il proprietario del progetto non Ã¨ un programmatore.

Le istruzioni devono quindi essere:

- passo passo;
- semplici;
- una modifica alla volta;
- indicare sempre quale file aprire;
- fornire il codice completo quando necessario;
- dire chiaramente cosa copiare;
- dire chiaramente dove incollare;
- far eseguire il test;
- controllare l'output;
- solo dopo procedere al passaggio successivo.

NON dare troppi comandi contemporaneamente.

NON saltare i test.

NON perdere i punti della roadmap.

NON creare duplicati.

NON cambiare architettura senza prima verificarne la necessitÃ .

============================================================
38. PROCEDURA STANDARD PER OGNI MODIFICA
============================================================

1. Identificare l'obiettivo.
2. Identificare il file/modulo coinvolto.
3. Controllare se esiste giÃ .
4. Modificare soltanto ciÃ² che serve.
5. Testare.
6. Eseguire:

python run.py

7. Controllare eventuali errori.
8. Eseguire:

git status

9. Se tutto Ã¨ corretto:

git add .

git commit -m "descrizione modifica"

git push origin main

10. Aggiornare questo Master State se cambia lo stato
    del progetto o il prossimo obiettivo.

============================================================
39. PRINCIPIO FONDAMENTALE
============================================================

NON RIPARTIRE DA ZERO.

NON PERDERE IL LAVORO PRECEDENTE.

NON RISCRIVERE MODULI GIÃ€ FUNZIONANTI SENZA MOTIVO.

Il progetto deve evolvere progressivamente.

Ogni nuova chat deve utilizzare questo documento come
riferimento principale.

============================================================
40. STATO DI RIFERIMENTO
============================================================

Cartella principale:

C:\ProjectPhoenixAI

Repository:

ProjectPhoenixAI

Branch:

main

Ultimo commit verificato:

6ae57df

Ultimo test verificato:

python run.py

Risultato:

Sistema avviato correttamente.

Trading Guard V1 inizializzato.

Prossimo obiettivo:

FASE 2 - PAPER TRADING

============================================================
FINE PHOENIX MASTER STATE
============================================================
============================================================
40. TRADE LIFECYCLE - CHECKPOINT 2026-08-25
============================================================

FASE 1 â€” TRADE LIFECYCLE

STATO:
VALIDATA IN AMBIENTE TEST / PAPER TRADING

VALIDAZIONE COMPLETA:

- Position Manager ............ PASS 5/5
- Position Monitor ............ PASS 3/3
- Position Controller ......... PASS 8/8
- Exit Manager ................ PASS 17/17
- Trade Builder ............... PASS 5/5
- Trade Manager ............... PASS 6/6
- Analysis Engine ............. PASS 3/3
- End-to-End Lifecycle ........ PASS 1/1

TOTALE CHECKPOINT:
48 TEST PASS
0 FAIL

CICLO POSIZIONE VALIDATO:

OPEN
  â†“
UPDATE
  â†“
BREAK EVEN 0.05%
  â†“
TAKE PROFIT
  â†“
CLOSE
  â†“
EXECUTION CLOSE REPORT

END-TO-END VALIDATO:

AnalysisEngine
  â†“
TradeManager
  â†“
TradeBuilder / Risk
  â†“
ExecutionEngine
  â†“
Paper Trading
  â†“
PositionController
  â†“
Break Even
  â†“
Take Profit
  â†“
Close
  â†“
Execution Report

CORREZIONE VALIDATA:

PositionController.close_position()
supporta ora current_price come parametro compatibile,
mantenendo exit_price e il comportamento esistente.

SICUREZZA:

- Nessun ordine MT5
- Nessun trading LIVE
- Test eseguiti in ambiente locale/Paper
- Nessuna modifica all'architettura principale

CHECKPOINT SALVATO:

Commit Git:
a65acbf - Complete Trade Lifecycle E2E validation

GitHub:
main sincronizzato con origin/main.

FASE 1 - TRADE LIFECYCLE:
COMPLETATA - 48 TEST PASS.

PROSSIMO OBIETTIVO:
FASE 2 - PAPER TRADING.

NESSUN ORDINE MT5.
NESSUN TRADING LIVE.

============================================================
FINE CHECKPOINT TRADE LIFECYCLE
============================================================


# PROJECT PHOENIX AI
# OFFICIAL CHECKPOINT - E37

Data checkpoint:
2026-08-26 21:28:03

## STATO UFFICIALE

Il progetto NON viene riavviato da zero.

Questo checkpoint conserva lo stato raggiunto dopo E37 Master Integration Audit.

## ARCHITETTURA VALIDATA

- Market Data
- Analysis Engine
- Indicators
- Market Analyzer
- Smart Money
- Phoenix Brain
- Signal Manager
- Risk Manager
- Trade Builder
- Execution Engine
- MT5 Bridge
- Position Manager
- Position Controller
- Position Monitor
- Portfolio Manager
- Trading Guard
- Paper Trading
- Backtest
- Live Trading Engine
- MT5 Position Synchronization
- Closed Trade Pipeline
- Database Pipeline

## E37 RISULTATI

FULL PROJECT COMPILE = PASS
PYTHON FILES = 278
FAILURES = 0

MT5 BRIDGE = PASS
EXECUTE = PASS
CHECK_ORDER = PASS
MODIFY POSITION = PASS
CLOSE POSITION = PASS

POSITION MANAGER = PASS
LIVE ENGINE = PASS
POSITION SYNC = PASS
PORTFOLIO = PASS
TRADING GUARD = PASS
PAPER ENGINE = PASS

## SICUREZZA

Durante gli audit E37:

ORDER_SEND = NO
REAL MODIFY = NO
REAL CLOSE = NO
NEW ORDER = NO
AUTONOMOUS EXECUTION = NO

Nessuna operazione MT5 reale Ã¨ stata eseguita durante E37.

## DEMO POSITION

Durante la fase di validazione era presente una posizione Phoenix sul conto DEMO:

Symbol = BTCUSD
Magic = 260813
Ticket = 86151265

La posizione Ã¨ stata utilizzata come riferimento per i test di sincronizzazione e lifecycle.

I test dry-run hanno confermato che la posizione rimane invariata.

## LIFECYCLE VALIDATO

Phoenix Decision
->
Risk
->
Trade Builder
->
Execution Engine
->
MT5 Bridge
->
Position
->
Position Sync
->
Position Controller
->
Position Monitor
->
Close Pipeline
->
Portfolio
->
Database
->
Trading Guard

## ULTIMO CHECKPOINT

E37 MASTER INTEGRATION AUDIT = COMPLETATO

Backup:
C:\PHOENIX_BACKUPS\E37_OFFICIAL_CHECKPOINT_20260826_212759

## PROSSIMO OBIETTIVO

Riprendere la roadmap esistente.

NON ripartire da zero.

Prima fase successiva:
E38 FINAL SYSTEM VALIDATION

E38 dovrÃ  verificare in modo coordinato:

1. project integrity
2. decision -> risk -> trade
3. execution -> MT5
4. position synchronization
5. position lifecycle
6. closed trade pipeline
7. portfolio update
8. database registration
9. trading guard
10. duplicate/reopen safety

Dopo E38:

- eventuali correzioni finali
- test finale
- consolidamento
- versione V1
- sincronizzazione GitHub
- aggiornamento definitivo del Master State

## REGOLA DI CONTINUITA'

Questo file Ã¨ il riferimento di continuitÃ  del progetto.

Non cancellare la roadmap precedente.

Non ricostruire il progetto da zero.

Non sostituire l'architettura senza una verifica preventiva.

Conservare backup, test, versioni e storico Git.

# PHOENIX E58 FINAL CONSOLIDATION

Data: 2026-08-27

## RISULTATO TEST MT5 DEMO

MODE=DEMO verificato.

Broker:
PepperstoneUK-Demo

Conto Demo:
62135893

Pipeline verificata:

Market Data
-> Analysis Engine
-> Signal Manager
-> Risk Manager
-> Trade Builder
-> MT5 Execution
-> Position Controller
-> Portfolio

Risultato:
- STRONG BUY generato
- Trade BUY BTC-USD costruito
- Ordine MT5 eseguito
- Posizione BUY aperta
- Posizione registrata nel Portfolio
- Gestione posizione avviata

## CORREZIONI E58

1. CoreSystem:
   DEMO -> _run_demo_trading_broker()

2. MT5Broker:
   aggiunto get_account_info()

3. CoreSystem:
   utilizzo del contratto pubblico get_account_info()

4. LiveTradingEngine:
   rimosso controllo errato:
   result.get("status") == "TRADE_OPENED"

   Un trade valido viene ora inoltrato all'Execution Engine.

## SICUREZZA

Il test Ã¨ stato eseguito esclusivamente su:
PepperstoneUK-Demo

Nessun conto reale utilizzato.

## STATO

MT5 Demo autonomous execution:
VERIFICATO

Checkpoint:
E58 FINAL CONSOLIDATION

NESSUN LIVE ACCOUNT TESTATO.


# E59 â€” FINAL SOFTWARE CONSOLIDATION

Data: 2026-08-27

## STATO FINALE VALIDATO

PROJECT PHOENIX AI Ã¨ arrivato alla fase di consolidamento finale.

Validato:
- Core completo
- Market Data
- Analysis Engine
- Technical Indicators
- Smart Money
- Phoenix Brain
- Signal Manager
- Risk Manager
- Trade Builder
- Paper Trading
- Position Controller
- Position Monitor
- Exit Manager
- Portfolio Manager
- Trading Guard
- Execution Engine
- MT5 Broker
- MT5 Demo routing
- MT5 Demo autonomous execution
- Database
- Performance Analytics
- Reporting
- Test suite

## TEST END-TO-END

Paper Trading:
PASS

Position Cycle:
PASS

Break Even:
PASS

Take Profit:
PASS

Position Close:
PASS

PnL:
PASS

MT5 Demo:
PASS

MT5 Demo account verified:
PepperstoneUK-Demo

MT5 Demo autonomous BUY execution:
PASS

## GIT

E58:
8a7aa8d

Repository:
main

Remote:
origin/main

## SICUREZZA

Il test MT5 Ã¨ stato eseguito esclusivamente su conto Demo.

Nessun test su conto reale eseguito.

## CHECKPOINT

E59 â€” FINAL SOFTWARE CONSOLIDATION


# ============================================================
# OFFICIAL STATE UPDATE - E76.77
# ============================================================

## CURRENT OFFICIAL CHECKPOINT

**Checkpoint:** E76.77
**Status:** PASS
**Repository:** main
**Project path:** C:\ProjectPhoenixAI

E76.77 rappresenta lo stato ufficiale corrente del progetto e SUPERA le precedenti sezioni di stato/roadmap che terminavano a E59.

### MT5 NATIVE EA

PhoenixAI_v3_21.mq5:

- Versione EA: 3.21.
- Compilazione MetaEditor: 0 errori, 0 warning.
- BUY/SELL execution: verificata.
- Risk management: verificato.
- OrderCheck: verificato e corretto.
- SL/TP: verificati.
- Break Even: verificato BUY e SELL.
- Trailing Stop: verificato BUY e SELL.
- Position management: verificato.
- Autonomous exits: verificati.

### STRATEGY TESTER

Test eseguito su:

- EURUSD
- H4
- Real ticks
- 01/01/2026 - 10/09/2026
- Initial deposit: 10,000 USD
- Leverage: 1:100

Risultati tecnici:

- 215 trading operations.
- 430 deals.
- Aperture BUY/SELL verificate.
- SL/TP verificati.
- Break Even verificato.
- Trailing Stop verificato.
- Chiusure autonome verificate.
- Chiusura a fine test correttamente distinta dalle chiusure autonome.

Il risultato economico negativo del test non costituisce un errore tecnico del motore di trading. L'ottimizzazione della performance NON viene considerata completata.

### PYTHON / DEMO PLATFORM

Risultano giÃ  verificati:

- Market Data.
- Analysis Engine.
- Technical Indicators.
- Smart Money.
- Phoenix Brain.
- Signal Manager.
- Risk Manager.
- Trade Builder.
- Paper Trading.
- Position Controller.
- Position Monitor.
- Exit Manager.
- Portfolio Manager.
- Trading Guard.
- Execution Engine.
- MT5 Broker.
- MT5 Demo routing.
- MT5 Demo autonomous execution.
- Database.
- Performance Analytics.
- Reporting.
- Active test suite.

### TEST SUITE

Ultimo stato verificato:

- 92/92 test PASS.
- 0 failed.
- PHOENIX DEMO SAFETY GATE: ACTIVE.
- Nessun ordine LIVE autorizzato nei test.

### SICUREZZA

Il progetto rimane in fase controllata DEMO/TEST.

Nessun passaggio a trading LIVE reale viene effettuato automaticamente.

### ROADMAP CORRENTE

Le principali aree ancora da completare/verificare sono:

1. Audit e correzione della semantica Multi-Timeframe H4 -> D1. CONTROLLATA E VALIDATA (E76.78-E76.79).
2. Historical Market Research.
3. Supervisor / Devil's Advocate.
4. Strategy Discovery.
5. Learning Engine.
6. Machine Learning / Optimization.
7. Prolungata validazione forward su MT5 Demo.
8. Consolidamento finale della piattaforma.
9. Preparazione controllata al LIVE.
10. Eventuale passaggio al LIVE reale solo dopo tutti i gate di sicurezza e validazione.

### STATO DI COMPLETAMENTO

La piattaforma operativa DEMO Ã¨ in fase avanzata e il ciclo tecnico nativo MT5 Ã¨ stato verificato end-to-end.

Il progetto complessivo PHOENIX AI NON Ã¨ ancora considerato concluso.

La roadmap deve continuare dal checkpoint E76.79 senza ripartire da zero e senza ripetere le attivitÃ  giÃ  validate.


# ============================================================
# OFFICIAL STATE UPDATE - E76.80
# ============================================================

## CURRENT OFFICIAL CHECKPOINT

**Checkpoint:** E76.80
**Status:** PASS
**Repository:** main
**Project path:** C:\ProjectPhoenixAI

E76.80 aggiorna lo stato ufficiale senza cancellare lo storico precedente.

### STRATEGY DISCOVERY

Strategy Discovery risulta integrata nel CoreSystem e validata.

- `Core/strategy_discovery.py` integrato.
- `Core/core_system.py` integrato con `run_strategy_discovery()`.
- Database di discovery isolato per ogni candidato tramite database `:memory:`.
- Database originale del backtest ripristinato dopo la discovery.
- Parametri originali ripristinati anche in caso di eccezione.
- Database temporanei chiusi correttamente.
- `run_backtest()` esistente mantenuto come motore reale di backtest.
- Test automatico di integrazione aggiunto.
- Test mirato Strategy Discovery: PASS.
- Test integrazione Strategy Discovery: PASS.
- Suite completa: **97/97 test PASS**.
- Nessun percorso MT5/LIVE modificato.

### GIT / CHECKPOINT

- Commit E71.6 iniziale: `d72a0e1`
- Commit consolidamento isolamento: `1db313d`
- GitHub `origin/main` sincronizzato.
- Repository locale pulito.
- Backup E71.6 conservato.
- `PHOENIX_MT5_HANDOFF.md` conservato.

### SICUREZZA

- PHOENIX DEMO SAFETY GATE: ACTIVE.
- Nessun ordine LIVE autorizzato dai test.
- Nessuna modifica LIVE/MT5 effettuata durante E76.80.

### ROADMAP

Strategy Discovery ? ora una componente integrata e validata della piattaforma.

La roadmap continua dal checkpoint E76.80 verso le aree successive gi? definite:

1. Historical Market Research.
2. Supervisor / Devil's Advocate.
3. Learning Engine.
4. Machine Learning / Optimization.
5. Prolungata validazione forward su MT5 Demo.
6. Consolidamento finale della piattaforma.
7. Preparazione controllata al LIVE.
8. Eventuale passaggio al LIVE reale solo dopo tutti i gate di sicurezza e validazione.

## END CURRENT OFFICIAL STATE - E76.80





# ============================================================
# OFFICIAL STATE UPDATE - E76.90
# ============================================================

## CURRENT OFFICIAL CHECKPOINT

**Checkpoint:** E76.90
**Status:** PASS
**Repository:** main
**Project path:** C:\ProjectPhoenixAI

### HISTORICAL MARKET RESEARCH

La fase Historical Market Research è stata sviluppata incrementalmente attraverso moduli separati e validati:

- E76.81 — preservazione del Market Regime nei trade di backtest.
- E76.82 — persistenza del Market Regime nel database storico del backtest.
- E76.83 — test del Market Scanner.
- E76.84 — `MarketResearch` Engine V1.
- E76.85 — analisi della durata dei trade e Risk/Reward.
- E76.86 — analisi oraria dei trade.
- E76.87 — preservazione del contesto storico di mercato nel trade durante il backtest.
- E76.88 — `PatternAnalysis` Engine V1.
- E76.89 — `MarketRegimeAnalysis` Engine V1.
- E76.90 — `ResearchAggregator` V1.

### RESEARCH COMPONENTS

La piattaforma dispone ora dei seguenti componenti di ricerca storica:

- Market Research — analisi generale dello storico.
- Pattern Analysis — analisi delle combinazioni Side / Reason / Regime.
- Market Regime Analysis — analisi delle performance per regime.
- Research Aggregator — aggregazione strutturata dei risultati dei motori di ricerca.

I moduli di ricerca rimangono separati dalla logica operativa di trading e non modificano il percorso LIVE/MT5.

### VALIDATION

- E76.89 validato con suite completa: **108 test PASS**.
- E76.90 validato con suite completa: **110 test PASS**.
- Nessun test fallito.
- Nessuna modifica LIVE effettuata.
- PHOENIX DEMO SAFETY GATE: ACTIVE.

### GIT / CHECKPOINT

- E76.81: `8e3213c`
- E76.82: `2e137f9`
- E76.83: `7cf8693`
- E76.84: `10e7b58`
- E76.85: `2635b0a`
- E76.86: `881a72a`
- E76.87: `e79ca06`
- E76.88: `8b58a4d`
- E76.89: `479c3b0`
- E76.90: `b533593`

**Current HEAD:** `b533593`
**GitHub origin/main:** `b533593`

### ROADMAP

Historical Market Research è ora strutturato e validato fino a E76.90.

La roadmap continua verso:

1. Supervisor / Devil's Advocate.
2. Strategy Discovery — già integrata e validata.
3. Learning Engine.
4. Machine Learning / Optimization.
5. Prolungata validazione forward su MT5 Demo.
6. Consolidamento finale della piattaforma.
7. Preparazione controllata al LIVE.
8. Eventuale passaggio al LIVE reale solo dopo tutti i gate di sicurezza e validazione.

## END CURRENT OFFICIAL STATE - E76.90


# ============================================================
# OFFICIAL STATE UPDATE - E76.107
# ============================================================

## CURRENT OFFICIAL CHECKPOINT

**Checkpoint:** E76.107
**Status:** PASS
**Repository:** main
**Project path:** C:\ProjectPhoenixAI

### SUPERVISOR / STRATEGY VALIDATION / LEARNING

La piattaforma ha proseguito l'integrazione tra Supervisor, Strategy Discovery, Strategy Validation e Learning Engine attraverso checkpoint incrementali e validati:

- E76.91 — rafforzamento del Supervisor Conflict Veto.
- E76.92 — test del Supervisor Integration Gate.
- E76.93 — `StrategyValidator` V1.
- E76.94 — Learning Engine Approval Gate.
- E76.95 — persistenza delle strategie apprese.
- E76.96 — persistenza della validazione delle strategie.
- E76.97 — cronologia del Learning Engine.
- E76.98 — esposizione delle strategie apprese.
- E76.99 — esposizione della cronologia del Learning Engine.
- E76.100 — integrazione dei componenti Learning.
- E76.101 — validazione dei risultati di Strategy Discovery.
- E76.102 — esposizione della validazione delle strategie.
- E76.103 — collegamento della validazione delle strategie al Learning Engine.
- E76.104 — integrazione della pipeline di Historical Market Research.
- E76.105 — validazione dei risultati di Strategy Discovery.
- E76.106 — apprendimento delle sole strategie validate.
- E76.107 — esposizione delle strategie apprese e della cronologia del Learning Engine tramite `CoreSystem`.

### LEARNING SAFETY

Il Learning Engine opera attraverso una sequenza controllata:

**STRATEGY → VALIDATION → APPROVAL → LEARNING**

Solo le strategie validate possono essere apprese.

Il Learning Engine non modifica autonomamente i parametri del sistema e non esegue ordini LIVE.

Le funzioni esposte da `CoreSystem` per strategie apprese e cronologia sono in sola lettura.

### VALIDATION

- E76.91 → E76.107 completati e consolidati.
- Suite completa al checkpoint E76.107: **137 test PASS**.
- Nessun test fallito.
- Nessuna modifica LIVE/MT5 effettuata.
- PHOENIX DEMO SAFETY GATE: ACTIVE.
- Nessun ordine LIVE autorizzato nei test.

### GIT / CHECKPOINT

- E76.91: `b8628af`
- E76.92: `2cc01a6`
- E76.93: `eda7906`
- E76.94: `d8e9de4`
- E76.95: `717455a`
- E76.96: `9a0500a`
- E76.97: `3aa67fd`
- E76.98: `e14c411`
- E76.99: `f27c6c6`
- E76.100: `7e348b8`
- E76.101: `5678307`
- E76.102: `4b65db1`
- E76.103: `b04a5a4`
- E76.104: `2a2e20e`
- E76.105: `cae34b2`
- E76.106: `d2e7550`
- E76.107: `14d14cf`

**Current HEAD:** `14d14cf`
**GitHub origin/main:** `14d14cf`

### ROADMAP

La piattaforma dispone ora di una pipeline integrata di ricerca storica, Strategy Discovery, validazione e apprendimento controllato.

La roadmap continua verso:

1. Consolidamento della Historical Market Research e utilizzo dei risultati nella Strategy Discovery.
2. Rafforzamento del ciclo Research → Strategy Discovery → Validation → Learning.
3. Paper Trading e validazione forward.
4. Machine Learning / Optimization.
5. Prolungata validazione forward su MT5 Demo.
6. Consolidamento finale della piattaforma.
7. Preparazione controllata al LIVE.
8. Eventuale passaggio al LIVE reale solo dopo tutti i gate di sicurezza e validazione.

## END CURRENT OFFICIAL STATE - E76.107



# ============================================================
# OFFICIAL STATE UPDATE - 2026-10-27
# ============================================================

## STATO DELLA VERIFICA

Data verifica: 2026-10-27
Repository: ProjectPhoenixAI
Percorso: C:\ProjectPhoenixAI
Branch: main

Ultimo commit verificato:
d5da7ea8765c852c27f978a8e327d3fc68252bbc

Messaggio:
PHOENIX AI - save progress and roadmap checkpoint

## TEST AUTOMATICI

Comando eseguito:
python -m pytest Tests -q

Risultato:
156 passed in 79.42s
0 test falliti.

Il risultato attesta il superamento dei test automatici presenti
nella cartella Tests. Non certifica la redditività delle strategie,
la validazione forward o la prontezza per il trading LIVE.

## STATO GIT E FILE LOCALI

Il branch main risulta allineato con origin/main per i file
tracciati al momento della verifica.

Sono presenti file locali non tracciati, comprendenti backup,
un file temporaneo e uno script PowerShell. Devono essere
conservati e verificati prima di qualsiasi eventuale consolidamento.

Backup del Master State creato e verificato:
PHOENIX_MASTER_STATE.pre_update_20261027.bak

L'hash SHA256 del backup coincide con quello del documento
originale prima dell'aggiornamento.

## SICUREZZA OPERATIVA

Il superamento della suite automatica non autorizza il trading LIVE.

Nessuna autorizzazione al trading LIVE deriva da questo checkpoint.
Le prove documentate devono essere distinte dalle verifiche
effettivamente eseguite durante questa sessione.

## ROADMAP E PROSSIMO OBIETTIVO

Roadmap storica ufficiale:
Docs/Docs/Docs/03_ROADMAP.md

Piano operativo di completamento:
Docs/ROADMAP_COMPLETION_PLAN.md

Il piano operativo dettaglia le verifiche necessarie per il completamento.
I due documenti sono complementari e la roadmap storica non viene sostituita.

La Fase 0, allineamento dello stato del progetto, è in corso.
Il Master State storico termina con E76.107; questo aggiornamento
registra le verifiche più recenti senza sostituire lo storico.

Prossimo obiettivo dopo l'allineamento documentale:
Fase 1 - definizione e approvazione del perimetro della versione 1.0.

Prima di dichiarare completata la Fase 0, occorre consolidare
in modo coerente i riferimenti allo stato corrente e alla roadmap.

## LIMITI DEL CHECKPOINT

Questo aggiornamento non dichiara completate le fasi residue
della roadmap e non modifica codice, configurazioni di trading,
parametri di rischio o autorizzazioni operative.

# END OFFICIAL STATE UPDATE - 2026-10-27

# OFFICIAL STATE UPDATE - 2026-10-29

## VERIFICHE AUTOMATICHE

Comando eseguito:
python -m pytest Tests -q

Risultato:
158 passed in 11.60s
0 test falliti.

Rispetto alla verifica precedente registrata il 2026-10-27,
sono stati aggiunti due test in Tests/test_mt5_close_ticket_safety.py:
- verifica del blocco della chiusura in MODE=DEMO;
- verifica del blocco dell'apertura in MODE=DEMO.

I test verificano che il broker simulato non registri chiamate
a order_send() nei due casi bloccati.

Queste verifiche non certificano la redditività delle strategie,
la validazione forward, la sicurezza completa dell'infrastruttura
o la prontezza per il trading LIVE.

## STATO GIT

Il branch main risultava allineato con origin/main nella verifica
precedente. In questa sessione sono state modificate localmente:
- PHOENIX_MASTER_STATE.md;
- Tests/test_mt5_close_ticket_safety.py.

Restano presenti file locali non tracciati, inclusi backup,
file temporanei e script PowerShell. Devono essere conservati
e verificati prima di qualsiasi consolidamento.

Backup del Master State creato prima di questo aggiornamento:
PHOENIX_MASTER_STATE.pre_update_20261029_192123.bak

## SICUREZZA OPERATIVA

Le verifiche di questa sessione hanno usato un broker simulato
per i due test aggiunti. Non sono stati inviati ordini MT5
durante queste verifiche.

Nessuna autorizzazione al trading LIVE deriva da questo checkpoint.
Non sono state modificate le impostazioni operative di trading.

## ROADMAP E PROSSIMO OBIETTIVO

Roadmap storica ufficiale:
Docs/Docs/Docs/03_ROADMAP.md

Piano operativo di completamento:
Docs/ROADMAP_COMPLETION_PLAN.md

La Fase 0 - allineamento dello stato del progetto - resta in corso.
Il Master State storico E76.107 e l'aggiornamento del 2026-10-27
sono preservati.

Prossimo obiettivo:
consolidare la Fase 0 e passare alla Fase 1, definendo il perimetro
della versione 1.0 Stable sulla base della roadmap esistente.
Successivamente, verificare le funzionalità mancanti e pianificare
lo sviluppo, con particolare attenzione alla dashboard professionale,
all'integrazione dei moduli e alla validazione end-to-end.

Il superamento dei test automatici non autorizza il trading LIVE.

# END OFFICIAL STATE UPDATE - 2026-10-29


============================================================
CHECKPOINT MT5 SYNC SAFETY - 31/10/2026
============================================================

Branch: fix/mt5-sync-safety-20261031
Base HEAD: 031b01d

Modifiche locali in corso (non consolidate):
- Execution/mt5_broker.py distingue errore/None da lista vuota nella lettura posizioni.
- Core/live_trading_engine.py conserva la posizione locale e sospende il ciclo se la sincronizzazione è incerta o la posizione MT5 scompare senza conferma.
- La chiusura broker viene considerata riuscita solo dopo aver verificato che il ticket esatto non sia più aperto.
- Tests/test_mt5_close_ticket_safety.py copre stato ignoto, conferma post-invio e gate esistenti.

Gate DEMO/LIVE mantenuti. Nessuna connessione a MT5, nessun ordine inviato,
nessun commit o push. File non tracciati e backup preesistenti conservati.
Test mirati finali: 15 passed (sync fail-closed, close safety, ticket resolution, DEMO safety).
py_compile e git diff --check: PASS.


============================================================
AGGIORNAMENTO VERIFICHE - 02/11/2026
============================================================

Modifiche locali non consolidate:
- Database/database_manager.py aggiunge la migrazione V8 per trade_id nullable con indice univoco e implementa has_trade(). save_trade() segnala se il record è stato inserito; l'engine salta gli aggiornamenti successivi quando il record è già presente.
- Execution/mt5_broker.py tratta le eccezioni di order_send e le letture post-invio non verificabili come chiusure non confermate.
- Tests/test_database_idempotency.py e Tests/test_mt5_close_ticket_safety.py aggiungono copertura per duplicati DB, eccezioni d'invio e lettura post-invio fallita.

Verifiche effettivamente eseguite:
- python del virtualenv .venv_dashboard: py_compile dei moduli e test aggiornati: PASS.
- Esecuzione diretta dei due controlli in Tests/test_database_idempotency.py: 2 controlli PASS.
- git diff --check: PASS.
- pytest non eseguibile: il launcher python di sistema non è accessibile e .venv_dashboard non contiene pytest. Di conseguenza, né i test mirati con pytest né la suite completa sono stati eseguiti.

Nessuna connessione a MT5 e nessun ordine inviato. MODE=DEMO e
MT5_DEMO_TRADING_ENABLED=False restano invariati. Nessun commit o push.
La suite completa e i test pytest restano da eseguire in un ambiente
con pytest disponibile.

# END AGGIORNAMENTO VERIFICHE - 02/11/2026


## INTEGRAZIONE RISULTATI PYTEST - 02/11/2026

Il runner Python di sistema è stato eseguito fuori dal sandbox dopo
che l'avvio nel sandbox era stato negato.

- Test mirati: `python -m pytest Tests/test_mt5_close_ticket_safety.py Tests/test_mt5_position_ticket_resolution.py Tests/test_database_idempotency.py Tests/test_demo_safety_gate.py -q` → **19 passed in 0.46s**.
- Suite completa: `python -m pytest Tests -q` → **167 passed in 32.75s**.

Nessun test ha aperto una connessione MT5 o inviato ordini. DEMO resta
attivo e MT5_DEMO_TRADING_ENABLED resta False. Nessun commit o push.


============================================================
AVVIO ROADMAP DI COMPLETAMENTO - 02/11/2026
============================================================

Documenti di riferimento letti:
- Docs/Docs/Docs/03_ROADMAP.md (roadmap storica ufficiale).
- Docs/ROADMAP_COMPLETION_PLAN.md (piano operativo).
- Docs/V1_SCOPE_AND_ACCEPTANCE.md (bozza di perimetro e criteri 1.0).

Stato:
- Fase 0 in consolidamento: il master state registra le verifiche correnti, ma conserva aggiornamenti storici superati; il punto di lettura corrente deve essere reso inequivocabile.
- Fase 1: bozza operativa redatta, non approvata. Restano da decidere universo/timeframe, secondo broker esterno a MT5 e soglie/metodo di valutazione economica.
- Audit read-only della Dashboard locale: mostra metriche e storico in sola lettura, ma espone una selezione LIVE; non presenta posizioni aperte o stato rischio. Il modulo ReportPDF esistente produce testo semplice, non un PDF.
- Verifica MT5 DEMO in sola lettura: server TenTrade-Server, `trade_allowed=False`; simboli e specifiche contrattuali rilevati e registrati in `Docs/V1_SCOPE_AND_ACCEPTANCE.md`.
- Il simulatore Paper e l'adapter MT5 sono presenti; un secondo broker esterno non è stato verificato.

La prima analisi è stata documentale; la successiva lettura MT5 è stata
in sola lettura e la connessione è stata chiusa. Nessun test aggiunto o
eseguito in questa attività, nessuna modifica ai file Dashboard untracked,
nessun ordine. MODE=DEMO, MT5_DEMO_TRADING_ENABLED=False e trading EA
disabilitato restano vincoli. Nessun commit o push.


## VERIFICA MT5 DEMO READ-ONLY - 02/11/2026

- Esito `MT5Broker.connect()`: connesso e verificato come conto DEMO sul server configurato `TenTrade-Server`.
- `terminal_info.trade_allowed`: `False`.
- Simboli canonici trovati: EURUSD, GBPUSD, USDJPY, XAUUSD, BTCUSD. Presenti anche varianti con suffissi broker.
- Richiesta storica minima (2 barre) disponibile per M5, M15, M30, H1, H4 e D1 sui cinque simboli canonici.
- Specifiche puntuali, volumi minimi/step e contract size registrati in `Docs/V1_SCOPE_AND_ACCEPTANCE.md`.
- Connessione chiusa regolarmente. Nessun ordine inviato; nessun saldo, login o password riportato.

I risultati attestano disponibilità osservata sul terminale DEMO in quella
sessione; non certificano profondità dello storico, esecuzione, costi,
redditività o idoneità del sizing.


============================================================
AVANZAMENTO ROADMAP - PDF E VALIDAZIONE - 02/11/2026
============================================================

- Universo approvato per il profilo iniziale 1.0: EURUSD, GBPUSD, USDJPY, XAUUSD, BTCUSD; H4 principale e D1 contesto.
- `Core/report_pdf.py` ora genera un PDF reale senza dipendenze esterne, gestisce più pagine e accetta metadati di modalità, periodo, universo e limiti; i campi mancanti sono marcati come non specificati.
- `StrategyValidator` ora rifiuta criteri incompleti, metriche mancanti/non numeriche e valori non finiti. Le soglie economiche e il protocollo OOS restano da definire prima di promuovere strategie.
- Test PDF/validazione mirati: 20 passed.
- Suite completa dopo le modifiche: 173 passed in 2.57s.
- Connessione MT5 DEMO precedente: `trade_allowed=False`, disconnessa regolarmente, nessun ordine.
- Nessun test economico o forward DEMO eseguito. `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, trading EA disabilitato. Nessun commit o push.


============================================================
AVANZAMENTO ROADMAP - DASHBOARD E REPORT - 02/11/2026
============================================================

- Suite completa dopo le modifiche: 179 passed in 3.20s.
- Test mirati dashboard/PDF: 10 passed; py_compile dei moduli coinvolti: PASS.
- Dashboard locale aggiornata preservando i file untracked: seleziona solo archivi BACKTEST/PAPER; visualizza MODE DEMO e il gate MT5; segnala che equity/ROI sono ricostruiti e non il saldo corrente; non presenta LIVE come scelta.
- Il report PDF è scaricabile dalla dashboard e include modalità, periodo, universo e stato dei limiti disponibili.
- Posizioni aperte, esposizione e rischio corrente non sono disponibili in modo completo nel journal; la dashboard li marca N/D e chiarisce che un journal vuoto non prova che il conto sia flat.
- Nessun test visuale Streamlit o PDF renderizzato è stato eseguito in questo checkpoint. Resta da chiudere l'integrazione di stato posizioni/rischio e la QA visuale.
- Nessuna connessione MT5 durante lo sviluppo dashboard, nessun ordine; modalità DEMO e gate EA invariati. Nessun commit o push.

# END AVVIO ROADMAP DI COMPLETAMENTO - 02/11/2026


============================================================
AGGIORNAMENTO GATE OOS E LEARNING - 02/11/2026
============================================================

- `Config/settings.py` lascia `STRATEGY_VALIDATION_POLICY=None`: in assenza di protocollo economico esplicitamente approvato la promozione è bloccata.
- `StrategyValidator` richiede tutti i cinque criteri, soglie coincidenti con la policy e contesto OOS/walk-forward con date ordinate, costi, slippage e baseline dichiarati.
- `CoreSystem.learn_validated_strategies()` rivalida i dati e i criteri contro la policy corrente; il flag `validation.valid` fornito dal chiamante non è considerato prova sufficiente.
- I test sono stati aggiornati per includere policy di fixture e rifiutare flag di validazione falsificati.
- Verifica statica eseguita: `.venv_dashboard\Scripts\python.exe -m compileall -q Core Config Dashboard Tests` → exit 0. `git diff --check` → exit 0 (solo avvisi Git LF/CRLF).
- In seguito è stato trovato pytest nel Python base; i test mirati e la suite senza `Tests/test_mt5_connection.py` sono stati eseguiti e i risultati correnti sono riportati nel checkpoint in fondo al documento.
- Nessuna connessione MT5 o ordine in questo aggiornamento. DEMO, `MT5_DEMO_TRADING_ENABLED=False` e EA disabilitato restano vincoli. Nessun commit o push.


## AGGIORNAMENTO RECUPERO DATABASE — 02/11/2026

- Aggiunto `Database/database_backup.py`: copia SQLite tramite online backup API, controllo `integrity_check` e pubblicazione atomica senza overwrite; restore su percorso nuovo.
- Aggiunti `Tests/test_database_backup.py` e `Docs/DATABASE_BACKUP_RECOVERY.md`. Round-trip con verifica riga ripristinata, rifiuto destinazione esistente (contenuto preservato) e sorgente corrotta non pubblicata: verifiche dirette su database temporanei PASS.
- `compileall` su Database/Tests: PASS. Il modulo backup è stato verificato con pytest nella suite corrente e con controlli diretti su database temporanei. La procedura su installazione pulita e il cutover dell’applicazione restano da verificare.


## QA DASHBOARD E HANDLE SQLITE — 02/11/2026

- `Dashboard/data_service.py` e `Dashboard/research_service.py` chiudono esplicitamente le connessioni read-only; i context manager SQLite gestivano solo transazioni e lasciavano gli handle aperti.
- `Dashboard/app.py` usa l’API Streamlit corrente `width="stretch"`.
- Aggiunti smoke test e prove di rilascio handle. Test service/dashboard: **8 passed, 1 skipped** nell’interprete di test (il test AppTest è opzionale quando Streamlit non è installato).
- Smoke AppTest eseguito nell’ambiente dashboard su database temporanei: modalità BACKTEST/PAPER, nessuna eccezione, controllo download PDF presente, file DB rinominabili dopo la lettura: PASS. Nessun server esposto e nessun DB di progetto usato.
- Suite di regressione senza `Tests/test_mt5_connection.py`: **189 passed, 1 skipped in 11.28s**. Il test escluso prova una vera connessione MT5.
- Resta da fare QA visuale con browser e prova su installazione pulita; nessuna connessione o ordine MT5.


## DOCUMENTAZIONE D’INSTALLAZIONE — 02/11/2026

- `README.md` non conteneva istruzioni; ora documenta ambienti separati core/dashboard/test, comando Streamlit, dipendenza MT5 opzionale, test con esclusione del test che si connette e procedura backup.
- Aggiunti `requirements.txt`, `requirements-dashboard.txt`, `requirements-test.txt`, `requirements-mt5.txt`, con versioni dirette osservate negli ambienti presenti. Non sono lockfile transitive.
- `pip check` nei due ambienti esistenti: PASS. Le versioni richieste sono presenti nei rispettivi ambienti. Non è stata effettuata installazione pulita né accesso a rete.
- Configurazione letta via import Python: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, `STRATEGY_VALIDATION_POLICY=None` — PASS.


## SUITE COMPLETA E BOOTSTRAP OFFLINE — 02/11/2026

- `python -m pytest -p no:cacheprovider --basetemp <temp> Tests -q`: **189 passed, 1 skipped in 29.12s**. `Tests/test_mt5_connection.py` è stato incluso: è uno script manuale sotto `if __name__ == "__main__"`; pytest non chiama `main()`. Nessuna connessione MT5 o invio ordini. Lo skip è il test AppTest opzionale nell’interprete senza Streamlit.
- Provato bootstrap pulito offline in venv temporaneo da `requirements-test.txt`: non completato perché non esistono wheel in cache per `pandas==3.0.5`. Il venv temporaneo è stato rimosso; nessuna rete usata. Installazione pulita con accesso pacchetti resta da verificare.
- README aggiornato per indicare che pytest può includere lo script manuale senza attivarlo; non eseguirlo direttamente senza autorizzazione/sessione apposita.


## MIGRAZIONE DB LEGACY E SUITE — CHECKPOINT CORRENTE

- Aggiunto test su schema V5 senza `initial_stop_loss`, `size`, `regime` o `trade_id`: le migrazioni aggiungono le colonne, conservano il record senza ID e permettono idempotenza per nuovi ID. Test Database mirati: **6 passed in 2.03s**.
- Suite completa `Tests`: **190 passed, 1 skipped in 4.91s**. Il modulo `Tests/test_mt5_connection.py` è raccolto ma non invocato da pytest grazie al main guard. Nessuna connessione o ordine.
- L’installazione pulita da rete resta non verificata; tentativo offline non è riuscito per mancanza del wheel pandas nella cache.


## PROFILO ASSET E GATE SYMBOL MT5 — CHECKPOINT 02/11/2026

- `Config/settings.py` espone il profilo MT5 approvato: EURUSD, GBPUSD, USDJPY, XAUUSD, BTCUSD.
- `Execution/mt5_broker.py` risolve alias solo se il valore finale è nell’allowlist; il fallback arbitrario è rimosso. Apertura, chiusura e query filtrate rifiutano simboli fuori profilo; un `mt5_symbol` fornito dal chiamante deve combaciare col mapping.
- `Tests/test_mt5_symbol_allowlist.py` copre i cinque contract size osservati con fixture, rounding volume al ribasso, no-round-up sotto il minimo e assenza di chiamate MT5 simulate per simboli rifiutati. Test mirati mapping/sizing/chiusure: **27 passed**; nessuna connessione reale.
- Suite completa `Tests`: **200 passed, 1 skipped in 4.93s**; nessuna connessione o ordine. Il test AppTest è skipped nell’interprete senza Streamlit.
- Il provider dati per l’intero universo (in particolare XAUUSD) resta da verificare end-to-end; la prova unit non certifica i contratti correnti del broker né prezzi/dati live.


## GATE RISCHIO PER ASSET — CHECKPOINT 02/11/2026

- Aggiunto `Tests/test_mt5_risk_gate.py`: stima via `order_calc_profit` simulata per ognuno dei cinque asset, limite rischio 1%, rifiuto di stime None/NaN/Inf e account info assente.
- Test mirati rischio/mapping/chiusure: **34 passed in 0.47s**, solo mock; nessuna connessione MT5 o ordine.
- Suite completa dopo le aggiunte: **210 passed, 1 skipped in 5.00s**. Lo skip è il test AppTest opzionale nell’interprete senza Streamlit.


## REGRESSIONE BROKER DIRETTO E SUITE — 17/11/2026

- `Core/live_trading_engine.py` ora conserva il ticket top-level quando il broker MT5 è iniettato direttamente; ticket assente o zero continua a impedire la registrazione locale della posizione.
- `Tests/test_mt5_close_ticket_safety.py`: **17 passed in 7.49s**. Suite completa nell’ambiente dashboard: **277 passed, 2 warning Pandas in 130.61s**.
- Suite completa nell’ambiente isolato creato da `requirements-test.txt` (incluso `requirements-mt5.txt`): **276 passed, 1 skipped in 14.63s**. Lo skip è il test AppTest dashboard opzionale, poiché Streamlit non è incluso in `requirements-test.txt`; dashboard smoke già verificato nell’ambiente dashboard.
- `pip check` nell’ambiente isolato: PASS. `git diff --check`: PASS, con soli avvisi Git LF/CRLF. Gate letto via import: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`.
- Test solo locali/mock: nessuna connessione MT5, nessun ordine. Nessun commit o push. Stato del broker non verificato; QA visuale e criteri economici OOS restano aperti.

## CORREZIONE TESTO FRESCHEZZA DASHBOARD — 17/11/2026

- La UI non dichiara più un aggiornamento automatico: spiega che i dati si ricaricano al refresh/rerun e che la cache dura al massimo 30 secondi. Il timestamp è etichettato come ultima chiusura registrata, non come aggiornamento del database.
- Smoke AppTest dashboard aggiornato e mirato: **1 passed, 2 warning Pandas in 21.57s**. Suite completa `Tests`: **277 passed, 2 warning Pandas in 11.77s**.
- Solo fixture/database temporanei. Nessuna connessione MT5 o ordine; gate DEMO invariato.

## EXPORT CONTESTO REPORT — 18/11/2026

- `ReportExporter.export_pdf` e `export_all` accettano ora `metadata=None` e lo inoltrano al generatore PDF; le chiamate precedenti senza metadata restano compatibili.
- Test mirati `Tests/test_report_exporter_metadata.py Tests/test_report_service.py`: **4 passed**.
- Suite completa: primo avvio **277 passed, 21 errori di setup** perché pytest non poteva scandire `%TEMP%`; riesecuzione con `--basetemp` nuovo nel workspace: **298 passed, 2 warning Pandas in 15.09s**, senza skip.
- `git diff --check`: PASS con soli avvisi di conversione LF/CRLF. Gate verificati: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, `InpEnableTrading=false`. Test locali; nessuna connessione MT5 o ordine.

## CORREZIONE SCHEMA ANALYTICS / REPORT E2E — 18/11/2026

- Il test end-to-end SQLite→PDF ha rilevato che `SELECT *` e gli indici analytics assumevano ordini di colonne differenti: i record nuovi collocano `pnl/open_time/close_time` agli indici 9/12/13, mentre le righe legacy usavano un ordine precedente. Il report poteva quindi mostrare metriche e periodo errati pur generando un PDF valido.
- `DatabaseManager.load_trades()` ora seleziona le colonne in ordine canonico esplicito, indipendente dall’ordine fisico dello schema legacy. Metriche P&L, equity e data mensile sono allineate agli indici canonici; ricerca mantiene la corrispondenza tra proiezione e nomi colonna.
- Regressioni: export PerformanceAnalytics→PDF con archivio SQLite temporaneo (P&L +15, equity 10015, drawdown 10, periodo/universo e limiti espliciti); test di proiezione su record legacy migrato. Test mirati DB/analytics/report/ricerca: **19 passed in 4.79s**.
- Suite completa `Tests`: **299 passed, 2 warning Pandas in 11.65s**, nessuno skip, con `--basetemp` nuovo nel workspace. `git diff --check`: verificato dopo la modifica. Nessuna connessione MT5 o ordine.

## SNAPSHOT PERSISTENTE POSIZIONI MT5 — 18/11/2026

- `DatabaseManager` crea tabelle dedicate agli snapshot runtime: lettura broker valida sostituisce le posizioni in transazione; errore/assenza dati marca lo stato incerto senza cancellare l’ultimo snapshot; ticket duplicati e valori non finiti vengono rifiutati. `LiveTradingEngine` persiste solo risultati `get_phoenix_positions()` del bridge Phoenix e sospende il ciclo se uno snapshot dichiarato fresco non è salvabile.
- `MT5Broker.get_position_risk()` stima in valuta conto la perdita dal prezzo corrente allo stop tramite `order_calc_profit`; valore assente/non valido resta N/D. Dopo una chiusura confermata lo snapshot diventa incerto fino alla successiva lettura broker completa.
- Dashboard legge il database runtime in sola lettura, non apre connessioni MT5, distingue stato fresco/incerto/scaduto/assente, mostra le posizioni dell’ultimo snapshot e non dichiara il conto flat quando i dati non sono freschi. Esposizione lorda resta N/D perché non è calcolata in modo confrontabile in valuta conto.
- Test mirati DB/snapshot/dashboard/broker/chiusure: **43 passed, 2 warning Pandas in 9.05s**. Suite completa: **305 passed, 2 warning Pandas in 14.97s**, senza skip. Test solo fixture/mock; nessuna verifica live MT5 e nessun ordine.
- Gate verificati: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, EA `InpEnableTrading=false`. QA browser reale e refresh da un runtime DEMO attivo restano da verificare.

## RISCONTRO MT5 READ-ONLY E SNAPSHOT — 18/11/2026

- Collegamento tramite `MT5Provider` accettato dal controllo DEMO/server. `positions_get()` ha restituito uno snapshot valido; filtrando localmente il magic Phoenix 260813 è risultata **1 posizione Phoenix aperta**. Stima residua allo stop disponibile con `order_calc_profit`.
- I soli campi della posizione necessari alla dashboard sono stati salvati in un DB temporaneo sotto `.phoenix_checkpoints/mt5_readonly_snapshot_20261118_e2e`; `load_runtime_positions()` ha restituito `status=fresh`, una posizione e rischio disponibile. Nessun ticket o dettaglio economico è stato stampato. Il DB operativo `phoenix_live.db` non è stato scritto.
- Nessun metodo di invio o chiusura ordini invocato; nessun ordine inviato. Questo prova la lettura MT5 e la pipeline DB/dashboard su snapshot puntuale, non dimostra che il LiveTradingEngine sia stato lasciato in esecuzione né la continuità futura del feed.

## AVVIO MONITOR DEMO READ-ONLY — 18/11/2026 09:25 Europe/Rome

- Dopo la verifica MT5 DEMO read-only è stato avviato `CoreSystem().run_live_trading("EURUSD")` tramite terminale esistente, con runner locale `.phoenix_checkpoints/demo_monitor_20261118_0920_retry/monitor_demo.py`, PID **5196**. Il processo è stato osservato vivo dal 09:23:30; il database runtime reale `phoenix_live.db` ha fornito alla dashboard uno snapshot `fresh` con 1 posizione Phoenix e rischio corrente disponibile. Due timestamp snapshot a 30s di distanza hanno confermato il refresh del loop.
- Configurazione riletta durante il processo: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, EA `InpEnableTrading=false`. La posizione già esistente viene monitorata; non è stato invocato l’invio ordini. Il gate disabilitato impedisce comunque apertura/chiusura via adapter.
- Nessun saldo, login, password, ticket o dettaglio economico è stato riportato. Il processo resta attivo al momento della verifica; la persistenza futura dipende da terminale/feed e processo.

## ESPOSIZIONE PER VALUTA E RIAVVIO MONITOR — 18/11/2026 09:35 Europe/Rome

- Estesa la snapshot MT5 con quantità firmate base/valuta profitto, calcolate dal bridge usando `trade_contract_size`, `currency_base`, `currency_profit`, volume e prezzo corrente. Dashboard aggrega lordo/netto per ciascuna valuta; non somma unità di valute diverse né dichiara conversione in valuta conto. Dati esposizione incompleti producono N/D.
- MT5Broker e pipeline engine/DB/dashboard verificati con mock; compatibilità del reader con lo schema runtime precedente coperta. Test mirati: **46 passed, 2 warning Pandas**; suite completa: **308 passed, 2 warning Pandas in 15.94s**, nessuno skip.
- Monitor locale riavviato per caricare la nuova versione: PID **1548**, start 09:33:41 Europe/Rome. Lo snapshot in `phoenix_live.db` è risultato `fresh`, una posizione Phoenix, rischio disponibile ed esposizione disponibile su due valute. I campi broker SL e TP erano presenti. Gate DEMO Python ed EA restano disabilitati; nessun ordine inviato.
- Il processo precedente PID 5196 è stato terminato prima di avviare il nuovo. Il monitor PID 1548 era vivo al controllo; questo non garantisce continuità futura.

## STATI VUOTO/PARZIALE DASHBOARD RUNTIME — 18/11/2026

- Aggiunta copertura per distinguere uno snapshot MT5 fresco e vuoto (posizioni 0, esposizione per valuta vuota) da stato assente/incerto; se una posizione non contiene metadati completi per il rischio o l’esposizione, quei totali restano N/D.
- Test mirati snapshot/dashboard: **17 passed, 2 warning Pandas in 10.08s**. Suite completa `Tests`: **310 passed, 2 warning Pandas in 15.71s**, senza skip.
- Solo DB temporanei/mock per i test; monitor DEMO attivo verificato separatamente, nessun ordine.

## ESPOSIZIONE STIMATA IN VALUTA CONTO — 18/11/2026

- Il bridge calcola un nozionale indicativo in valuta conto dal profitto stimato per tick MT5; il reader dashboard lo aggrega solo se tutte le posizioni hanno importi finiti e la stessa valuta. La UI lo etichetta come stima e conserva separata l’esposizione nelle unità native base/profitto.
- Un valore infinito introdotto direttamente nel DB produce esposizione N/D; il test copre il fail-closed anche per dati corrotti fuori dal percorso di scrittura validato.
- Test mirati runtime/dashboard/broker/UI: **33 passed, 3 warning Pandas in 13.12s**. Suite completa `Tests`: **314 passed, 3 warning Pandas in 17.50s**, senza skip. La UI su fixture mostra lordo/netto in USD come stima; i warning sono deprecazioni Pandas nello smoke test Streamlit.
- Verifiche esclusivamente con mock e DB temporanei in questo checkpoint; nessuna connessione MT5, nessun ordine. Gate configurati `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, EA `InpEnableTrading=false`. Un controllo locale `Get-Process -Id 1548` non ha restituito il monitor precedentemente registrato; nessuna riconnessione è stata effettuata. `pip check`, `compileall` su Dashboard/Database/Execution/Tests e `git diff --check`: PASS. Aggiunto lock di 50 distribuzioni per Windows/Python 3.14.6, confrontato con `pip freeze`; reinstallazione indipendente dal lock ancora non eseguita.
- Test DB mirati idempotenza/backup/restore: **9 passed in 3.64s**. Aggiunta regressione compatibilità che simula l’INSERT esplicito legacy e `SELECT *` dopo V8: la colonna nullable `trade_id` resta aggiunta in coda e non altera il prefisso delle 18 colonne precedenti. Questo prova il contratto SQLite essenziale, non un rollback applicativo completo.
- Gli esempi di backup/ripristino in `Docs/DATABASE_BACKUP_RECOVERY.md` ora usano `.venv_release`, il profilo creato dalle istruzioni README; nessun DB operativo è stato modificato.
- Audit metadati rilascio: `Config/settings.py` dichiara ancora `VERSION = "0.0.1"` e non risultano `pyproject.toml`/`setup.py`; non è stata dichiarata o impacchettata una release 1.0. Il bump di versione resta subordinato alla chiusura dei criteri OOS e del cutover.

## SUITE PORTABILE SENZA CREDENZIALI — 18/11/2026

- La validazione del bundle senza credenziali ha individuato che il vecchio `Tests/test_demo_safety_gate.py` eseguiva codice al momento della raccolta pytest: costruiva `ExecutionEngine(mt5_enabled=True)`, che istanziava `MT5Broker` e importava `Config/mt5_credentials.py`. In quel run il modulo è stato caricato in memoria, ma i valori non sono stati stampati; non sono stati invocati connessione o invio ordini. Questo ha contraddetto il vincolo di non accedere ai segreti.
- Correzione: il file è ora un test pytest vero e sostituisce `MT5Broker` con un oggetto finto. La suite completa è stata eseguita sia nel worktree sia nel bundle sorgente estratto senza il file credenziali: **314 passed, 3 warning Pandas** nel worktree (**17.50s**) e nel bundle (**21.56s**). Nessuna connessione MT5 né ordine.
- Bundle sorgente temporaneo: 394 file selezionati da commit, modifiche locali e nuovi sorgenti; credenziali, DB, backup e dump generati esclusi. Archivio e SHA-256 sono in `.phoenix_checkpoints/20261118_release_bundle_secretsafe/`. Il bundle serve per la verifica portabile, non è una release firmata.

## PROBE ROLLBACK DATABASE V8 — 18/11/2026

- Su DB sintetico temporaneo, `DatabaseManager` esatto da `git show HEAD` ha aperto lo schema corrente V8, letto il record preesistente e inserito un nuovo trade con writer esplicito storico (`trade_id=NULL`). Il manager corrente ha poi riaperto il file, riconosciuto l’ID originale e riportato `integrity_check=ok`.
- La compatibilità DatabaseManager pre/post migrazione è PASS; non equivale al cutover/rollback completo di Core, dashboard, processi e archivi reali. Evidenza riproducibile (sorgente baseline, DB sintetico e risultati) in `.phoenix_checkpoints/20261118_legacy_manager_rollback_probe/`.

## STAGING DASHBOARD DAL BUNDLE — 18/11/2026

- Avviata la dashboard estratta dal bundle senza credenziali, con archivi BACKTEST/PAPER sintetici nella staging. HTTP locale su `127.0.0.1:18776`: **200**. Nessun DB operativo letto o modificato.
- Due prove CLI con watcher predefinito e `--server.fileWatcherType none` hanno risposto HTTP 200; Ctrl+C ha chiuso il listener ma il processo Python è rimasto vivo oltre il timeout ed è stato terminato esplicitamente dal test harness. La causa del mancato exit del wrapper CLI non è determinata.
- Prova di lifecycle controllata con Streamlit 1.66.1: il bundle staging ha restituito HTTP 200; il bootstrap ha invocato `Server.stop()` sullo stesso server, stampato `Stopping...` e terminato con exit code 0 dopo lo shutdown runtime. Controllo finale: porte di test chiuse e nessun processo Python residuo. Arresto interno PASS; propagazione Ctrl+C dal wrapper PowerShell resta non verificata.

## RUNBOOK RILASCIO — 19/11/2026

- Aggiunto `Docs/RELEASE_DEPLOYMENT_ROLLBACK.md` con procedura Windows per staging, preflight, backup su percorso nuovo, checklist di cutover e rollback. Sono dichiarati non eseguiti il bootstrap indipendente dal lock, il cutover e il rollback end-to-end.
- Collegato il runbook ai criteri di accettazione. In questo aggiornamento documentale non sono stati eseguiti test applicativi o collegamenti a MT5; `git diff --check` è stato eseguito e non ha segnalato errori (restano avvisi Git di conversione LF/CRLF su file locali preesistenti).

## LOCK IN VENV INDIPENDENTE — 19/11/2026

- Creato `.venv_lock_independent_20261119` con Python 3.14.6 e installato `requirements-test-lock-win-py314.txt` da PyPI. `pip check`: PASS. Confronto ordinato `pip freeze`/lock: corrispondenza esatta di tutte le 50 distribuzioni.
- Suite completa nel venv indipendente: **314 passed, 3 warning Pandas in 28.44s**. Comando: `python.exe -m pytest Tests -q -p no:cacheprovider --basetemp .pytest-lock-independent-20261119`. I warning sono deprecazioni Pandas nello smoke test Streamlit.
- Non è stata effettuata alcuna connessione MT5 né inviato alcun ordine. Restano da verificare arresto CLI nel wrapper target e cutover/rollback applicativo end-to-end; il protocollo OOS necessita approvazione esplicita prima della configurazione.

## PROVA MT5 DEMO E SIZING BROKER-AWARE — 19/11/2026

- Prova iniziale in DEMO: Phoenix ha scelto USDJPY BUY, ma il sizing espresso in unità base è stato convertito direttamente in lotti e rifiutato sotto il minimo. Nessun ordine è stato inviato in quel tentativo.
- Correzione `Execution/mt5_broker.py`: il volume MT5 ora deriva da `order_calc_profit` per un lotto tra prezzo eseguibile corrente e stop, applica `MAX_RISK` in valuta conto, arrotonda sempre verso il basso e rifiuta stime incerte, stop incoerenti o lotto minimo oltre budget. La verifica finale usa lo stesso prezzo corrente.
- Test mirati sizing/allowlist: **32 passed in 0.38s**. Suite completa dopo la correzione: **322 passed, 3 warning Pandas in 20.34s**. Venv `.venv_lock_independent_20261119`; i warning restano nello smoke Streamlit.
- Seconda prova su richiesta esplicita: terminale e conto DEMO `TenTrade-Server` verificati; Phoenix ha scelto USDJPY BUY. MT5 ha confermato **0,54 lotti a 159,376**; perdita stimata allo stop **104,48** contro limite **104,71 (1%)**. Il ciclo successivo ha riportato `Gestione posizione USDJPY`. Nessun login o saldo è stato riportato.
- Il gate Python `True` era solo una variabile in memoria nel processo DEMO autorizzato. Dopo la prova quel processo è stato fermato e riavviato con il gate predefinito `False`; il log conferma la sincronizzazione della posizione USDJPY nel monitor, senza invio di altri ordini. `Config/settings.py` resta `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`; default EA `InpEnableTrading=false`. Nessun commit/push. Il risultato non è una prova di redditività.

## PERSISTENZA LEARNING VERSIONATA — 19/11/2026

- `LearningEngine` registra eventi append-only `LEARNED`, `REJECTED` e `ROLLED_BACK` nel DB operativo soltanto quando esiste una policy OOS esplicita. Ogni evento conserva la versione schema, la strategia e validazione serializzate, lo snapshot integrale della policy e il fingerprint SHA-256.
- Al riavvio le strategie attive vengono restaurate solo se il fingerprint e lo snapshot policy corrispondono alla policy corrente. Eventi con policy modificata, payload alterato, versione sconosciuta o dati non finiti non vengono riattivati. Rollback/reset aggiunge eventi di revoca invece di cancellare la cronologia.
- `STRATEGY_VALIDATION_POLICY=None` resta il default: la persistenza non viene attivata da `CoreSystem`, nessuna strategia viene promossa e nessuna migrazione viene applicata al DB dell’utente in questo checkpoint.
- Test mirati learning/integrazione Core: **19 passed in 17.57s**. Suite completa dopo snapshot policy e migrazione compatibile del nuovo store: **330 passed, 3 warning Pandas in 53.44s**. Coperti riavvio, policy diversa, revoca, payload alterato, schema store precedente e flusso Core end-to-end, tutto su DB temporanei.
- Il monitor DEMO read-only resta attivo con gate configurato `False`; questa modifica non ha aperto connessioni né inviato ordini. `pip check`, compilazione e `git diff --check` da rieseguire nel controllo finale.


## REGISTRO STRATEGY DISCOVERY — 19/11/2026

- Le run completate vengono salvate come snapshot JSON finiti e immutabili nel DB BACKTEST; ogni risultato porta un run ID. I metodi Core consentono restore e rollback persistente tramite evento append-only. Il caricamento standard esclude le run revocate; la cronologia resta consultabile esplicitamente.
- I risultati non promuovono strategie né cambiano parametri operativi. La policy OOS resta None; il salvataggio viene invocato solo dopo il completamento della ricerca. Test d’integrazione usano DB temporanei.
- Test mirati Discovery/persistenza/validazione/learning: **35 passed in 21.87s**. Suite completa: **335 passed, 3 warning Pandas in 82.64s** nel venv indipendente Python 3.14.6; warning nello smoke Streamlit.
- compileall, pip check e git diff --check in verifica finale; gate config verificati DEMO, trading Python disabilitato, EA disabilitato. Nessuna connessione MT5 o ordine in questa fase.


## LIFECYCLE LAUNCHER DASHBOARD — 19/11/2026

- Aggiunto `run_dashboard.py`: launcher sulla versione Streamlit fissata nel lock, bind loopback predefinito, shutdown affidato ai gestori SIGINT/SIGBREAK del bootstrap.
- Staging isolato con archivi sintetici: HTTP 200, CTRL+BREAK, messaggio `Stopping...`, exit code 0; il test controlla che il processo termini. Test mirati launcher e AppTest: **3 passed, 3 warning Pandas**.
- Suite completa dopo la modifica: **336 passed, 3 warning Pandas in 64.52s**. Resta da verificare Ctrl+C dall’host PowerShell, oltre a cutover e rollback applicativo end-to-end.


- Verifica Ctrl+C da sessione PowerShell/PTTY: dopo HTTP 200 il listener è rimasto attivo; il processo temporaneo del launcher è stato arrestato esplicitamente e il successivo controllo HTTP ha restituito connessione chiusa. L’arresto CTRL+BREAK del test dedicato resta PASS, ma la propagazione Ctrl+C dall’host non è dimostrata.


## VERIFICA LINK EXPORT PDF — 19/11/2026

- Lo smoke AppTest verifica ora etichetta e URL mock di st.download_button, incluso suffisso .pdf. Test dashboard mirati: **2 passed, 3 warning Pandas in 5.80s**; suite completa: **336 passed, 3 warning Pandas in 60.51s**.
- Il click e il salvataggio in un browser reale non sono dimostrati da AppTest e restano aperti.


## DOWNLOAD PDF E IMPORT PATH LAUNCHER — 19/11/2026

- Il browser ha rivelato ModuleNotFoundError: Config avviando il launcher da cwd temporanea. run_dashboard.py ora inserisce la root progetto nel percorso import prima del bootstrap.
- Verifica browser su staging: dashboard fixture renderizzata con runtime DEMO/gate disabilitato; download completato come phoenix_backtest_report.pdf.
- Test mirati launcher + smoke: 4 passed, 3 warning Pandas in 19.77s. Suite completa: 337 passed, 3 warning Pandas in 64.11s. Il server staging è stato arrestato.
- Ctrl+C dall’host PTY resta non verificato; CTRL+BREAK diretto nel test dedicato termina correttamente.


- Il messaggio di avvio di run_dashboard.py e README/runbook indicano ora CTRL+BREAK come comando di arresto Windows verificato. CTRL+C dai PTY Codex resta non inoltrato e non è il comando documentato.


## FLUSSO RECOVERY STAGING — 19/11/2026

- Test recovery integra backup SQLite, restore nella directory candidata, integrity check, launcher da cwd isolata, HTTP 200, CTRL+BREAK e exit 0.
- Test mirati recovery + launcher: 4 passed in 9.81s. Suite completa dopo il test: 338 passed, 3 warning Pandas in 69.22s.
- Flusso staging-only; rollback del servizio precedente e cutover host target restano aperti poiché l’ambiente deploy non è definito.

## Verifica MT5 DEMO read-only — 19/11/2026

- Collegamento tramite `MT5Provider` al terminale esistente riuscito; il controllo del provider ha validato conto DEMO sul server configurato `TenTrade-Server`. Configurazione runtime letta: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`. Nessuna credenziale, login o saldo è stato stampato.
- Il tick EURUSD è stato letto tramite `get_price`. La lettura H4 a 3 mesi ha restituito 540 barre valide per USDJPY (ultima barra 19/11/2026 10:00 UTC). Per EURUSD, GBPUSD, XAUUSD e BTCUSD il provider ha rifiutato lo storico perché il tick usato per la verifica era arretrato di circa 14 ore; nessun dato è stato accettato per quei simboli.
- Connessione chiusa dal provider. Nessun ordine o chiusura invocati. Il gate resta chiuso; non è stato avviato il motore automatico perché 4 dei 5 simboli dell'universo non superano il controllo di freschezza e non è possibile verificare la selezione autonoma multi-asset con il feed corrente.

## Selezione autonoma MT5 DEMO in sola lettura — 19/11/2026

- Eseguita `CoreSystem.select_best_market()` senza costruire `CoreSystem` completo: scanner e `AnalysisEngine` reali, `MT5Provider` collegato alla sessione DEMO verificata e solo lettura. Il saldo usato per l'analisi di ranking era un valore fixture di 10.000, non il saldo del conto; le size stampate dall'analisi non sono state usate per ordini e non costituiscono sizing validato.
- I cinque simboli dell'allowlist hanno prodotto decisioni. Classifica: USDJPY `STRONG BUY` (score 100), BTCUSD `SELL` (30), GBPUSD `SELL` (28), EURUSD `SELL` (20), XAUUSD `STRONG SELL` (15). Lo scanner ha scelto autonomamente USDJPY.
- `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`; il test non ha chiamato il motore live né metodi di esecuzione, e il provider è stato disconnesso nel `finally`. Nessun ordine o chiusura. Questa prova verifica la selezione, non l'esecuzione, la sicurezza del sizing basato sui dati del conto o la redditività.

## Test di selezione e gate MT5 — 19/11/2026

- Eseguiti i test esistenti sui percorsi terminale MT5 già aperto, selezione autonoma, gate di rischio e sicurezza DEMO: `Tests/test_mt5_existing_terminal.py Tests/test_mt5_risk_gate.py Tests/test_demo_safety_gate.py` → **32 passed in 1.93s**.
- La selezione reale read-only documentata sopra ha scelto USDJPY; i test mock verificano il routing e il rifiuto quando i gate non autorizzano l'esecuzione. Queste prove non inviano ordini.

## Controllo processo DEMO — 19/11/2026

- Ispezione processi per nome (senza leggere argomenti di comando): nessun processo `python`/`pythonw` attivo; il terminale MT5 `terminal64` resta aperto. Configurazione corrente verificata: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, EA `InpEnableTrading=false`. Nessun ciclo Phoenix automatico risulta in esecuzione al momento del controllo.

## Blocco live adapter con gate chiuso — 19/11/2026

- Invocato `MT5Broker.execute()` su trade fittizio USDJPY con `MODE=DEMO` e `MT5_DEMO_TRADING_ENABLED=False`. L'adapter ha restituito `executed=False`, `reason=PHOENIX DEMO SAFETY GATE` prima della connessione e prima di `order_send`. Test eseguito senza leggere credenziali e senza connettersi al terminale; nessun ordine.

## Suite completa finale dopo ripresa — 19/11/2026

- Suite completa rieseguita sul checkout corrente: `338 passed, 3 warnings in 107.18s`, nessun test saltato. I tre warning sono deprecazioni Pandas nello smoke Streamlit. Il run include i test di dashboard, restore, selezione MT5 e gate; non effettua connessioni MT5 né ordini.

## Regressione gate chiuso — riesecuzione 19/11/2026

- Aggiunto `test_mt5_broker_gate_closed_rejects_before_any_mt5_call`: con `MODE=DEMO` e gate `False`, `execute()` deve restituire `PHOENIX DEMO SAFETY GATE` senza consultare alcuna API MT5. Test mirati rischio/chiusure/gate: **41 passed in 0.59s**.
- Suite completa aggiornata: **339 passed, 3 warning in 62.64s**, nessuno skip; warning Pandas nello smoke Streamlit.
- Gate persistenti invariati: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, EA `InpEnableTrading=false`. Nessuna connessione MT5 o ordine durante i test.

## Ciclo automatico DEMO a gate chiuso — 19/11/2026

- Eseguito `CoreSystem.run_live_trading()` contro la sessione MT5 DEMO esistente, senza passare un simbolo: broker ha verificato il conto/server, scanner ha scelto autonomamente il mercato e `LiveTradingEngine` ha completato un ciclo fino all'intervallo di arresto controllato.
- Il test ha usato database SQLite nuovi in una directory temporanea, chiusi prima della pulizia. `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`; EA default `InpEnableTrading=false`. Nessun gate è stato aperto e nessuna chiamata `order_send` è stata autorizzata. Questo prova avvio, selezione e un ciclo di monitoraggio; non prova esecuzione né redditività.

## Prova DEMO a due cicli — 19/11/2026

- Rieseguito il percorso `CoreSystem.run_live_trading()` senza simbolo esplicito. La sessione DEMO/server è stata verificata, la selezione del mercato è stata autonoma e il `LiveTradingEngine` è rimasto attivo per due cicli fino allo stop di prova.
- I database live/backtest erano file SQLite temporanei nuovi e sono stati chiusi prima della pulizia. `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, EA default `InpEnableTrading=false`. Nessun gate aperto; il percorso ordini Python resta bloccato. La prova copre due iterazioni del motore, non l'esecuzione di operazioni.

## Suite completa di ripresa — riesecuzione 19/11/2026

- Checkout corrente: `pytest Tests -q -p no:cacheprovider --basetemp .pytest-resume-final-20261119` → **339 passed, 3 warnings in 56.37s**, nessuno skip.
- `compileall`, `pip check` e `git diff --check`: PASS. I warning sono deprecazioni Pandas nello smoke Streamlit; Git emette solo avvisi di conversione LF/CRLF.
- Gate confermati `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, EA default `InpEnableTrading=false`.

## Stato processi dopo suite — 19/11/2026

- Controllo processi per nome dopo la suite: `python`/`pythonw` **0**, `streamlit` **0**. Nessun monitor Phoenix né dashboard di staging rimasto in esecuzione.
- Configurazione riletta: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, EA default `InpEnableTrading=false`.

## Bundle candidato isolato e suite — 19/11/2026

- Il test staging ora copia in `tmp_path/candidate` i soli pacchetti applicativi necessari, esclude `mt5_credentials.py` e relativi backup (il template `.example.py` resta consentito), ripristina il DB sintetico e avvia il launcher della copia, non quello del checkout. Il server risponde HTTP 200 e termina con CTRL+BREAK/exit 0.
- Mirati restore/launcher: **4 passed in 9.01s**. Suite completa dopo il nuovo isolamento: **339 passed, 3 warning in 62.64s**, nessuno skip.
- Il candidato usa l’interprete/venv di test già installato; non è una prova di installazione dipendenze da rete né cutover/rollback target.

## Integrazione Economic Model V1 nel Backtest — 20/11/2026

- Aggiunto `Core/backtest_economic_adapter.py`: traduce un trade chiuso del Core in input espliciti per `EconomicModelV1`; non deduce unità, base prezzo, condizioni, costi o conversioni. Senza provider di evidenze il risultato è `NOT_VALIDATED` e `net_pnl=None`.
- `CoreSystem.run_backtest()` registra la valutazione separatamente dal record storico. L’integrazione non intercetta `BacktestEngine.add_trade()` usato anche dal percorso live e non modifica i componenti operativi/Portfolio. `trade["pnl"]` e saldo Portfolio mantengono il comportamento storico; le nuove chiavi economiche restano separate e il campo `net_profit` non viene promosso.
- `BacktestEngine` costruisce un ledger economico per trade e un aggregato in valuta conto solo con copertura completa, valuta coerente e risultati validati. Evidenze incomplete, costi assenti o provider non valido mantengono `NOT_VALIDATED`, importi incompleti `None` e costi non dichiarati applicati.
- Test mirati Economic Model/Backtest/Core: **29 passed in 2.41s**. Suite sicura `Tests`, con esclusione esplicita di `Tests/test_mt5_connection.py` e `Tests/test_demo_safety_gate.py`: **389 passed, 3 warning in 60.73s**, nessuno skip. I warning sono deprecazioni Pandas nello smoke Streamlit. Un’asserzione di test bundle basata sulla precedente stringa letterale di stato è stata allineata al nuovo stato dinamico; suite finale passata.
- `compileall` mirato e `git diff --check`: PASS; Git segnala solo conversioni LF/CRLF. Gate verificati: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, `STRATEGY_VALIDATION_POLICY=None`, EA `InpEnableTrading=false`. Non è stata usata MT5 né inviato alcun ordine.
- Le evidenze del test completo sono sintetiche e non rappresentano TenTrade. Il backtest normale resta `NOT_VALIDATED`; il modello non è collegato a MT5, Portfolio o policy OOS/promozione. Conversioni/costi storici verificati e protocollo OOS approvato restano aperti.

## Economic Evidence Store V1 — 20/11/2026

- Aggiunti `Database/economic_evidence_store.py` e `Tests/test_economic_evidence_store.py`. Lo store SQLite richiede un percorso esplicito e rifiuta database con tabelle diverse da quelle dedicate, senza migrare o alterare lo schema operativo.
- Ogni osservazione conserva simboli canonico/broker, tipo, valore decimale o codice, unità ammessa, valuta/direzione FX, fonte e riferimento/hash non segreto, timestamp UTC di acquisizione, validità, scope, stato di verifica, versione schema e hash record. `CURRENT_SNAPSHOT` e `HISTORICAL` sono distinti; lo stato predefinito è `UNVERIFIED`. Solo record `HISTORICAL_VERIFIED` sono restituiti dalla ricerca di evidenze storiche, senza selezionare automaticamente tra conflitti.
- Chiavi uniche sull’hash normalizzato rifiutano duplicati esatti; le revisioni restano append-only. Trigger SQLite bloccano UPDATE/DELETE e `INSERT OR REPLACE`. Le etichette rifiutano forme riconoscibili di credenziali/dati account e lo schema non ha campi login/password/token/account number. Il record può produrre il contratto `Evidence` di EconomicModelV1, ma lo store non assembla termini/costi e non è collegato a Backtest.
- Test mirati store + EconomicModel + integrazione Backtest: **44 passed in 12.45s**. Suite sicura `Tests`, con esclusione esplicita di `Tests/test_mt5_connection.py` e `Tests/test_demo_safety_gate.py`: **407 passed, 3 warning in 83.00s**, nessuno skip; warning Pandas nello smoke Streamlit. `compileall` e `git diff --check`: PASS; restano avvisi Git LF/CRLF.
- Gate riletti: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, `STRATEGY_VALIDATION_POLICY=None`, EA `InpEnableTrading=false`. Nessuna connessione MT5 o ordine. Nessun dato reale TenTrade è stato importato o verificato; il flag di verifica resta una dichiarazione esplicita del revisore, non una firma/autenticazione dello store.

## Economic Evidence Verification Protocol V1 — 20/11/2026

- Implementato `Core/economic_evidence_verifier.py`, validatore offline/read-only e rapporto esplicativo. Controlla schema e hash del record, completezza della fonte/riferimento, simbolo, unità, valuta, intervallo UTC, scope, stato store e checklist attestata dal chiamante; separa `FORMALLY_CHECKED` da `HISTORICAL_APPROVED` e mantiene sempre `model_eligible=False`.
- Il rapporto distingue record non verificati, check incompleti/falliti, fonte non autenticabile, flag verified non supportato, approvazione, rifiuto/revoca, duplicati, conflitti, snapshot correnti, scadenza e copertura del periodo target. Non promuove né modifica righe SQLite, non risolve conflitti e non alimenta Backtest/EconomicModel.
- Aggiunti `Tests/test_economic_evidence_verifier.py` e `Docs/ECONOMIC_EVIDENCE_VERIFICATION_PROTOCOL_V1.md`. `Database/economic_evidence_store.py` espone solo helper di schema/unità/hash riusati dal validatore; nessuna migrazione dello schema.
- Verifiche effettive: mirati verifier/store/model **56 passed in 22.16s**; suite sicura **421 passed, 3 warning in 121.84s**, con esclusione esplicita di `Tests/test_mt5_connection.py` e `Tests/test_demo_safety_gate.py`; `compileall` mirato e `git diff --check` PASS. I tre warning sono deprecazioni Pandas nello smoke Streamlit; Git ha segnalato avvisi LF/CRLF.
- Gate letti: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, `STRATEGY_VALIDATION_POLICY=None`, EA `InpEnableTrading=false`. Nessuna connessione MT5, nessun ordine, commit o push.
- Limiti: attestazioni e autenticità dipendono da revisione umana esterna; hash non prova l'emittente. Reject/revoke e report non hanno ancora un journal persistente controllato. Nessuna evidenza reale TenTrade è stata verificata. Prima di collegare l'archivio al modello servono fonti e approvazioni documentate e un audit trail durevole.

- Riesecuzione finale dopo la guardia su hash malformati: mirati **56 passed in 20.12s**; suite sicura **421 passed, 3 warning in 85.14s**. Questi conteggi sostituiscono i tempi della prima esecuzione riportata sopra; le esclusioni restano identiche.

## Economic Evidence Audit Journal V1 — 20/11/2026

- Creato `Database/economic_evidence_audit_journal.py`, journal SQLite separato con schema versione 1, tabelle dedicate per snapshot dei rapporti e sequenza eventi. L’apertura rifiuta DB con tabelle estranee, schema non atteso o protezioni append-only mancanti.
- `record_report()` salva JSON canonico e SHA-256; `append_event()` registra ID/hash evidenza e rapporto, stato formale, decisione REVIEW/APPROVE/REJECT/REVOKE, identificativo revisore e riferimento non segreti, data UTC, motivazione, protocollo e hash decisione/evento. Riferimenti assenti o incoerenti, duplicati e timestamp retrodatati sono rifiutati. APPROVE richiede un rapporto `FORMALLY_CHECKED`; sequenze di decisioni incoerenti sono segnalate da `audit_evidence()`.
- Trigger bloccano UPDATE/DELETE ordinari; gli eventi hanno hash concatenati per evidenza e `verify_integrity()` ricontrolla report, decisioni e collegamenti. Questa protezione non rende SQLite immutabile contro un amministratore del filesystem/database, che può rimuovere trigger o riscrivere dati/hash. L’identificativo revisore non autentica una persona.
- Aggiunti `Tests/test_economic_evidence_audit_journal.py` e `Docs/ECONOMIC_EVIDENCE_AUDIT_JOURNAL_V1.md`; aggiornato il protocollo di verifica. Il journal non modifica Evidence Store, non attribuisce `HISTORICAL_VERIFIED`, non abilita `model_eligible` e non è collegato a Backtest/trading.
- Verifiche effettive: mirati journal/verifier/store/model **70 passed in 32.80s**; suite sicura **435 passed, 3 warning in 90.58s**, esclusi esplicitamente `Tests/test_mt5_connection.py` e `Tests/test_demo_safety_gate.py`; `compileall` e `git diff --check` PASS. Warning Pandas nello smoke Streamlit; avvisi Git LF/CRLF.
- Gate letti: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, `STRATEGY_VALIDATION_POLICY=None`, EA `InpEnableTrading=false`. Nessuna connessione MT5, ordine, commit o push.
- Nessun documento TenTrade, revisore reale o approvazione reale è stato inserito o autenticato. Prossimo passo: valutare uno storage WORM/firma/autenticazione esterna se serve garanzia oltre i controlli locali, poi gestire acquisizione documentale controllata; integrazione economica resta bloccata.

### MT5 Safety Fix Phase 1 - 20/11/2026

- La sincronizzazione di una posizione Phoenix gia aperta confronta il `mt5_ticket` locale con l'unica posizione Phoenix osservata. Ticket mancanti, non interi/non positivi o divergenti sospendono il ciclo prima di persistere lo snapshot; una risposta con piu posizioni resta ambigua e non sovrascrive ne persiste lo stato quando esiste gia una posizione locale. Il conflitto e registrato nel log.
- Prima di costruire la richiesta di chiusura, il broker richiede un ticket positivo intero, una lista posizioni valida con ticket positivi univoci, corrispondenza esatta del ticket, simbolo e magic, tipo esclusivamente BUY/SELL e volume/prezzo numerici, finiti e positivi. Valori mancanti o non validi bloccano `order_send`. La verifica post-invio rifiuta risposte incomplete o ambigue.
- Test offline/mock mirati su chiusure, sincronizzazione e idempotenza DB: **53 passed in 3.59s**. Suite `Tests` sicura, esclusi esplicitamente `Tests/test_mt5_connection.py` e `Tests/test_demo_safety_gate.py`: **468 passed, 3 warning Pandas in 90.71s**. `compileall` mirato e `git diff --check`: PASS; restano avvisi Git LF/CRLF.
- Gate verificati: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, `STRATEGY_VALIDATION_POLICY=None`, EA `InpEnableTrading=false`. Tutte le verifiche sono mock/offline: nessuna connessione MT5 e nessun ordine.
- Questo fix non completa la sincronizzazione MT5. Restano aperti: riconciliazione del PnL realizzato, stato di chiusura pendente, recupero dopo riavvio, idempotenza end-to-end tra DB e memoria e sicurezza del ramo `MT5 EXTERNAL CLOSE`.

### MT5 Safety Fix Phase 2 - 20/11/2026

- Sequenza precedente: `PositionController.close_position()` restituiva il trade e azzerava subito la posizione; solo dopo `LiveTradingEngine` interrogava il broker, salvava il trade e aggiornava backtest, saldo, guard e portfolio. Un rifiuto/errore DB poteva quindi lasciare Phoenix senza la posizione da riconciliare.
- Nel percorso Live il controller mantiene ora la posizione con stato `CLOSE_PENDING`. Gli stati in memoria distinguono `CLOSE_REQUESTED`, `CLOSE_REQUEST_IN_FLIGHT`, `CLOSE_UNCERTAIN`, `CLOSE_CONFIRMED_UNACCOUNTED`, `CLOSE_ACCOUNTING_UNCERTAIN` e `CLOSE_ACCOUNTED` (ultimo evento, posizione rilasciata). Backtest/Paper mantengono la retention disabilitata per compatibilita.
- Un esito broker nullo/incompleto, eccezione o esito non positivo rende la chiusura incerta: non viene ritentata, non viene salvato un trade e non cambiano saldo/guard; la posizione pending blocca update e nuove aperture. Un esito positivo passa a confermata/non contabilizzata. Eccezione DB o `save_trade() is not True` conserva lo stato pending e impedisce aggiornamenti in memoria. La posizione viene rilasciata solo dopo il completamento delle attuali operazioni DB/backtest/portfolio/guard; un errore parziale resta in `CLOSE_ACCOUNTING_UNCERTAIN` senza retry.
- Test mirati di chiusura, controller, multi-market e idempotenza DB: **75 passed in 3.90s**. Suite `Tests` sicura, esclusi `Tests/test_mt5_connection.py` e `Tests/test_demo_safety_gate.py`: **476 passed, 3 warning Pandas in 108.32s**. `compileall` e `git diff --check`: PASS; restano avvisi Git LF/CRLF.
- `CLOSE_ACCOUNTED` indica che il salvataggio e i passaggi legacy in memoria sono terminati; non verifica che il PnL sia realizzato. La fase non riconcilia deal, PnL, commissioni o finanziamento. Non modifica EconomicModelV1.
- Il ciclo pending e `last_close_state` sono solo in memoria. Un riavvio ricrea il controller senza recuperarli; non e fornita garanzia durevole e non e stata introdotta migrazione DB. Restano aperti atomicita DB/memoria, recupero dopo riavvio e ramo `MT5 EXTERNAL CLOSE`.
- Gate verificati: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, `STRATEGY_VALIDATION_POLICY=None`, EA `InpEnableTrading=false`. Test esclusivamente offline/mock; nessuna connessione MT5 e nessun ordine.

## MT5 Durable Reconciliation V9 — Step 1 repository isolato — 21/11/2026

- Creati `Database/mt5_close_journal.py` e `Tests/test_mt5_close_journal.py`. Il repository crea solo le quattro tabelle V9 (`mt5_close_workflows`, `mt5_close_events`, `mt5_close_deals`, `accounting_events`) su un percorso esplicito temporaneo fuori dal repository o su una connessione SQLite in memoria/temporanea. Rifiuta i nomi DB operativi Phoenix, tabelle non riconosciute, schemi V9 parziali o incompatibili e versioni SQLite incoerenti. Non è istanziato da CoreSystem né importato dal percorso Live.
- La migrazione è additiva e ripetibile, preserva la fixture V8 senza modificare colonne o righe `trades`, usa foreign key, indici/chiavi univoche e transazioni SQLite. Eventi, deal ed eventi contabili hanno trigger contro UPDATE/DELETE/REPLACE applicativi. Le identità sono distinte; `close_id` è derivato da scope UUID sintetico, server e `position_identifier`. I deal vincolano anche l’identificatore posizione alla workflow.
- Decimali canonici, timestamp UTC, payload allowlisted e duplicati identici/divergenti sono validati. Eventi/deal/accounting inseriti da questa API sono marcati `SYNTHETIC_UNVERIFIED`; il repository non promuove PnL, non finalizza trade Live e non implementa provisioning reale dello scope, `position_identifier` operativo, invio MT5, recovery o accounting operativo.
- Test mirati: **32 passed**. Suite offline `Tests`, con esclusione esplicita di `Tests/test_mt5_connection.py` e `Tests/test_demo_safety_gate.py`: **508 passed, 3 warning Pandas in 103.35s**, nessuno skip. Il test `test_mt5_existing_terminal.py` usa un bridge interamente mockato. `compileall` sui due file V9 e `git diff --check`: PASS; restano avvisi Git LF/CRLF su file preesistenti.
- Gate verificati: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, `STRATEGY_VALIDATION_POLICY=None`, EA `InpEnableTrading=false`. Tutte le verifiche sono offline; nessuna credenziale o DB operativo è stato letto, nessuna connessione/ordine MT5.
- I trigger SQLite proteggono dalle normali mutazioni applicative, non da un amministratore del DB/filesystem. Nessuna garanzia V9 è collegata al motore Live; i limiti della Safety Phase 2 restano aperti.

## MT5 Opening Reconciliation V10.4.3 — 23/11/2026

- Creato Core/mt5_opening_reconciliation.py: valutatore offline di osservazioni sintetiche relative agli intenti di apertura MT5.
- Creato Tests/test_mt5_opening_reconciliation.py con 12 test di sicurezza superati.
- Verificati intenti mancanti, stati non validi, account/server/magic discordanti, identita incomplete o ambigue e identificativi MT5 divergenti.
- Una corrispondenza completa restituisce SYNTHETIC_MATCH, non una conferma autenticata del broker.
- broker_verified=False e release_authorized=False: nessuno sblocco automatico degli intenti.
- Regressione offline aggregata: 101 passed in 32.59s.
- Compilazione Python PASS. Controllo isolamento da funzioni MT5 operative PASS.
- Nessuna connessione MT5, nessun ordine e nessuna modifica all'archivio degli intenti.
- Non implementati: acquisizione autenticata dello storico broker, riconciliazione autorevole e procedura sicura di rilascio delle prenotazioni.
- Il componente non e collegato al percorso operativo Live. Le protezioni esistenti rimangono invariate.


## MT5 Opening Reconciliation V10.4.4 — 23/11/2026

- Correlazione offline tra intento recuperato, binding dell'archivio, snapshot della posizione e fill sintetici. Il confronto richiede un riferimento registrato all'ordine o al deal e verifica la copertura temporale e il volume dei fill.
- Una risposta persa senza riferimenti sufficienti, uno snapshot vuoto, una history incompleta o identificativi discordanti mantengono il blocco. Il replay deduplica i deal identici e blocca i duplicati in conflitto.
- Verifica offline completata: 44 test dedicati e 161 test di regressione, per un totale di 205 superati e 0 falliti. Verificata la conservazione dell'intento, del saldo e dei contatori della TradingGuard.
- Le fixture sintetiche consentono al massimo SYNTHETIC_MATCH. Tutti gli esiti mantengono broker_verified=False e release_authorized=False. Restano aperti l'acquisizione autenticata della history broker e il rilascio sicuro della prenotazione.

## MT5 Opening Evidence Contract V10.4.5 — 23/11/2026

- Creato Core/mt5_opening_evidence_contract.py.
- Creato Tests/test_mt5_opening_evidence_contract.py.
- Implementata la classificazione delle evidenze sintetiche ed esterne non autenticate.
- Implementata assess_combined_opening_evidence(), che combina gli esiti dei controlli di sessione, attestazione e storico.
- Le evidenze esterne non autenticate vengono bloccate.
- Sessioni, attestazioni e storici non coerenti vengono bloccati.
- Anche con tutti i controlli sintetici positivi, broker_verified=False e release_authorized=False.
- Nessuna autenticazione broker, nessuna connessione MT5, nessun ordine e nessun rilascio automatico delle prenotazioni.
- Test dedicati: 22 passed.
- Regressione MT5 mirata: 135 passed.
- Regressione generale offline: 1007 passed, 0 failed, 0 skipped, in 521.91s.
- Esclusi esplicitamente Tests/test_mt5_connection.py e Tests/test_demo_safety_gate.py.
- Sintassi Python verificata: PASS.
- LIVE e DEMO trading disabilitati.
- Restano da implementare acquisizione autenticata delle evidenze broker, riconciliazione autorevole e rilascio sicuro delle prenotazioni.
- Modulo non collegato al percorso operativo Live.

---

## CHECKPOINT V10.4.6 — MT5 Broker Provenance Contract
Data: 23/11/2026

### Obiettivo
Definizione e verifica offline dei requisiti dichiarati di provenienza delle evidenze broker MT5, mantenendo il blocco operativo in assenza di autenticazione autorevole.

### Implementazione
- Creato Core/mt5_broker_provenance_contract.py.
- Creato Tests/test_mt5_broker_provenance_contract.py.
- Introdotti BrokerProvenanceEvidence, BrokerProvenanceAssessment e ProvenanceStatus.
- Implementata assess_broker_provenance().
- Controllati presenza e tipo dei campi dichiarati relativi a fonte, account, server, sessione, digest e riferimento univoco.
- Introdotto controllo strutturale del timestamp UTC.
- Distinti BLOCKED e REQUIREMENTS_DECLARED.

### Sicurezza
- REQUIREMENTS_DECLARED non equivale ad autenticazione broker.
- broker_verified=False in tutti i risultati.
- release_authorized=False in tutti i risultati.
- Nessuna connessione MT5.
- Nessun ordine o rilascio operativo.
- LIVE e DEMO trading disabilitati.
- Nessuna modifica ai moduli MT5 precedenti.

### Test
- Sintassi Python: PASS.
- Test dedicati V10.4.6: 33 passed.
- Regressione MT5 offline: 681 passed, 359 deselected.
- Regressione generale offline: 1040 passed.
- Esclusi Tests/test_mt5_connection.py e Tests/test_demo_safety_gate.py.

### Git
- Branch: fix/mt5-sync-safety-20261031
- Commit tecnico: 43593d8
- Commit documentale precedente: 8a38c29
- Push remoto V10.4.6 non confermato.

### Limitazioni
- Nessuna autenticazione crittografica del broker.
- Nessuna verifica indipendente dell'origine dei dati.
- Nessuna verifica della freschezza rispetto a un riferimento temporale autorevole.
- Nessuna protezione completa contro replay.
- Nessuna autorizzazione per trading o contabilizzazione reale.

### Prossima fase
Definire il successivo checkpoint secondo la roadmap ufficiale, completando progressivamente i requisiti di autenticità, integrità, binding e anti-replay, senza abilitare l'operatività reale.

---

## CHECKPOINT V10.4.7 — Broker Authentication Requirements
Data: 23/11/2026

### Implementazione
- Creato Core/mt5_broker_authentication_requirements.py.
- Creato Tests/test_mt5_broker_authentication_requirements.py.
- Definiti AuthenticationRequirements, AuthenticationAssessment e AuthenticationStatus.
- Implementata assess_authentication_requirements().
- Valutati sei requisiti dichiarati: fonte autorevole, identità verificabile, integrità autenticata, binding di sessione, freschezza e policy anti-replay.
- Distinti BLOCKED, REQUIREMENTS_INCOMPLETE e REQUIREMENTS_DECLARED.

### Verifiche
- Test dedicati V10.4.7: 16 passed.
- Regressione V10.4.6 + V10.4.7: 49 passed.
- Sintassi Python: PASS.
- git diff --check: nessun errore mostrato; avvisi LF/CRLF su file preesistenti.
- Regressione generale offline non ancora eseguita.

### Sicurezza
- I requisiti booleani sono dichiarazioni, non prove di autenticazione.
- broker_verified=False e release_authorized=False in tutti gli esiti.
- Nessuna fonte broker reale autenticata.
- Nessuna connessione MT5, nessun ordine e nessuna integrazione nel percorso Live.
- LIVE e DEMO trading rimangono disabilitati.
- Nessuna modifica ai moduli V10.4.6 o ai backup.

### Limitazioni e prossima fase
- Identificare una fonte broker autorevole e un meccanismo di verifica indipendente.
- Progettare verifica crittografica, binding e controlli temporali.
- Definire un registro anti-replay persistente e affidabile.
- Eseguire la regressione offline sicura, escludendo i due test MT5 vietati.
- Mantenere separata ogni eventuale autorizzazione operativa.

---

## CHECKPOINT FTMO NEWS & SESSION GUARD V1
Data: 24/11/2026
Stato: OFFLINE PASS

### Implementazione
- Creato Core/ftmo_news_session_guard.py.
- Creato Tests/test_ftmo_news_session_guard.py.
- Introdotti RestrictedNewsEvent e RestrictionAssessment.
- Implementata assess_news_restriction().
- Implementata assess_session_restriction().
- Distinte le fasi Challenge, Verification e Account.
- Controllo finestra news di 2 minuti prima e dopo.
- Controllo degli strumenti interessati dalle news.
- Controllo della copertura temporale del calendario.
- Blocco in presenza di calendario non verificato.
- Controllo delle interruzioni di mercato superiori a 2 ore.
- Introdotto buffer preventivo prima della chiusura.
- Controllo degli orari e dei dati non validi.

### Validazione
- FTMO News & Session Guard: 26 passed.
- FTMO 2-Step Risk: 49 passed.
- Test mirati complessivi: 75 passed in 23.72s.
- Regressione generale offline: 1188 passed.
- Zero failed, zero errors, 3 warnings.
- Durata regressione: 567.19s.
- Sintassi Python: PASS.
- git diff --check: exit code 0.
- Prima regressione invalidata dalla directory temporanea
  interna al progetto e da ulteriori timeout.
- Regressione ripetuta con directory temporanea esterna:
  PASS completo senza modificare le protezioni.
- Esclusi Tests/test_mt5_connection.py e
  Tests/test_demo_safety_gate.py.

### Sicurezza
- MODE = DEMO.
- MT5_DEMO_TRADING_ENABLED = False.
- InpEnableTrading = false nel sorgente EA.
- MAX_RISK = 1.0.
- MAX_DAILY_LOSS_PERCENT = 3.0.
- MAX_CONSECUTIVE_LOSSES = 4.
- release_authorized=False in tutti gli esiti.
- Nessuna autorizzazione operativa.
- Nessuna integrazione nel percorso Live.
- Nessuna modifica alle protezioni MT5.
- I flag di verifica sono dichiarazioni, non autenticazione.

### Git
- Branch: fix/mt5-sync-safety-20261031.
- HEAD verificato: 38d9eac.
- Nuovi file FTMO non ancora tracciati.
- Staging vuoto prima dell'aggiornamento documentale.
- Nessun commit e nessun push effettuato.

### Limitazioni e prossime fasi
- Verificare e mantenere aggiornate le regole ufficiali FTMO.
- Acquisire calendario economico da fonte autorevole.
- Autenticare calendario e orari delle sessioni.
- Validare freschezza, completezza e mapping dei simboli.
- Implementare controllo delle pratiche di gap trading.
- Completare gestione preventiva delle posizioni aperte.
- Gestire il rischio di esecuzione SL/TP durante le news.
- Integrare FTMO Risk e News Guard nel Trading Guard.
- Mantenere separati i limiti interni e quelli FTMO.
- Eseguire test integrati prima di qualsiasi autorizzazione.
- Proseguire il percorso MT5 Broker Authentication.
- LIVE e DEMO automatico devono rimanere disabilitati.
- La conformita FTMO operativa completa non e ancora validata.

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

### Current checkpoint
V10.4.8-L.8 completed.
Documentation consolidation in progress.
Final regression, backup and authorized local commit pending.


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

Status: OFFLINE TARGETED VALIDATION PASS.
Development checkpoint only. Final release not authorized.

### Repository

- Primary workspace: C:\ProjectPhoenixAI
- Branch: fix/mt5-sync-safety-20261031
- Base HEAD: 50f14fb
- Previous final checkpoint: V10.4.8
- Previous full regression: 1492 passed
- Current targeted consolidation: 398 passed
- Current full regression: NOT EXECUTED
- No commit or push authorized.

### Completed development

- FTMO 2-Step loss assessment composed with Trading Guard.
- FTMO news and session restriction assessment.
- Projected loss and equity headroom checks.
- Internal daily loss and consecutive loss checks.
- Immutable account-scoped risk state.
- Decimal-based deterministic closed-trade accounting.
- Persistent SQLite V3 risk state archive.
- Atomic and idempotent closed-trade registration.
- Atomic and idempotent daily rollover registration.
- Mixed accounting history reconstruction.
- Append-only state and event protection.
- Detection of missing, orphaned and inconsistent events.
- Account, server and currency isolation.
- Concurrent replay and transaction rollback protection.
- Europe/Prague midnight reconciliation.
- Daylight saving time transition validation.
- Consecutive losses preserved across daily rollover.
- Break-even events conservatively preserve loss counters.
- Direct state updates after initialization forbidden.

### Modified production files

- Core/trading_guard.py
- Core/trading_guard_accounting.py
- Core/trading_guard_rollover.py
- Core/trading_guard_state.py
- Database/trading_guard_state_store.py

### New test files

- Tests/test_trading_guard_accounting.py
- Tests/test_trading_guard_close_events.py
- Tests/test_trading_guard_ftmo.py
- Tests/test_trading_guard_rollover.py
- Tests/test_trading_guard_rollover_store.py
- Tests/test_trading_guard_state.py
- Tests/test_trading_guard_state_store.py

### Safety configuration

- MODE = DEMO
- MT5_DEMO_TRADING_ENABLED = False
- EA InpEnableTrading = false
- MAX_RISK = 1.0
- MAX_DAILY_LOSS_PERCENT = 3.0
- MAX_CONSECUTIVE_LOSSES = 4
- STOP_LOSS_ATR = 1.5
- STRATEGY_VALIDATION_POLICY = None
- broker_verified = False
- release_authorized = False
- LIVE and automatic DEMO trading remain disabled.

### Verified intermediate backup

Archive:

C:\PhoenixAI_SafeBackups\V10.4.9_B37_20261125_182316_043\PHOENIX_V10.4.9_B37.zip

SHA256:

8C85A073D397B69D669010A76AA26D54426A150405C8566F40748EAE99B07FB1

- All 12 checkpoint files verified against source SHA256.
- Extracted manifest verified.
- Backup contains 12 source/test files and one manifest.
- This is not a complete repository or operational database backup.
- No complete operational restore has been validated.

### Remaining limitations

- FTMO Paper Trading integration is not implemented.
- New persistent guard is not integrated into operational execution.
- Broker authority and evidence authenticity remain unverified.
- Independent archive continuity and trusted time remain unresolved.
- Complete archive rollback cannot be detected by local consistency alone.
- Exact replay returns historical resulting state, not current state.
- Current state must be obtained through load_latest().
- Equal-timestamp accounting events require explicit reconciliation.
- Cash adjustments require a separate reconciliation contract.
- SQLite V1/V2 automatic migration is not supported.
- MAX_RISK per-trade enforcement on verified monetary loss remains open.
- Internal and persistent day-start balance consistency remains open.
- News restrictions across evaluation phases require explicit policy.
- Historical credential revocation and Git push safety remain unresolved.
- Full regression and final checkpoint are pending.

### Next development step

Resume at B.40 after documentation checkpoint verification.

Inspect the Paper Trading engine, risk profile, history replay,
execution accounting and existing FTMO integration boundaries.

Integrate the validated FTMO guard and persistent risk state
into the offline Paper Trading path without enabling MT5 trading.

Do not restart development or duplicate completed modules.
Do not treat synthetic evidence as operational authorization.
Do not close unresolved roadmap gates.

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

### Repository

- Workspace: C:/ProjectPhoenixAI
- Branch: fix/mt5-sync-safety-20261031
- Base HEAD: 50f14fb
- Development checkpoint only.
- No commit or push performed.

### Completed offline development

- Verified monetary stop-loss risk contract.
- Internal per-trade risk cap.
- Persistent day-start balance consistency.
- Phoenix news policy: 15 minutes before and after.
- FTMO paper risk assessment integration.
- Monetary close assessment.
- Persistent FTMO risk state integration.
- Daily rollover reconciliation.
- Unique paper position identity.
- SQLite V4 persistent paper lifecycle.
- Atomic opening and closing accounting.
- Duplicate accounting protection.
- Persistent account and position recovery.
- SQLite V5 dynamic protection history.
- Stop-loss and take-profit assessment.
- Persistent break-even and trailing protection.
- Monetary profit, loss and break-even settlement.
- Portfolio balance reconciliation.
- Paper Decision Bridge persistent interfaces.
- Account identity isolation.
- Legacy execution path guards.

### Validation evidence

- Monetary risk contract: 34 passed.
- Paper monetary sizing: 20 passed.
- FTMO news and session policy: 153 passed.
- Paper FTMO integration: 25 passed.
- Monetary close assessment: 35 passed.
- Initial persistent FTMO assessment: 21 passed.
- Persistent rollover: 20 passed.
- Paper position identity: 14 passed.
- Latest targeted regression E.6.3: 169 passed.
- Bridge interface tests E.6.5: 16 passed.
- Latest two separate suites: 185 passed.
- Full offline regression: NOT EXECUTED.

Earlier targeted suites may overlap later regression coverage.
Counts must not be interpreted as unique cumulative tests.

### Roadmap assessment

Remaining V10.4.9 work items: 13.

- Completed offline: 5.
- Advanced, pending final integration validation: 4.
- Remaining consolidation and release preparation: 4.

This is a task count, not a project completion percentage.

### Verified intermediate backup

C:/PhoenixAI_SafeBackups/V10.4.9_E65_20261130_131313_544

- Files verified: 538.
- SHA256 integrity: PASS.
- Source modifications during backup: NONE.
- Operational database restore: NOT VALIDATED.
- Complete credential audit: NOT COMPLETED.

### Remaining limitations

- Bridge tests use mocked engine dependencies.
- End-to-end persistent Bridge validation remains pending.
- Autonomous offline decision cycle integration remains pending.
- Authoritative monetary and broker evidence remains unresolved.
- Trusted time and independent archive continuity remain unresolved.
- Operational FTMO compliance is not certified.
- Full offline regression remains pending.
- Operational database restore and rollback remain pending.
- Credential revocation and secure GitHub push remain pending.

### Next development checkpoint

E.6.6 - End-to-end persistent Paper Decision Bridge validation.

Resume only after documentation consolidation and verified backup.

Preserve the official roadmap and existing architecture.
Do not duplicate completed modules.
Keep institutional, quantitative, predictive and Binance
development within the unified Phoenix AI architecture.

### Safety

- MT5 connection: NOT AUTHORIZED.
- LIVE trading: NOT AUTHORIZED.
- Automatic DEMO trading: NOT AUTHORIZED.
- RELEASE AUTHORIZED: FALSE.

- Git commit: pending explicit authorization.
- Git push: blocked pending credential safety verification.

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

### Current authoritative checkpoint

Supersedes the pending validation status in checkpoint E.6.5.

- Persistent Paper Trading lifecycle V4/V5 validated offline.
- Monetary settlement and atomic accounting validated.
- BUY/SELL, break-even, trailing stop and restart recovery validated.
- Persistent Bridge lifecycle and rollover validated.
- Full offline regression completed.
- Final backup and local Git checkpoint remain pending.

### Remaining operational gates

- Autonomous offline decision cycle integration.
- Authoritative broker and monetary evidence.
- Trusted time and independent archive continuity.
- Accounting precision and operational reconciliation limitations.
- Operational FTMO compliance and preventive position management.
- Historical costs, strategy robustness and OOS validation policy.
- Operational database restore and release rollback.
- Credential revocation and secure GitHub push.
- Remaining V1 acceptance requirements.

Next: verified final backup and authorized local Git checkpoint.
Preserve the official roadmap and unified Phoenix AI architecture.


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

## V10.5 - CHECKPOINT F.5.7.B / F.5.8 / G.1 FINAL / G.2 - 2026-12-01

- F.5.7.B: positive synthetic integrated isolated walk-forward coverage
  added for three evaluation windows, capital carry-forward, economic
  validation and research-only authorization flags.
- F.5.8: IPC timeouts and cleanup hardened. Active IPC threads are retained
  and reported; timed-out analysis instances are not reusable. A process
  surviving kill remains referenced and is reported instead of being closed
  or discarded.
- F.5.8 targeted suite: 19 passed in 10.73 seconds.
- G.1 FINAL command:
  `python -m pytest -q Tests --ignore=Tests/test_mt5_connection.py --ignore=Tests/test_demo_safety_gate.py`
- G.1 FINAL result: 2306 passed, 0 failed, 0 skipped, 0 pytest warnings;
  pytest duration 620.61 seconds; EXIT_CODE=0.
- Full output report:
  `C:\PhoenixAI_SafeBackups\V105_G1_FINAL_20261201_203741.txt`
- G.1 HEAD unchanged:
  `5a17d7566ce42caea7c931e55867ca35d95aea1e`.
- Source SHA256:
  - `Core/isolated_research_analysis.py`:
    `F4D51B797215BF6EC9EBFA97D2F0F7CBBC58B9CF3AF5E16797552DC470C34696`
  - `Tests/test_isolated_research_analysis.py`:
    `3068D2C1AD5F3D47F037DE0A91E6646BC7375DB8B1FB026E48E2D1C41A859A9C`
- Static safety gates remain fail-closed: MODE=DEMO,
  MT5_DEMO_TRADING_ENABLED=False, STRATEGY_VALIDATION_POLICY=None;
  execution and promotion authorization remain FALSE.
- The MT5 connection and demo safety-gate test modules were excluded as
  specified. No MT5 connection or trading activation occurred.

### IPC limitations

- Python cannot forcibly terminate a thread blocked in an IPC/native call.
  Such a daemon thread remains registered and retained until the call returns;
  cleanup reports it and retains the connection. The analysis instance stays
  unusable while cleanup is unresolved.
- A process still alive after terminate/kill is reported and retained for
  retry/escalation. The survivor path was validated with a simulated process,
  not an unkillable operating-system process.
- These offline tests do not establish definitive scientific validity,
  production readiness or trading authorization.

### Remaining roadmap work

- Indicator/ATR-period bindings for the isolated AnalysisEngine are validated
  in the G.2 progress note below. Remaining parameter work includes controls
  not consumed by that path, including risk multipliers; these remain rejected.
- Same-UTC-day daily risk continuity between Walk-forward windows is
  implemented and targeted-validated in the G.2 progress note below.
- Overnight mark-to-market equity is supported when UTC-day Open prices and
  time-valid EconomicModel inputs exist; missing inputs fail closed.
- Exact intratrade drawdown remains unvalidated without ordered intrabar
  data. Realistic execution assumptions and authoritative historical
  monetary evidence remain open.
- Approve OOS policy and economic acceptance criteria; verify Learning Engine
  integration and promotion controls.
- Complete operational MT5/FTMO, persistent paper-cycle, dashboard/risk,
  recovery/rollback and credential/GitHub-push work.
- The specified full offline regression is complete; the two excluded test
  modules and operational validations remain separate work.
- This checkpoint supersedes the earlier pending-regression status; prior
  roadmap history is retained.
- RELEASE AUTHORIZED: FALSE.

### G.2 parameter-binding progress (2026-12-01)

- Confirmed and corrected the AnalysisEngine indicator gap: IndicatorManager
  now reads and passes the 11 supported EMA/SMA/RSI/MACD/ATR/ADX/Bollinger
  settings dynamically. The existing operational defaults were not changed.
- All 11 Phoenix weights are exercised through the isolated Brain. Targeted
  tests also verify indicator output changes, parent-process settings remain
  unchanged, and the ATR output is consumed by RiskManager.
- Targeted test command:
  `python -m pytest -q Tests\test_isolated_research_analysis.py Tests\test_strategy_research_worker.py`
  Result: 66 passed in 32.50 seconds; EXIT_CODE=0.
- Brain-only evaluation rejects indicator parameters. EMA_PERIOD,
  STOP_LOSS_ATR, TAKE_PROFIT_ATR and MAX_RISK remain unsupported/rejected;
  RiskManager stop/target multipliers remain unchanged at 1x/2x ATR.
- Daily risk continuity was not included in this parameter-binding run; see
  the subsequent targeted result below. No general regression, MT5 access,
  trading activation, or scientific validation was performed. Execution,
  promotion and release remain FALSE.

### G.2 daily risk continuity (2026-12-01)

- Walk-forward passes the day-start balance between evaluation windows on the
  same UTC date; a UTC-day change starts a new baseline from that day's
  evaluated balance. The carry-forward context is included in each window
  report and checked by aggregation.
- A synthetic integration test spends nearly all of the daily loss budget in
  one window and verifies the next same-day window rejects a minimum-size
  position. The test also verifies balances and UTC-day context remain aligned.
- Targeted command: `python -B -m pytest -q Tests/test_backtest_quantitative_cycle.py Tests/test_isolated_research_analysis.py Tests/test_strategy_discovery_safety.py Tests/test_strategy_evaluation_protocol.py Tests/test_strategy_research_worker.py`.
- Result: 160 passed, 0 failed, 0 skipped, no pytest warnings; pytest
  duration 45.12 seconds, wall duration 53.534 seconds; EXIT_CODE=0.
  Full output: `C:\PhoenixAI_SafeBackups\V105_G2_BINDING_RISK_TESTS_20261201_225540.txt`.
- The same run validates the 22 supported research parameters through
  discovery, frozen strategies and isolated Walk-forward, including
  combination checks and unchanged defaults. Unsupported controls and
  operational risk multipliers remain unchanged/rejected.
- Synthetic offline validation only. The overnight equity path and the
  intratrade drawdown limitation are documented below. Authoritative
  historical evidence and other roadmap work remain open. Execution,
  promotion and release remain FALSE.

### G.2 overnight equity and drawdown (2026-12-01)

- BacktestEngine now carries an open position across a UTC-day boundary only
  when the next candle supplies an Open price and EconomicModel validates the
  mark with time-valid instrument, cost and conversion inputs. The daily
  risk baseline starts from that marked equity; missing inputs produce
  NOT_VALIDATED.
- Marked equity is tracked at entry, bar close, trade close and UTC-day Open.
  StrategyValidator reconciles realized balances to the closed-trade ledger
  and recomputes peak equity and observed drawdown.
- A bar touching both stop and target is rejected as
  `INTRABAR_EXIT_ORDER_AMBIGUOUS`; no sequence or fill is fabricated.
- Exact intratrade drawdown remains NOT_VALIDATED because OHLC does not show
  intrabar event order. Current peak/drawdown values cover observed bar-close
  and UTC-day-Open marks only, not the full intratrade path.
- Targeted command: `python -B -m pytest -q C:\ProjectPhoenixAI\Tests\test_backtest_quantitative_cycle.py C:\ProjectPhoenixAI\Tests\test_isolated_research_analysis.py C:\ProjectPhoenixAI\Tests\test_strategy_discovery_safety.py C:\ProjectPhoenixAI\Tests\test_strategy_evaluation_protocol.py C:\ProjectPhoenixAI\Tests\test_strategy_research_worker.py`.
- Result: 164 passed, 0 failed, 0 skipped, no pytest warnings; pytest
  duration 41.39 seconds, wall duration 46.343735 seconds; EXIT_CODE=0.
  Raw-capture report:
  `C:\PhoenixAI_SafeBackups\V105_G2_OVERNIGHT_POSTREFINEMENT_TESTS_20261201_233133.txt`.
- Synthetic offline tests only; no full regression, MT5 or trading.
  Authoritative historical evidence and other roadmap work remain open.
  Execution, promotion and release remain FALSE.

### G.2 historical execution and monetary authority (2026-12-01)

- Checkpoint preserved: the preceding overnight suite reported 164 passed;
  that suite was not rerun in this phase. Overnight equity used explicitly
  synthetic fixtures and exact intratrade drawdown remains NOT_VALIDATED.
- BacktestEngine now validates available OHLC values and applies an explicit
  gap-fill rule: stop gaps use the observed bar Open; target gaps use the
  target limit. Missing Open while a position is active fails closed.
  Simultaneous intrabar stop/target touches remain NOT_VALIDATED.
- Walk-forward aggregation now joins each window's chronological equity
  observations and retains the prior window's equity peak when computing
  observed drawdown. It reports closed-trade drawdown separately.
- EconomicModel already rejects absent/unverified time-valid cost and
  instrument evidence, stale/missing direct FX conversions, and missing
  spread, slippage, commission or financing observations. It does not infer
  inverse or cross-currency rates.
- No authenticated historical price/cost source or source-authority verifier
  is configured. Caller-supplied `Evidence.verified` is an assertion, not
  proof of source authenticity. Results therefore carry
  `AUTHENTICATED_HISTORICAL_SOURCE_NOT_CONFIGURED`; the operational gate is
  BLOCKED. Synthetic tests validate software behavior only.
- Targeted validation: 107 passed, 0 failed, 0 skipped; pytest 3.79 seconds,
  wall 5.029154 seconds; EXIT_CODE=0. Captured report:
  `C:\PhoenixAI_SafeBackups\V105_G2_HISTORICAL_TARGETED_TESTS_20261201_234859.txt`.
- An earlier run exposed one stale assertion (realized-only drawdown 0 versus
  observed equity drawdown 4): 105 passed, 1 failed, EXIT_CODE=1. The
  assertion was corrected and the complete targeted set rerun. Failed-run
  report/raw streams:
  `C:\PhoenixAI_SafeBackups\V105_G2_HISTORICAL_TARGETED_TESTS_20261201_234611.txt`
  `C:\PhoenixAI_SafeBackups\V105_G2_HISTORICAL_TARGETED_TESTS_20261201_234611.stdout.bin`
  `C:\PhoenixAI_SafeBackups\V105_G2_HISTORICAL_TARGETED_TESTS_20261201_234611.stderr.bin`.
  No full regression,
  MT5 or trading; intratrade drawdown and authoritative evidence remain open.
  Execution, promotion and release remain FALSE.

### G.2 evidence binding completion (2026-12-02)

- Completed the evidence-binding correction from the 01/12/2026 checkpoint.
  The audit journal accepts valid UUID evidence identifiers and rejects
  malformed or potentially sensitive identifiers. Complete offline review
  bindings remain review-only and cannot authorize a model.
- Binding status remains offline-only: `model_eligible=False`,
  `operational_gate=BLOCKED`, and no authenticated source authority is
  configured. Synthetic fixtures remain synthetic evidence, not market
  evidence or trading authorization.
- Five-file targeted suite: 75 passed, 0 failed, 0 skipped, 0 pytest warnings;
  wall duration 87.00 seconds; EXIT_CODE=0. The final report and original
  stdout/stderr streams are preserved under
  `C:\PhoenixAI_SafeBackups\V105_G2_EVIDENCE_BINDING_TARGETED_20261202_000947.txt`
  and the matching `.stdout.bin` / `.stderr.bin` files.
- An initial run exposed a UUID-validation defect: 73 passed, 2 failed,
  EXIT_CODE=1. The failing evidence binding paths were corrected; the failed
  report and original streams remain preserved under
  `C:\PhoenixAI_SafeBackups\V105_G2_EVIDENCE_BINDING_TARGETED_20261202_000840.txt`
  and the matching raw stream files.
- No general regression, MT5 connection, trading activation, promotion or
  release authorization was performed. Next checkpoint: OOS policy and
  economic acceptance criteria, followed by Learning Engine integration.
- RELEASE AUTHORIZED: FALSE.

### G.2 morning revalidation and OOS policy proposal (2026-12-02)

- The previous 75-pass report is retained as historical evidence only; it is
  not the result of the morning rerun. Two morning runs failed (74 passed,
  1 failed each). The failures exposed an unreachable provenance comparison
  in `BacktestEconomicAdapter` and nondeterministic rejection of valid UUIDs
  whose numeric groups matched the sensitive-identifier pattern.
- Corrected evidence-to-record provenance matching and made the dedicated
  UUID validator accept syntactically valid UUIDs independent of numeric
  content. Added a deterministic audit-journal regression test for an
  all-numeric UUID group. The five requested test modules then passed:
  76 passed, 0 failed, 0 skipped; pytest 46.24 seconds; wall 47.321833
  seconds; EXIT_CODE=0. All modified-file SHA-256 values were unchanged
  during the final run.
- Final report, original stdout/stderr and source hashes:
  `C:\PhoenixAI_SafeBackups\V105_G2_OOS_PREP_20261202_091700\test_report.txt`
  `C:\PhoenixAI_SafeBackups\V105_G2_OOS_PREP_20261202_091700\targeted.stdout.bin`
  `C:\PhoenixAI_SafeBackups\V105_G2_OOS_PREP_20261202_091700\targeted.stderr.bin`
  `C:\PhoenixAI_SafeBackups\V105_G2_OOS_PREP_20261202_091700\source_sha256.csv`
- OOS/economic criteria below are a proposal for decision, not an approved
  policy or validation result. `STRATEGY_VALIDATION_POLICY` remains `None`;
  no threshold, baseline, asset profile or promotion gate has been activated.
- Reuse proposal: select only from each walk-forward selection slice, freeze
  parameters for its subsequent non-overlapping evaluation slice, aggregate
  only completed and integrity-checked windows, and report existing
  `assess_walk_forward_robustness()` measures as descriptive rather than
  approved. `StrategyValidator` remains the fail-closed policy check;
  Learning Engine may consume only a separately validated result under an
  explicitly approved, fingerprinted policy. No current research-worker
  policy guard is changed.
- Proposed criteria to approve per asset/profile: net return after a
  reconciled per-trade cost ledger and an explicitly chosen baseline;
  observed drawdown in account currency with its measurement limitation
  declared; profit factor and win rate with undefined/zero-loss handling;
  a justified total and per-window sample-size requirement plus uncertainty
  method; predeclared robustness and between-window stability criteria;
  evidence-backed spread, commission, slippage, financing and direct FX
  inputs; and chronological holdout integrity including warmup, frozen
  parameters and non-overlapping evaluation windows. No numeric limits are
  proposed here. Exact intratrade drawdown and authenticated historical
  source authority remain unavailable; accordingly, current results cannot
  pass a real-evidence acceptance gate.
- Synthetic/software fixtures and any future authenticated historical
  results must be labeled and stored separately. Synthetic results cannot
  count toward real-market sample size or establish data authority. Existing
  evidence binding remains offline-only, `model_eligible=False`, and
  `operational_gate=BLOCKED`.
- Decision needed before implementation: approve the protocol fields,
  baseline, statistical method, data profile and per-profile thresholds.
  Until then policy configuration, Learning promotion, execution and release
  remain disabled. No general regression, MT5 or trading was run.
- RELEASE AUTHORIZED: FALSE.

### G.2 OOS scientific policy — partial owner approval and contract implementation (2026-12-02)

- Checkpoint G.2 remains the already recorded 76 passed, 0 failed,
  0 skipped; it was not rerun.
- Before implementation, 25 modified/untracked files, including the OOS
  proposal, were backed up and SHA-256 verified 25/25 at
  `C:\PhoenixAI_SafeBackups\V105_G2_OOS_POLICY_IMPL_20261202_210859`
  (`manifest_sha256.csv`).
- Explicitly approved: versioned profiles; 200 trades, 5 windows, 30 trades
  per window; PF tiers 1.10/1.25/1.50; block bootstrap 95%, Holm 5%; cost
  stress 1.5x/slippage 2x; H1/H4/D1; ordinary drawdown 8%; FTMO buffer 80%;
  independent one-shot chronological holdout. Other section 12 choices remain
  unapproved and are enumerated in the proposal.
- Implemented `Core/scientific_validation_policy.py`: strict profile and
  parameter contract, partial-approval/pending-decision state, canonical
  SHA-256 fingerprint, exact profile resolution and tri-state assessment
  delegating quantitative integrity and walk-forward measures to existing
  validators. Synthetic evidence is always insufficient; all outcomes keep
  `promotion_authorized=False`.
- Focused validation and raw streams are recorded in the backup's
  `focused_tests` directory: 108 passed, exit 0. No G.2 76-test rerun or
  general regression.
- `STRATEGY_VALIDATION_POLICY=None`; no operational activation, MT5, trading,
  commit, push or release. RELEASE AUTHORIZED: FALSE.

### G.2 OOS statistical inference — offline component (2026-12-02)

- Added `Core/oos_statistical_inference.py`: paired moving-block bootstrap
  stratified within ordered windows, one-sided 95% percentile lower bound,
  centered one-sided p-values and Holm step-down at the approved 5% family
  alpha. The mean paired-difference statistic, measurement/observation units,
  block length, replicate count, seed, baseline and attempt-family identifiers
  are explicit run inputs; no operational defaults were added for undecided
  values.
- Each run binds profile, policy fingerprint, normalized paired-sample
  fingerprint, baseline, metric/unit, trade/window counts, seed, block length,
  replicates, trial/attempt IDs and family fingerprint. Holm rejects mixed
  endpoints/units/baselines and incomplete declared attempt sets. Assessment
  reuses `StrategyValidator` and walk-forward measures and compares per-window
  sample trade counts against the walk-forward report.
- Targeted tests: 52 passed, exit 0. Every test invocation has its own archived
  directory with original stdout/stderr, real exit code and source hashes
  before/after; details are in `PHOENIX_TEST_REGISTRY.md` and the run index.
  The earlier 76 G.2 tests and general regression were not rerun.
- Statistical inputs are consumed, not generated: baseline/endpoint approval,
  mapping and authentication of per-window net values from `EconomicModel`,
  source authority, and durable append-only attempt/holdout ledgers remain
  open. Holm completeness is only verified against the caller-declared
  attempt set. A non-positive lower bound is `INSUFFICIENT`; no unapproved
  upper-bound rule is inferred.
- `STRATEGY_VALIDATION_POLICY=None`; all assessments retain
  `promotion_authorized=False`. Phoenix/FTMO risk limits are unchanged.
  No general regression, commit, push, MT5, trading or release.
  RELEASE AUTHORIZED: FALSE.

## V10.5 - G.4 DURABLE SCIENTIFIC VALIDATION LIFECYCLE - 2026-12-02

- Recuperato e completato `Database/scientific_lifecycle.py`, riusando fingerprint, bootstrap/Holm, policy e freeze della strategia esistenti. SQLite registra append-only il piano completo della famiglia prima dei tentativi, gli esiti e le interruzioni; la catena hash e il checkpoint opzionale rilevano alterazioni e replay discordanti.
- L'holdout viene riservato solo dopo il completamento Holm e il consumo è confermato durevolmente prima di caricare i byte o invocare codice del chiamante. Il report e l'esito di assessment sono legati ai fingerprint registrati; una ripetizione identica restituisce la ricevuta esistente. Campioni e holdout sintetici non possono autorizzare promozione.
- Test lifecycle finali: **22 passed**; coperti replay dopo riapertura, tentativi e holdout concorrenti, famiglia incompleta, integrità/rollback SQLite e terminazione del processo prima e dopo commit. Run combinato precedente: **44 passed**. Iterazione del test harness fallita per sintassi del subprocess conservata e corretta; dettagli e stream originali nel backup G.4.
- Confronto col manifest G.3: 32 file presenti; due sorgenti preesistenti modificate (`Core/scientific_validation_policy.py`, `Core/strategy_evaluation_protocol.py`) e due nuove (`Database/scientific_lifecycle.py`, `Tests/test_scientific_lifecycle.py`). Il backup pre-intervento dei 34 file locali è verificato in `C:\PhoenixAI_SafeBackups\G4_CODEX_RECOVERY_20261202_230231`.
- **G.4 software offline: PASS. Validazione scientifica end-to-end: INCOMPLETE.** Non è configurata autorità/custodia storica; `reserve_holdout()` resta deliberatamente limitato a `SYNTHETIC`. Restano integrazione di campioni economici autenticati, decisioni policy irrisolte, simulazione completa di esecuzione/rischio e custodia esterna per identificativo/checkpoint dell'archivio.
- Gate verificati: `STRATEGY_VALIDATION_POLICY=None`; nessuna connessione MT5, promozione o trading. Nessuna regressione generale, commit, push o release. RELEASE AUTHORIZED: FALSE.

## V10.5 - G.3 OOS ECONOMIC ROBUSTNESS - 2026-12-02

- Implementato `Core/oos_economic_robustness.py` come stress contabile offline, riusando `EconomicModel`, ledger Backtest, `StrategyValidator` e report walk-forward: baseline, costi 1,5x, slippage 2x e scenario combinato ricalcolano i risultati a partire dal ledger originale, senza comporre due volte gli stress.
- Ogni trade e report sono riconciliati e legati tramite fingerprint a evidenza originale, profilo, policy e walk-forward. I controlli comprendono PnL netto, PF, drawdown e perdite su trade chiusi, daily loss Phoenix, serie di perdite e utilizzo dei limiti FTMO/buffer 80%.
- Trattamento dei crediti finanziari: mantenuti al valore base; scelta codificata e fingerprintata ma non approvata. Il gate impedisce `ACCEPTED` finché il titolare non delibera. Il motore è stress contabile, non simula esecuzione, sizing/stop-risk per trade, esposizione flottante o rischio intratrade; i casi senza una violazione contabile restano `INSUFFICIENT`.
- Validazione mirata: 151 passed, exit 0. Le sorgenti e i flussi originali dei tentativi, inclusi quelli falliti, sono archiviati in `C:\PhoenixAI_SafeBackups\V105_OOS_ECONOMIC_ROBUSTNESS_20261202_2157\runs`; il backup pre-modifica di 29 file è verificato e la snapshot finale è riportata nel registro test.
- Resta necessario: approvare il trattamento dei crediti, autenticare fonte storica/evidenze, simulare o validare sizing e rischio intratrade, chiudere le decisioni residue della policy e implementare i registri durevoli di tentativi/famiglia e holdout monouso. Le fixture sintetiche non sono promuovibili.
- `STRATEGY_VALIDATION_POLICY=None`; limiti Phoenix e FTMO invariati. Nessuna promozione, regressione generale, commit, push, MT5 o trading. RELEASE AUTHORIZED: FALSE.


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


## V10.5 B43C5 - Net economic scientific validation

Date: 2026-12-03
Technical status: PASS
Targeted integrated validation: 234 passed in 30.60s.
Workspace integrity: 36/36 verified.
Reviewed source hashes: 2/2 verified.

Completed:
- Net winning and losing trade amounts.
- Average net win and average net loss.
- Net payoff ratio.
- Net expectancy per trade.
- Economic breakeven win rate for nonzero trades.
- Walk-forward economic aggregation and reconciliation.
- Winning, losing, mixed, breakeven and no-trade coverage.
- Scientific economic viability gate.
- Profit Factor gate precedence preserved.
- Combined stress net_pnl producer-consumer alignment.
- Rejection of inconsistent or tampered economic metrics.

Safety:
- Synthetic evidence is not authenticated historical evidence.
- Scientific policy remains inactive.
- Promotion and execution remain unauthorized.
- No MT5 connection or order execution performed.
- Release authorized: FALSE.

Known limitations:
- Undefined Profit Factor synthetic fixture consistency.
- No-trade status contract remains provisional.
- Full regression has not been executed.
- Authenticated historical evidence remains pending.
- Full execution and intratrade stress risk remain pending.

Checkpoint:
C:/PhoenixAI_SafeBackups/V105_B43C5_FINAL_20261203_180012_108143

Evidence:
C:/PhoenixAI_SafeBackups/V105_B43C5B34_20261203_175807_264307/PYTEST_REPORT.txt

Next development:
Continue the existing scientific validation roadmap.
Inspect and extend the daily net return endpoint using
the existing economic and statistical infrastructure.
Do not duplicate existing modules or activate the policy.


## V10.5 B44C1E FINAL REGRESSION PASS - 2026-12-03

### Completed implementation

- Observed UTC daily net equity returns.
- Explicit expected timestamp coverage checks.
- Preliminary CASH_NO_TRADE paired observations.
- Synthetic multiwindow statistical sample construction.
- Walk-forward economic and ledger reconciliation.
- Initial interval return recovery.
- Full monetary change reconciliation across windows.
- Timeout test monetary input corrected to Decimal("10000").
- Production timeout and safety controls unchanged.

### Test evidence

- B44 focused tests: 164 passed.
- Isolated research suite: 25 passed.
- Original full regression: 2532 passed, 1 failed.
- Corrected full offline regression: 2533 passed, 0 failed.
- Final regression duration: 690.98 seconds.
- Final regression exit code: 0.
- MT5 connection and demo safety gate tests excluded.
- Regression report SHA256:
  1ce2724338fb89b77ecc9dff9070394fa28b66d7eb65a9863bebbad30a93f941

### Remaining scientific gates

- Historical evidence authentication pending.
- Expected schedule authentication pending.
- Initial interval full-day verification pending.
- Interwindow temporal return coverage pending.
- Authenticated statistical inclusion not authorized.
- Full execution and intratrade stress validation pending.
- Approved policy activation not performed.

### Safety and consolidation

- Research only.
- Execution authorized: FALSE.
- Promotion authorized: FALSE.
- Release authorized: FALSE.
- Existing roadmap preserved.
- Git consolidation pending B44C3.

### V10.5 B45 - Historical economic evidence checkpoint

Date: 2026-12-03
Checkpoint: B45C7 INTEGRATED REGRESSION PASS.

Completed:
- Historical review and local journal approval reconciliation.
- Approval report content, chronology and period binding.
- Consistent SQLite read snapshots.
- Atomic journal chain-head comparison before event insertion.
- Historical Ed25519 signature verification.
- Declared broker, server, account, instrument and period binding.
- Declared public key fingerprint pinning.
- Integrated signature and journal assessment with SHA256 digest.

Focused regression: 128 passed, zero failed.
Previous full offline regression: 2533 passed at B44.
Full B45 regression has not been performed.

The integrated assessment remains preliminary.
Independent source authority, trusted signing time and
independent custody remain pending.
Scientific validation integration remains pending.

MODEL ELIGIBLE: FALSE.
POLICY ACTIVATION: NOT PERFORMED.
RELEASE AUTHORIZED: FALSE.
TRADING AUTHORIZATION: NOT GRANTED.

Resume from B45C7 after consolidation.
Do not repeat completed development or introduce a new roadmap.


## V10.5 B45C19 - Historical Authority Integration

Date: 2026-12-04

Development checkpoint: B45C18C3 PASS.
Consolidation checkpoint: B45C19A PASS.

Completed:
- Declared historical authority root registry.
- Signed authority attestations.
- Integrated historical economic evidence verifier V2.
- Declared authority acquisition and key-document reconciliation.
- Signed declared revocation evidence.
- Declared timestamp evidence with subject and signature binding.
- Declared custody receipts and canonical archive manifests.
- Integrated historical economic evidence verifier V3.
- Three signed timestamp bindings.
- Five distinct cryptographic role keys.
- Cross-component identity, content and chronology reconciliation.
- Deterministic assessment digests.
- Preservation of V1 and V2.

Validation:
- 404 cumulative focused test passes across eight reports.
- V3 integration: 27 passed, 116 deselected.
- No new full offline regression performed.
- Backup manifest: 25 verified files.

Development files:
- `Core/economic_evidence_verifier.py`
- `Core/mt5_broker_trust_registry.py`
- `Tests/test_economic_evidence_verifier.py`
- `Tests/test_historical_authority_acquisition.py`
- `Tests/test_historical_authority_revocation.py`
- `Tests/test_historical_authority_timestamp.py`
- `Tests/test_historical_authority_custody.py`
- `Tests/test_historical_authority.py`

Outstanding limitations:

- Independent external acquisition: NOT VERIFIED.
- Independent authority and key ownership: NOT VERIFIED.
- Independent revocation status: NOT VERIFIED.
- Persistent revocation rollback protection: NOT VERIFIED.
- Trusted external signing time: NOT VERIFIED.
- Independent archive retrieval and immutability: NOT VERIFIED.
- Independent custody: NOT VERIFIED.
- Source authentication: FALSE.
- Model eligibility: FALSE.
- Scientific policy activation: NOT PERFORMED.
- Execution, promotion and release authorization: FALSE.


The integrated V3 remains preliminary and offline.
It does not establish independent external trust.
No trading activation or scientific policy activation occurred.

Branch: fix/mt5-sync-safety-20261031
Pre-consolidation HEAD: de30ffba862124099439c6b2c5a79cefd64ee501

Consolidation evidence:
`C:\PhoenixAI_SafeBackups\V105_B45C19A_CONSOLIDATION_20261204_092434_712125\B45C19A_CHECKPOINT.json`

Next checkpoint: B45C19C - Git consolidation.
After consolidation, resume the existing official roadmap
from the verified project state without recreating modules.


## Direttiva generale unificata - 4 dicembre 2026

APPROVATA DALL'UTENTE.

L'unica roadmap generale di riferimento e:
Docs/ROADMAP_COMPLETION_PLAN.md

La sezione iniziale consolida le undici fasi
ufficiali, la visione quantitativa e predittiva,
la strategia Binance e l'espansione multi-broker
e multi-prop firm.

La prima versione stabile mantiene MT5
come unico adattatore di esecuzione.

Nessun nuovo progetto o roadmap parallela.
Nessuna duplicazione dei componenti esistenti.

Ultimo checkpoint tecnico: B45C20G1 PASS.
Prossimo passaggio: B45C20G2.

Consolidamento esclusivamente documentale.
Nessuna attivazione operativa.
RELEASE AUTHORIZED: FALSE.


---

<!-- B45C21B_DOCUMENTATION_20261204 -->
## V10.5 - B45C21B - Historical revocation continuity

Date: 2026-12-04

Development checkpoint: B45C20G4F PASS.
Consolidated backup: B45C21A PASS.

Phase 3 - Historical Market Research:
- Persistent historical authority revocation store implemented.
- Superseded GOOD evidence and permanent revocation blocking implemented.
- Archive identity and hash-chain continuity checkpoints implemented.
- Explicit V1 to V2 migration with approved baseline implemented.
- Signed custodian checkpoint protocol implemented.
- Single-use nonce-bound checkpoint requests implemented.
- Pending checkpoint confirmation blocks strict V3 assessment.
- Strict checkpoint reconciliation integrated into V3.
- Legacy preliminary assessment remains non-authorizing.

Validation:
- 446 tests passed across eight related test modules.
- Zero failures.
- Seven development files verified.
- 582 workspace files unchanged during final regression.
- Full project regression not performed at this checkpoint.

Remaining limitations:
- Independent external custodian not verified.
- Independent current checkpoint not verified.
- Full archive rollback protection requires an independently
  retained and authenticated current checkpoint.
- External source authenticity and independent role ownership
  remain unverified.
- Scientific validation policy remains inactive.

Safety:
- Source authenticated: FALSE.
- Model eligible: FALSE.
- Execution authorized: FALSE.
- Promotion authorized: FALSE.
- Release authorized: FALSE.
- DEMO and LIVE trading authorization unchanged.

Next: B45C21C controlled Git consolidation.
Subsequent development follows the unified official roadmap.


---

## V10.5 - B45C22 completion - 2026-12-04

<!-- B45C23B_DOCUMENTATION_20261204 -->
- Version: V10.5.
- Roadmap phase: 3 - Historical Market Research.
- Validated checkpoint: B45C22R.
- Consolidated backup checkpoint: B45C23A.
- Coordinated regression: 786 passed, zero failed.
- Test modules: 10.
- Development files verified: 6.
- Workspace files unchanged during validation: 586.
- Pytest duration: 305.52 seconds.
- Full project regression: NOT PERFORMED.
- Source authenticated: FALSE.
- Model eligible: FALSE.
- Execution authorized: FALSE.
- Promotion authorized: FALSE.
- Policy activation: NOT PERFORMED.
- Release authorized: FALSE.

### Implemented capabilities

- Historical content acquisition with strict input validation,
  UTC chronology and SHA256 content binding.
- Local content-addressed archive with verified retrieval,
  bounded reads and no-overwrite publication.
- Integration with the existing Economic Evidence Store,
  preserving UNVERIFIED evidence status.
- External acquisition request and response contracts.
- Protected HTTPS transport with explicit endpoint approval,
  public-address validation, pinned connection address,
  TLS hostname verification and bounded response processing.
- Isolated HTTPS worker and supervisor with bounded request
  processing, timeout handling and independent cleanup.
- Local archive reconciliation and declared acquisition
  binding in Economic Evidence Verifier V3.
- Legacy verifier behavior preserved when optional
  acquisition and archive requirements are not enabled.
- Six local TLS scenarios using the real HTTP parser
  validated after correcting Python 3.14 test instrumentation.
- No production transport modification was required by Q48.

### Development files

- Core/historical_evidence_acquisition.py
- Database/historical_content_archive.py
- Core/economic_evidence_verifier.py
- Tests/test_historical_evidence_acquisition.py
- Tests/test_historical_content_archive.py
- Tests/test_economic_evidence_verifier.py

### Remaining gates and limitations

- Independent authentication of external historical sources.
- Verification of real provider identity and key ownership.
- Independent external revocation status acquisition.
- Independent custodian checkpoint acquisition and trust.
- Independent archive retrieval, immutability and custody.
- Trusted external timestamp verification.
- Direct coverage of the final V3 timestamp-after-acquisition
  condition remains pending.
- Local archive integrity is not independent custody.
- Declared acquisition binding is not source authentication.
- Local TLS tests do not establish real provider reliability.
- Complete resistance to hostile filesystem races, archive
  rollback and power-loss scenarios is not established.
- Hard disk quota and certified end-to-end timeout guarantees
  are not established by the isolated supervisor.
- Economic interpretation of acquired source content requires
  independently validated extraction and semantic binding.
- Statistical sample integration, temporal coverage,
  intratrade risk and scientific validation remain open.
- No scientific policy activation or trading authorization.
- A new full project regression remains pending.

### Validation evidence

- Regression report SHA256:
  DB5778076D0D7E8A68C67660A3D8ACE1F5F930AD74FF514126323C8B65A380AC
- Validation receipt SHA256:
  738D2A9287EA887256B61477C98B515BF7390C08102ACE1A8D45BE477787F37B
- Workspace manifest SHA256:
  4EA6B3A4835D0F2DBF53A92690FF3C65CC49F182C520249CFD3645AEBF9216A5
- Consolidated backup manifest SHA256:
  9E5703A246873CFFBF03CBAE4DDBF6529252BCBCB5EB72614963D42BD768F441

### Continuation

Continue the existing Phase 3 development from this
checkpoint after documentation and Git consolidation.
Do not restart the project or duplicate existing modules.


---

## V10.5 B45C24G2 - External Authority Integration
- Date: 2026-12-04.
- Official roadmap phase: 3 - Historical Market Research.
- Previous checkpoint: B45C23D.
- Development checkpoint: B45C24F2 PASS.
- Integrated regression: B45C24G1 PASS.
- Focused validation: 111/111 passed.
- Integrated regression: 931 passed across 12 test modules.
- Regression duration: 337.45 seconds.
- Protected tracked files: 586 unchanged during regression.
- Full project regression: NOT PERFORMED.
- Focused and integrated test counts overlap and must not be added.

### Implemented functionality

- Protected acquisition of canonical historical authority key documents
  through the existing supervised HTTPS transport.
- Registry reconciliation and mandatory expected SHA256 digest.
- Authority identity, key validity and acquisition chronology checks.
- Preliminary external authority provenance construction.
- Revalidation of acquired original content and provenance assessment.
- Binding of authority acquisition to the V3 attestation inputs.
- Integration with the existing historical economic evidence V3 verifier.
- Verification of the canonical V3 assessment digest.
- Mandatory fail-closed enforcement of 17 trust and authorization flags.
- Preliminary status enforcement and optional checkpoint trust guard.
- Offline end-to-end integration using real cryptographic verification
  and synthetic authority documents.
- Existing economic verifier and historical authority registry preserved.

### Development files

- Core/historical_evidence_acquisition.py
- Tests/test_historical_authority_acquisition.py
- Tests/test_economic_evidence_verifier.py

### Remaining limitations and open development

- Independent real-world source authentication is not established.
- No real external authority provider has been authenticated.
- Provider and channel identities remain declared.
- The canonical authority document format is project-specific.
- Authority-specific independent endpoint and key ownership binding
  remains to be established.
- Independent revocation, trusted timestamp and custody acquisition
  remain open.
- Independent archive immutability and external rollback protection
  remain unverified.
- Semantic extraction and economic evidence binding remain open.
- Scientific validation and operational release remain unauthorized.
- No production network acquisition was performed in this block.

### Mandatory safety state

- SOURCE AUTHENTICATED: FALSE.
- MODEL ELIGIBLE: FALSE.
- EXECUTION AUTHORIZED: FALSE.
- PROMOTION AUTHORIZED: FALSE.
- POLICY ACTIVATION: NOT PERFORMED.
- RELEASE AUTHORIZED: FALSE.
- MT5 connection and DEMO safety gate tests excluded.
- No trading activation authorized.

### Roadmap continuity

- All existing roadmap phases and strategic directions are preserved.
- Phase 3 remains in progress.
- B45C24 completes preliminary external authority acquisition
  and economic V3 integration.
- B45C24 does not complete independent authority authentication.
- Next development candidate: B45C25.
- Candidate scope: authority-specific endpoint, provider and channel
  binding, followed by independently established trust evidence.
- Reuse existing modules and avoid duplicate acquisition infrastructure.
- Preserve all existing multi-broker and prop-firm requirements.
- No new roadmap phase or operational authorization is introduced.


## B45C25 CONSOLIDATION - 2026-12-04

### Current technical checkpoint

- Version: V10.5.
- Roadmap phase: 3 - Historical Market Research.
- Development block: B45C25.
- Technical validation checkpoint: B45C25E1 PASS.
- Integrated regression: 1081/1081 passed.
- New focused tests: 150/150 passed.
- Regression modules: 12.
- Workspace integrity: 586 tracked files unchanged during regression.
- Git branch: fix/mt5-sync-safety-20261031.
- Pre-consolidation HEAD: bad919a600e2254c822fdbf9d6ecef6aacdef467.

### Implemented capabilities

- Immutable historical authority endpoint binding.
- Authority-specific endpoint, provider and channel reconciliation.
- Authority key fingerprint and acquisition reference reconciliation.
- UTC validity interval enforcement.
- Pre-acquisition and post-acquisition binding validation.
- Full bound provenance assessment recomputation.
- Immutable declared endpoint configuration.
- Canonical configuration serialization.
- Deterministic SHA256 configuration digest.
- Duplicate binding identifier and route rejection.
- Configuration-controlled authority endpoint resolution.
- Configured acquisition using existing protected HTTPS infrastructure.
- Configuration digest revalidation after acquisition.
- Preliminary configured acquisition assessment.

### Development files

- Core/historical_evidence_acquisition.py
- Tests/test_historical_authority_acquisition.py

### Remaining limitations

- Independent configuration authenticity is not established.
- The expected configuration digest is not independently provisioned.
- Production authority configuration is not provisioned.
- Configured acquisition assessment reconciliation is not yet exhaustive.
- Existing preliminary acquisition entry points remain available.
- Real external provider acquisition is not demonstrated.
- Independent source authentication is not demonstrated.
- External revocation, timestamp and custody requirements remain open.
- Semantic economic evidence validation remains open.
- Full project regression was not performed.

### Mandatory authorization state

- SOURCE AUTHENTICATED: FALSE.
- MODEL ELIGIBLE: FALSE.
- EXECUTION AUTHORIZED: FALSE.
- PROMOTION AUTHORIZED: FALSE.
- POLICY ACTIVATION: NOT PERFORMED.
- RELEASE AUTHORIZED: FALSE.

### Continuation

Complete B45C25 documentation and Git consolidation.
Continue the existing Phase 3 evidence trust chain development.
Preserve all eleven official roadmap phases.
Do not activate trading or scientific validation policy.


## B45C26 CONSOLIDATION - 2026-12-04


Version: V10.5
Roadmap phase: 3 - Historical Market Research.
Official roadmap: 11 existing phases preserved.
Development baseline: B45C25E3.
Baseline HEAD: d4ac0448b33b8962f67ebd2c8f92503ea7348493.

B45C26 integrated regression: PASS.
13 test modules; 1378 collected; 1378 passed.
Previous integrated baseline: 1081 tests.
New B45C26 tests: 297, included in the 1378 total.
Elapsed regression time: 379.63 seconds.
Workspace integrity: 588 files unchanged during G1.

Evidence:
C:/PhoenixAI_SafeBackups/V105_B45C26G1_20261204_211739_387824

PYTEST_REPORT SHA256:
c5297361a46a4e0a7c3cd51e99c5d22b3926cb35ef094ac266a7ba1b0a9a1128

MANIFEST SHA256:
02b250aee577248b47821de56224b7eabe0cc0c59265a60b161c63752625bc37

Implemented capabilities:

- Canonical historical authority configuration authorization.
- Signed configuration digest, identity, revision and validity.
- Ed25519 verification against a declared signer fingerprint.
- Declared trust anchor reconciliation and scope enforcement.
- Persistent local configuration revision history.
- Rejection of obsolete revisions and conflicting authorizations.
- Idempotent replay of the current identical authorization.
- Local checkpoint and archive consistency checks.
- Signature verification before persistent registration.
- Registered authority acquisition using existing configured
  acquisition and protected HTTPS infrastructure.
- Signature, validity and revision recheck after acquisition.
- Rejection of unauthorized assessment states.
- Canonical assessment and revision event digest binding.

Development files:

- Core/historical_evidence_acquisition.py
- Database/historical_configuration_revision_store.py
- Tests/test_historical_authority_acquisition.py
- Tests/test_historical_configuration_revision_store.py

Existing historical revocation store preserved.
Existing preliminary acquisition entry points preserved.
No production configuration or external trust anchor activated.

Remaining limitations and acceptance requirements:

- Declared signer and anchor reconciliation is not independent
  verification of signer identity or key ownership.
- Caller-supplied anchor pins do not establish independent trust.
- Local revision enforcement does not establish independent
  rollback protection or independent checkpoint custody.
- Coordinated archive and checkpoint replacement resistance
  has not been independently demonstrated.
- Registration persists if subsequent acquisition fails.
- Pre/post revision checks do not make network acquisition
  an atomic transaction.
- Legacy preliminary entry points remain available.
- Configuration signer revocation remains open.
- Real external provider acquisition was not performed.
- Independent source authentication, authority verification,
  external revocation, trusted timestamps and custody remain open.
- Semantic economic evidence extraction and binding remain open.
- Statistical sample adequacy, temporal coverage, intratrade risk
  and scientific validation completion remain open.
- Full project regression was not performed.

Phase 3 remains incomplete.
No transition to Phase 4 is authorized by this checkpoint.

Safety state:

- SOURCE AUTHENTICATED: FALSE
- MODEL ELIGIBLE: FALSE
- EXECUTION AUTHORIZED: FALSE
- PROMOTION AUTHORIZED: FALSE
- POLICY ACTIVATION: NOT PERFORMED
- RELEASE AUTHORIZED: FALSE

MT5 connection tests and DEMO safety gate tests not selected.
No real external acquisition.
No trading authorization.
Scientific validation policy remains unchanged.


## B45C27 CONSOLIDATION - 2026-12-04

### V10.5 B45C27 - Historical Economic Semantic Evidence

Status: integrated offline regression PASS.

Official roadmap phase: 3 - Historical Market Research.
Phase 3 remains incomplete.
The original eleven roadmap phases remain unchanged.

Implemented:

- Strict extraction of PHX_HISTORICAL_ECONOMIC_CONTENT_V1.
- Immutable extracted historical economic content representation.
- Exact original document SHA256 reconciliation.
- Strict JSON schema, duplicate-field rejection and decimal strings.
- Economic type, unit, currency and conversion-direction checks.
- Historical validity period and UTC chronology checks.
- Semantic reconciliation against EconomicEvidenceRecord.
- Exact decimal equality without numerical tolerance.
- Exact code and economic metadata reconciliation.
- Selected existing store label and timeframe constraints.
- Canonical semantic assessment SHA256.
- Semantic integration with the existing historical V3 verifier.
- Historical validity end must not follow acquisition.
- Real Ed25519 cryptographic integration tests.
- Rejection of signed but economically inconsistent documents.
- Rejection of altered content and invalid signatures.
- Integration with existing content acquisition and local archive.
- Existing economic evidence store and audit journal preserved.

New production entry points:

- extract_historical_economic_content
- assess_historical_semantic_binding
- assess_semantically_bound_historical_economic_evidence_v3

Evidence:

- Extraction: 152 tests.
- Semantic binding: 61 tests.
- V3 contract integration: 62 tests.
- Real cryptographic integration: 5 tests.
- Total new focused tests: 280.
- Previous integrated baseline: 1378.
- Integrated regression: 1658/1658 across 13 modules.
- Exit code: 0.
- Workspace files unchanged during regression: 588.
- Full project regression: NOT PERFORMED.

Limitations:

- The semantic document protocol is an internal Phoenix format.
- Real external provider-specific extraction remains outstanding.
- Synthetic Ed25519 keys do not establish real source ownership.
- Semantic consistency does not establish economic truth.
- Store constraints reconciled covers selected constraints,
  not certification of every store append contract.
- Broker/server/account-profile scope is reconciled by V3,
  not independently established by the semantic document.
- Existing legacy V3 entry points remain available.
- Mandatory semantic routing for downstream scientific consumers
  remains to be implemented.
- Independent source, authority, revocation, timestamps and custody
  remain unverified.
- Local archive and revision integrity do not establish independent
  custody or independent rollback protection.
- Scientific sample integration, temporal coverage, intratrade risk
  and final scientific validation remain outstanding.

Safety state:

SOURCE AUTHENTICATED: FALSE
MODEL ELIGIBLE: FALSE
EXECUTION AUTHORIZED: FALSE
PROMOTION AUTHORIZED: FALSE
POLICY ACTIVATION: NOT PERFORMED
RELEASE AUTHORIZED: FALSE

Regression backup:

C:\PhoenixAI_SafeBackups\V105_B45C27E_20261204_221716_816650

Production SHA256: 3d5f67691c14f93dc53165816df0a01fc54765eab93457b6d8e6a4c401aa77a2
Test SHA256: 000c486ca8f094cc8dc1f9356a2e2fab9fdadd6e82b00bed0847a07015d4cba0
