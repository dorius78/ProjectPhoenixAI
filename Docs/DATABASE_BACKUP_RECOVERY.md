# Backup e ripristino del journal SQLite

Il modulo `Database/database_backup.py` crea copie consistenti con l’API SQLite online backup. L’operazione verifica `PRAGMA integrity_check` sulla sorgente e sulla copia. La destinazione viene pubblicata solo dopo la verifica e non viene mai sovrascritta; backup e ripristino richiedono quindi un nuovo percorso in una directory esistente sullo stesso volume del file temporaneo.

## Backup

Da PowerShell, con l’interprete dell’ambiente Python del progetto:

```powershell
.venv_release\Scripts\python.exe -c "from Database.database_backup import backup_database; print(backup_database(r'<percorso-db-sorgente>', r'<percorso-nuovo-backup>'))"
```

## Ripristino senza sostituzione

Ripristinare prima su un nuovo percorso e verificare l’applicazione su quella copia. L’helper non sostituisce il database originale:

```powershell
.venv_release\Scripts\python.exe -c "from Database.database_backup import restore_database; print(restore_database(r'<percorso-backup-verificato>', r'<percorso-nuovo-db-ripristinato>'))"
```

Se la destinazione esiste già, il comando fallisce senza modificarla. Errori SQLite o copie con integrità non valida non vengono pubblicati. Un cambio del database usato dall’applicazione è un’operazione separata: chiudere l’applicazione, verificare la copia ripristinata e configurare esplicitamente il nuovo percorso secondo il deployment locale. Non usare un ripristino come sovrascrittura in-place.

## Verifica disponibile

`Tests/test_database_backup.py` copre round-trip, destinazione esistente e sorgente corrotta. `Tests/test_database_restore_dashboard_integration.py` verifica inoltre backup e restore in un percorso temporaneo `clean-install/data`, apertura read-only dalla dashboard, metriche attese e `PRAGMA integrity_check=ok`; test mirati complessivi: 13 passati. Questa integrazione non equivale al cutover di produzione né certifica un backup di un database operativo reale.
