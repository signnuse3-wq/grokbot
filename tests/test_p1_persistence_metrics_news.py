import json
import pytest

from crokbot.config import Config
from crokbot.dashboard.store import TradeRecord, TradeStore
from crokbot.desk.orchestrator import Desk
from crokbot.execution.broker import Order
from crokbot.execution.paper import PaperBroker
from crokbot.market.external_context import classify_news_headlines
from crokbot.strategy.trend import Signal


def test_desk_persists_and_restores_open_bracket_cash_and_risk_state_across_restart(tmp_path):
    state_file = tmp_path / "trading_state.json"
    events_file = tmp_path / "events.jsonl"
    cfg = Config(
        initial_balance=300.0,
        max_order_notional=300.0,
        max_position_notional=300.0,
        maker_fee_bps=25.0,
        taker_fee_bps=50.0,
        state_path=str(state_file),
        events_path=str(events_file),
    )

    b1 = PaperBroker.from_config(cfg, initial_balance=300.0)
    b1.set_book("BTC-EUR", bid=55_000.0, ask=55_010.0)
    d1 = Desk(cfg=cfg, broker=b1)

    sig = Signal(
        symbol="BTC-EUR", side="buy", setup="breakout",
        stop_distance=600.0, target_distance=1_200.0, atr=400.0,
        target_bps=218.0, bar_ts=3600 * 50, reason="breakout",
    )
    d1.position_manager.submit_entry(sig, qty=0.0025, bid=55_000.0, ask=55_010.0, now_ts=10_000.0)
    b1.set_book("BTC-EUR", bid=54_980.0, ask=54_990.0)
    d1.position_manager.step_symbol("BTC-EUR", bid=54_980.0, ask=54_990.0, now_ts=10_005.0)

    orig_cash = b1.balance()
    orig_pos = b1.positions()["BTC-EUR"]
    assert d1.position_manager.active_position("BTC-EUR") is not None
    d1.save_state()
    d1.close()

    # Simulate process restart with fresh PaperBroker & Desk reading state_path
    b2 = PaperBroker.from_config(cfg, initial_balance=300.0)
    d2 = Desk(cfg=cfg, broker=b2, restore_state=True)

    assert b2.balance() == pytest.approx(orig_cash, abs=1e-4)
    assert b2.positions().get("BTC-EUR") == pytest.approx(orig_pos)
    assert len(b2.open_orders()) == 1
    restored = d2.position_manager.active_position("BTC-EUR")
    assert restored is not None
    assert restored.stop_price == pytest.approx(54_400.0)
    assert restored.target_price == pytest.approx(56_200.0)
    assert d2.risk.trades_today == 1

    # Verify the restored bracket still triggers its protective stop-loss if price drops!
    b2.set_book("BTC-EUR", bid=54_350.0, ask=54_360.0)
    evs = d2.position_manager.step_symbol("BTC-EUR", bid=54_350.0, ask=54_360.0, now_ts=10_100.0)
    assert any(e.get("event") == "stop_loss" for e in evs)
    assert b2.positions().get("BTC-EUR", 0.0) == 0.0
    d2.close()


def test_entry_fee_does_not_count_as_losing_trade_and_fill_events_replay_in_store(tmp_path):
    b = PaperBroker(initial_balance=1_000.0, maker_fee_bps=25.0, taker_fee_bps=50.0)
    b.set_book("BTC-EUR", bid=99.90, ask=100.00)
    store = TradeStore()

    # Opening buy pays €0.50 taker fee, but trade is NOT closed yet -> realized_pnl on entry is 0.0
    buy_ord = b.place(Order(symbol="BTC-EUR", side="buy", qty=1.0, price=0.0, order_type="market"))
    entry_fill = b.fills[-1]
    assert entry_fill["realized_pnl"] == 0.0
    store.record(TradeRecord(
        trade_id=buy_ord.order_id, timestamp="2026-12-01T00:00:00Z", symbol="BTC-EUR",
        side="buy", qty=1.0, price=float(entry_fill["price"]), notional=100.0,
        status="filled", realized_pnl=float(entry_fill["realized_pnl"]),
    ))
    m_open = store.get_metrics(initial_balance=1_000.0, current_balance=b.equity())
    assert m_open.losing_trades == 0
    assert m_open.winning_trades == 0

    # Closing sell at 105.00 realizes gross +5.00 minus both entry fee (0.50) and exit fee (0.525) = +3.975
    b.set_book("BTC-EUR", bid=105.00, ask=105.10)
    sell_ord = b.place(Order(symbol="BTC-EUR", side="sell", qty=1.0, price=0.0, order_type="market"))
    exit_fill = b.fills[-1]
    assert exit_fill["realized_pnl"] == pytest.approx(5.00 - 0.50 - 0.525, abs=1e-3)
    store.record(TradeRecord(
        trade_id=sell_ord.order_id, timestamp="2026-12-01T01:00:00Z", symbol="BTC-EUR",
        side="sell", qty=1.0, price=float(exit_fill["price"]), notional=105.0,
        status="filled", realized_pnl=float(exit_fill["realized_pnl"]),
    ))
    m_closed = store.get_metrics(initial_balance=1_000.0, current_balance=b.equity())
    assert m_closed.winning_trades == 1
    assert m_closed.losing_trades == 0
    assert m_closed.win_rate_pct == 100.0

    # Also verify load_from_jsonl replays 'fill' events so resting orders become 'filled'
    ev_path = tmp_path / "replay.jsonl"
    ev_path.write_text(
        json.dumps({"type": "order", "order_id": "lim-1", "symbol": "BTC-EUR", "side": "buy",
                    "qty": 0.1, "price": 50000.0, "status": "new"}) + "\n" +
        json.dumps({"type": "fill", "order_id": "lim-1", "symbol": "BTC-EUR", "side": "buy",
                    "qty": 0.1, "price": 50000.0, "status": "filled", "realized_pnl": 0.0}) + "\n",
        encoding="utf-8",
    )
    replayed = TradeStore()
    replayed.load_from_jsonl(str(ev_path))
    rec = replayed.get_trades(limit=5)[0]
    assert rec.trade_id == "lim-1"
    assert rec.status == "filled"


def test_news_classifier_uses_word_boundaries_avoiding_false_positives():
    # Words containing 'ban', 'war', 'fed', 'hack' as substrings must NOT trigger high/critical bearish!
    benign = [
        "European banking sector adopts new hardware wallet software standards",
        "Developers gather for global Ethereum hackathon as FedEx expands logistics",
        "Investors move forward toward digital asset custody awareness",
    ]
    imp, sent, types = classify_news_headlines(benign)
    assert imp == "low"
    assert sent == "neutral"
    assert "regulatory" not in types
    assert "geopolitical" not in types
    assert "security_hack" not in types

    # Real whole-word triggers still fire accurately
    imp_real, sent_real, types_real = classify_news_headlines(["Country announces sudden crypto ban amid war escalation"])
    assert imp_real == "high"
    assert sent_real == "bearish"
