"""
========================================
PROJECT PHOENIX AI
Database Manager
Versione 5.1
========================================
"""

import sqlite3
import math
import json
from datetime import datetime, timezone

from Logs.logger import Logger


class DatabaseManager:

    TRADE_COLUMNS = (
        "id", "symbol", "side", "entry", "exit", "stop_loss",
        "initial_stop_loss", "take_profit", "size", "pnl", "status",
        "reason", "open_time", "close_time", "duration", "result",
        "risk_reward", "regime", "trade_id",
    )

    def __init__(self, database_path="phoenix_ai.db"):

        self.database_path = database_path

        Logger.success(
            f"Database Manager V5.1 inizializzato: {self.database_path}"
        )

        self.connection = sqlite3.connect(
            self.database_path
        )

        self.cursor = self.connection.cursor()

        self.create_tables()

    # =====================================
    # CREA TABELLA
    # =====================================

    def create_tables(self):

        self.cursor.execute("""

        CREATE TABLE IF NOT EXISTS trades(

            id INTEGER PRIMARY KEY AUTOINCREMENT,

            symbol TEXT,
            side TEXT,

            entry REAL,
            exit REAL,

            stop_loss REAL,
            initial_stop_loss REAL,
            take_profit REAL,

            size REAL,

            pnl REAL,

            status TEXT,
            reason TEXT,

            open_time TEXT,
            close_time TEXT,

            duration REAL,

            result TEXT,

            risk_reward REAL

        )

        """)

        self.connection.commit()

        self.migrate_schema_v6()
        self.migrate_schema_v7()
        self.migrate_schema_v8()
        self.create_runtime_position_tables()

    def create_runtime_position_tables(self):
        """Persist read-only snapshots of Phoenix-owned MT5 positions."""
        self.cursor.execute("""
            CREATE TABLE IF NOT EXISTS runtime_positions (
                ticket INTEGER PRIMARY KEY,
                symbol TEXT NOT NULL,
                side TEXT NOT NULL,
                entry REAL NOT NULL,
                stop_loss REAL,
                take_profit REAL,
                volume REAL NOT NULL,
                current_price REAL NOT NULL,
                profit REAL NOT NULL,
                current_risk REAL,
                base_currency TEXT,
                base_exposure REAL,
                quote_currency TEXT,
                quote_exposure REAL,
                account_currency TEXT,
                account_exposure REAL,
                magic INTEGER NOT NULL,
                observed_at TEXT NOT NULL
            )
        """)
        runtime_columns = {
            row[1] for row in self.cursor.execute(
                "PRAGMA table_info(runtime_positions)"
            ).fetchall()
        }
        runtime_migrations = {
            "current_risk": "REAL",
            "base_currency": "TEXT",
            "base_exposure": "REAL",
            "quote_currency": "TEXT",
            "quote_exposure": "REAL",
            "account_currency": "TEXT",
            "account_exposure": "REAL",
        }
        for column, definition in runtime_migrations.items():
            if column not in runtime_columns:
                self.cursor.execute(
                    f"ALTER TABLE runtime_positions ADD COLUMN {column} {definition}"
                )
        self.cursor.execute("""
            CREATE TABLE IF NOT EXISTS runtime_position_state (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                status TEXT NOT NULL,
                observed_at TEXT NOT NULL
            )
        """)
        self.connection.commit()

    def create_strategy_learning_table(self):
        """Create the additive, append-only store used by an approved policy."""
        self.cursor.execute("""
            CREATE TABLE IF NOT EXISTS strategy_learning_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_version INTEGER NOT NULL,
                strategy_key TEXT NOT NULL,
                strategy_json TEXT NOT NULL,
                validation_json TEXT NOT NULL,
                decision TEXT NOT NULL,
                policy_fingerprint TEXT,
                policy_json TEXT,
                created_at TEXT NOT NULL
            )
        """)
        learning_columns = {
            row[1] for row in self.cursor.execute(
                "PRAGMA table_info(strategy_learning_events)"
            ).fetchall()
        }
        if "policy_json" not in learning_columns:
            self.cursor.execute(
                "ALTER TABLE strategy_learning_events ADD COLUMN policy_json TEXT"
            )
        self.cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_strategy_learning_key_id
            ON strategy_learning_events(strategy_key, id)
        """)
        self.connection.commit()

    def save_strategy_learning_event(
        self,
        *,
        strategy_key,
        strategy_json,
        validation_json,
        decision,
        policy_fingerprint,
        policy_json,
        created_at=None,
    ):
        if decision not in {"LEARNED", "REJECTED", "ROLLED_BACK"}:
            raise ValueError("Decisione learning non valida.")
        if not isinstance(strategy_key, str) or not strategy_key:
            raise ValueError("Chiave strategia non valida.")
        if not isinstance(strategy_json, str) or not isinstance(validation_json, str):
            raise ValueError("Payload learning non valido.")
        if created_at is None:
            created_at = datetime.now(timezone.utc).isoformat()
        with self.connection:
            cursor = self.connection.execute(
                """INSERT INTO strategy_learning_events (
                       event_version, strategy_key, strategy_json,
                       validation_json, decision, policy_fingerprint,
                       policy_json, created_at
                   ) VALUES (1, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    strategy_key,
                    strategy_json,
                    validation_json,
                    decision,
                    policy_fingerprint,
                    policy_json,
                    str(created_at),
                ),
            )
            return int(cursor.lastrowid)

    def load_strategy_learning_events(self):
        exists = self.connection.execute(
            """SELECT 1 FROM sqlite_master
               WHERE type='table' AND name='strategy_learning_events'"""
        ).fetchone()
        if exists is None:
            return []
        return self.connection.execute(
            """SELECT id, event_version, strategy_key, strategy_json,
                      validation_json, decision, policy_fingerprint,
                      policy_json, created_at
               FROM strategy_learning_events ORDER BY id"""
        ).fetchall()

    def save_strategy_discovery_run(self, run_id, results, created_at=None):
        """Append an immutable, finite JSON snapshot of one discovery run."""
        if not isinstance(run_id, str) or not run_id.strip():
            raise ValueError("ID run Strategy Discovery non valido.")
        try:
            payload = json.dumps(
                results, sort_keys=True, separators=(",", ":"), allow_nan=False
            )
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError("Risultati Strategy Discovery non serializzabili.") from error
        if created_at is None:
            created_at = datetime.now(timezone.utc).isoformat()
        with self.connection:
            self.connection.execute("""
                CREATE TABLE IF NOT EXISTS strategy_discovery_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    event_type TEXT NOT NULL CHECK (event_type IN ('COMPLETED', 'ROLLED_BACK')),
                    payload_json TEXT NOT NULL,
                    reason TEXT,
                    created_at TEXT NOT NULL
                )
            """)
            exists = self.connection.execute(
                "SELECT 1 FROM strategy_discovery_events WHERE run_id=? AND event_type='COMPLETED'",
                (run_id,),
            ).fetchone()
            if exists:
                raise ValueError("Run Strategy Discovery già registrato.")
            cursor = self.connection.execute(
                """INSERT INTO strategy_discovery_events
                   (run_id, event_type, payload_json, reason, created_at)
                   VALUES (?, 'COMPLETED', ?, NULL, ?)""",
                (run_id, payload, str(created_at)),
            )
            return int(cursor.lastrowid)

    def rollback_strategy_discovery_run(self, run_id, reason="Manual rollback", created_at=None):
        """Append a revocation event; never deletes discovery history."""
        if not isinstance(run_id, str) or not run_id.strip():
            raise ValueError("ID run Strategy Discovery non valido.")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("Motivo rollback Strategy Discovery non valido.")
        if created_at is None:
            created_at = datetime.now(timezone.utc).isoformat()
        with self.connection:
            table = self.connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='strategy_discovery_events'"
            ).fetchone()
            if table is None:
                raise ValueError("Run Strategy Discovery inesistente.")
            completed = self.connection.execute(
                "SELECT 1 FROM strategy_discovery_events WHERE run_id=? AND event_type='COMPLETED'",
                (run_id,),
            ).fetchone()
            rolled_back = self.connection.execute(
                "SELECT 1 FROM strategy_discovery_events WHERE run_id=? AND event_type='ROLLED_BACK'",
                (run_id,),
            ).fetchone()
            if completed is None or rolled_back is not None:
                raise ValueError("Run Strategy Discovery inesistente o già revocato.")
            cursor = self.connection.execute(
                """INSERT INTO strategy_discovery_events
                   (run_id, event_type, payload_json, reason, created_at)
                   VALUES (?, 'ROLLED_BACK', '{}', ?, ?)""",
                (run_id, reason.strip(), str(created_at)),
            )
            return int(cursor.lastrowid)

    def load_strategy_discovery_runs(self, include_rolled_back=False):
        """Load valid completed snapshots, excluding revoked runs by default."""
        table = self.connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='strategy_discovery_events'"
        ).fetchone()
        if table is None:
            return []
        rows = self.connection.execute(
            """SELECT c.id, c.run_id, c.payload_json, c.created_at,
                      EXISTS (SELECT 1 FROM strategy_discovery_events r
                              WHERE r.run_id=c.run_id AND r.event_type='ROLLED_BACK')
               FROM strategy_discovery_events c
               WHERE c.event_type='COMPLETED' ORDER BY c.id"""
        ).fetchall()
        runs = []
        for event_id, run_id, payload_json, created_at, revoked in rows:
            if revoked and not include_rolled_back:
                continue
            try:
                payload = json.loads(payload_json, parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
            except (TypeError, ValueError, json.JSONDecodeError):
                continue
            runs.append({
                "event_id": event_id,
                "run_id": run_id,
                "results": payload,
                "created_at": created_at,
                "rolled_back": bool(revoked),
            })
        return runs

    @staticmethod
    def _runtime_number(value, field, *, positive=False, allow_none=False):
        if value is None and allow_none:
            return None
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError(f"{field} non valido.") from error
        if not math.isfinite(number) or (positive and number <= 0):
            raise ValueError(f"{field} non valido.")
        return number

    def save_mt5_position_snapshot(self, positions, status="fresh", observed_at=None):
        """Atomically replace the snapshot after a successful broker read.

        ``positions=None`` records an uncertain read without deleting the last
        known positions. An empty sequence is a confirmed empty snapshot.
        """
        if status not in {"fresh", "uncertain"}:
            raise ValueError("Stato snapshot non valido.")
        if observed_at is None:
            observed_at = datetime.now(timezone.utc).isoformat()
        observed_at = str(observed_at)
        if not observed_at:
            raise ValueError("Timestamp snapshot non valido.")

        normalized = None
        if positions is not None:
            if status != "fresh":
                raise ValueError("Uno snapshot incerto non può sostituire le posizioni.")
            normalized = []
            seen_tickets = set()
            for position in positions:
                if not isinstance(position, dict):
                    raise ValueError("Posizione runtime non valida.")
                try:
                    ticket = int(position.get("ticket") or 0)
                    magic = int(position.get("magic") or 0)
                except (TypeError, ValueError, OverflowError) as error:
                    raise ValueError("Ticket o magic runtime non valido.") from error
                symbol = str(position.get("symbol") or "").strip()
                side = str(position.get("side") or "").upper()
                if ticket <= 0 or ticket in seen_tickets or not symbol or side not in {"BUY", "SELL"}:
                    raise ValueError("Identità posizione runtime non valida.")
                seen_tickets.add(ticket)
                stop_loss = self._runtime_number(
                    position.get("stop_loss"), "stop_loss", allow_none=True
                )
                take_profit = self._runtime_number(
                    position.get("take_profit"), "take_profit", allow_none=True
                )
                current_risk = self._runtime_number(
                    position.get("current_risk"),
                    "current_risk",
                    allow_none=True,
                )
                if current_risk is not None and current_risk < 0:
                    raise ValueError("current_risk non valido.")
                base_currency = position.get("base_currency")
                quote_currency = position.get("quote_currency")
                base_exposure = self._runtime_number(
                    position.get("base_exposure"), "base_exposure", allow_none=True
                )
                quote_exposure = self._runtime_number(
                    position.get("quote_exposure"), "quote_exposure", allow_none=True
                )
                account_currency = position.get("account_currency")
                account_exposure = self._runtime_number(
                    position.get("account_exposure"),
                    "account_exposure",
                    allow_none=True,
                )
                exposure_fields = (
                    base_currency, quote_currency, base_exposure, quote_exposure
                )
                if any(value is not None for value in exposure_fields):
                    if any(value is None for value in exposure_fields):
                        raise ValueError("Esposizione runtime incompleta.")
                    base_currency = str(base_currency).strip().upper()
                    quote_currency = str(quote_currency).strip().upper()
                    if not base_currency or not quote_currency:
                        raise ValueError("Valuta esposizione runtime non valida.")
                if account_currency is not None or account_exposure is not None:
                    if account_currency is None or account_exposure is None:
                        raise ValueError("Esposizione valuta conto incompleta.")
                    account_currency = str(account_currency).strip().upper()
                    if not account_currency:
                        raise ValueError("Esposizione valuta conto non valida.")
                normalized.append((
                    ticket,
                    symbol,
                    side,
                    self._runtime_number(position.get("entry"), "entry", positive=True),
                    stop_loss if stop_loss and stop_loss > 0 else None,
                    take_profit if take_profit and take_profit > 0 else None,
                    self._runtime_number(position.get("volume"), "volume", positive=True),
                    self._runtime_number(position.get("current_price"), "current_price", positive=True),
                    self._runtime_number(position.get("profit"), "profit"),
                    current_risk,
                    base_currency,
                    base_exposure,
                    quote_currency,
                    quote_exposure,
                    account_currency,
                    account_exposure,
                    magic,
                    observed_at,
                ))

        with self.connection:
            if normalized is not None:
                self.cursor.execute("DELETE FROM runtime_positions")
                self.cursor.executemany(
                    """INSERT INTO runtime_positions (
                        ticket, symbol, side, entry, stop_loss, take_profit,
                        volume, current_price, profit, current_risk,
                        base_currency, base_exposure, quote_currency, quote_exposure,
                        account_currency, account_exposure, magic, observed_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    normalized,
                )
            self.cursor.execute(
                """INSERT INTO runtime_position_state (id, status, observed_at)
                   VALUES (1, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                       status=excluded.status, observed_at=excluded.observed_at""",
                (status, observed_at),
            )
        return True

    def load_mt5_position_snapshot(self):
        state = self.cursor.execute(
            "SELECT status, observed_at FROM runtime_position_state WHERE id=1"
        ).fetchone()
        if state is None:
            return None
        positions = self.cursor.execute(
            """SELECT ticket, symbol, side, entry, stop_loss, take_profit,
                      volume, current_price, profit, current_risk,
                      base_currency, base_exposure, quote_currency, quote_exposure,
                      account_currency, account_exposure,
                      magic, observed_at
               FROM runtime_positions ORDER BY ticket"""
        ).fetchall()
        return {
            "status": state[0],
            "observed_at": state[1],
            "positions": [dict(zip(
                ("ticket", "symbol", "side", "entry", "stop_loss", "take_profit",
                 "volume", "current_price", "profit", "current_risk",
                 "base_currency", "base_exposure", "quote_currency", "quote_exposure",
                 "account_currency", "account_exposure",
                 "magic", "observed_at"),
                row,
            )) for row in positions],
        }

    # =====================================
    # DATABASE SCHEMA V6
    # =====================================

    def migrate_schema_v6(self):

        self.cursor.execute(
            "PRAGMA table_info(trades)"
        )

        columns = {
            row[1]
            for row in self.cursor.fetchall()
        }

        if "initial_stop_loss" not in columns:

            self.cursor.execute(
                "ALTER TABLE trades ADD COLUMN initial_stop_loss REAL"
            )

            Logger.info(
                "Database Schema V6: aggiunta initial_stop_loss."
            )

        if "size" not in columns:

            self.cursor.execute(
                "ALTER TABLE trades ADD COLUMN size REAL"
            )

            Logger.info(
                "Database Schema V6: aggiunta size."
            )

        self.connection.commit()

    # =====================================
    # DATABASE SCHEMA V7
    # =====================================

    def migrate_schema_v7(self):

        self.cursor.execute(
            "PRAGMA table_info(trades)"
        )

        columns = {
            row[1]
            for row in self.cursor.fetchall()
        }

        if "regime" not in columns:

            self.cursor.execute(
                "ALTER TABLE trades ADD COLUMN regime TEXT"
            )

            Logger.info(
                "Database Schema V7: aggiunta regime."
            )

        self.connection.commit()

    # =====================================
    # DATABASE SCHEMA V8 - IDEMPOTENT TRADES
    # =====================================

    def migrate_schema_v8(self):
        self.cursor.execute("PRAGMA table_info(trades)")
        columns = {row[1] for row in self.cursor.fetchall()}

        if "trade_id" not in columns:
            self.cursor.execute("ALTER TABLE trades ADD COLUMN trade_id TEXT")

        self.cursor.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_trades_trade_id "
            "ON trades(trade_id) WHERE trade_id IS NOT NULL"
        )
        self.connection.commit()

    # =====================================
    # SALVA
    # =====================================

    def save_trade(self, trade):
        values = (
            trade["symbol"],
            trade["side"],
            trade["entry"],
            trade["exit"],
            trade["stop_loss"],
            trade.get("initial_stop_loss", trade["stop_loss"]),
            trade["take_profit"],
            trade.get("size", 0.0),
            trade["pnl"],
            trade["status"],
            trade["reason"],
            str(trade["open_time"]),
            str(trade["close_time"]),
            trade["duration"],
            trade["result"],
            trade["risk_reward"],
            (
                trade.get("regime", {}).get("regime")
                if isinstance(trade.get("regime"), dict)
                else trade.get("regime")
            ),
            str(trade["trade_id"]) if trade.get("trade_id") is not None else None,
        )

        try:
            self.cursor.execute(
                """
                INSERT INTO trades(
                    symbol, side, entry, exit, stop_loss, initial_stop_loss,
                    take_profit, size, pnl, status, reason, open_time,
                    close_time, duration, result, risk_reward, regime, trade_id
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                values,
            )
        except sqlite3.IntegrityError:
            trade_id = trade.get("trade_id")
            if trade_id is not None and self.has_trade(trade_id):
                return False
            raise

        self.connection.commit()
        return self.cursor.rowcount == 1

    def has_trade(self, trade_id):
        if trade_id is None:
            return False
        self.cursor.execute(
            "SELECT 1 FROM trades WHERE trade_id = ? LIMIT 1",
            (str(trade_id),),
        )
        return self.cursor.fetchone() is not None

    # =====================================
    # ELENCO
    # =====================================

    def load_trades(self):

        self.cursor.execute(

            "SELECT " + ", ".join(self.TRADE_COLUMNS)
            + " FROM trades ORDER BY id DESC"

        )

        return self.cursor.fetchall()

    # =====================================
    # STATISTICHE
    # =====================================

    def count(self):

        self.cursor.execute(

            "SELECT COUNT(*) FROM trades"

        )

        return self.cursor.fetchone()[0]

    def wins(self):

        self.cursor.execute(

            "SELECT COUNT(*) FROM trades WHERE pnl>0"

        )

        return self.cursor.fetchone()[0]

    def losses(self):

        self.cursor.execute(

            "SELECT COUNT(*) FROM trades WHERE pnl<0"

        )

        return self.cursor.fetchone()[0]

    def breakeven(self):

        self.cursor.execute(

            "SELECT COUNT(*) FROM trades WHERE pnl=0"

        )

        return self.cursor.fetchone()[0]

    def total_profit(self):

        self.cursor.execute(

            "SELECT SUM(pnl) FROM trades"

        )

        value = self.cursor.fetchone()[0]

        return 0 if value is None else round(value,2)

    def gross_profit(self):

        self.cursor.execute(

            "SELECT SUM(pnl) FROM trades WHERE pnl>0"

        )

        value = self.cursor.fetchone()[0]

        return 0 if value is None else round(value,2)

    def gross_loss(self):

        self.cursor.execute(

            "SELECT SUM(pnl) FROM trades WHERE pnl<0"

        )

        value = self.cursor.fetchone()[0]

        return 0 if value is None else round(abs(value),2)

    def best_trade(self):

        self.cursor.execute(

            "SELECT MAX(pnl) FROM trades"

        )

        value = self.cursor.fetchone()[0]

        return 0 if value is None else round(value,2)

    def worst_trade(self):

        self.cursor.execute(

            "SELECT MIN(pnl) FROM trades"

        )

        value = self.cursor.fetchone()[0]

        return 0 if value is None else round(value,2)

    def average_profit(self):

        self.cursor.execute(

            "SELECT AVG(pnl) FROM trades"

        )

        value = self.cursor.fetchone()[0]

        return 0 if value is None else round(value,2)

    def profit_factor(self):

        gp = self.gross_profit()

        gl = self.gross_loss()

        if gl == 0:

            return 0

        return round(gp/gl,2)

    def win_rate(self):

        total = self.wins()+self.losses()

        if total == 0:

            return 0

        return round(

            self.wins()*100/total,

            2

        )

    # =====================================
    # RESET
    # =====================================

    def reset(self):

        self.cursor.execute(

            "DELETE FROM trades"

        )

        self.connection.commit()

        Logger.warning(

            "Database azzerato."

        )

    # =====================================
    # CLOSE
    # =====================================

    def close(self):

        self.connection.close()
