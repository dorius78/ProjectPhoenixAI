# Procedura di staging, rilascio e rollback

Questa procedura separa i controlli riproducibili in staging dal cutover operativo. La presenza della procedura non prova che un rilascio o un rollback reali siano stati eseguiti.

## Vincoli del checkpoint

- Mantenere `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False` e `InpEnableTrading=false`.
- Non collegare MT5 durante installazione, staging, avvio dashboard o rollback.
- Non copiare credenziali, database operativi, log sensibili o backup nel bundle sorgente.
- Eseguire le prove in una copia di staging separata, preservando checkout e file locali.
- Usare percorsi nuovi per backup e restore; l'helper SQLite rifiuta la sovrascrittura.

## Staging riproducibile su Windows

Da PowerShell nella root della copia sorgente:

```powershell
py -3.14 -m venv .venv_release
.venv_release\Scripts\python.exe -m pip install --upgrade pip
.venv_release\Scripts\python.exe -m pip install -r requirements-release.txt
.venv_release\Scripts\python.exe -m pip check
.venv_release\Scripts\python.exe run_dashboard.py --host 127.0.0.1 --port 18776
```

Per costruire un bundle sorgente candidato dalla allowlist runtime, senza database, log, backup o credenziali operative:

```powershell
.venv_lock_independent_20261119\Scripts\python.exe Scripts\build_release_bundle.py --output .release_artifacts\phoenix-ai-source.zip
```

Il builder rifiuta di sovrascrivere un file esistente e inserisce `MANIFEST.sha256`. Il bundle usa la versione dichiarata in `Config/settings.py`; finché questa è `0.0.1` e i criteri 1.0 restano aperti, l'artefatto è solo un candidato sorgente, non un rilascio 1.0. Il test `Tests/test_release_bundle.py` verifica esclusioni, manifest e avvio/arresto della dashboard dall'archivio estratto su fixture sintetiche.

Artefatto costruito il 19/11/2026: `.release_artifacts/phoenix-ai-0.0.1-candidate-final.zip`, 128 file, SHA-256 `9ba4b30b1ca27a301252aa490850508717e120ce0cc5efdf7b0bf87cd1815295`. La prova di estrazione/avvio è su fixture in staging; target operativo e rollback applicativo restano distinti.

Aprire `http://127.0.0.1:18776` e verificare schermata, modalità e archivi sintetici BACKTEST/PAPER. Non usare archivi operativi. Arrestare con CTRL+BREAK, il segnale verificato dal test lifecycle Windows, quindi controllare exit code, processo e listener. Il launcher usa i gestori SIGINT/SIGBREAK del bootstrap Streamlit. Ctrl+C inviato dai PTY Codex provati non è stato inoltrato; non è il comando documentato per questa release.

Il lock `requirements-test-lock-win-py314.txt` è stato installato il 19/11/2026 in `.venv_lock_independent_20261119`, un venv nuovo separato. L'installazione è riuscita, il freeze coincide esattamente con 50 distribuzioni e `pip check` è passato. L'ultima suite completa, inclusi i test bundle rilascio, intervallo UTC/spread provider, sicurezza import e launcher, ha restituito **349 passed, 3 warning in 51.79s**, nessuno skip, usando Python 3.14.6. La dashboard è stata aperta nel browser su fixture temporanee e il PDF è stato scaricato. La verifica non sostituisce il deploy/cutover target.

## Checklist di cutover

Il cutover resta non eseguito. Prima di autorizzarlo nell'ambiente target:

1. Registrare revisione sorgente, versione Python, dipendenze, host, percorsi dati e responsabile rollback.
2. Verificare gate DEMO e EA disabilitati senza esporre segreti.
3. Fermare il servizio precedente con una procedura che permetta di osservare exit code e stato processo.
4. Creare un backup SQLite in un percorso nuovo e verificarne l'integrità; conservare l'originale.
5. Installare il candidato in ambiente isolato, eseguire `pip check`, suite completa e smoke dashboard su archivi sintetici.
6. Avviare il candidato solo sull'interfaccia prevista per l'ambiente; verificare health check, log senza segreti, sola lettura e accesso agli archivi previsti.
7. Registrare esito, timestamp, versione, evidenze e responsabile. Dichiarare cutover completato solo dopo aver verificato il nuovo processo e i dati.

Bind, porte, gestore servizio, percorso installazione e archivi dipendono dall'ambiente target; l'indirizzo loopback e la porta sopra sono solo per staging locale.

## Rollback

Il rollback applicativo end-to-end non è stato provato. Prima del cutover identificare una revisione precedente e verificarne la compatibilità DB. In caso di errore: fermare il candidato e verificarne l'uscita; ripristinare la revisione precedente in una directory separata; se serve recuperare il DB, usare `restore_database()` su un percorso nuovo; controllare integrità e smoke in staging; riavviare solo dopo la verifica. Non sostituire il DB in-place né effettuare migrazioni inverse non documentate. Registrare tempi, revisione ripristinata e integrità osservata.

Il probe disponibile verifica che il `DatabaseManager` della revisione base legga uno schema V8 sintetico e inserisca un record legacy. Non prova il rollback di Core, dashboard, processi o dati operativi.

## Criteri ancora aperti

- arresto CLI affidabile e osservabile nel wrapper scelto;
- cutover e rollback applicativi end-to-end nell'ambiente target;
- protocollo economico OOS approvato e configurato prima di valutazioni o promozioni.

Verifica successiva 19/11/2026: aggiunta regressione che richiede il rifiuto di `MT5Broker.execute()` prima di qualsiasi API MT5 con il gate chiuso. Suite completa: **339 passed, 3 warning in 56.37s**, nessuno skip; `compileall` mirato e `git diff --check` PASS. Questa verifica non ha eseguito un cutover target.

Verifica staging aggiornata 19/11: il launcher proviene da un bundle candidato allowlist estratto, senza credenziali operative, database o backup; HTTP 200 e arresto CTRL+BREAK/exit 0 PASS. La suite completa più recente: **349 passed, 3 warning in 51.79s**, nessuno skip. Il bundle usa il venv già verificato; installazione e cutover/rollback nel target restano aperti.

Verifica 20/11/2026 del bundle corrente `.release_artifacts/phoenix-ai-0.0.1-candidate-fail-closed-pnl-20261120.zip`: manifest e 128 hash sorgenti validi; staging temporaneo con soli database sintetici, dashboard HTTP 200, CTRL+BREAK/exit 0 e pulizia staging verificati. SHA-256 archivio `4155080864aa125a29530dfa23c0646da5fa6eda5d94452deba6e20c730cca93`. Questo smoke non prova installazione su host target né rollback applicativo end-to-end.

Bundle successivo del 20/11/2026, dopo l'allineamento dei report PnL: `.release_artifacts/phoenix-ai-0.0.1-candidate-pnl-labels-20261120.zip`, SHA-256 `456659692a6aadcdc84f2e21e9de78a8f5eef1bb9f772d00a9ef674322e05e0f`. Manifest, gate DEMO, esclusioni e smoke sull'archivio esatto (HTTP 200, CTRL+BREAK/exit 0) verificati. Resta candidato 0.0.1; cutover/rollback nel target ancora aperti.

Bundle aggiornato 20/11/2026 con selezione sequenziale del simbolo: `.release_artifacts/phoenix-ai-0.0.1-candidate-sequential-scope-20261120.zip`, SHA-256 `e50e0577928f59809ed1174358e97fee3fe716b67d561e71df6c278d38884b2c`. Manifest, esclusioni, gate, perimetro aggiornato e smoke esatto (HTTP 200, CTRL+BREAK/exit 0) verificati. Non è un forward test, cutover o rollback target.

Riesecuzione sul worktree corrente 20/11/2026: test mirati di chiusura MT5 fail-closed, idempotenza DB, backtest/Core, selezione sequenziale e validatore **54 passed in 24.14s**; suite completa **365 passed, 3 warning Pandas in 72.50s**, nessuno skip. La suite include lo smoke su bundle appena generato in staging (fixture DB, HTTP 200, CTRL+BREAK/exit 0); `compileall` mirato e `git diff --check` PASS. Gate `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`, EA `InpEnableTrading=false`. Nessuna connessione MT5 né ordine. Queste prove staging non sostituiscono il cutover e rollback end-to-end sull'host target.
