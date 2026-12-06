from fastapi.testclient import TestClient

from crokbot.config import Config
from crokbot.dashboard.server import create_app
from crokbot.dashboard.store import TradeStore
from crokbot.desk.orchestrator import Desk
from crokbot.execution.coinbase_broker import CoinbaseAdvancedBroker
from crokbot.execution.paper import PaperBroker


def test_mode_switch_rejects_live_when_credentials_missing_and_stays_in_paper():
    cfg = Config(
        execution_mode="paper",
        broker="paper",
        coinbase_api_key="",
        coinbase_api_secret="",
        etoro_app_key="",
        etoro_username="",
    )
    broker = PaperBroker.from_config(cfg, initial_balance=300.0)
    desk = Desk(cfg=cfg, broker=broker, trade_store=TradeStore())
    app = create_app(desk=desk, trade_store=desk.trade_store)
    client = TestClient(app)

    r0 = client.get("/api/mode")
    assert r0.status_code == 200
    assert r0.json()["execution_mode"] == "paper"

    # Attempting to switch to live without API keys fails safely and stays in paper
    r_fail = client.post("/api/mode", json={"mode": "live"})
    assert r_fail.status_code == 400
    assert "credential" in r_fail.json()["reason"].lower() or "api" in r_fail.json()["reason"].lower()
    assert desk.cfg.execution_mode == "paper"
    assert isinstance(desk.broker, PaperBroker)
    desk.close()


def test_mode_switch_toggles_between_paper_and_live_when_credentials_present():
    cfg = Config(
        execution_mode="paper",
        broker="paper",
        initial_balance=300.0,
        coinbase_api_key="organizations/org1/apiKeys/key1",
        coinbase_api_secret="dummy-pem-secret",
    )
    broker = PaperBroker.from_config(cfg, initial_balance=300.0)
    desk = Desk(cfg=cfg, broker=broker, trade_store=TradeStore())
    app = create_app(desk=desk, trade_store=desk.trade_store)
    client = TestClient(app)

    # Flip to LIVE -> swaps to CoinbaseAdvancedBroker
    r_live = client.post("/api/mode", json={"mode": "live"})
    assert r_live.status_code == 200
    body_live = r_live.json()
    assert body_live["execution_mode"] == "live"
    assert body_live["broker"] == "coinbase"
    assert isinstance(desk.broker, CoinbaseAdvancedBroker)
    assert desk.risk.broker is desk.broker
    assert desk.position_manager.broker is desk.broker

    # Summary reflects live execution_mode
    s_live = client.get("/api/summary").json()
    assert s_live["execution_mode"] == "live"

    # Flip back to PAPER -> restores fee-aware PaperBroker
    r_paper = client.post("/api/mode", json={"mode": "paper"})
    assert r_paper.status_code == 200
    body_paper = r_paper.json()
    assert body_paper["execution_mode"] == "paper"
    assert body_paper["broker"] == "paper"
    assert isinstance(desk.broker, PaperBroker)
    assert desk.risk.broker is desk.broker
    desk.close()


def test_dashboard_html_renders_top_bar_paper_and_live_buttons_with_red_active_highlight():
    cfg = Config()
    broker = PaperBroker.from_config(cfg, initial_balance=300.0)
    desk = Desk(cfg=cfg, broker=broker, trade_store=TradeStore())
    app = create_app(desk=desk, trade_store=desk.trade_store)
    client = TestClient(app)

    html = client.get("/").text
    assert 'id="btn-mode-paper"' in html
    assert 'id="btn-mode-live"' in html
    assert "switchExecutionMode('paper')" in html
    assert "switchExecutionMode('live')" in html
    assert ".mode-btn.active" in html
    assert "var(--red)" in html
    desk.close()
