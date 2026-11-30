"""
========================================
PROJECT PHOENIX AI
Settings
Versione 8.0

Questa e' l'UNICA fonte di configurazione del progetto. Prima
esisteva anche Core/config.py con alcuni parametri duplicati
(es. MAX_RISK con due valori diversi, 1.0 e 2.0) e altri presenti
solo li' (APP_NAME, MODE, START_BALANCE, CURRENCIES): tutto e'
stato unificato qui per evitare che due moduli leggano parametri
diversi per lo stesso concetto.
========================================
"""

# ======================================
# PROGETTO
# ======================================

APP_NAME = "PROJECT PHOENIX AI"

VERSION = "0.0.1"

MODE = "DEMO"          # DEMO / LIVE

# Abilitazione esplicita degli ordini MT5 sul solo conto DEMO.
# Lasciare False finch? tutti i controlli non sono verificati.
MT5_DEMO_TRADING_ENABLED = False

# Server required when attaching to an already authenticated MT5 terminal.
MT5_DEMO_SERVER = "TenTrade-Server"

# TenTrade market-watch time is UTC+2 on 05/11/2026; server rollover docs
# use GMT+3. Europe/Nicosia models the observed winter/summer offsets.
MT5_SERVER_TIMEZONE = "Europe/Nicosia"

# ======================================
# MERCATO
# ======================================

SYMBOL = "BTC-USD"

PERIOD = "5d"

INTERVAL = "4h"

CURRENCIES = [
    "EURUSD",
    "GBPUSD",
    "USDJPY",
    "XAUUSD"
]

# Explicit MT5 execution universe approved for Phoenix 1.0.
SUPPORTED_MT5_SYMBOLS = ("EURUSD", "GBPUSD", "USDJPY", "XAUUSD", "BTCUSD")

# ======================================
# INDICATORI
# ======================================

EMA_PERIOD = 20

EMA_FAST = 20

EMA_SLOW = 50

SMA_PERIOD = 20

RSI_PERIOD = 14

ATR_PERIOD = 14

ADX_PERIOD = 14

# ======================================
# MACD
# ======================================

MACD_FAST = 12

MACD_SLOW = 26

MACD_SIGNAL = 9

# ======================================
# BOLLINGER
# ======================================

BOLLINGER_PERIOD = 20

BOLLINGER_STD = 2

# ======================================
# TRADE
# ======================================

STOP_LOSS_ATR = 1.5

TAKE_PROFIT_ATR = 3.0

# ======================================
# RISK MANAGEMENT
# ======================================

# Prima erano due valori diversi in due file (1.0 in Core/config.py,
# 2.0 qui): quello realmente in uso per il position sizing era 1.0
# (Core/config.py), quindi e' quello mantenuto per non alterare il
# comportamento gia' verificato nei backtest.
MAX_RISK = 1.0

MIN_CONFIDENCE = 60

# ======================================
# PROTEZIONI LIVE TRADING
# ======================================

# Se la perdita del giorno supera questa percentuale del saldo
# di inizio giornata, il Live Trading si ferma da solo (nessun
# nuovo trade, quelli aperti restano gestiti fino alla chiusura
# naturale via SL/TP).
MAX_DAILY_LOSS_PERCENT = 3.0

# Se si accumulano questi trade in perdita DI FILA, il Live
# Trading si ferma da solo (protezione contro condizioni di
# mercato anomale o un bug non ancora scoperto).
MAX_CONSECUTIVE_LOSSES = 4

# Strategy promotion remains disabled until the project owner approves
# thresholds and an out-of-sample/walk-forward evaluation protocol.
STRATEGY_VALIDATION_POLICY = None

# ======================================
# CAPITALE / BACKTEST
# ======================================

START_BALANCE = 10000

COMMISSION = 0.001

SLIPPAGE = 0.0

# ======================================
# LOG
# ======================================

LOG_LEVEL = "INFO"
# =====================================
# DATABASE
# =====================================

LIVE_DATABASE = "phoenix_live.db"
BACKTEST_DATABASE = "phoenix_backtest_h4.db"

# =====================================
# BREAK EVEN
# =====================================

# Buffer minimo richiesto prima di attivare
# il Break Even.
#
# 0.05% significa:
# BUY  -> entry + 0.05%
# SELL -> entry - 0.05%

BREAK_EVEN_BUFFER_PERCENT = 0.05

# ======================================
# PHOENIX BRAIN - OPTIMIZATION PARAMETERS
# ======================================

# Pesi scoring direzionale
PHOENIX_WEIGHT_TREND = 20
PHOENIX_WEIGHT_EMA = 10
PHOENIX_WEIGHT_MACD = 10
PHOENIX_WEIGHT_RSI = 15
PHOENIX_WEIGHT_ADX = 10
PHOENIX_WEIGHT_VOLUME = 10
PHOENIX_WEIGHT_BOS = 15
PHOENIX_WEIGHT_CHOCH = 10
PHOENIX_WEIGHT_FVG = 8
PHOENIX_WEIGHT_ORDER_BLOCK = 10
PHOENIX_WEIGHT_LIQUIDITY = 8

# Soglie Phoenix Brain
PHOENIX_CONFLICT_THRESHOLD = 15
PHOENIX_MIN_ADVANTAGE = 15
PHOENIX_MIN_CONFIDENCE = 30
PHOENIX_STRONG_ADVANTAGE = 35
PHOENIX_STRONG_CONFIDENCE = 65

# Confidence
PHOENIX_CONFIDENCE_NO_CONFLICT_BONUS = 10
PHOENIX_CONFIDENCE_CONFLICT_PENALTY = 10
PHOENIX_CONFIDENCE_RISK_MEDIUM_PENALTY = 10
PHOENIX_CONFIDENCE_RISK_HIGH_PENALTY = 20


# Internal Phoenix news protection (all FTMO phases)
PHOENIX_NEWS_WINDOW_MINUTES = 15
