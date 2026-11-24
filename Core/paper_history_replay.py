"""Replay historical quotes and supplied signals for one PAPER symbol."""

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from math import isfinite

from Core.paper_risk_profile import load_paper_risk_profile


@dataclass(frozen=True, slots=True)
class PaperReplayQuote:
    timestamp: datetime
    price: Decimal
    side: str | None = None
    stop_loss: Decimal | None = None
    take_profit: Decimal | None = None
    high: Decimal | None = None
    low: Decimal | None = None
    close: Decimal | None = None


def replay_ordinary_paper(engine, *, symbol, quotes, profile_path):
    """Apply ordered UTC quotes to a fresh single-symbol paper session.

    Each UTC day's reference is equity at its first observed quote, after
    marking any carried position. Quotes can carry a precomputed signal.
    Open positions at the end remain in the supplied engine.
    """
    if engine.mode != "PAPER" or engine.has_position():
        raise ValueError("Replay requires a PAPER engine with no open position")

    day_start_equity = None
    risk_for_symbol = load_paper_risk_profile(profile_path, lambda _: day_start_equity)
    previous = None
    closed_positions = []

    for quote in quotes:
        if quote.timestamp.utcoffset() is None:
            raise ValueError("Replay quote timestamps require a timezone")
        timestamp = quote.timestamp.astimezone(timezone.utc)
        if previous is not None and timestamp <= previous:
            raise ValueError("Replay quote timestamps must be strictly increasing")
        price = float(quote.price)
        if not isfinite(price) or price <= 0:
            raise ValueError("Replay quote price must be positive and finite")
        ohlc = (quote.high, quote.low, quote.close)
        if any(value is not None for value in ohlc):
            if any(value is None for value in ohlc):
                raise ValueError("Replay bar requires high, low and close")
            high, low, close = map(float, ohlc)
            if (not all(isfinite(value) and value > 0 for value in (high, low, close))
                    or not low <= price <= high or not low <= close <= high):
                raise ValueError("Invalid replay bar prices")

        closed = engine.update_price(price, timestamp=timestamp)
        if closed is not None and closed.get("status") == "CLOSED":
            closed_positions.append(closed)
        if previous is None or timestamp.date() != previous.date():
            day_start_equity = Decimal(str(engine.get_equity()))
        previous = timestamp

        if quote.side in ("BUY", "SELL") and not engine.has_position():
            risk = risk_for_symbol(symbol)
            if risk is not None:
                engine.open_ordinary_trade(
                    symbol=symbol, side=quote.side, entry=quote.price,
                    stop_loss=quote.stop_loss, take_profit=quote.take_profit,
                    timestamp=timestamp, **risk,
                )

        if quote.close is not None and engine.has_position():
            closed = engine.update_price(close, timestamp=timestamp, high=high, low=low)
            if closed is not None and closed.get("status") == "CLOSED":
                closed_positions.append(closed)

    return closed_positions


def replay_ordinary_candles(engine, *, symbol, candles, profile_path, warmup=200, analyzer=None):
    """Analyse completed candles and simulate execution at a later bar's open.

    The index must contain timezone-aware bar opening times. Bars must not
    overlap. Intrabar exits use the bar's opening timestamp as a bar label.
    """
    if type(warmup) is not int or warmup < 1:
        raise ValueError("Replay warmup must be a positive number of bars")
    if (getattr(candles.index, "tz", None) is None or candles.index.hasnans
            or not candles.index.is_monotonic_increasing or not candles.index.is_unique):
        raise ValueError("Candle opening times must be ordered, unique and timezone-aware")

    if analyzer is None:
        from Core.analysis_engine import AnalysisEngine

        analyzer = AnalysisEngine()

    def historical_quotes():
        for index, timestamp in enumerate(candles.index):
            row = candles.iloc[index]
            price = Decimal(str(row["Open"]))
            trade = None
            if index >= warmup:
                completed = candles.iloc[:index].copy()
                result = analyzer.analyze(
                    data=completed, price=float(completed["Close"].iloc[-1]),
                    symbol=symbol, account_balance=engine.get_balance(),
                )
                if result["signal"]["valid"]:
                    trade = result["trade"]
            yield PaperReplayQuote(
                timestamp=timestamp, price=price,
                side=trade["side"] if trade else None,
                stop_loss=Decimal(str(trade["stop_loss"])) if trade else None,
                take_profit=Decimal(str(trade["take_profit"])) if trade else None,
                high=Decimal(str(row["High"])), low=Decimal(str(row["Low"])),
                close=Decimal(str(row["Close"])),
            )

    return replay_ordinary_paper(
        engine, symbol=symbol, quotes=historical_quotes(), profile_path=profile_path,
    )
