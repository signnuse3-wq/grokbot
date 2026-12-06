import json
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from crokbot.config import Config
from crokbot.dashboard.server import create_app
from crokbot.dashboard.store import TradeStore
from crokbot.desk.orchestrator import Desk
from crokbot.execution.coinbase_broker import CoinbaseAdvancedBroker
from crokbot.execution.paper import PaperBroker
from crokbot.math.indicators import compute_state
from crokbot.risk.engine import RiskEngine
from crokbot.state import BookLevel, OrderBook
from crokbot.strategy.position_manager import PositionManager
from crokbot.strategy.trend import Signal


def test_coinbase_broker_sync_order_detects_live_maker_fill_and_arms_stop():
    session = MagicMock()

    # 1st POST: entry limit order -> cb-entry-1; 2nd POST: resting TP order -> cb-tp-1
    post_entry = MagicMock(status_code=200)
    post_entry.json.return_value = {"success": True, "success_response": {"order_id": "cb-entry-1"}}
    post_tp = MagicMock(status_code=200)
    post_tp.json.return_value = {"success": True, "success_response": {"order_id": "cb-tp-1"}}
    session.post.side_effect = [post_entry, post_tp]

    # GET historical order status: entry filled on Coinbase, TP still OPEN
    get_entry_filled = MagicMock(status_code=200)
    get_entry_filled.json.return_value = {
        "order": {
            "order_id": "cb-entry-1",
            "status": "FILLED",
            "average_filled_price": "55700.0",
            "filled_size": "0.0025",
            "total_fees": "0.3481",
        }
    }
    get_accounts = MagicMock(status_code=200)
    get_accounts.json.return_value = {
        "accounts": [
            {"currency": "EUR", "available_balance": {"value": "160.0"}},
            {"currency": "BTC", "available_balance": {"value": "0.0025"}},
        ]
    }
    get_open = MagicMock(status_code=200)
    get_open.json.return_value = {"orders": []}
    get_tp_open = MagicMock(status_code=200)
    get_tp_open.json.return_value = {
        "order": {"order_id": "cb-tp-1", "status": "OPEN"}
    }

    def get_side_effect(url, **kwargs):
        if "orders/historical/cb-entry-1" in url:
            return get_entry_filled
        if "orders/historical/cb-tp-1" in url:
            return get_tp_open
        if "orders/historical/batch" in url:
            return get_open
        return get_accounts

    session.get.side_effect = get_side_effect

    cfg = Config(initial_balance=300.0, max_order_notional=300.0, max_position_notional=300.0)
    broker = CoinbaseAdvancedBroker(
        api_key="org/key",
        api_secret="secret",
        quote_currency="EUR",
        session=session,
        token_provider=lambda m, p: "jwt",
    )
    risk = RiskEngine(cfg, broker)
    pm = PositionManager(cfg, broker, risk)

    sig = Signal(
        symbol="BTC-EUR", side="buy", setup="breakout",
        stop_distance=600.0, target_distance=1_200.0, atr=400.0,
        target_bps=215.0, bar_ts=3600 * 10, reason="live breakout",
    )
    o = pm.submit_entry(sig, qty=0.0025, bid=55_700.0, ask=55_705.0, now_ts=1_000.0)
    assert o is not None and o.status == "new"
    assert pm.pending_entry("BTC-EUR") is not None

    # Next tick: PositionManager syncs with Coinbase, sees FILLED @ 55700, arms bracket & resting TP!
    events = pm.step_symbol("BTC-EUR", bid=55_710.0, ask=55_715.0, now_ts=1_003.0)
    assert any(e.get("event") == "entry_filled" for e in events)
    pos = pm.active_position("BTC-EUR")
    assert pos is not None
    assert pos.entry_price == 55_700.0
    assert pos.stop_price == 55_100.0
    assert pos.target_price == 56_900.0
    assert pos.tp_order is not None and pos.tp_order.order_id == "cb-tp-1"


def test_dashboard_api_token_blocks_unauthenticated_mutations_while_allowing_reads(tmp_path):
    cfg = Config(
        dashboard_api_token="top-secret-token",
        events_path=str(tmp_path / "events.jsonl"),
        state_path=str(tmp_path / "state.json"),
    )
    broker = PaperBroker.from_config(cfg, initial_balance=300.0)
    desk = Desk(cfg=cfg, broker=broker, trade_store=TradeStore())
    app = create_app(desk=desk, trade_store=desk.trade_store)
    client = TestClient(app)

    # Read endpoints remain accessible for dashboard / keepalive probes
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/summary").status_code == 200

    # All mutating POST endpoints reject unauthenticated callers with 401
    assert client.post("/api/emergency/kill").status_code == 401
    assert client.post("/api/mode", json={"mode": "paper"}).status_code == 401
    assert client.post("/api/orders/manual", json={"symbol": "BTC-EUR", "side": "buy", "qty": 0.001}).status_code == 401
    assert client.post("/api/context/news", json={"headline": "test"}).status_code == 401

    # Valid Bearer or X-API-Token header succeeds
    r_ok = client.post(
        "/api/mode",
        json={"mode": "paper"},
        headers={"Authorization": "Bearer top-secret-token"},
    )
    assert r_ok.status_code == 200
    desk.close()


def test_desk_tick_broadcasts_ws_without_writing_tick_bloat_to_events_jsonl(tmp_path):
    events_file = tmp_path / "events.jsonl"
    cfg = Config(
        enable_trend_strategy=False,
        events_path=str(events_file),
        state_path=str(tmp_path / "state.json"),
    )
    broker = PaperBroker.from_config(cfg, initial_balance=300.0)
    broadcasted = []
    desk = Desk(cfg=cfg, broker=broker, event_callback=lambda ev: broadcasted.append(ev))

    book = OrderBook("BTC-EUR", bids=[BookLevel(55_000.0, 1.0)], asks=[BookLevel(55_005.0, 1.0)])
    st = compute_state(book, [55_000.0, 55_002.5], reference_price=55_000.0)
    for _ in range(15):
        desk.tick(st)
    desk.close()

    # Live WebSocket callback received all 15 ticks
    assert sum(1 for e in broadcasted if e.get("type") == "tick") == 15
    # Durable disk log has 0 tick lines!
    lines = events_file.read_text(encoding="utf-8").splitlines() if events_file.exists() else []
    assert all(json.loads(line).get("type") != "tick" for line in lines if line.strip())


def test_paper_broker_generates_unique_restart_safe_order_ids():
    b1 = PaperBroker(initial_balance=300.0)
    b1.set_market("BTC-EUR", 50_000.0)
    b2 = PaperBroker(initial_balance=300.0)
    b2.set_market("BTC-EUR", 50_000.0)
    from crokbot.execution.broker import Order

    o1 = b1.place(Order(symbol="BTC-EUR", side="buy", qty=0.001, price=49_000.0))
    o2 = b2.place(Order(symbol="BTC-EUR", side="buy", qty=0.001, price=49_000.0))
    assert o1.order_id != o2.order_id
