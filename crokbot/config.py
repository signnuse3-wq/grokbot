"""Configuration. Single source of truth, loaded from env / .env with paper defaults.

Convention: every *_pct field is an ACTUAL PERCENTAGE (1.2 = 1.2%), matching the
risk_engine math which divides by 100.0.
"""
from __future__ import annotations

import os
from pathlib import Path

from pydantic import BaseModel, Field

try:
    from dotenv import load_dotenv

    if os.environ.get("CROKBOT_DISABLE_DOTENV", "").strip().lower() not in ("1", "true", "yes"):
        load_dotenv()
except Exception:  # dotenv optional
    pass

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

# Jev runs through the local Omniroute router. Bare "typesafe/jev-router"
# returns 401; the OpenRouter-qualified name is the one that works.
JEVE_BASE_URL = os.environ.get("JEVE_BASE_URL", "http://127.0.0.1:20128/v1")
JEVE_MODEL = os.environ.get("JEVE_MODEL", "openrouter/typesafe/jev-router")


def _env_bool(name: str, default: bool) -> bool:
    v = os.environ.get(name)
    if v is None:
        return default
    return v.strip().lower() in ("true", "1", "yes", "on")


class Config(BaseModel):
    # ---- decision layer ----
    omniroute_api_key: str = Field(default_factory=lambda: os.environ.get("OMNIROUTE_API_KEY", ""), repr=False)
    jev_model: str = JEVE_MODEL
    jev_base_url: str = JEVE_BASE_URL
    jev_confidence_floor: float = float(os.environ.get("JEV_CONFIDENCE_FLOOR", "0.6"))

    # ---- execution ----
    execution_mode: str = os.environ.get("EXECUTION_MODE", "paper").lower()  # paper | demo | live
    broker: str = os.environ.get("BROKER", "paper").lower()  # paper | coinbase | etoro

    # ---- Coinbase Advanced Trade (CDP JWT credentials, loaded from env only) ----
    coinbase_api_key: str = Field(default_factory=lambda: os.environ.get("COINBASE_API_KEY", ""), repr=False)
    coinbase_api_secret: str = Field(default_factory=lambda: os.environ.get("COINBASE_API_SECRET", ""), repr=False)

    # ---- eToro (wired when credentials arrive) ----
    etoro_username: str = Field(default_factory=lambda: os.environ.get("ETORO_USERNAME", ""), repr=False)
    etoro_password: str = Field(default_factory=lambda: os.environ.get("ETORO_PASSWORD", ""), repr=False)
    etoro_app_key: str = Field(default_factory=lambda: os.environ.get("ETORO_APP_KEY", ""), repr=False)
    etoro_account_id: str = os.environ.get("ETORO_ACCOUNT_ID", "")
    etoro_env: str = Field(default_factory=lambda: os.environ.get("ETORO_ENV", "demo").strip().lower() or "demo")

    # ---- risk & sizing (percentages) ----
    initial_balance: float = float(os.environ.get("INITIAL_BALANCE", "100000.0"))
    max_order_notional: float = float(os.environ.get("MAX_ORDER_NOTIONAL", "5000.0"))
    max_position_notional: float = float(os.environ.get("MAX_POSITION_NOTIONAL", "25000.0"))
    max_open_orders: int = int(os.environ.get("MAX_OPEN_ORDERS", "8"))
    max_daily_loss_pct: float = float(os.environ.get("MAX_DAILY_LOSS_PCT", "5.0"))
    price_band_pct: float = float(os.environ.get("PRICE_BAND_PCT", "0.5"))
    self_trade_prevention: bool = _env_bool("SELF_TRADE_PREVENTION", True)

    # ---- market making & pair / coinbase settings ----
    primary_symbol: str = os.environ.get("PRIMARY_SYMBOL", "BTCUSDT")
    secondary_symbol: str = os.environ.get("SECONDARY_SYMBOL", "ETHUSDT")
    mm_tick_size: float = float(os.environ.get("MM_TICK_SIZE", "0.01"))
    mm_quote_size: float = float(os.environ.get("MM_QUOTE_SIZE", "1.0"))
    eth_quote_size: float = float(os.environ.get("ETH_QUOTE_SIZE", "0.03"))
    mm_post_only: bool = _env_bool("MM_POST_ONLY", True)
    mm_min_spread_bps: float = float(os.environ.get("MM_MIN_SPREAD_BPS", "2"))
    # Coinbase Advanced lowest tier ($0-10k 30d volume), EU/UK: 0.25% maker / 0.50% taker.
    # US tier is 0.50% / 0.90%. Verify against your account and override via env.
    maker_fee_bps: float = float(os.environ.get("MAKER_FEE_BPS", "25.0"))
    taker_fee_bps: float = float(os.environ.get("TAKER_FEE_BPS", "50.0"))
    slippage_bps: float = float(os.environ.get("SLIPPAGE_BPS", "2.0"))
    # ETH/BTC relative-strength filter, measured over a rolling window of trend candles
    eth_btc_window_bars: int = int(os.environ.get("ETH_BTC_WINDOW_BARS", "4"))
    eth_btc_drop_threshold_bps: float = float(os.environ.get("ETH_BTC_DROP_THRESHOLD_BPS", "-60.0"))
    eth_btc_rise_threshold_bps: float = float(os.environ.get("ETH_BTC_RISE_THRESHOLD_BPS", "60.0"))

    # ---- which seats are active (legacy microstructure bots are off by default:
    #      a 1-cent Coinbase spread cannot pay a 25+ bps maker fee) ----
    enable_trend_strategy: bool = _env_bool("ENABLE_TREND_STRATEGY", True)
    enable_market_maker: bool = _env_bool("ENABLE_MARKET_MAKER", False)
    enable_house_farm: bool = _env_bool("ENABLE_HOUSE_FARM", False)
    enable_llm_directional: bool = _env_bool("ENABLE_LLM_DIRECTIONAL", False)
    allow_short: bool = _env_bool("ALLOW_SHORT", False)  # Coinbase spot cannot short

    # ---- trend strategy (deterministic, candle based) ----
    signal_granularity: int = int(os.environ.get("SIGNAL_GRANULARITY", "3600"))   # 1h bars
    trend_granularity: int = int(os.environ.get("TREND_GRANULARITY", "21600"))    # 6h bars
    ema_fast: int = int(os.environ.get("EMA_FAST", "9"))
    ema_slow: int = int(os.environ.get("EMA_SLOW", "21"))
    ema_trend: int = int(os.environ.get("EMA_TREND", "20"))
    ema_trend_slow: int = int(os.environ.get("EMA_TREND_SLOW", "50"))
    min_trend_slope_bps: float = float(os.environ.get("MIN_TREND_SLOPE_BPS", "35.0"))
    breakout_lookback: int = int(os.environ.get("BREAKOUT_LOOKBACK", "24"))
    breakout_min_rvol: float = float(os.environ.get("BREAKOUT_MIN_RVOL", "1.0"))
    min_close_location: float = float(os.environ.get("MIN_CLOSE_LOCATION", "0.55"))
    enable_pullback_entries: bool = _env_bool("ENABLE_PULLBACK_ENTRIES", False)
    max_pullback_extension_atr: float = float(os.environ.get("MAX_PULLBACK_EXTENSION_ATR", "1.25"))
    atr_period: int = int(os.environ.get("ATR_PERIOD", "14"))
    min_atr_bps: float = float(os.environ.get("MIN_ATR_BPS", "25.0"))
    min_stop_bps: float = float(os.environ.get("MIN_STOP_BPS", "120.0"))
    stop_atr_mult: float = float(os.environ.get("STOP_ATR_MULT", "3.5"))
    reward_risk: float = float(os.environ.get("REWARD_RISK", "2.5"))
    pullback_atr: float = float(os.environ.get("PULLBACK_ATR", "0.75"))
    time_stop_bars: int = int(os.environ.get("TIME_STOP_BARS", "48"))
    breakeven_at_r: float = float(os.environ.get("BREAKEVEN_AT_R", "1.6"))
    trail_start_r: float = float(os.environ.get("TRAIL_START_R", "0.5"))
    trail_distance_r: float = float(os.environ.get("TRAIL_DISTANCE_R", "1.0"))
    fee_hurdle_mult: float = float(os.environ.get("FEE_HURDLE_MULT", "3.0"))
    entry_ttl_seconds: float = float(os.environ.get("ENTRY_TTL_SECONDS", "300"))
    chase_breakout_on_ttl: bool = _env_bool("CHASE_BREAKOUT_ON_TTL", True)
    max_chase_slip_atr: float = float(os.environ.get("MAX_CHASE_SLIP_ATR", "1.25"))
    correlated_position_mult: float = float(os.environ.get("CORRELATED_POSITION_MULT", "0.5"))

    # ---- per-trade sizing & desk-level limits ----
    risk_per_trade_pct: float = float(os.environ.get("RISK_PER_TRADE_PCT", "1.0"))
    max_trades_per_day: int = int(os.environ.get("MAX_TRADES_PER_DAY", "4"))
    max_consecutive_losses: int = int(os.environ.get("MAX_CONSECUTIVE_LOSSES", "3"))
    loss_cooldown_minutes: float = float(os.environ.get("LOSS_COOLDOWN_MINUTES", "240"))
    max_drawdown_pct: float = float(os.environ.get("MAX_DRAWDOWN_PCT", "15.0"))

    # ---- scheduled macro blackout (no NEW entries inside the window) ----
    macro_blackout_before_min: float = float(os.environ.get("MACRO_BLACKOUT_BEFORE_MIN", "15"))
    macro_blackout_after_min: float = float(os.environ.get("MACRO_BLACKOUT_AFTER_MIN", "30"))
    macro_events: str = os.environ.get("MACRO_EVENTS", "")  # extra ISO UTC times, comma separated
    halt_on_critical_news: bool = _env_bool("HALT_ON_CRITICAL_NEWS", True)
    enable_external_context: bool = _env_bool("ENABLE_EXTERNAL_CONTEXT", True)
    crypto_24_7: bool = _env_bool("CRYPTO_24_7", True)  # eToro & spot crypto trade continuously 24/7
    weekend_size_multiplier: float = float(os.environ.get("WEEKEND_SIZE_MULTIPLIER", "1.0"))
    market_data_source: str = os.environ.get("MARKET_DATA_SOURCE", "coinbase").lower()
    # Coinbase quote currency for BTC/ETH products: USD -> BTC-USD, EUR -> BTC-EUR
    quote_currency: str = os.environ.get("QUOTE_CURRENCY", "USD").upper()

    # ---- trust ladder ----
    trust_stage: str = os.environ.get("TRUST_STAGE", "paper").lower()  # paper|small|scale

    # ---- dashboard security ----
    dashboard_api_token: str = Field(default_factory=lambda: os.environ.get("DASHBOARD_API_TOKEN", ""), repr=False)
    dashboard_cors_origins: str = os.environ.get("DASHBOARD_CORS_ORIGINS", "")

    # ---- persistence ----
    state_path: str = str(DATA_DIR / "trading_state.json")
    events_path: str = str(DATA_DIR / "events.jsonl")

    def is_paper(self) -> bool:
        return self.execution_mode == "paper"

    def is_demo(self) -> bool:
        return self.execution_mode == "demo"

    def is_live(self) -> bool:
        return self.execution_mode == "live"

    def round_trip_cost_bps(self) -> float:
        """Worst-case cost of one trade: maker entry + taker (stop) exit + slippage."""
        return self.maker_fee_bps + self.taker_fee_bps + self.slippage_bps


config = Config()