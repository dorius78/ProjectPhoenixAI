"""Phoenix Paper lifecycle schema V4 candidate.

Offline schema contract. No automatic migration.
"""

PAPER_SCHEMA_VERSION = 4

PAPER_SCHEMA_STATEMENTS = (
    """
    CREATE TABLE paper_openings (
        account_scope_id TEXT NOT NULL,
        server_id TEXT NOT NULL,
        position_id TEXT NOT NULL,
        account_currency TEXT NOT NULL,
        trade_id TEXT NOT NULL,
        opening_revision INTEGER NOT NULL
            CHECK (opening_revision >= 1),
        opened_at TEXT NOT NULL,
        payload TEXT NOT NULL,
        payload_digest TEXT NOT NULL,
        PRIMARY KEY (
            account_scope_id, server_id, position_id
        ),
        UNIQUE (
            account_scope_id, server_id, trade_id
        )
    )
    """,
    """
    CREATE TABLE paper_closures (
        account_scope_id TEXT NOT NULL,
        server_id TEXT NOT NULL,
        position_id TEXT NOT NULL,
        accounting_revision INTEGER NOT NULL
            CHECK (accounting_revision >= 2),
        closed_at TEXT NOT NULL,
        net_pnl TEXT NOT NULL,
        payload TEXT NOT NULL,
        payload_digest TEXT NOT NULL,
        PRIMARY KEY (
            account_scope_id, server_id, position_id
        ),
        FOREIGN KEY (
            account_scope_id, server_id, position_id
        ) REFERENCES paper_openings (
            account_scope_id, server_id, position_id
        )
    )
    """,
)

PAPER_PROTECTION_STATEMENTS = (
    """
    CREATE TRIGGER paper_single_active_position
    BEFORE INSERT ON paper_openings
    WHEN EXISTS (
        SELECT 1 FROM paper_openings AS o
        WHERE o.account_scope_id = NEW.account_scope_id
          AND o.server_id = NEW.server_id
          AND NOT EXISTS (
              SELECT 1 FROM paper_closures AS c
              WHERE c.account_scope_id = o.account_scope_id
                AND c.server_id = o.server_id
                AND c.position_id = o.position_id
          )
    )
    BEGIN
        SELECT RAISE(ABORT, 'PAPER_POSITION_ALREADY_ACTIVE');
    END
    """,
)

for _table in ("paper_openings", "paper_closures"):
    for _action in ("UPDATE", "DELETE"):
        PAPER_PROTECTION_STATEMENTS += (
            f"""
            CREATE TRIGGER {_table}_no_{_action.lower()}
            BEFORE {_action} ON {_table}
            BEGIN
                SELECT RAISE(ABORT, 'PAPER_HISTORY_IMMUTABLE');
            END
            """,
        )

PAPER_SCHEMA_STATEMENTS += PAPER_PROTECTION_STATEMENTS

PAPER_REPLACEMENT_STATEMENTS = (
    """
    CREATE TRIGGER paper_openings_no_replace
    BEFORE INSERT ON paper_openings
    WHEN EXISTS (
        SELECT 1 FROM paper_openings
        WHERE account_scope_id = NEW.account_scope_id
          AND server_id = NEW.server_id
          AND (
              position_id = NEW.position_id
              OR trade_id = NEW.trade_id
          )
    )
    BEGIN
        SELECT RAISE(ABORT, 'PAPER_OPENING_ALREADY_EXISTS');
    END
    """,
    """
    CREATE TRIGGER paper_closures_no_replace
    BEFORE INSERT ON paper_closures
    WHEN EXISTS (
        SELECT 1 FROM paper_closures
        WHERE account_scope_id = NEW.account_scope_id
          AND server_id = NEW.server_id
          AND position_id = NEW.position_id
    )
    BEGIN
        SELECT RAISE(ABORT, 'PAPER_CLOSURE_ALREADY_EXISTS');
    END
    """,
)

PAPER_SCHEMA_STATEMENTS += PAPER_REPLACEMENT_STATEMENTS


# V5 candidate: append-only position protection history.
PAPER_PROTECTION_SCHEMA_VERSION = 5

PAPER_DYNAMIC_PROTECTION_STATEMENTS = (
    """
    CREATE TABLE paper_position_protections (
        account_scope_id TEXT NOT NULL,
        server_id TEXT NOT NULL,
        position_id TEXT NOT NULL,
        sequence INTEGER NOT NULL CHECK (sequence >= 1),
        evaluated_at TEXT NOT NULL,
        opening_digest TEXT NOT NULL,
        previous_digest TEXT NOT NULL,
        payload TEXT NOT NULL,
        payload_digest TEXT NOT NULL,
        PRIMARY KEY (
            account_scope_id, server_id, position_id, sequence
        ),
        FOREIGN KEY (
            account_scope_id, server_id, position_id
        ) REFERENCES paper_openings (
            account_scope_id, server_id, position_id
        )
    )
    """,
    """
    CREATE TRIGGER paper_protection_no_replace
    BEFORE INSERT ON paper_position_protections
    WHEN EXISTS (
        SELECT 1 FROM paper_position_protections
        WHERE account_scope_id = NEW.account_scope_id
          AND server_id = NEW.server_id
          AND position_id = NEW.position_id
          AND sequence = NEW.sequence
    )
    BEGIN
        SELECT RAISE(ABORT, 'PAPER_PROTECTION_ALREADY_EXISTS');
    END
    """,
    """
    CREATE TRIGGER paper_protection_closed_position
    BEFORE INSERT ON paper_position_protections
    WHEN EXISTS (
        SELECT 1 FROM paper_closures
        WHERE account_scope_id = NEW.account_scope_id
          AND server_id = NEW.server_id
          AND position_id = NEW.position_id
    )
    BEGIN
        SELECT RAISE(ABORT, 'PAPER_POSITION_ALREADY_CLOSED');
    END
    """,
)

for _action in ("UPDATE", "DELETE"):
    PAPER_DYNAMIC_PROTECTION_STATEMENTS += (
        f"""
        CREATE TRIGGER paper_protection_no_{_action.lower()}
        BEFORE {_action} ON paper_position_protections
        BEGIN
            SELECT RAISE(ABORT, 'PAPER_PROTECTION_IMMUTABLE');
        END
        """,
    )

PAPER_SCHEMA_V5_STATEMENTS = (
    PAPER_SCHEMA_STATEMENTS
    + PAPER_DYNAMIC_PROTECTION_STATEMENTS
)
