import pytest
from fastapi.testclient import TestClient

from crokbot.config import Config
from crokbot.desk.bots import DirectionalBot, HouseBot, MarketMakerBot
from crokbot.desk.orchestrator import Desk
from crokbot.execution.paper import PaperBroker
from crokbot.market.external_context import (
    ExternalContext,
    ExternalContextProvider,
    classify_news_headlines,
)
from crokbot.market.coinbase import parse_coinbase_book
from crokbot.math.indicators import compute_state
from crokbot.policy.compose import JevAnswers, directional_policy, market_maker_policy
from crokbot.state import BookLevel, ComputedState, OrderBook


def _state_with_context(
    symbol: str = "BTCUSDT",
    spread_bps_val: float = 25.0,
    news_impact: str = "none",
    news_sentiment: str = "neutral",
    fear_greed: float = 50.0,
    session_window: str = "us_market_open",
) -> ComputedState:
    mid = 65_000.0 if symbol.startswith("BTC") else 3_250.0
    half = mid * (spread_bps_val / 20_000.0)
    return ComputedState(
        symbol=symbol,
        mid_price=mid,
        spread=half * 2,
        spread_bps=spread_bps_val,
        order_imbalance=0.1,
        near_imbalance=0.1,
        realized_vol=0.004,
        price_change_bps=25.0,
        reference_price=mid * 0.9975,
        bid_depth=5.0,
        ask_depth=4.0,
        bid_price=round(mid - half, 4),
        ask_price=round(mid + half, 4),
        extra={
            "news_impact": news_impact,
            "news_sentiment": news_sentiment,
            "fear_greed_index": fear_greed,
            "session_window": session_window,
            "eth_btc_ratio": 0.05,
            "eth_btc_change_bps": 0.0,
            "eth_btc_regime": "neutral",
        },
    )


def test_classify_news_headlines_detects_critical_world_and_macro_events():
    impact, sentiment, types = classify_news_headlines([
        "Major crypto exchange suffers $400M hack, withdrawals halted",
    ])
    assert impact == "critical"
    assert sentiment == "bearish"
    assert "security_hack" in types

    impact2, sentiment2, types2 = classify_news_headlines([
        "Federal Reserve FOMC holds emergency briefing ahead of CPI inflation print",
    ])
    assert impact2 in ("high", "critical")
    assert "macro_fed" in types2

    impact3, sentiment3, types3 = classify_news_headlines([
        "Spot Bitcoin and Ethereum ETFs record $800M net daily inflow",
    ])
    assert impact3 in ("medium", "high")
    assert sentiment3 == "bullish"
    assert "etf_institutional" in types3


def test_critical_world_news_pulls_mm_quotes_and_blocks_directional():
    cfg = Config(halt_on_critical_news=True)
    s = _state_with_context(news_impact="critical", news_sentiment="bearish")

    mm_ans = JevAnswers(raw=["normal", "balanced", "low", "quote", "neutral"], confidence=0.95)
    mm_intents = market_maker_policy(mm_ans, s, cfg)
    assert all(i.action == "cancel" for i in mm_intents)
    assert "news" in mm_intents[0].reason.lower()

    dir_ans = JevAnswers(raw=["trending_up", "yes", "long", "high"], confidence=0.95)
    dir_intents = directional_policy(dir_ans, s, cfg)
    assert len(dir_intents) == 1
    assert dir_intents[0].action == "noop"
    assert "news" in dir_intents[0].reason.lower()


def test_bearish_high_impact_news_blocks_longs_and_skews_mm():
    cfg = Config(mm_quote_size=0.01, maker_fee_bps=0.0)
    s = _state_with_context(news_impact="high", news_sentiment="bearish")

    dir_ans = JevAnswers(raw=["trending_up", "yes", "long", "high"], confidence=0.90)
    dir_intents = directional_policy(dir_ans, s, cfg)
    assert dir_intents[0].action == "noop"
    assert "bearish" in dir_intents[0].reason.lower()

    mm_ans = JevAnswers(raw=["normal", "balanced", "low", "quote", "neutral"], confidence=0.90)
    mm_intents = market_maker_policy(mm_ans, s, cfg)
    buy_q = next(i for i in mm_intents if i.side == "buy")
    sell_q = next(i for i in mm_intents if i.side == "sell")
    assert buy_q.qty < sell_q.qty


def test_coinbase_maker_fee_floor_prevents_unprofitable_mm_quotes():
    # On Coinbase, 2 * maker_fee_bps = 20 bps; a 5 bps spread is unprofitable for MM
    cfg = Config(mm_min_spread_bps=2.0, maker_fee_bps=10.0)
    s = _state_with_context(spread_bps_val=5.0)
    mm_ans = JevAnswers(raw=["normal", "balanced", "low", "quote", "neutral"], confidence=0.95)
    intents = market_maker_policy(mm_ans, s, cfg)
    assert len(intents) == 1
    assert intents[0].action == "noop"
    assert "fee" in intents[0].reason.lower() or "spread" in intents[0].reason.lower()


def test_parse_coinbase_l2_book():
    raw = {
        "bids": [["65000.50", "0.42", 2], ["64990.00", "1.10", 3]],
        "asks": [["65015.50", "0.35", 1], ["65025.00", "0.90", 2]],
    }
    book = parse_coinbase_book("BTC-USD", raw)
    assert book.symbol == "BTC-USD"
    assert book.best_bid == 65000.50
    assert book.best_ask == 65015.50
    assert book.bid_depth == pytest.approx(1.52)


def test_external_context_provider_manual_news_injection():
    provider = ExternalContextProvider(enable_network=False)
    provider.inject_news("Breaking: Stablecoin USDC temporarily depegs on major venue")
    ctx = provider.get_context()
    assert isinstance(ctx, ExternalContext)
    assert ctx.news_impact == "critical"
    assert ctx.news_sentiment == "bearish"
    assert len(ctx.news_headlines) >= 1


def test_dashboard_context_and_news_injection_endpoint():
    from crokbot.dashboard.server import create_app
    from crokbot.dashboard.store import TradeStore

    cfg = Config()
    broker = PaperBroker(initial_balance=10_000.0)
    provider = ExternalContextProvider(enable_network=False)
    desk = Desk(cfg=cfg, broker=broker, bots=[], trade_store=TradeStore(), context_provider=provider)
    app = create_app(desk=desk, trade_store=desk.trade_store)
    client = TestClient(app)

    res = client.post("/api/context/news", json={"headline": "Emergency FOMC rate hike announced"})
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "injected"
    assert body["context"]["news_impact"] in ("high", "critical")

    res_get = client.get("/api/context")
    assert res_get.status_code == 200
    assert "Emergency FOMC rate hike announced" in res_get.json()["news_headlines"]
    desk.close()


def test_risk_engine_exposure_invariant_property():
    from hypothesis import HealthCheck, given, settings, strategies as st
    from crokbot.execution.broker import Order
    from crokbot.risk.engine import RiskEngine

    @settings(suppress_health_check=[HealthCheck.too_slow], deadline=None)
    @given(
        qty=st.floats(min_value=0.001, max_value=2.0, allow_nan=False, allow_infinity=False),
        price=st.floats(min_value=100.0, max_value=100_000.0, allow_nan=False, allow_infinity=False),
        existing_btc=st.floats(min_value=0.0, max_value=0.01, allow_nan=False, allow_infinity=False),
    )
    def check_invariant(qty: float, price: float, existing_btc: float):
        broker = PaperBroker(initial_balance=1_000.0)
        broker.set_market("BTCUSDT", price)
        broker._pos["BTCUSDT"] = existing_btc
        cfg = Config(initial_balance=1_000.0, max_order_notional=300.0, max_position_notional=300.0)
        eng = RiskEngine(cfg, broker)
        o = Order(symbol="BTCUSDT", side="buy", qty=qty, price=0.0, order_type="market")
        dec = eng.check(o, reference_price=price, position=existing_btc)
        if dec.ok:
            assert qty * price <= 300.0 + 1e-6
            assert (existing_btc + qty) * price <= 300.0 + 1e-6

    check_invariant()

