import math
from datetime import datetime, timezone

import yfinance as yf


class YFinanceProvider:

    # Phoenix canonical symbols mapped to Yahoo Finance identifiers.
    # XAUUSD is intentionally absent: Yahoo's GC=F is a COMEX futures
    # contract, not a verified equivalent for the approved XAUUSD spot/CFD.
    YAHOO_SYMBOL_MAP = {
        "EURUSD": "EURUSD=X",
        "GBPUSD": "GBPUSD=X",
        "USDJPY": "JPY=X",
        "BTCUSD": "BTC-USD",
    }
    UNSUPPORTED_CANONICAL_SYMBOLS = frozenset({"XAUUSD"})

    def __init__(self):
        print("Yahoo Finance Provider inizializzato.")

    @classmethod
    def _resolve_symbol(cls, symbol):
        normalized = str(symbol).strip().upper()
        if normalized in cls.UNSUPPORTED_CANONICAL_SYMBOLS:
            return None
        return cls.YAHOO_SYMBOL_MAP.get(normalized, symbol)

    # =====================================
    # PREZZO CORRENTE
    # =====================================

    def get_price(self, symbol):

        try:

            yahoo_symbol = self._resolve_symbol(symbol)
            if yahoo_symbol is None:
                print(f"Nessun mapping Yahoo verificato per {symbol}")
                return None

            ticker = yf.Ticker(yahoo_symbol)

            data = ticker.history(
                period="5d",
                interval="1d",
                auto_adjust=False
            )

            if data is not None and not data.empty:

                close = data["Close"].dropna()

                if not close.empty:

                    price = float(close.iloc[-1])

                    if not math.isfinite(price) or price <= 0:
                        print(f"Prezzo non valido per {symbol}")
                        return None

                    print(
                        f"{symbol} -> {price}"
                    )

                    return price

            # Tentativo alternativo
            try:

                fast_info = ticker.fast_info

                if fast_info is not None:

                    price = fast_info.get(
                        "lastPrice"
                    )

                    if price is not None:

                        price = float(price)

                        if not math.isfinite(price) or price <= 0:
                            print(f"Prezzo fast_info non valido per {symbol}")
                            return None

                        print(
                            f"{symbol} -> {price}"
                        )

                        return price

            except Exception:
                pass

            print(
                f"Nessun prezzo trovato per {symbol}"
            )

            return None

        except Exception as e:

            print(
                f"Errore Yahoo Finance "
                f"prezzo {symbol}: {e}"
            )

            return None

    # =====================================
    # DATI STORICI
    # =====================================

    def get_historical_data(
        self,
        symbol,
        period="3mo",
        interval="1h",
        start_utc=None,
        end_utc=None,
    ):

        try:

            if (start_utc is None) != (end_utc is None):
                raise ValueError("start_utc and end_utc must be supplied together")
            if start_utc is not None:
                boundaries = (start_utc, end_utc)
                if any(
                    not isinstance(value, datetime)
                    or value.tzinfo is None
                    or value.utcoffset() is None
                    for value in boundaries
                ) or start_utc >= end_utc:
                    raise ValueError("date-range boundaries must be ordered and timezone-aware")

            yahoo_symbol = self._resolve_symbol(symbol)
            if yahoo_symbol is None:
                print(f"Nessun mapping Yahoo verificato per {symbol}")
                return None

            print(
                f"Download dati {symbol} "
                f"({period} - {interval})"
            )

            ticker = yf.Ticker(yahoo_symbol)

            history_args = {
                "interval": interval,
                "auto_adjust": False,
                "actions": False,
            }
            if start_utc is None:
                history_args["period"] = period
            else:
                history_args["start"] = start_utc
                history_args["end"] = end_utc

            data = ticker.history(**history_args)

            if data is None or data.empty:

                print(
                    f"Nessun dato storico "
                    f"ricevuto per {symbol}"
                )

                return None

            # Normalizzazione colonne
            data = data.copy()

            if start_utc is not None:
                if data.index.tz is None:
                    print(f"Indice orario senza fuso per lo storico {symbol}")
                    return None
                data.index = data.index.tz_convert("UTC")
                start_utc = start_utc.astimezone(timezone.utc)
                end_utc = end_utc.astimezone(timezone.utc)
                data = data.loc[
                    (data.index >= start_utc) & (data.index < end_utc)
                ]
                if data.empty:
                    return None

            data.columns = [
                str(column)
                for column in data.columns
            ]

            # Manteniamo solamente le colonne
            # necessarie al motore di trading.
            required_columns = [
                "Open",
                "High",
                "Low",
                "Close",
                "Volume"
            ]

            missing = [
                column
                for column in required_columns
                if column not in data.columns
            ]

            if missing:

                print(
                    "Colonne mancanti: "
                    f"{missing}"
                )

                return None

            data = data[
                required_columns
            ].copy()

            # Elimina righe senza prezzi
            data = data.dropna(
                subset=[
                    "Open",
                    "High",
                    "Low",
                    "Close"
                ]
            )

            if data.empty:

                print(
                    f"Dati inutilizzabili "
                    f"per {symbol}"
                )

                return None

            # Volume può essere assente/null
            # in alcuni strumenti.
            data["Volume"] = (
                data["Volume"]
                .fillna(0)
            )

            # Conversione numerica
            for column in required_columns:

                data[column] = (
                    data[column]
                    .astype(float)
                )

            # Do not forward malformed history to indicators or backtests.
            # Yahoo payloads are external input: a successful HTTP response
            # alone does not prove that timestamps and OHLC values are usable.
            if (
                not data.index.is_monotonic_increasing
                or data.index.has_duplicates
                or data.index.isna().any()
            ):
                print(f"Indice temporale non valido per {symbol}")
                return None

            for row in data.itertuples(index=False):
                open_price, high, low, close, volume = row
                values = (open_price, high, low, close, volume)
                if not all(math.isfinite(value) for value in values):
                    print(f"Valori non finiti nei dati di {symbol}")
                    return None
                if min(open_price, high, low, close) <= 0:
                    print(f"Prezzi non positivi nei dati di {symbol}")
                    return None
                if high < max(open_price, close, low) or low > min(
                    open_price, close, high
                ):
                    print(f"Candle OHLC incoerente per {symbol}")
                    return None
                if volume < 0:
                    print(f"Volume negativo nei dati di {symbol}")
                    return None

            print(
                f"Dati ricevuti: "
                f"{len(data)} candele"
            )

            print(
                f"Periodo: "
                f"{data.index[0]} -> "
                f"{data.index[-1]}"
            )

            return data

        except Exception as e:

            print(
                f"Errore Yahoo Finance "
                f"storico {symbol}: {e}"
            )

            return None
