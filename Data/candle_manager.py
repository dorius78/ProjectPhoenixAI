from Logs.logger import Logger
from Data.market_provider import MarketProvider


class CandleManager:

    def __init__(self):

        Logger.success(
            "Candle Manager V9 inizializzato."
        )

        self.provider = MarketProvider()

    # =====================================
    # PREZZO CORRENTE
    # =====================================

    def get_current_price(
        self,
        symbol
    ):

        try:

            price = self.provider.get_price(
                symbol
            )

            if price is None:

                Logger.warning(
                    f"Prezzo corrente non disponibile "
                    f"per {symbol}"
                )

                return None

            price = float(price)

            if price <= 0:

                Logger.warning(
                    f"Prezzo corrente non valido "
                    f"per {symbol}: {price}"
                )

                return None

            return price

        except Exception as e:

            Logger.error(
                f"Errore prezzo corrente "
                f"{symbol}: {e}"
            )

            return None

    # =====================================
    # DOWNLOAD
    # =====================================

    def _download(
        self,
        symbol,
        period,
        interval,
        provider=None,
        start_utc=None,
        end_utc=None,
    ):

        try:

            Logger.info(
                f"Download dati "
                f"{symbol} ({period} - {interval})"
            )

            source = provider or self.provider
            history_kwargs = {"period": period, "interval": interval}
            if start_utc is not None or end_utc is not None:
                history_kwargs["start_utc"] = start_utc
                history_kwargs["end_utc"] = end_utc
            data = source.get_historical_data(symbol, **history_kwargs)

            if data is None or data.empty:

                Logger.warning(
                    "Nessun dato ricevuto."
                )

                return None

            Logger.success(
                f"Candele ricevute: {len(data)}"
            )

            return data

        except Exception as e:

            Logger.error(
                f"Errore download dati: {e}"
            )

            return None

    # =====================================
    # LIVE
    # =====================================

    def get_candles(
        self,
        symbol,
        period="5d",
        interval="1h"
    ):

        return self._download(
            symbol,
            period,
            interval
        )

    # =====================================
    # BACKTEST
    # =====================================

    def get_backtest_data(
        self,
        symbol,
        period="1y",
        interval="1h",
        provider=None,
        start_utc=None,
        end_utc=None,
    ):

        return self._download(
            symbol,
            period,
            interval,
            provider=provider,
            start_utc=start_utc,
            end_utc=end_utc,
        )

    # =====================================
    # CUSTOM
    # =====================================

    def get_custom_data(
        self,
        symbol,
        period,
        interval
    ):

        return self._download(
            symbol,
            period,
            interval
        )

    # =====================================
    # ULTIMA CANDELA
    # =====================================

    def last_candle(
        self,
        data
    ):

        return data.iloc[-1]

    # =====================================
    # MASSIMO RECENTE
    # =====================================

    def recent_high(
        self,
        data,
        bars=20
    ):

        return float(
            data["High"]
            .tail(bars)
            .max()
        )

    # =====================================
    # MINIMO RECENTE
    # =====================================

    def recent_low(
        self,
        data,
        bars=20
    ):

        return float(
            data["Low"]
            .tail(bars)
            .min()
        )

    # =====================================
    # RANGE MEDIO
    # =====================================

    def average_range(
        self,
        data,
        bars=20
    ):

        rng = (
            data["High"]
            - data["Low"]
        )

        return float(
            rng.tail(bars).mean()
        )

    # =====================================
    # TREND PREZZO
    # =====================================

    def price_direction(
        self,
        data
    ):

        first = float(
            data["Close"].iloc[0]
        )

        last = float(
            data["Close"].iloc[-1]
        )

        if last > first:

            return "UP"

        if last < first:

            return "DOWN"

        return "SIDEWAYS"
