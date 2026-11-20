# Economic Evidence Audit Journal V1

**Stato:** journal tecnico isolato; nessuna evidenza economica reale o identità di revisore è stata autenticata.

## Scopo e separazione

`Database/economic_evidence_audit_journal.py` conserva snapshot JSON dei rapporti offline e una sequenza di eventi umani `REVIEW`, `APPROVE`, `REJECT` e `REVOKE`. Il file SQLite deve essere dedicato al journal. L’inizializzazione rifiuta database contenenti tabelle estranee e non modifica l’Evidence Store o il database operativo.

Il journal non aggiorna `economic_evidence`, non assegna `HISTORICAL_VERIFIED`, non seleziona condizioni economiche e non si collega a EconomicModelV1, Backtest, Portfolio, broker o trading. Ogni risposta di audit dichiara `model_eligible=false`. `APPROVE` registra un atto dichiarato, non costituisce autorizzazione del modello o una garanzia di autenticità.

## Schema versione 1

`PRAGMA user_version=1`; le tabelle sono `verification_reports` e `verification_events`.

- `verification_reports`: sequenza, ID rapporto, SHA-256 del JSON canonico, versione protocollo, timestamp UTC di registrazione e payload JSON del rapporto.
- `verification_events`: sequenza, UUID evento, ID/hash evidenza, ID/hash rapporto referenziato, esito formale, tipo decisione, revisore e riferimento documentale non segreti, timestamp UTC, motivazione, versione protocollo, hash decisione, hash evento precedente per la stessa evidenza e hash evento.
- Chiavi/indici unici impediscono duplicati di report e decisioni identiche. Foreign key e controlli applicativi rifiutano riferimenti a report assenti, hash discordanti e record evidenza assenti dal rapporto.
- Trigger SQLite impediscono UPDATE/DELETE nelle normali operazioni. Gli eventi sono collegati da hash in ordine di inserimento per evidenza; `verify_integrity()` ricalcola hash e collegamenti e segnala alterazioni.

Timestamp di decisione sono normalizzati a UTC e devono essere non decrescenti per ciascuna evidenza. `APPROVE` richiede un rapporto con `FORMALLY_CHECKED`; l’approvazione senza verifica formale viene rifiutata. `REVOKE` viene aggiunto come nuovo evento, senza riscrivere l’approvazione. `audit_evidence()` segnala sequenze incoerenti, ad esempio REJECT dopo APPROVE, e non elimina eventi.

## Uso

1. Ottenere un rapporto da `EconomicEvidenceVerifier.validate(...).to_dict()`.
2. Registrarlo con `record_report(report_id, report, recorded_at_utc=...)`; l’ID deve essere non segreto e il journal restituisce l’hash calcolato.
3. Aggiungere l’atto con `append_event(...)`, riferendo ID/hash del rapporto e ID/hash dell’evidenza, esito formale, decisione, revisore, documento, timestamp, motivazione e versione protocollo.
4. Leggere con `list_reports()`, `list_events()` o `audit_evidence(...)`; controllare `verify_integrity()` dopo apertura/trasferimento del file.

Il journal rifiuta identificativi/riferimenti riconoscibili come potenziali segreti o numeri di conto. Non memorizzare credenziali, token, login, numeri conto o documenti sensibili; conservare i documenti originali in un archivio autorizzato e usare solo riferimenti non segreti.

## Limiti di sicurezza

SQLite append-only protegge dai normali UPDATE/DELETE attraverso l’applicazione. **Non è un registro immutabile contro un amministratore del filesystem o del database**, che può sostituire il file, rimuovere trigger o riscrivere dati e hash. La concatenazione hash aiuta a rilevare modifiche non ricalcolate, ma non dà non ripudio se chi altera il DB può ricalcolare la catena. Per garanzie più forti servono storage esterno controllato/WORM, firma digitale o servizio indipendente, gestione chiavi e autenticazione dei revisori: non sono implementati in V1.

Il campo revisore è un identificativo dichiarato, non una prova d’identità o un’autenticazione. I test usano solo dati sintetici. Nessuna fonte TenTrade è stata verificata. Non è previsto alcun adattamento automatico dal journal allo stato `HISTORICAL_VERIFIED`.
