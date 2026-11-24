# Project Phoenix AI

Phoenix AI è in sviluppo. La configurazione supportata in questo checkpoint resta `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False`; l’EA resta disabilitato. La dashboard è storica e read-only. Nessun comando di avvio qui sotto invia ordini o abilita LIVE.

## Requisiti e ambienti

Il progetto è stato verificato con Python 3.14.6. Le dipendenze dirette sono divise per uso:

- `requirements.txt`: provider dati Yahoo e pandas per il core;
- `requirements-dashboard.txt`: dipendenze core e Streamlit per la dashboard;
- `requirements-release.txt`: profilo runtime combinato core, dashboard e adapter MT5;
- `requirements-test.txt`: profilo runtime release più pytest;
- `requirements-test-lock-win-py314.txt`: snapshot completo delle versioni installate nel venv candidato Windows/Python 3.14.6 (runtime, dashboard, MT5 e test);
- `requirements-mt5.txt`: dipendenza Windows opzionale per l’adapter MT5. Non contiene credenziali e non abilita il trading.

I manifesti fissano le versioni dirette; il lock `requirements-test-lock-win-py314.txt` fissa le 50 distribuzioni verificate per Windows/Python 3.14.6. Il 19/11/2026 il lock è stato installato in un venv indipendente nuovo; `pip freeze` corrisponde esattamente alle 50 voci e `pip check` è passato. Riesecuzione sul worktree corrente il 20/11/2026: suite completa **365 passed, 3 warning Pandas in 72.50s**, senza skip; `compileall` mirato e `git diff --check` passati. I warning sono deprecazioni Pandas nello smoke test Streamlit. Questa verifica non effettua cutover né rollback nell'host target.

## Ambiente core e dati

Da PowerShell, nella root del repository:

```powershell
python -m venv .venv_core
.venv_core\Scripts\python.exe -m pip install --upgrade pip
.venv_core\Scripts\python.exe -m pip install -r requirements.txt
```

## Profilo runtime 1.0

```powershell
python -m venv .venv_release
.venv_release\Scripts\python.exe -m pip install --upgrade pip
.venv_release\Scripts\python.exe -m pip install -r requirements-release.txt
.venv_release\Scripts\python.exe run_dashboard.py
```

Avviare dalla root del repository: i percorsi degli archivi BACKTEST/PAPER sono relativi alla directory corrente. La dashboard non crea archivi mancanti, non si connette a MT5 e non invia ordini. Su Windows il launcher stampa CTRL+BREAK come comando di arresto verificato.

## Test isolati

```powershell
python -m venv .venv_test
.venv_test\Scripts\python.exe -m pip install --upgrade pip
.venv_test\Scripts\python.exe -m pip install -r requirements-test.txt
# Per riprodurre il set di versioni verificato su Windows/Python 3.14.6:
# .venv_test\Scripts\python.exe -m pip install -r requirements-test-lock-win-py314.txt
.venv_test\Scripts\python.exe -m pip check
.venv_test\Scripts\python.exe -m pytest -p no:cacheprovider --basetemp .pytest-release-test Tests -q
```

`Tests/test_mt5_connection.py` è uno script manuale: pytest importa il modulo ma non chiama `main()`, quindi non avvia una connessione. `Tests/test_demo_safety_gate.py` è un test unitario che sostituisce il broker con un mock. Non lanciare lo script manuale senza sessione MT5 autorizzata. Il profilo test include Streamlit e quindi esegue anche lo smoke test AppTest della dashboard.

## Adapter MT5 (opzionale)

Per un profilo core senza adapter, installare la dipendenza MT5 solo quando si deve svilupparlo:

```powershell
.venv_core\Scripts\python.exe -m pip install -r requirements-mt5.txt
```

Le credenziali devono restare locali e mai essere copiate nei documenti o nel repository. Il percorso standard resta DEMO con gate MT5 disabilitato; l’installazione del pacchetto non autorizza connessioni né ordini.

### Controllo dell’autonomia DEMO

Phoenix prende le decisioni sui segnali dal proprio motore; non è necessario chiedere a ChatGPT cosa aprire o chiudere. L’autorizzazione operativa resta sotto il controllo dell’operatore tramite due gate indipendenti:

- **Motore Python:** `MODE` deve essere `DEMO` e `MT5_DEMO_TRADING_ENABLED` in `Config/settings.py` deve essere `True`. Per applicare un cambiamento alla configurazione Python, fermare e riavviare il processo. Con `False`, `MT5Broker` blocca apertura e chiusura.
- **Expert Advisor nativo MT5:** `InpEnableTrading` nelle proprietà dell’EA deve essere attivato in MT5. Il valore predefinito nel sorgente è `false`; il gate dell’EA non abilita il motore Python e viceversa.

Per mantenere il sistema fermo, lasciare entrambi disabilitati e verificare che il conto MT5 sia DEMO prima di avviare un motore. Per abilitare un percorso, l’operatore agisce sul relativo gate e sulle protezioni di rischio; il programma decide autonomamente simbolo, direzione e momento secondo la propria strategia. Questo checkpoint non avvia il trading: `MODE=DEMO`, `MT5_DEMO_TRADING_ENABLED=False` e `InpEnableTrading=false`.

## Backup del database

Usare `Database/database_backup.py` per creare una copia SQLite verificata o ripristinare su un nuovo percorso. La procedura è descritta in [Docs/DATABASE_BACKUP_RECOVERY.md](Docs/DATABASE_BACKUP_RECOVERY.md). L’helper rifiuta di sovrascrivere destinazioni esistenti.
