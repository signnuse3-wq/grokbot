from fastapi.testclient import TestClient

from crokbot.config import Config
from crokbot.dashboard.server import create_app
from crokbot.dashboard.store import TradeStore
from crokbot.desk.orchestrator import Desk
from crokbot.execution.paper import PaperBroker
from crokbot.market.candles import Candle
from crokbot.market.external_context import ExternalContextProvider
from crokbot.math.indicators import compute_state
from crokbot.state import BookLevel, OrderBook


def _book(symbol: str, bid: float, ask: float) -> OrderBook:
    return OrderBook(symbol=symbol, bids=[BookLevel(bid, 1.0)], asks=[BookLevel(ask, 1.0)])


def _breakout_candles() -> tuple[list[Candle], list[Candle]]:
    trend_bars = [
        Candle(ts=21600 * i, open=50_000 + i * 300, high=50_400 + i * 300,
               low=49_900 + i * 300, close=50_300 + i * 300, volume=50.0)
        for i in range(26)
    ]
    sig_bars = [
        Candle(ts=3600 * i, open=55_000 + i * 120, high=55_900 + i * 120,
               low=54_300 + i * 120, close=55_150 + i * 120, volume=20.0)
        for i in range(25)
    ]
    prev_high = max(c.high for c in sig_bars[-20:])
    sig_bars.append(
        Candle(ts=3600 * 25, open=prev_high - 100, high=prev_high + 600,
               low=prev_high - 500, close=prev_high + 450, volume=35.0)
    )
    return sig_bars, trend_bars


def test_default_desk_disables_legacy_mm_and_house_churn_and_runs_trend_brackets():
    cfg = Config(
        initial_balance=1_000.0,
        max_order_notional=1_000.0,
        max_position_notional=1_000.0,
        maker_fee_bps=25.0,
        taker_fee_bps=50.0,
    )
    broker = PaperBroker.from_config(cfg, initial_balance=1_000.0)
    store = TradeStore()
    desk = Desk(cfg=cfg, broker=broker, trade_store=store)

    # Legacy microstructure seats are off by default
    assert desk.bots == []

    sig_bars, trend_bars = _breakout_candles()
    last_px = sig_bars[-1].close
    book = _book("BTCUSDT", bid=last_px - 1.0, ask=last_px + 1.0)
    broker.set_book("BTCUSDT", bid=last_px - 1.0, ask=last_px + 1.0)
    st = compute_state(book, [last_px - 10.0, last_px], reference_price=last_px - 10.0)

    orders = desk.step_candles("BTCUSDT", st, sig_bars, trend_bars, now_ts=100_000.0)
    assert len(orders) == 1
    entry_order = orders[0]
    assert entry_order.post_only is True
    assert entry_order.side == "buy"
    assert desk.position_manager.pending_entry("BTCUSDT") is not None

    # Same bar_ts does NOT submit a duplicate order on the next 3s tick
    orders_dup = desk.step_candles("BTCUSDT", st, sig_bars, trend_bars, now_ts=100_003.0)
    assert orders_dup == []

    # Real book trades strictly through entry limit -> fills entry and arms bracket (House does NOT flatten it!)
    broker.set_book("BTCUSDT", bid=entry_order.price - 5.0, ask=entry_order.price - 2.0)
    st2 = compute_state(
        _book("BTCUSDT", entry_order.price - 5.0, entry_order.price - 2.0),
        [last_px, entry_order.price - 3.5],
        reference_price=last_px,
    )
    desk.step_candles("BTCUSDT", st2, sig_bars, trend_bars, now_ts=100_006.0)
    active = desk.position_manager.active_position("BTCUSDT")
    assert active is not None
    assert broker.positions().get("BTCUSDT", 0.0) == entry_order.qty
    desk.close()


def test_dashboard_clear_news_and_summary_risk_fields():
    cfg = Config()
    broker = PaperBroker.from_config(cfg, initial_balance=1_000.0)
    prov = ExternalContextProvider(enable_network=False)
    desk = Desk(cfg=cfg, broker=broker, trade_store=TradeStore(), context_provider=prov)
    app = create_app(desk=desk, trade_store=desk.trade_store)
    client = TestClient(app)

    # Inject then clear via empty headline
    r1 = client.post("/api/context/news", json={"headline": "Exchange suffers major hack"})
    assert r1.status_code == 200
    assert r1.json()["context"]["news_impact"] == "critical"

    r2 = client.post("/api/context/news", json={"headline": ""})
    assert r2.status_code == 200
    assert r2.json()["status"] == "cleared"
    assert r2.json()["context"]["news_impact"] == "none"

    # Summary includes fees_paid, trades_today, drawdown_pct, and html has news-inject-text input
    summary = client.get("/api/summary").json()
    assert "fees_paid" in summary
    assert "trades_today" in summary
    assert "drawdown_pct" in summary

    html = client.get("/").text
    assert 'id="auto-news-list"' in html
    desk.close()
