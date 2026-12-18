"""TDD tests for £400 total-order exposure limit (positions + resting open orders) and GBP UI metadata."""
from __future__ import annotations

from fastapi.testclient import TestClient

from crokbot.config import Config
from crokbot.dashboard.server import create_app
from crokbot.dashboard.store import TradeStore
from crokbot.desk.orchestrator import Desk
from crokbot.execution.broker import Order
from crokbot.execution.paper import PaperBroker
from crokbot.risk.engine import RiskEngine, gate_and_place


def test_risk_engine_limits_total_open_orders_plus_positions_to_400_cap():
    cfg = Config(
        quote_currency="GBP",
        primary_symbol="BTC-GBP",
        secondary_symbol="ETH-GBP",
        initial_balance=400.0,
        max_order_notional=400.0,
        max_position_notional=400.0,
        price_band_pct=5.0,
    )
    broker = PaperBroker.from_config(cfg, initial_balance=400.0)
    broker.set_market("BTC-GBP", 40_000.0)
    broker.set_market("ETH-GBP", 1_000.0)
    eng = RiskEngine(cfg, broker)

    # 1. Place a resting non-filled limit buy of £250 on BTC-GBP (0.00625 * 40,000 = 250)
    ord1 = Order(symbol="BTC-GBP", side="buy", qty=0.00625, price=39_900.0, order_type="limit", post_only=True)
    res1 = gate_and_place(eng, broker, ord1, ref=40_000.0, bid=39_950.0, ask=40_050.0, position=0.0)
    assert res1.status == "new"

    # 2. A second resting limit buy of £200 on ETH-GBP would push total committed orders to ~£449 > £400 -> REJECTED
    ord2 = Order(symbol="ETH-GBP", side="buy", qty=0.20, price=999.0, order_type="limit", post_only=True)
    res2 = gate_and_place(eng, broker, ord2, ref=1_000.0, bid=999.5, ask=1_000.5, position=0.0)
    assert res2.status == "rejected"
    assert "400" in res2.reason or "cap" in res2.reason.lower()

    # 3. A smaller £140 buy on ETH-GBP keeps total committed orders at ~£389 <= £400 -> ALLOWED
    ord3 = Order(symbol="ETH-GBP", side="buy", qty=0.14, price=999.0, order_type="limit", post_only=True)
    res3 = gate_and_place(eng, broker, ord3, ref=1_000.0, bid=999.5, ask=1_000.5, position=0.0)
    assert res3.status == "new"


def test_risk_engine_does_not_double_count_reducing_tp_orders_against_400_cap():
    cfg = Config(
        quote_currency="GBP",
        primary_symbol="BTC-GBP",
        secondary_symbol="ETH-GBP",
        initial_balance=400.0,
        max_order_notional=400.0,
        max_position_notional=400.0,
        price_band_pct=5.0,
    )
    broker = PaperBroker.from_config(cfg, initial_balance=400.0)
    broker.set_market("BTC-GBP", 40_000.0)
    broker.set_market("ETH-GBP", 1_000.0)
    eng = RiskEngine(cfg, broker)

    # Open £200 BTC-GBP long (0.005 * 40,000 = 200)
    filled = gate_and_place(
        eng, broker,
        Order(symbol="BTC-GBP", side="buy", qty=0.005, price=0.0, order_type="market"),
        ref=40_000.0, position=0.0,
    )
    assert filled.status == "filled"

    # Place a resting reducing take-profit sell order for the £200 position (0.005 @ 42,000 = £210)
    tp = gate_and_place(
        eng, broker,
        Order(symbol="BTC-GBP", side="sell", qty=0.005, price=42_000.0, order_type="limit", post_only=True),
        ref=40_000.0, bid=39_990.0, ask=40_010.0, position=0.005,
    )
    assert tp.status == "new"

    # Remaining headroom should still be ~£200 (not £0 from double-counting the reducing TP sell!)
    eth_buy = gate_and_place(
        eng, broker,
        Order(symbol="ETH-GBP", side="buy", qty=0.15, price=999.0, order_type="limit", post_only=True),
        ref=1_000.0, bid=999.5, ask=1_000.5, position=0.0,
    )
    assert eth_buy.status == "new"


def test_api_summary_and_dashboard_expose_gbp_currency_and_400_cap():
    cfg = Config(
        quote_currency="GBP",
        primary_symbol="BTC-GBP",
        secondary_symbol="ETH-GBP",
        initial_balance=400.0,
        max_order_notional=400.0,
        max_position_notional=400.0,
    )
    broker = PaperBroker.from_config(cfg, initial_balance=400.0)
    desk = Desk(cfg=cfg, broker=broker, trade_store=TradeStore())
    app = create_app(desk=desk, trade_store=desk.trade_store)
    client = TestClient(app)

    s = client.get("/api/summary").json()
    assert s["quote_currency"] == "GBP"
    assert s["primary_symbol"] == "BTC-GBP"
    assert s["secondary_symbol"] == "ETH-GBP"
    assert s["notional_cap"] == 400.0

    html = client.get("/").text
    assert "BTC-GBP" in html
    assert "ETH-GBP" in html
    assert "£" in html
    desk.close()
