"""Tests verifying 24/7 eToro crypto schedule, weekend full-size behavior, and API metadata."""
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

import crokbot_live_run
from crokbot.config import Config
from crokbot.dashboard.server import create_app
from crokbot.dashboard.store import TradeStore
from crokbot.desk.orchestrator import Desk
from crokbot.execution.etoro import EToroBroker, is_crypto_symbol
from crokbot.execution.paper import PaperBroker
from crokbot.market.external_context import ExternalContextProvider, current_session_window
from crokbot.policy.compose import _sentiment_params
from crokbot.state import ComputedState
from crokbot.strategy.trend import size_multiplier


def test_etoro_identifies_crypto_symbols_as_24_7_and_equities_as_market_hours():
    assert is_crypto_symbol("BTC") is True
    assert is_crypto_symbol("BTC-GBP") is True
    assert is_crypto_symbol("ETH-EUR") is True
    assert is_crypto_symbol("SOL-USD") is True
    assert is_crypto_symbol("BTCUSDT") is True
    assert is_crypto_symbol("AAPL") is False
    assert is_crypto_symbol("NVDA") is False

    broker = EToroBroker(api_key="k", user_key="u", env="real", known_symbols=("BTC-GBP", "ETH-GBP"))
    assert broker.supports_24_7_crypto is True
    assert broker.is_24_7_symbol("BTC-GBP") is True
    assert broker.is_24_7_symbol("ETH-GBP") is True
    assert broker.trading_schedule("BTC-GBP") == "24/7"
    assert broker.trading_schedule("AAPL") == "market_hours"


def test_weekend_session_window_and_sizing_stay_full_size_in_24_7_crypto_mode():
    # Saturday 14:00 UTC
    sat_utc = datetime(2026, 12, 19, 14, 0, tzinfo=timezone.utc)
    assert current_session_window(sat_utc, crypto_24_7=True) == "crypto_24_7_weekend"
    assert current_session_window(sat_utc, crypto_24_7=False) == "weekend_thin"

    provider_24_7 = ExternalContextProvider(enable_network=False, crypto_24_7=True)
    ctx_24_7 = provider_24_7.get_context(now=sat_utc)
    assert ctx_24_7.session_window == "crypto_24_7_weekend"
    assert ctx_24_7.crypto_24_7 is True
    assert ctx_24_7.market_schedule == "24/7"

    cfg_24_7 = Config(crypto_24_7=True, weekend_size_multiplier=1.0)
    assert size_multiplier("buy", {"session_window": "crypto_24_7_weekend"}, cfg_24_7) == pytest.approx(1.0)
    assert size_multiplier("buy", {"session_window": "weekend_thin"}, cfg_24_7) == pytest.approx(1.0)

    cfg_throttled = Config(crypto_24_7=False, weekend_size_multiplier=0.75)
    assert size_multiplier("buy", {"session_window": "weekend_thin"}, cfg_throttled) == pytest.approx(0.75)

    state = ComputedState(
        symbol="BTC-GBP",
        mid_price=35000.0,
        spread=2.0,
        spread_bps=0.5,
        order_imbalance=0.0,
        near_imbalance=0.0,
        realized_vol=0.01,
        price_change_bps=0.0,
        reference_price=35000.0,
        bid_depth=1.0,
        ask_depth=1.0,
        bid_price=34999.0,
        ask_price=35001.0,
        extra={"session_window": "crypto_24_7_weekend"},
    )
    _, mult_24_7 = _sentiment_params(state, cfg_24_7)
    _, mult_throttled = _sentiment_params(state, cfg_throttled)
    assert mult_24_7 == pytest.approx(1.0)
    assert mult_throttled == pytest.approx(0.75)


def test_live_runner_config_and_api_expose_24_7_crypto_schedule():
    cfg = crokbot_live_run.build_live_runner_config({
        "EXECUTION_MODE": "live",
        "BROKER": "etoro",
        "ETORO_ENV": "real",
        "CRYPTO_24_7": "true",
        "WEEKEND_SIZE_MULTIPLIER": "1.0",
    })
    assert cfg.crypto_24_7 is True
    assert cfg.weekend_size_multiplier == pytest.approx(1.0)

    broker = PaperBroker(initial_balance=400.0)
    desk = Desk(
        cfg=cfg,
        broker=broker,
        bots=[],
        trade_store=TradeStore(),
        context_provider=ExternalContextProvider(enable_network=False, crypto_24_7=True),
    )
    client = TestClient(create_app(desk=desk, trade_store=desk.trade_store))

    health = client.get("/api/health").json()
    assert health["crypto_24_7"] is True
    assert health["market_schedule"] == "24/7"

    mode = client.get("/api/mode").json()
    assert mode["crypto_24_7"] is True
    assert mode["market_schedule"] == "24/7"

    summary = client.get("/api/summary").json()
    assert summary["crypto_24_7"] is True
    assert summary["market_schedule"] == "24/7"
