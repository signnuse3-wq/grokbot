"""TDD tests for EToroBroker wiring, Demo<->Live switching, and trade close paths."""
from __future__ import annotations

from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from crokbot.config import Config
from crokbot.dashboard.server import create_app
from crokbot.dashboard.store import TradeStore
from crokbot.desk.orchestrator import Desk
from crokbot.execution.broker import Order
from crokbot.execution.etoro import EToroBroker
from crokbot.execution.factory import build_broker
from crokbot.execution.paper import PaperBroker


def _mock_resp(status_code: int, payload: dict):
    r = MagicMock()
    r.status_code = status_code
    r.json.return_value = payload
    r.text = str(payload)
    return r


def test_etoro_broker_maps_crypto_pair_symbols_and_uses_real_vs_demo_urls():
    session_demo = MagicMock()
    session_demo.post.return_value = _mock_resp(200, {"orderId": "demo-ord-1"})
    # No existing positions on open
    session_demo.get.return_value = _mock_resp(200, {"clientPortfolio": {"positions": []}})

    demo_brk = EToroBroker(
        api_key="api-k",
        user_key="usr-k",
        env="demo",
        session=session_demo,
        min_request_interval=0.0,
        known_symbols=("BTC-EUR", "ETH-EUR"),
    )
    demo_brk.set_market("BTC-EUR", 60_000.0)
    buy_ord = Order(symbol="BTC-EUR", side="buy", qty=0.002, price=0.0, order_type="market")
    placed_demo = demo_brk.place(buy_ord)

    assert placed_demo.status == "filled"
    assert placed_demo.order_id == "demo-ord-1"
    demo_url = session_demo.post.call_args.args[0]
    demo_json = session_demo.post.call_args.kwargs["json"]
    assert demo_url.endswith("/trading/execution/demo/market-open-orders/by-amount")
    assert demo_json["InstrumentID"] == 100000
    assert demo_json["IsBuy"] is True
    assert demo_json["Amount"] == 120.0  # 0.002 * 60000 (not 0.0!)

    # Real account must NOT contain '/real/' in execution URL
    session_real = MagicMock()
    session_real.post.return_value = _mock_resp(200, {"orderId": "real-ord-1"})
    session_real.get.return_value = _mock_resp(200, {"clientPortfolio": {"positions": []}})

    real_brk = EToroBroker(
        api_key="api-k",
        user_key="usr-k",
        env="real",
        session=session_real,
        min_request_interval=0.0,
        known_symbols=("BTC-EUR", "ETH-EUR"),
    )
    real_brk.set_market("ETH-EUR", 2_000.0)
    eth_ord = Order(symbol="ETH-EUR", side="buy", qty=0.05, price=0.0, order_type="market")
    placed_real = real_brk.place(eth_ord)

    assert placed_real.status == "filled"
    real_url = session_real.post.call_args.args[0]
    real_json = session_real.post.call_args.kwargs["json"]
    assert real_url.endswith("/trading/execution/market-open-orders/by-amount")
    assert "/real/" not in real_url
    assert real_json["InstrumentID"] == 100001
    assert real_json["IsBuy"] is True
    assert real_json["Amount"] == 100.0


def test_etoro_broker_positions_map_instrument_ids_back_to_active_symbols():
    session = MagicMock()
    session.get.return_value = _mock_resp(
        200,
        {
            "clientPortfolio": {
                "positions": [
                    {"positionID": 7711, "instrumentID": 100000, "isBuy": True, "units": 0.004, "amount": 240.0, "openRate": 60000.0},
                    {"positionID": 7712, "instrumentID": 100001, "isBuy": False, "units": 0.05, "amount": 100.0, "openRate": 2000.0},
                ]
            }
        },
    )
    brk = EToroBroker(
        api_key="api-k",
        user_key="usr-k",
        env="demo",
        session=session,
        min_request_interval=0.0,
        known_symbols=("BTC-EUR", "ETH-EUR"),
    )
    pos = brk.positions()
    assert pos["BTC-EUR"] == 0.004
    assert pos["ETH-EUR"] == -0.05

    details = brk.list_positions_detailed()
    assert len(details) == 2
    assert details[0]["position_id"] == "7711"
    assert details[0]["symbol"] == "BTC-EUR"


def test_etoro_broker_sell_on_open_long_routes_to_market_close_orders_endpoint():
    session = MagicMock()
    session.get.return_value = _mock_resp(
        200,
        {
            "clientPortfolio": {
                "positions": [
                    {"positionID": 9901, "instrumentID": 100000, "isBuy": True, "units": 0.005, "amount": 300.0, "openRate": 60000.0},
                ]
            }
        },
    )
    session.post.return_value = _mock_resp(200, {"orderId": "close-ord-9901"})

    brk = EToroBroker(
        api_key="api-k",
        user_key="usr-k",
        env="real",
        session=session,
        min_request_interval=0.0,
        known_symbols=("BTC-EUR", "ETH-EUR"),
    )
    brk.set_market("BTC-EUR", 61_000.0)
    close_ord = Order(symbol="BTC-EUR", side="sell", qty=0.005, price=0.0, order_type="market", reason="bracket stop_loss")
    result = brk.place(close_ord)

    assert result.status == "filled"
    assert result.order_id == "close-ord-9901"
    post_url = session.post.call_args.args[0]
    post_json = session.post.call_args.kwargs["json"]
    assert post_url.endswith("/trading/execution/market-close-orders/positions/9901")
    assert post_json["InstrumentId"] == 100000
    assert "UnitsToDeduct" not in post_json  # full close of the lot


def test_etoro_broker_partial_close_sends_units_to_deduct_and_close_position_works():
    session = MagicMock()
    session.get.return_value = _mock_resp(
        200,
        {
            "clientPortfolio": {
                "positions": [
                    {"positionID": 8801, "instrumentID": 100001, "isBuy": True, "units": 0.10, "amount": 200.0, "openRate": 2000.0},
                ]
            }
        },
    )
    session.post.return_value = _mock_resp(200, {"orderId": "close-part-1"})

    brk = EToroBroker(
        api_key="api-k",
        user_key="usr-k",
        env="demo",
        session=session,
        min_request_interval=0.0,
        known_symbols=("BTC-EUR", "ETH-EUR"),
    )
    res = brk.close_symbol("ETH-EUR", qty=0.04)
    assert res["success"] is True
    assert res["closed_count"] == 1
    post_url = session.post.call_args.args[0]
    post_json = session.post.call_args.kwargs["json"]
    assert post_url.endswith("/trading/execution/demo/market-close-orders/positions/8801")
    assert post_json["InstrumentId"] == 100001
    assert abs(post_json["UnitsToDeduct"] - 0.04) < 1e-9


def test_mode_switch_toggles_between_paper_etoro_demo_and_etoro_live_real():
    cfg = Config(
        execution_mode="paper",
        broker="etoro",
        initial_balance=300.0,
        coinbase_api_key="",
        coinbase_api_secret="",
        etoro_app_key="test-etoro-api-key",
        etoro_username="test-etoro-user-key",
        primary_symbol="BTC-EUR",
        secondary_symbol="ETH-EUR",
    )
    broker = PaperBroker.from_config(cfg, initial_balance=300.0)
    desk = Desk(cfg=cfg, broker=broker, trade_store=TradeStore())
    app = create_app(desk=desk, trade_store=desk.trade_store)
    client = TestClient(app)

    # 1. Switch to eToro DEMO
    r_demo = client.post("/api/mode", json={"mode": "demo"})
    assert r_demo.status_code == 200
    b_demo = r_demo.json()
    assert b_demo["execution_mode"] == "demo"
    assert b_demo["broker"] == "etoro"
    assert b_demo["etoro_env"] == "demo"
    assert isinstance(desk.broker, EToroBroker)
    assert desk.broker.env == "demo"

    # 2. Switch from DEMO to LIVE (eToro Real)
    r_live = client.post("/api/mode", json={"mode": "live"})
    assert r_live.status_code == 200
    b_live = r_live.json()
    assert b_live["execution_mode"] == "live"
    assert b_live["broker"] == "etoro"
    assert b_live["etoro_env"] == "real"
    assert isinstance(desk.broker, EToroBroker)
    assert desk.broker.env == "real"
    assert desk.cfg.trust_stage == "small"

    # 3. Switch back to DEMO
    r_demo2 = client.post("/api/mode", json={"mode": "demo"})
    assert r_demo2.status_code == 200
    assert isinstance(desk.broker, EToroBroker)
    assert desk.broker.env == "demo"
    desk.close()


def test_api_close_position_and_close_all_endpoints_flatten_open_trades():
    cfg = Config(execution_mode="paper", broker="paper", initial_balance=300.0)
    broker = PaperBroker.from_config(cfg, initial_balance=300.0)
    broker.set_market("BTC-EUR", 50_000.0)
    broker.set_market("ETH-EUR", 2_000.0)
    broker.place(Order(symbol="BTC-EUR", side="buy", qty=0.002, price=0.0, order_type="market"))
    broker.place(Order(symbol="ETH-EUR", side="buy", qty=0.05, price=0.0, order_type="market"))

    desk = Desk(cfg=cfg, broker=broker, trade_store=TradeStore())
    app = create_app(desk=desk, trade_store=desk.trade_store)
    client = TestClient(app)

    assert "BTC-EUR" in broker.positions()
    assert "ETH-EUR" in broker.positions()

    # Close single symbol
    r1 = client.post("/api/positions/close", json={"symbol": "BTC-EUR"})
    assert r1.status_code == 200
    assert r1.json()["status"] == "ok"
    assert "BTC-EUR" not in broker.positions()
    assert "ETH-EUR" in broker.positions()

    # Close all remaining positions
    r2 = client.post("/api/positions/close_all")
    assert r2.status_code == 200
    assert r2.json()["status"] == "ok"
    assert broker.positions() == {}
    desk.close()


def test_dashboard_html_has_demo_live_toggle_and_close_trade_controls():
    cfg = Config()
    broker = PaperBroker.from_config(cfg, initial_balance=300.0)
    desk = Desk(cfg=cfg, broker=broker, trade_store=TradeStore())
    app = create_app(desk=desk, trade_store=desk.trade_store)
    client = TestClient(app)

    html = client.get("/").text
    assert 'id="btn-mode-paper"' in html
    assert 'id="btn-mode-demo"' in html
    assert 'id="btn-mode-live"' in html
    assert "switchExecutionMode('demo')" in html
    assert "switchExecutionMode('live')" in html
    assert 'id="btn-close-all-positions"' in html
    assert "closePosition(" in html
    assert "closeAllPositions()" in html
    assert "/api/positions/close" in html
    desk.close()
