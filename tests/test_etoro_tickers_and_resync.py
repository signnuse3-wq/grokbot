"""TDD tests for live eToro instrument ticker resolution, paper-trade purging, and desk resync."""
from __future__ import annotations

import json
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from crokbot.config import Config
from crokbot.dashboard.server import create_app
from crokbot.dashboard.store import TradeRecord, TradeStore
from crokbot.desk.orchestrator import Desk
from crokbot.execution.etoro import EToroBroker
from crokbot.execution.paper import PaperBroker


def _mock_resp(status_code: int, payload: dict):
    r = MagicMock()
    r.status_code = status_code
    r.json.return_value = payload
    r.text = str(payload)
    return r


def test_etoro_broker_resolves_unknown_instrument_ids_to_real_tickers_via_api():
    session = MagicMock()

    def fake_get(url, headers=None, timeout=10):
        if "/trading/info/" in url:
            return _mock_resp(
                200,
                {
                    "clientPortfolio": {
                        "credit": 29.5,
                        "positions": [
                            {"positionID": 101, "instrumentID": 1028, "isBuy": False, "units": 1.17, "amount": 30.34, "openRate": 25.88},
                            {"positionID": 102, "instrumentID": 1098, "isBuy": True, "units": 2.94, "amount": 150.0, "openRate": 50.89},
                        ],
                    }
                },
            )
        if "/market-data/instruments" in url:
            return _mock_resp(
                200,
                {
                    "instrumentDisplayDatas": [
                        {"instrumentID": 1028, "symbolFull": "PFE", "instrumentDisplayName": "Pfizer"},
                        {"instrumentID": 1098, "symbolFull": "FLOT", "instrumentDisplayName": "iShares Floating Rate Bond ETF"},
                    ]
                },
            )
        return _mock_resp(404, {})

    session.get.side_effect = fake_get
    brk = EToroBroker(
        api_key="api-k",
        user_key="usr-k",
        env="real",
        session=session,
        min_request_interval=0.0,
        known_symbols=("BTC-GBP", "ETH-GBP"),
    )

    pos = brk.positions()
    assert "PFE" in pos
    assert "FLOT" in pos
    assert "1028" not in pos
    assert "1098" not in pos
    assert abs(pos["PFE"] - (-1.17)) < 1e-6
    assert abs(pos["FLOT"] - 2.94) < 1e-6

    details = brk.list_positions_detailed()
    assert details[0]["symbol"] == "PFE"
    assert details[0]["display_name"] == "Pfizer"
    assert details[1]["symbol"] == "FLOT"


def test_trade_store_purge_paper_trades_removes_paper_records_and_rewrites_jsonl(tmp_path):
    events_file = tmp_path / "events.jsonl"
    events_file.write_text(
        "\n".join(
            [
                json.dumps({"type": "order", "order_id": "paper-111-1", "symbol": "BTC-EUR", "side": "buy", "qty": 0.005, "price": 55000.0, "status": "filled"}),
                json.dumps({"type": "fill", "order_id": "paper-111-2", "symbol": "BTC-EUR", "side": "sell", "qty": 0.005, "price": 55100.0, "status": "filled", "realized_pnl": 0.5}),
                json.dumps({"type": "bracket_event", "symbol": "BTC-EUR", "event": "entry_filled"}),
                json.dumps({"type": "fill", "order_id": "etoro-live-99", "symbol": "BTC-GBP", "side": "buy", "qty": 0.002, "price": 36000.0, "status": "filled"}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    store = TradeStore()
    store.load_from_jsonl(str(events_file))
    assert len(store.get_trades()) == 3

    removed = store.purge_paper_trades(events_path=str(events_file))
    assert removed == 2
    remaining = store.get_trades()
    assert len(remaining) == 1
    assert remaining[0].trade_id == "etoro-live-99"

    # Reloading from jsonl must NOT bring paper trades back
    store2 = TradeStore()
    store2.load_from_jsonl(str(events_file))
    assert [t.trade_id for t in store2.get_trades()] == ["etoro-live-99"]


def test_api_resync_endpoint_purges_paper_trades_and_returns_live_ticker_positions(tmp_path):
    events_file = tmp_path / "events.jsonl"
    state_file = tmp_path / "trading_state.json"
    cfg = Config(
        execution_mode="paper",
        broker="paper",
        initial_balance=400.0,
        quote_currency="GBP",
        primary_symbol="BTC-GBP",
        secondary_symbol="ETH-GBP",
        events_path=str(events_file),
        state_path=str(state_file),
    )
    store = TradeStore()
    store.record(
        TradeRecord(
            trade_id="paper-999-1",
            timestamp="2026-12-17T10:00:00Z",
            symbol="BTC-EUR",
            side="buy",
            qty=0.005,
            price=55_000.0,
            notional=275.0,
            status="filled",
        )
    )
    broker = PaperBroker.from_config(cfg, initial_balance=400.0)
    desk = Desk(cfg=cfg, broker=broker, trade_store=store)
    app = create_app(desk=desk, trade_store=store)
    client = TestClient(app)

    r = client.post("/api/resync", json={"purge_paper_trades": True})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["paper_trades_removed"] == 1
    assert client.get("/api/trades").json()["total"] == 0
    desk.close()


def test_dashboard_html_renders_ticker_positions_and_resync_button():
    cfg = Config()
    broker = PaperBroker.from_config(cfg, initial_balance=400.0)
    desk = Desk(cfg=cfg, broker=broker, trade_store=TradeStore())
    app = create_app(desk=desk, trade_store=desk.trade_store)
    client = TestClient(app)

    html = client.get("/").text
    assert 'id="btn-resync-desk"' in html
    assert "resyncDesk()" in html
    assert "/api/resync" in html
    assert "detailed_positions" in html
    desk.close()
