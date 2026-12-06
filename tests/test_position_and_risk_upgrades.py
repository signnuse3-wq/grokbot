from datetime import datetime, timedelta, timezone

import pytest

from crokbot.config import Config
from crokbot.execution.broker import Order
from crokbot.execution.paper import PaperBroker
from crokbot.risk.engine import RiskEngine, gate_and_place
from crokbot.strategy.position_manager import PositionManager
from crokbot.strategy.trend import Signal


def test_risk_engine_utc_daily_rollover_resets_daily_loss_and_trade_count():
    b = PaperBroker(initial_balance=1_000.0)
    cfg = Config(initial_balance=1_000.0, max_daily_loss_pct=5.0, max_trades_per_day=2)
    day1 = datetime(2026, 11, 29, 23, 50, tzinfo=timezone.utc)
    eng = RiskEngine(cfg, b, now=day1)

    # Lose 6% on day 1 and hit max trades
    b._balance = 940.0
    eng.record_entry(now=day1)
    eng.record_entry(now=day1)

    new_buy = Order(symbol="BTCUSDT", side="buy", qty=0.001, price=50_000.0)
    assert eng.check(new_buy, reference_price=50_000.0, now=day1).ok is False

    # Next UTC day (00:01 UTC): daily start balance resets to 940 and trades_today resets to 0
    day2 = datetime(2026, 11, 30, 0, 1, tzinfo=timezone.utc)
    eng.maybe_roll_day(day2)
    assert eng.trades_today == 0
    assert eng.daily_loss_pct == pytest.approx(0.0)
    assert eng.check(new_buy, reference_price=50_000.0, best_ask=50_010.0, now=day2).ok is True


def test_risk_engine_max_trades_per_day_blocks_new_entries_allows_reducing_exit():
    b = PaperBroker(initial_balance=10_000.0)
    b.set_market("BTCUSDT", 50_000.0)
    cfg = Config(initial_balance=10_000.0, max_trades_per_day=2)
    t0 = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
    eng = RiskEngine(cfg, b, now=t0)

    eng.record_entry(now=t0)
    eng.record_entry(now=t0)

    # Third new entry is blocked
    entry = Order(symbol="BTCUSDT", side="buy", qty=0.01, price=0.0, order_type="market")
    dec_entry = eng.check(entry, reference_price=50_000.0, position=0.02, now=t0)
    assert dec_entry.ok is False
    assert "trades" in dec_entry.reason.lower()

    # Protective stop exit reducing the existing 0.02 long MUST be allowed
    stop_exit = Order(symbol="BTCUSDT", side="sell", qty=0.02, price=0.0, order_type="market")
    dec_exit = eng.check(stop_exit, reference_price=50_000.0, position=0.02, now=t0)
    assert dec_exit.ok is True


def test_risk_engine_consecutive_loss_cooldown_and_expiry():
    b = PaperBroker(initial_balance=10_000.0)
    b.set_market("BTCUSDT", 50_000.0)
    cfg = Config(
        initial_balance=10_000.0,
        max_consecutive_losses=3,
        loss_cooldown_minutes=120.0,
    )
    t0 = datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc)
    eng = RiskEngine(cfg, b, now=t0)

    eng.record_trade_outcome(-5.0, now=t0)
    eng.record_trade_outcome(-4.0, now=t0)
    assert not eng.in_cooldown(now=t0)
    eng.record_trade_outcome(-6.0, now=t0)
    assert eng.in_cooldown(now=t0)

    entry = Order(symbol="BTCUSDT", side="buy", qty=0.01, price=0.0, order_type="market")
    dec_during = eng.check(entry, reference_price=50_000.0, now=t0 + timedelta(minutes=60))
    assert dec_during.ok is False
    assert "cooldown" in dec_during.reason.lower()

    # After 121 minutes cooldown expires
    t_after = t0 + timedelta(minutes=121)
    assert not eng.in_cooldown(now=t_after)
    assert eng.check(entry, reference_price=50_000.0, now=t_after).ok is True


def test_risk_engine_high_water_mark_drawdown_gate():
    b = PaperBroker(initial_balance=1_000.0)
    cfg = Config(initial_balance=1_000.0, max_daily_loss_pct=50.0, max_drawdown_pct=15.0)
    eng = RiskEngine(cfg, b)

    # Equity grows to 1,200 (new high-water mark), then drops across days to 1,000 (-16.67% DD)
    b._balance = 1_200.0
    eng.maybe_roll_day(datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc))
    assert eng.high_water_mark == pytest.approx(1_200.0)

    b._balance = 1_000.0
    eng.maybe_roll_day(datetime(2026, 12, 2, 0, 0, tzinfo=timezone.utc))
    assert eng.drawdown_pct == pytest.approx((200.0 / 1_200.0) * 100.0)

    entry = Order(symbol="BTCUSDT", side="buy", qty=0.005, price=50_000.0)
    dec = eng.check(entry, reference_price=50_000.0, best_ask=50_010.0)
    assert dec.ok is False
    assert "drawdown" in dec.reason.lower()


def _make_pm_setup() -> tuple[Config, PaperBroker, RiskEngine, PositionManager]:
    cfg = Config(
        initial_balance=1_000.0,
        max_order_notional=1_000.0,
        max_position_notional=1_000.0,
        maker_fee_bps=25.0,
        taker_fee_bps=50.0,
        slippage_bps=2.0,
        entry_ttl_seconds=300.0,
        time_stop_bars=4,
        signal_granularity=3600,
        breakeven_at_r=1.0,
    )
    broker = PaperBroker.from_config(cfg, initial_balance=1_000.0)
    risk = RiskEngine(cfg, broker)
    pm = PositionManager(cfg, broker, risk)
    return cfg, broker, risk, pm


def test_position_manager_maker_entry_ttl_expiry_cancels_unfilled_order():
    cfg, broker, risk, pm = _make_pm_setup()
    broker.set_book("BTCUSDT", bid=50_000.0, ask=50_010.0)
    sig = Signal(
        symbol="BTCUSDT", side="buy", setup="pullback",
        stop_distance=500.0, target_distance=1_000.0, atr=333.3,
        target_bps=200.0, bar_ts=3600 * 10, reason="test pullback",
    )
    o = pm.submit_entry(sig, qty=0.01, bid=50_000.0, ask=50_010.0, now_ts=1_000.0)
    assert o is not None and o.status == "new" and o.post_only is True
    assert o.price == 50_000.0

    # Price drifts away for 301 seconds -> entry TTL expires and cancels resting order
    actions = pm.step_symbol("BTCUSDT", bid=50_100.0, ask=50_110.0, now_ts=1_301.0)
    assert any(a.get("event") == "entry_expired" for a in actions)
    assert broker.open_orders() == []
    assert pm.active_position("BTCUSDT") is None


def test_position_manager_bracket_stop_loss_and_breakeven_ratchet():
    cfg, broker, risk, pm = _make_pm_setup()
    broker.set_book("BTCUSDT", bid=50_000.0, ask=50_010.0)
    sig = Signal(
        symbol="BTCUSDT", side="buy", setup="breakout",
        stop_distance=500.0, target_distance=1_200.0, atr=333.3,
        target_bps=240.0, bar_ts=3600 * 10, reason="test breakout",
    )
    o = pm.submit_entry(sig, qty=0.01, bid=50_000.0, ask=50_010.0, now_ts=1_000.0)
    assert o is not None and o.status == "new"

    # Ask trades strictly through 50,000 -> maker entry fills, bracket & resting maker TP armed
    broker.set_book("BTCUSDT", bid=49_980.0, ask=49_990.0)
    pm.step_symbol("BTCUSDT", bid=49_980.0, ask=49_990.0, now_ts=1_010.0)
    pos = pm.active_position("BTCUSDT")
    assert pos is not None
    assert pos.stop_price == pytest.approx(49_500.0)
    assert pos.target_price == pytest.approx(51_200.0)
    assert len(broker.open_orders()) == 1  # resting post-only TP sell order

    # Price rallies +1R (+500 to 50,510) -> breakeven ratchet moves stop above entry + round-trip fees
    broker.set_book("BTCUSDT", bid=50_510.0, ask=50_520.0)
    pm.step_symbol("BTCUSDT", bid=50_510.0, ask=50_520.0, now_ts=1_100.0)
    assert pos.breakeven_armed is True
    assert pos.stop_price > 50_000.0

    # Price reverses back down to breakeven stop -> cancels resting TP and exits via market stop
    stop_px = pos.stop_price
    broker.set_book("BTCUSDT", bid=stop_px - 5.0, ask=stop_px + 5.0)
    actions = pm.step_symbol("BTCUSDT", bid=stop_px - 5.0, ask=stop_px + 5.0, now_ts=1_200.0)
    assert any(a.get("event") == "stop_loss" for a in actions)
    assert broker.positions().get("BTCUSDT", 0.0) == 0.0
    assert broker.open_orders() == []
    assert pm.active_position("BTCUSDT") is None


def test_position_manager_bracket_maker_take_profit_and_time_stop():
    cfg, broker, risk, pm = _make_pm_setup()
    broker.set_book("BTCUSDT", bid=50_000.0, ask=50_010.0)
    sig = Signal(
        symbol="BTCUSDT", side="buy", setup="pullback",
        stop_distance=500.0, target_distance=1_000.0, atr=333.3,
        target_bps=200.0, bar_ts=3600 * 10, reason="test tp",
    )
    pm.submit_entry(sig, qty=0.01, bid=50_000.0, ask=50_010.0, now_ts=1_000.0)
    broker.set_book("BTCUSDT", bid=49_980.0, ask=49_990.0)
    pm.step_symbol("BTCUSDT", bid=49_980.0, ask=49_990.0, now_ts=1_005.0)
    assert pm.active_position("BTCUSDT") is not None

    # Bid trades strictly above target 51,000 -> resting maker TP fills automatically!
    broker.set_book("BTCUSDT", bid=51_050.0, ask=51_060.0)
    actions = pm.step_symbol("BTCUSDT", bid=51_050.0, ask=51_060.0, now_ts=1_200.0)
    assert any(a.get("event") == "take_profit" for a in actions)
    assert broker.positions().get("BTCUSDT", 0.0) == 0.0
    assert pm.active_position("BTCUSDT") is None

    # Second trade: stalls sideways past time_stop_bars (4 * 3600s) -> exits via time_stop
    broker.set_book("ETHUSDT", bid=3_000.0, ask=3_001.0)
    sig_eth = Signal(
        symbol="ETHUSDT", side="buy", setup="pullback",
        stop_distance=50.0, target_distance=120.0, atr=33.0,
        target_bps=400.0, bar_ts=3600 * 20, reason="test time stop",
    )
    pm.submit_entry(sig_eth, qty=0.1, bid=3_000.0, ask=3_001.0, now_ts=2_000.0)
    broker.set_book("ETHUSDT", bid=2_998.0, ask=2_999.0)
    pm.step_symbol("ETHUSDT", bid=2_998.0, ask=2_999.0, now_ts=2_010.0)
    assert pm.active_position("ETHUSDT") is not None

    actions_ts = pm.step_symbol("ETHUSDT", bid=3_005.0, ask=3_006.0, now_ts=2_010.0 + 4 * 3600 + 5)
    assert any(a.get("event") == "time_stop" for a in actions_ts)
    assert broker.positions().get("ETHUSDT", 0.0) == 0.0
    assert pm.active_position("ETHUSDT") is None
