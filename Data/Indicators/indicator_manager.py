"""
========================================
PROJECT PHOENIX AI
Indicator Manager
Versione 7.1
========================================
"""

from Logs.logger import Logger
from Config import settings

from .ema import EMA
from .sma import SMA
from .rsi import RSI
from .macd import MACD
from .atr import ATR
from .adx import ADX
from .bollinger import Bollinger


class IndicatorManager:

    def __init__(self):

        Logger.success("Indicator Manager V7 inizializzato.")

        self.ema = EMA()
        self.sma = SMA()
        self.rsi = RSI()
        self.macd = MACD()
        self.atr = ATR()
        self.adx = ADX()
        self.bollinger = Bollinger()

    # =====================================
    # INDICATORI COMPLETI
    # =====================================

    def get_indicators(self, data):

        ema20 = self.ema.calculate(data, settings.EMA_FAST)
        ema50 = self.ema.calculate(data, settings.EMA_SLOW)

        sma20 = self.sma.calculate(data, settings.SMA_PERIOD)

        rsi = self.rsi.calculate(data, settings.RSI_PERIOD)

        macd, macd_signal, histogram = self.macd.calculate(
            data,
            settings.MACD_FAST,
            settings.MACD_SLOW,
            settings.MACD_SIGNAL,
        )

        atr = self.atr.calculate(data, settings.ATR_PERIOD)

        adx = self.adx.calculate(data, settings.ADX_PERIOD)

        upper, middle, lower = self.bollinger.calculate(
            data,
            settings.BOLLINGER_PERIOD,
            settings.BOLLINGER_STD,
        )

        price = float(data["Close"].iloc[-1])

        volume = float(data["Volume"].iloc[-1])

        volume_avg = float(data["Volume"].tail(20).mean())

        volume_ratio = volume / volume_avg if volume_avg > 0 else 1.0

        return {

            # PREZZO

            "price": price,

            # EMA

            "ema20": float(ema20.iloc[-1]),
            "ema50": float(ema50.iloc[-1]),

            # SMA

            "sma20": float(sma20.iloc[-1]),

            # RSI

            "rsi": float(rsi.iloc[-1]),

            # MACD

            "macd": float(macd.iloc[-1]),
            "macd_signal": float(macd_signal.iloc[-1]),
            "macd_histogram": float(histogram.iloc[-1]),

            # ATR

            "atr": float(atr.iloc[-1]),

            # ADX

            "adx": float(adx.iloc[-1]),

            # BOLLINGER

            "bb_upper": float(upper.iloc[-1]),
            "bb_middle": float(middle.iloc[-1]),
            "bb_lower": float(lower.iloc[-1]),

            # VOLUME

            "volume": volume,
            "volume_avg": volume_avg,
            "volume_ratio": volume_ratio,

            # SMART MONEY (placeholder)

            "breakout": False,
            "support": False,
            "resistance_break": False,
            "order_block": False,
            "liquidity": False,
            "smart_money": False,
            "bos": False,
            "choch": False,
            "fvg": False

        }