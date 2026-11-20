# Economic Evidence Verification Protocol V1

**Stato:** procedura offline; nessuna fonte TenTrade o evidenza reale è stata verificata da questo documento o dai test sintetici.

## Scopo e separazione

Questo protocollo disciplina la revisione manuale dei record in `economic_evidence` prima di un eventuale uso futuro con `EconomicModelV1`. `Core/economic_evidence_verifier.py` legge record e attestazioni fornite dal chiamante, produce un rapporto e non scrive nel database, non modifica record e non alimenta il Backtest.

L’hash identifica una sequenza di byte, non chi l’ha pubblicata né se il contenuto è autentico. Analogamente `verification_status`, `verified_by` e qualsiasi checklist sono dichiarazioni da corroborare con il materiale sorgente. Il validatore controlla consistenza e completezza delle dichiarazioni; non può autenticare una fonte o l’identità di una persona.

## Stati del rapporto

Il rapporto separa lo stato del flusso di revisione da quello temporale:

| Campo/stato | Significato |
|---|---|
| `ACQUIRED_UNVERIFIED` | record acquisito senza checklist completa; è lo stato iniziale atteso |
| `FORMAL_CHECK_INCOMPLETE` / `FORMAL_CHECK_FAILED` | controlli mancanti o esplicitamente falliti |
| `SOURCE_UNVERIFIABLE` | il revisore non ha potuto autenticare la fonte |
| `FORMALLY_CHECKED` | checklist completa, ma manca l’approvazione storica esplicita |
| `HISTORICAL_APPROVED` | checklist, approvazione esplicita e metadati append-only coincidono per il periodo richiesto |
| `CLAIMED_VERIFIED_UNSUPPORTED` | il DB dichiara `HISTORICAL_VERIFIED`, ma manca la prova di revisione/approvazione fornita al validatore |
| `REJECTED` / `REVOKED` | decisione esplicita fornita come azione di revisione esterna |
| `DUPLICATE_INPUT` | lo stesso hash record è stato passato più volte nel batch |
| `CONFLICTED` | record storici con periodi sovrapposti discordano su valore, unità, valuta o simbolo broker |
| `CURRENT_SNAPSHOT_ONLY` | snapshot puntuale non idoneo a provare termini storici |
| `lifecycle_state=EXPIRED` | il periodo di validità è terminato alla data di revisione; può comunque aver coperto un trade passato |
| `target_period_coverage` | `COVERED`, `PARTIAL`, `OUTSIDE` o `NOT_ASSESSED` per l’intervallo UTC esplicitamente richiesto |

Anche `HISTORICAL_APPROVED` produce sempre `model_eligible=false`: l’esito non autorizza l’assemblaggio di termini né l’uso operativo. L’integrazione richiede una decisione tecnica separata.

## Procedura di revisione

1. **Acquisizione:** importare un record con `UNVERIFIED`. Conservare separatamente il documento/export originale o un riferimento verificabile. Non includere password, login, token, numeri di conto o identificativi personali nel riferimento.
2. **Autenticazione della fonte:** consultare il documento nel canale ufficiale o acquisire l’export direttamente dalla fonte autorizzata. Controllare intestazione, emittente, integrità e contesto del documento. Se esiste un hash, ricalcolarlo sul contenuto originale e confrontarlo; questo prova solo la corrispondenza dei byte, non l’autenticità dell’emittente.
3. **Controllo del campo:** confrontare simbolo canonico e simbolo broker, profilo/ambito contrattuale applicabile, valore, unità, valuta e direzione della conversione. Verificare che il periodo effettivo copra l’intero periodo di trade o valutazione; uno snapshot corrente non dimostra termini passati.
4. **Controllo del metodo:** documentare la definizione dell’unità e il metodo di calcolo/conversione. Per spread, prezzi e slippage chiarire la base Bid/Ask/Last/MID e l’eventuale doppio conteggio. Per commissioni, swap e finanziamento usare posting o tariffa contrattuale temporalmente applicabile; non convertire un valore pubblicitario “da” in condizione storica.
5. **Verifica formale:** un revisore compila tutti i campi di `VerificationChecklist` con valori espliciti. `True` è un’attestazione del revisore, non una prova prodotta dal programma. Controlli mancanti, falsi, fonte non autenticabile, valute/unità ambigue o periodo non coperto restano non approvati.
6. **Approvazione storica:** richiede un periodo target esplicito, checklist completa, riferimento di approvazione e corrispondenza esatta tra revisore/istante dell’approvazione e i metadati `HISTORICAL_VERIFIED` del record immutabile. Il validatore non cambia questi campi. Un record già marcato verified senza checklist corrispondente è `CLAIMED_VERIFIED_UNSUPPORTED`.
7. **Rifiuto/revoca:** fornire `VerificationAction` con hash del record, `REJECT` o `REVOKE`, attore, timestamp UTC, motivo e riferimento dell’atto. La revoca prevale nel rapporto. Per conservare rapporto e decisioni utilizzare il journal isolato descritto in `ECONOMIC_EVIDENCE_AUDIT_JOURNAL_V1.md`. L’identificativo revisore è solo un dato dichiarato e non autentica l’identità.
8. **Conflitti/scadenza:** verificare tutti i record sovrapposti riportati; non selezionare automaticamente il più recente. Un termine scaduto può ancora essere applicabile a un trade passato solo se il suo intervallo copre tutto il target e la fonte è verificata.

## Attestazioni necessarie

La checklist richiede conferma esplicita di autenticità della fonte, riferimento sorgente, hash quando disponibile, mapping simbolo, unità, valuta, validità temporale e metodo economico. L’approvazione storica aggiunge approvatore, timestamp e riferimento decisionale. I nomi e gli atti devono essere forniti dal processo autorizzato: Phoenix non crea identità o approvazioni.

Per `currency_conversion`, l’evidenza deve dichiarare direzione `from_currency` → `to_currency`, unità `target_currency_per_source_currency` e valuta di destinazione. Il protocollo non autorizza inversioni, cross-rate, interpolazioni o parametri TenTrade stimati.

## Limiti V1

- Il validatore non autentica firme, documenti, account TenTrade o identità; verifica attestazioni esplicite e coerenza offline.
- Il journal dedicato conserva rapporti e azioni reject/revoke con trigger append-only e hash concatenati per evidenza. SQLite e il filesystem sottostante restano modificabili da un amministratore: i trigger proteggono le normali operazioni applicative, non forniscono immutabilità o non ripudio.
- Nessuna migrazione dello schema `economic_evidence` è richiesta o introdotta. I record esistenti rimangono invariati.
- Nessun collegamento a `EconomicModelV1`, Backtest, StrategyValidator, Portfolio, MT5 o promozione OOS.
- Il protocollo non sceglie il metodo di ricostruzione dei prezzi H4, i costi broker, la valuta conto o le soglie OOS.
