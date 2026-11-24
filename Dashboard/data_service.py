"""Read-only dashboard queries for historical backtest and paper databases."""

import math
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from Config.settings import LIVE_DATABASE, START_BALANCE


DATABASES = {
    "BACKTEST": Path("phoenix_backtest_h4.db"),
    "PAPER": Path("phoenix_paper.db"),
}
RUNTIME_DATABASE = Path(LIVE_DATABASE)


def load_runtime_positions(database_path=None, max_age_seconds=120, now=None):
    """Read the last persisted MT5 snapshot without connecting to the broker."""
    try:
        max_age_seconds = float(max_age_seconds)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError("max_age_seconds non valido.") from error
    if not math.isfinite(max_age_seconds) or max_age_seconds <= 0:
        raise ValueError("max_age_seconds deve essere positivo e finito.")

    db_path = Path(database_path) if database_path is not None else RUNTIME_DATABASE
    unavailable = {
        "status": "unavailable",
        "observed_at": None,
        "age_seconds": None,
        "positions": [],
        "current_risk": None,
        "current_exposure": None,
        "exposure_by_currency": None,
    }
    if not db_path.is_file():
        return unavailable

    try:
        uri = db_path.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            tables = {
                row[0] for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            if not {"runtime_positions", "runtime_position_state"} <= tables:
                return unavailable
            state = connection.execute(
                "SELECT status, observed_at FROM runtime_position_state WHERE id=1"
            ).fetchone()
            if state is None:
                return unavailable
            position_columns = {
                row[1] for row in connection.execute(
                    "PRAGMA table_info(runtime_positions)"
                ).fetchall()
            }
            required_columns = (
                "ticket", "symbol", "side", "entry", "stop_loss", "take_profit",
                "volume", "current_price", "profit", "magic", "observed_at",
            )
            if not set(required_columns) <= position_columns:
                return unavailable
            optional_columns = (
                "current_risk", "base_currency", "base_exposure",
                "quote_currency", "quote_exposure", "account_currency",
                "account_exposure",
            )
            selected_columns = required_columns + tuple(
                column for column in optional_columns if column in position_columns
            )
            projection = ", ".join(selected_columns)
            positions = []
            for row in connection.execute(
                f"SELECT {projection} FROM runtime_positions ORDER BY ticket"
            ).fetchall():
                item = dict(row)
                for column in optional_columns:
                    item.setdefault(column, None)
                positions.append(item)
    except (sqlite3.Error, OSError, ValueError):
        return unavailable

    try:
        observed_at = datetime.fromisoformat(
            str(state["observed_at"]).replace("Z", "+00:00")
        )
        if observed_at.utcoffset() is None:
            return unavailable
        observed_at = observed_at.astimezone(timezone.utc)
        now = now or datetime.now(timezone.utc)
        if now.utcoffset() is None:
            return unavailable
        age_seconds = (now.astimezone(timezone.utc) - observed_at).total_seconds()
        if not math.isfinite(age_seconds) or age_seconds < 0:
            return unavailable
    except (TypeError, ValueError, OverflowError):
        return unavailable

    fresh = (
        str(state["status"]).lower() == "fresh"
        and age_seconds <= max_age_seconds
    )
    current_risk = None
    if fresh and all(position["current_risk"] is not None for position in positions):
        current_risk = round(sum(position["current_risk"] for position in positions), 2)

    exposure_by_currency = None
    exposure_complete = all(
        position["base_currency"]
        and position["quote_currency"]
        and position["base_exposure"] is not None
        and position["quote_exposure"] is not None
        for position in positions
    )
    if fresh and exposure_complete:
        exposure_by_currency = {}
        for position in positions:
            for currency_key, amount_key in (
                ("base_currency", "base_exposure"),
                ("quote_currency", "quote_exposure"),
            ):
                currency = position[currency_key]
                amount = float(position[amount_key])
                bucket = exposure_by_currency.setdefault(
                    currency, {"gross": 0.0, "net": 0.0}
                )
                bucket["gross"] += abs(amount)
                bucket["net"] += amount
        for bucket in exposure_by_currency.values():
            bucket["gross"] = round(bucket["gross"], 8)
            bucket["net"] = round(bucket["net"], 8)

    current_exposure = None
    if fresh and not positions:
        current_exposure = {"currency": None, "gross": 0.0, "net": 0.0}
    elif fresh and all(
        position["account_currency"] and position["account_exposure"] is not None
        for position in positions
    ):
        account_currencies = {
            str(position["account_currency"]).upper() for position in positions
        }
        try:
            amounts = [float(position["account_exposure"]) for position in positions]
        except (TypeError, ValueError, OverflowError):
            amounts = []
        if (
            len(account_currencies) == 1
            and next(iter(account_currencies), "")
            and len(amounts) == len(positions)
            and all(math.isfinite(value) for value in amounts)
        ):
            current_exposure = {
                "currency": next(iter(account_currencies)),
                "gross": round(sum(abs(value) for value in amounts), 2),
                "net": round(sum(amounts), 2),
            }

    return {
        "status": "fresh" if fresh else (
            "uncertain" if str(state["status"]).lower() == "uncertain" else "stale"
        ),
        "observed_at": observed_at.isoformat(timespec="seconds"),
        "age_seconds": round(age_seconds, 1),
        "positions": positions,
        "current_risk": current_risk,
        "current_exposure": current_exposure,
        "exposure_by_currency": exposure_by_currency,
    }


def load_dashboard_data(mode="BACKTEST", limit=500, initial_capital=None):
    """Load historical statistics without writing to the selected database."""
    if mode not in DATABASES:
        raise ValueError("Modalità database non valida.")
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise ValueError("limit deve essere un intero positivo.")

    if initial_capital is None:
        initial_capital = START_BALANCE
    try:
        initial_capital = float(initial_capital)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError("initial_capital non valido.") from error
    if not math.isfinite(initial_capital) or initial_capital <= 0:
        raise ValueError("initial_capital deve essere positivo e finito.")

    db_path = DATABASES[mode].resolve()
    if not db_path.is_file():
        raise FileNotFoundError(f"Database non trovato: {db_path.name}")

    uri = db_path.as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=10)) as connection:
        connection.row_factory = sqlite3.Row
        table = connection.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type='table' AND name='trades'"
        ).fetchone()
        if table is None:
            raise RuntimeError("Tabella trades non presente.")
        rows = connection.execute(
            # Realized equity and drawdown must follow the close sequence,
            # which can differ from insertion order for imported or replayed
            # histories. The id is a stable tie-breaker for equal timestamps.
            "SELECT * FROM trades ORDER BY close_time ASC, id ASC"
        ).fetchall()
        columns = rows[0].keys() if rows else []
        trades = [{key: row[key] for key in columns} for row in rows]

    closed_trades = [
        trade for trade in trades
        if str(trade.get("status", "")).upper() == "CLOSED"
    ]
    open_positions = sum(
        1 for trade in trades
        if str(trade.get("status", "")).upper() == "OPEN"
    )

    pnls = []
    for trade in closed_trades:
        try:
            pnl = float(trade["pnl"])
        except (KeyError, TypeError, ValueError, OverflowError) as error:
            raise RuntimeError("PnL non valido nel trade chiuso.") from error
        if not math.isfinite(pnl):
            raise RuntimeError("PnL non finito nel trade chiuso.")
        pnls.append(pnl)

    wins = sum(pnl > 0 for pnl in pnls)
    losses = sum(pnl < 0 for pnl in pnls)
    breakeven = sum(pnl == 0 for pnl in pnls)
    gross_profit = sum(pnl for pnl in pnls if pnl > 0)
    gross_loss = sum(abs(pnl) for pnl in pnls if pnl < 0)
    net_profit = sum(pnls)
    total = len(pnls)
    resolved = wins + losses
    win_rate = wins / resolved * 100 if resolved else 0
    profit_factor = gross_profit / gross_loss if gross_loss else 0

    equity = initial_capital
    peak = initial_capital
    max_drawdown = 0.0
    equity_curve = [round(initial_capital, 2)] if pnls else []
    for pnl in pnls:
        equity += pnl
        peak = max(peak, equity)
        max_drawdown = max(max_drawdown, peak - equity)
        equity_curve.append(round(equity, 2))

    close_times = [
        str(trade["close_time"])
        for trade in closed_trades
        if trade.get("close_time")
    ]
    latest_close_time = close_times[-1] if close_times else None
    universe = sorted({
        str(trade["symbol"])
        for trade in closed_trades
        if trade.get("symbol")
    })

    return {
        "mode": mode,
        "database": db_path.name,
        "data_as_of": latest_close_time,
        "period": f"{close_times[0]} - {close_times[-1]}" if close_times else None,
        "universe": universe,
        "initial_capital": round(initial_capital, 2),
        "equity_basis": "configured initial capital plus recorded closed-trade PnL",
        "pnl_basis": "recorded_trade_pnl_before_unverified_costs",
        "total": total,
        "wins": wins,
        "losses": losses,
        "breakeven": breakeven,
        "net_profit": round(net_profit, 2),
        "gross_profit": round(gross_profit, 2),
        "gross_loss": round(gross_loss, 2),
        "average_trade": round(net_profit / total, 2) if total else 0,
        "best_trade": round(max(pnls), 2) if pnls else 0,
        "worst_trade": round(min(pnls), 2) if pnls else 0,
        "win_rate": round(win_rate, 2),
        "profit_factor": round(profit_factor, 2),
        "equity": round(equity, 2),
        "roi": round((equity - initial_capital) / initial_capital * 100, 2),
        "max_drawdown": round(max_drawdown, 2),
        "equity_curve": equity_curve,
        "trades": closed_trades[-limit:][::-1],
        "open_positions_in_journal": open_positions,
        "open_positions_complete": False,
        "current_exposure": None,
    }
