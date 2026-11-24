import MetaTrader5 as mt5
import pandas as pd
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import math

from Config.settings import (
    MODE,
    MT5_DEMO_SERVER,
    MT5_SERVER_TIMEZONE,
    SUPPORTED_MT5_SYMBOLS,
)

MT5_INITIALIZE_TIMEOUT_MS = 10_000


class MT5Provider:

    @staticmethod
    def _server_epoch_to_utc(epoch):
        """Convert MT5's broker-wall-clock epoch to UTC, rejecting DST gaps."""
        try:
            zone = ZoneInfo(MT5_SERVER_TIMEZONE)
            server_wall_time = datetime.fromtimestamp(
                float(epoch), timezone.utc
            ).replace(tzinfo=None)
            first = server_wall_time.replace(tzinfo=zone, fold=0)
            second = server_wall_time.replace(tzinfo=zone, fold=1)
            if first.utcoffset() != second.utcoffset():
                return None
            utc_time = first.astimezone(timezone.utc)
            round_trip = utc_time.astimezone(zone).replace(tzinfo=None)
            return utc_time if round_trip == server_wall_time else None
        except (TypeError, ValueError, OverflowError, ZoneInfoNotFoundError):
            return None

    @classmethod
    def _resolve_timestamp_basis(cls, epoch, now=None):
        """Choose UTC or broker-wall-clock interpretation from a fresh tick."""
        try:
            timestamp = float(epoch)
            if not math.isfinite(timestamp):
                return None, None
            utc_time = datetime.fromtimestamp(timestamp, timezone.utc)
        except (TypeError, ValueError, OverflowError, OSError):
            return None, None

        if now is None:
            now = datetime.now(timezone.utc)

        candidates = [("UTC", utc_time)]
        server_time = cls._server_epoch_to_utc(timestamp)
        if server_time is not None and server_time != utc_time:
            candidates.append(("SERVER_WALL", server_time))

        tolerance = timedelta(minutes=5)
        fresh = [
            (basis, candidate)
            for basis, candidate in candidates
            if abs(now - candidate) <= tolerance
        ]
        if len(fresh) != 1:
            return None, None
        return fresh[0]

    def __init__(self):
        self.initialized = False

    # =====================================
    # CONNESSIONE
    # =====================================

    def connect(self):

        if self.initialized:
            return True

        try:
            ok = mt5.initialize(timeout=MT5_INITIALIZE_TIMEOUT_MS)
        except Exception as error:
            print(
                "Errore inizializzazione MT5: "
                f"{type(error).__name__}"
            )
            return False

        if not ok:
            try:
                error = mt5.last_error()
            except Exception:
                error = ("UNKNOWN", "last_error non disponibile")
            print(f"Errore inizializzazione MT5: {error}")
            return False

        terminal = mt5.terminal_info()
        account = mt5.account_info()
        demo_mode = getattr(mt5, "ACCOUNT_TRADE_MODE_DEMO", None)
        if (
            str(MODE).upper() == "DEMO"
            and (
                terminal is None
                or not getattr(terminal, "connected", False)
                or account is None
                or demo_mode is None
                or getattr(account, "trade_mode", None) != demo_mode
                or str(getattr(account, "server", "")).casefold()
                != MT5_DEMO_SERVER.casefold()
            )
        ):
            mt5.shutdown()
            print("Sessione dati MT5 rifiutata: conto/server DEMO non verificati.")
            return False

        self.initialized = True

        return True

    # =====================================
    # DISCONNESSIONE
    # =====================================

    def disconnect(self):

        if self.initialized:
            mt5.shutdown()
            self.initialized = False

    # =====================================
    # MAPPATURA SIMBOLO
    # =====================================

    def _map_symbol(self, symbol):
        if not isinstance(symbol, str):
            return None
        canonical = symbol.strip().upper()
        allowed = {item.upper() for item in SUPPORTED_MT5_SYMBOLS}
        return canonical if canonical in allowed else None

    # =====================================
    # PREZZO CORRENTE
    # =====================================

    def get_price(self, symbol):

        mt5_symbol = self._map_symbol(symbol)
        if mt5_symbol is None:
            return None

        if not self.connect():
            return None

        info = mt5.symbol_info_tick(
            mt5_symbol
        )

        if info is None:

            print(
                f"Nessun tick MT5 per "
                f"{mt5_symbol}"
            )

            return None

        now = datetime.now(timezone.utc)
        _, tick_time = self._resolve_timestamp_basis(
            getattr(info, "time", None),
            now=now,
        )
        if tick_time is None:
            print(f"Orario tick MT5 non fresco o ambiguo per {mt5_symbol}")
            return None

        # Per un prezzo unico utilizziamo
        # il midpoint Bid/Ask quando entrambi
        # sono disponibili.

        try:
            bid = float(info.bid)
            ask = float(info.ask)
        except (TypeError, ValueError, OverflowError):
            return None

        if not math.isfinite(bid) or not math.isfinite(ask):
            return None

        if bid > 0 and ask > 0 and ask < bid:
            print(f"Quote MT5 incrociate per {mt5_symbol}")
            return None

        if bid > 0 and ask > 0:

            price = (bid + ask) / 2.0

        elif bid > 0:

            price = bid

        elif ask > 0:

            price = ask

        else:

            return None

        return float(price)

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

        """Load MT5 bars by lookback or by a half-open UTC date range.

        Explicit ranges use [start_utc, end_utc), matching Yahoo's range API.
        MQL5 returns bar-open timestamps in UTC, so historical bars are
        converted directly without inferring a broker-wall-clock offset from
        a current tick. Explicit ranges do not apply the live-data staleness
        limit.
        """

        if (start_utc is None) != (end_utc is None):
            raise ValueError("start_utc and end_utc must be supplied together")

        date_range = None
        if start_utc is not None:
            boundaries = (start_utc, end_utc)
            if any(
                not isinstance(value, datetime)
                or value.tzinfo is None
                or value.utcoffset() is None
                for value in boundaries
            ):
                raise ValueError("date-range boundaries must be timezone-aware")
            start_utc = start_utc.astimezone(timezone.utc)
            end_utc = end_utc.astimezone(timezone.utc)
            if start_utc >= end_utc:
                raise ValueError("start_utc must be before end_utc")
            date_range = (start_utc, end_utc)

        mt5_symbol = self._map_symbol(symbol)
        if mt5_symbol is None:
            return None

        if not self.connect():
            return None

        timeframe_map = {

            "1m": mt5.TIMEFRAME_M1,
            "5m": mt5.TIMEFRAME_M5,
            "15m": mt5.TIMEFRAME_M15,
            "30m": mt5.TIMEFRAME_M30,
            "1h": mt5.TIMEFRAME_H1,
            "4h": mt5.TIMEFRAME_H4,
            "1d": mt5.TIMEFRAME_D1

        }

        timeframe = timeframe_map.get(
            interval
        )

        if timeframe is None:

            print(
                f"Intervallo MT5 non supportato: "
                f"{interval}"
            )

            return None

        if date_range is not None:
            rates = mt5.copy_rates_range(
                mt5_symbol,
                timeframe,
                date_range[0],
                date_range[1],
            )
        else:
            rates = mt5.copy_rates_from_pos(
                mt5_symbol,
                timeframe,
                0,
                self._period_to_bars(
                    period,
                    interval
                )
            )

        if rates is None or len(rates) == 0:

            print(
                f"Nessun dato storico MT5 "
                f"per {mt5_symbol}"
            )

            return None

        now = datetime.now(timezone.utc)

        data = pd.DataFrame(rates)
        utc_times = []
        for epoch in data["time"]:
            try:
                converted = datetime.fromtimestamp(
                    float(epoch), timezone.utc
                )
            except (TypeError, ValueError, OverflowError, OSError):
                converted = None
            if converted is None:
                print(f"Timestamp MT5 ambiguo o non valido per {mt5_symbol}")
                return None
            utc_times.append(converted)
        data["time"] = pd.DatetimeIndex(utc_times)

        data = data.set_index("time")

        if date_range is not None:
            if (data.index < date_range[0]).any():
                print(f"Barre MT5 fuori dall'intervallo richiesto per {mt5_symbol}")
                return None
            data = data.loc[data.index < date_range[1]]

        data = data.rename(
            columns={
                "open": "Open",
                "high": "High",
                "low": "Low",
                "close": "Close",
                "tick_volume": "Volume",
                "spread": "SpreadPoints",
            }
        )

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
                f"Colonne MT5 mancanti: "
                f"{missing}"
            )

            return None

        optional_columns = []
        if "SpreadPoints" in data.columns:
            spread_points = pd.to_numeric(
                data["SpreadPoints"], errors="coerce"
            )
            if (
                spread_points.isna().any()
                or not spread_points.map(math.isfinite).all()
                or (spread_points < 0).any()
            ):
                print(f"Spread MT5 non valido per {mt5_symbol}")
                return None
            data["SpreadPoints"] = spread_points.astype(float)
            optional_columns.append("SpreadPoints")

        data = data[
            required_columns + optional_columns
        ].copy()

        data = data.dropna(
            subset=[
                "Open",
                "High",
                "Low",
                "Close"
            ]
        )

        if data.empty:
            return None

        for column in required_columns:

            data[column] = (
                data[column]
                .astype(float)
            )

        if (
            not data.index.is_monotonic_increasing
            or data.index.has_duplicates
            or data.index.isna().any()
        ):
            print(f"Indice storico MT5 non valido per {mt5_symbol}")
            return None

        for row in data.itertuples(index=False):
            open_price, high, low, close, volume = row[:5]
            values = (open_price, high, low, close, volume)
            if not all(math.isfinite(float(value)) for value in values):
                print(f"Valori storici MT5 non finiti per {mt5_symbol}")
                return None
            if min(open_price, high, low, close) <= 0:
                print(f"Prezzi storici MT5 non positivi per {mt5_symbol}")
                return None
            if high < max(open_price, close, low) or low > min(open_price, close, high):
                print(f"Candela MT5 incoerente per {mt5_symbol}")
                return None
            if volume < 0:
                print(f"Volume storico MT5 negativo per {mt5_symbol}")
                return None
            if len(row) > 5 and row[5] < 0:
                print(f"Spread storico MT5 negativo per {mt5_symbol}")
                return None

        # Preserve current contract/chart metadata separately from historical
        # bars. It is useful for cost calculations, but is not represented as
        # historical broker terms and must not be assumed to have been constant.
        symbol_info_getter = getattr(mt5, "symbol_info", None)
        if callable(symbol_info_getter):
            info = symbol_info_getter(mt5_symbol)
            if info is not None:
                metadata = {
                    "symbol": mt5_symbol,
                    "captured_at_utc": datetime.now(timezone.utc).isoformat(),
                    "chart_mode": getattr(info, "chart_mode", None),
                    "point_size": getattr(info, "point", None),
                    "contract_size": getattr(info, "trade_contract_size", None),
                    "currency_base": getattr(info, "currency_base", None),
                    "currency_profit": getattr(info, "currency_profit", None),
                    "tick_size": getattr(info, "trade_tick_size", None),
                    "tick_value": getattr(info, "trade_tick_value", None),
                    "historical_terms_verified": False,
                }
                data.attrs["mt5_instrument_metadata"] = metadata

        minutes_map = {
            "1m": 1,
            "5m": 5,
            "15m": 15,
            "30m": 30,
            "1h": 60,
            "4h": 240,
            "1d": 1440,
        }
        interval_minutes = minutes_map[interval]
        age = now - data.index[-1].to_pydatetime()
        maximum_age = timedelta(minutes=interval_minutes * 3)
        if date_range is None and (
            age > maximum_age or age < timedelta(minutes=-5)
        ):
            print(f"Storico MT5 non aggiornato per {mt5_symbol}: {age}")
            return None

        return data

    # =====================================
    # CONVERSIONE PERIODO → NUMERO CANDELE
    # =====================================

    def _period_to_bars(
        self,
        period,
        interval
    ):

        period_days = {

            "1d": 1,
            "5d": 5,
            "1mo": 30,
            "3mo": 90,
            "6mo": 180,
            "1y": 365

        }.get(
            period,
            90
        )

        minutes_map = {

            "1m": 1,
            "5m": 5,
            "15m": 15,
            "30m": 30,
            "1h": 60,
            "4h": 240,
            "1d": 1440

        }

        minutes = minutes_map.get(
            interval,
            60
        )

        bars = int(
            (period_days * 1440)
            / minutes
        )

        # Limite prudenziale per il primo test.

        return max(
            10,
            min(
                bars,
                5000
            )
        )
