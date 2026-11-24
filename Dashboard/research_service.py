import sqlite3
from contextlib import closing
from pathlib import Path

from Dashboard.data_service import DATABASES
from Core.market_research import MarketResearch
from Core.pattern_analysis import PatternAnalysis
from Core.market_regime_analysis import MarketRegimeAnalysis
from Core.research_aggregator import ResearchAggregator


class ReadOnlyTradeDatabase:
    """Adattatore SQLite in sola lettura per MarketResearch."""

    def __init__(self, connection):
        self.connection = connection
        self.cursor = connection.cursor()

    def load_trades(self):
        rows = self.connection.execute(
            "SELECT * FROM trades ORDER BY id ASC"
        ).fetchall()

        return [dict(row) for row in rows]


def _safe_float(value, default=0.0):
    try:
        if value is None:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def load_research_data(mode="BACKTEST"):
    """
    Esegue la ricerca Phoenix sui dati storici.

    Il database viene aperto esclusivamente in lettura.
    Non inizializza CoreSystem e non esegue operazioni di trading.
    """

    if mode not in DATABASES:
        raise ValueError("Modalità database non valida.")

    db_path = DATABASES[mode].resolve()

    if not db_path.is_file():
        raise FileNotFoundError(
            f"Database non trovato: {db_path.name}"
        )

    uri = db_path.as_uri() + "?mode=ro"

    with closing(sqlite3.connect(uri, uri=True, timeout=10)) as connection:
        connection.row_factory = sqlite3.Row

        table = connection.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type='table' AND name='trades'"
        ).fetchone()

        if table is None:
            raise RuntimeError("Tabella trades non presente.")

        database = ReadOnlyTradeDatabase(connection)

        market_research = MarketResearch().analyze(database)

        trades = database.load_trades()

        normalized_trades = []

        for trade in trades:
            item = dict(trade)

            item["pnl"] = _safe_float(item.get("pnl"))
            item["duration"] = _safe_float(item.get("duration"))
            item["risk_reward"] = _safe_float(
                item.get("risk_reward")
            )

            normalized_trades.append(item)

        pattern_analysis = PatternAnalysis().analyze(
            normalized_trades
        )

        market_regime_analysis = MarketRegimeAnalysis().analyze(
            normalized_trades
        )

        result = ResearchAggregator().analyze(
            market_research=market_research,
            pattern_analysis=pattern_analysis,
            market_regime_analysis=market_regime_analysis
        )

    return {
        "mode": mode,
        "database": db_path.name,
        "total_trades": len(normalized_trades),
        "research": result
    }
