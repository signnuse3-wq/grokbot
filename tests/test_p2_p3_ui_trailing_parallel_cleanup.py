from pathlib import Path
from unittest.mock import patch
import pytest
from fastapi.testclient import TestClient

from crokbot.config import Config
from crokbot.dashboard.server import create_app
from crokbot.dashboard.store import TradeStore
from crokbot.desk.orchestrator import Desk
from crokbot.execution.paper import PaperBroker
from crokbot.market.coinbase import CoinbaseFeed
from crokbot.risk.engine import RiskEngine
from crokbot.state import BookLevel, OrderBook
from crokbot.strategy.position_manager import PositionManager
from crokbot.strategy.trend import Signal


def test_dashboard_replaces_dead_bot_cards_with_live_bracket_risk_and_eur_symbols(tmp_path):
    cfg = Config(
        events_path=str(tmp_path / "events.jsonl"),
        state_path=str(tmp_path / "state.json"),
    )
    broker = PaperBroker.from_config(cfg, initial_balance=300.0)
    desk = Desk(cfg=cfg, broker=broker, trade_store=TradeStore())
    app = create_app(desk=desk, trade_store=desk.trade_store)
    client = TestClient(app)

    html = client.get("/").text
    assert 'id="active-brackets-box"' in html
    assert 'id="risk-budget-detail"' in html
    assert "BTC-EUR" in html
    assert "ETH-EUR" in html
    assert "trend_entry" in html
    # Dead static fake cards removed
    assert "QUOTING (0.90)" not in html
    assert "AT TARGET (0.90)" not in html
    desk.close()


def test_position_manager_trailing_stop_locks_in_gains_above_1_5_r():
    cfg = Config(
        initial_balance=1_000.0,
        max_order_notional=1_000.0,
        max_position_notional=1_000.0,
        maker_fee_bps=25.0,
        taker_fee_bps=50.0,
        breakeven_at_r=1.0,
        trail_start_r=1.5,
        trail_distance_r=1.0,
    )
    broker = PaperBroker.from_config(cfg, initial_balance=1_000.0)
    broker.set_book("BTC-EUR", bid=50_000.0, ask=50_010.0)
    risk = RiskEngine(cfg, broker)
    pm = PositionManager(cfg, broker, risk)

    # Initial risk R = 500, target = +1200 (2.4R -> 51,200)
    sig = Signal(
        symbol="BTC-EUR", side="buy", setup="breakout",
        stop_distance=500.0, target_distance=1_200.0, atr=333.3,
        target_bps=240.0, bar_ts=3600 * 10, reason="trail test",
    )
    pm.submit_entry(sig, qty=0.01, bid=50_000.0, ask=50_010.0, now_ts=1_000.0)
    broker.set_book("BTC-EUR", bid=49_980.0, ask=49_990.0)
    pm.step_symbol("BTC-EUR", bid=49_980.0, ask=49_990.0, now_ts=1_005.0)
    pos = pm.active_position("BTC-EUR")
    assert pos is not None

    # Rally to +1.8R (50,900) -> trailing stop lifts to 50,900 - 1.0*500 = 50,400 (+0.8R locked!)
    broker.set_book("BTC-EUR", bid=50_900.0, ask=50_910.0)
    evs = pm.step_symbol("BTC-EUR", bid=50_900.0, ask=50_910.0, now_ts=1_100.0)
    assert pos.stop_price == pytest.approx(50_400.0)
    assert any(e.get("event") == "trailing_stop_updated" for e in evs)


def test_coinbase_feed_fetch_books_fetches_multiple_symbols_in_parallel():
    feed = CoinbaseFeed(quote="EUR")

    def fake_fetch(sym: str, depth: int = 5):
        px = 55_000.0 if "BTC" in sym else 1_550.0
        return OrderBook(sym, bids=[BookLevel(px - 1, 1.0)], asks=[BookLevel(px + 1, 1.0)])

    with patch.object(feed, "fetch_book", side_effect=fake_fetch):
        books = feed.fetch_books(["BTC-EUR", "ETH-EUR"])
    assert set(books.keys()) == {"BTC-EUR", "ETH-EUR"}
    assert books["BTC-EUR"].best_bid == 54_999.0
    assert books["ETH-EUR"].best_bid == 1_549.0


def test_dead_disconnected_modules_removed():
    repo = Path(__file__).resolve().parent.parent / "crokbot"
    assert not (repo / "alerts" / "alerts.py").exists()
    assert not (repo / "execution" / "liquidity.py").exists()
    assert not (repo / "math" / "coin_indicators.py").exists()
    assert not (repo / "risk" / "portfolio_risk.py").exists()
