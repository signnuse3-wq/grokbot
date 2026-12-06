import pytest

from crokbot.config import Config
from crokbot.execution.broker import Order
from crokbot.execution.paper import PaperBroker
from crokbot.market.candles import Candle, closed_only, parse_candles
from crokbot.math.ta import atr, compute_trend_features, ema, pair_signal_from_candles, session_vwap
from crokbot.strategy.trend import evaluate, position_size


def test_paper_broker_deducts_maker_and_taker_fees_and_slippage():
    b = PaperBroker(
        initial_balance=1_000.0,
        maker_fee_bps=25.0,
        taker_fee_bps=50.0,
        slippage_bps=10.0,
        trade_through=True,
    )
    b.set_book("BTC-EUR", bid=99.90, ask=100.00)

    # Market buy fills at ask + 10 bps slippage = 100.10, plus 50 bps taker fee
    o_mkt = b.place(Order(symbol="BTC-EUR", side="buy", qty=1.0, price=0.0, order_type="market"))
    assert o_mkt.status == "filled"
    expected_fill_px = 100.00 * (1.0 + 10.0 / 10_000.0)
    expected_fee = expected_fill_px * (50.0 / 10_000.0)
    assert b.balance() == pytest.approx(1_000.0 - expected_fill_px - expected_fee, abs=1e-4)
    assert float(b.fees_paid) == pytest.approx(expected_fee, abs=1e-4)

    # Post-only limit crossing the ask is rejected rather than taking liquidity
    o_cross = b.place(Order(symbol="BTC-EUR", side="buy", qty=1.0, price=100.00, order_type="limit", post_only=True))
    assert o_cross.status == "rejected"
    assert "post-only" in o_cross.reason.lower()

    # Resting buy limit at 99.00 does NOT fill on touch (ask == 99.00) when trade_through=True
    o_lim = b.place(Order(symbol="BTC-EUR", side="buy", qty=1.0, price=99.00, order_type="limit", post_only=True))
    assert o_lim.status == "new"
    assert b.set_book("BTC-EUR", bid=98.90, ask=99.00) == 0
    assert o_lim.status == "new"

    # Ask trades strictly through 99.00 -> fills at 99.00 paying maker fee (25 bps)
    assert b.set_book("BTC-EUR", bid=98.80, ask=98.95) == 1
    assert o_lim.status == "filled"
    assert b.fills[-1]["liquidity"] == "maker"
    assert b.fills[-1]["fee"] == pytest.approx(99.00 * 0.0025, abs=1e-4)


def test_parse_candles_sorts_oldest_first_and_filters_unclosed():
    raw = [
        [3600 * 3, 99.0, 105.0, 100.0, 104.0, 12.0],
        [3600 * 1, 95.0, 101.0, 96.0, 100.0, 10.0],
        [3600 * 2, 98.0, 102.0, 100.0, 101.0, 11.0],
    ]
    candles = parse_candles(raw)
    assert [c.ts for c in candles] == [3600, 7200, 10800]
    closed = closed_only(candles, granularity=3600, now=3600 * 3 + 500)
    assert [c.ts for c in closed] == [3600, 7200]


def test_ta_ema_atr_vwap_and_pair_signal():
    vals = [float(i) for i in range(1, 25)]
    e = ema(vals, 9)
    assert len(e) == len(vals)
    assert e[-1] > e[0]

    candles = [
        Candle(ts=3600 * i, open=100 + i, high=102 + i, low=99 + i, close=101 + i, volume=10.0)
        for i in range(25)
    ]
    assert atr(candles, 14) == pytest.approx(3.0, abs=0.2)
    assert session_vwap(candles) > 0

    btc = [Candle(ts=3600 * i, open=60_000, high=60_100, low=59_900, close=60_000, volume=5) for i in range(6)]
    eth = [
        Candle(ts=3600 * i, open=3_000, high=3_010, low=2_990, close=3_000 - i * 10, volume=20)
        for i in range(6)
    ]
    sig = pair_signal_from_candles(eth, btc, window_bars=4, drop_threshold_bps=-60.0)
    assert sig["eth_btc_regime"] == "falling_sharply"


def _uptrend_series() -> tuple[list[Candle], list[Candle]]:
    trend_bars = [
        Candle(ts=21600 * i, open=50_000 + i * 300, high=50_400 + i * 300,
               low=49_900 + i * 300, close=50_300 + i * 300, volume=50.0)
        for i in range(26)
    ]
    sig_bars = []
    for i in range(25):
        base = 55_000 + i * 120
        sig_bars.append(
            Candle(ts=3600 * i, open=base, high=base + 900, low=base - 700, close=base + 150, volume=20.0)
        )
    # Final bar breaks above prior 20-bar high with strong ATR so target clears 3x fee hurdle
    last_prev_high = max(c.high for c in sig_bars[-20:])
    sig_bars.append(
        Candle(ts=3600 * 25, open=last_prev_high - 100, high=last_prev_high + 600,
               low=last_prev_high - 500, close=last_prev_high + 450, volume=35.0)
    )
    return sig_bars, trend_bars


def test_trend_strategy_fires_on_valid_breakout_and_enforces_fee_hurdle():
    sig_bars, trend_bars = _uptrend_series()
    feats = compute_trend_features("BTCUSDT", sig_bars, trend_bars)
    assert feats is not None
    assert feats.trend_dir == "up"

    cfg_ok = Config(maker_fee_bps=25.0, taker_fee_bps=50.0, slippage_bps=2.0, fee_hurdle_mult=3.0)
    dec = evaluate(feats, cfg_ok)
    assert dec.signal is not None
    assert dec.signal.side == "buy"
    assert dec.signal.setup == "breakout"
    assert dec.signal.target_bps >= 3.0 * cfg_ok.round_trip_cost_bps()

    # If fees are absurdly high so 3x cost exceeds target_bps, trade is blocked by fee hurdle
    cfg_expensive = Config(maker_fee_bps=300.0, taker_fee_bps=500.0, fee_hurdle_mult=3.0)
    dec_blocked = evaluate(feats, cfg_expensive)
    assert dec_blocked.signal is None
    assert "hurdle" in dec_blocked.reason.lower()


def test_position_size_caps_loss_at_one_percent_of_equity():
    cfg = Config(risk_per_trade_pct=1.0, max_order_notional=10_000.0, max_position_notional=10_000.0,
                 maker_fee_bps=25.0, taker_fee_bps=50.0, slippage_bps=2.0)
    qty, reason = position_size(
        equity=1_000.0,
        cash=1_000.0,
        entry_price=50_000.0,
        stop_distance=1_000.0,
        cfg=cfg,
        notional_cap=10_000.0,
    )
    assert reason == "ok"
    assert qty > 0
    # Worst-case loss (stop + round-trip fees) <= 1% of 1000 EUR = 10 EUR
    worst_loss = qty * (1_000.0 + 50_000.0 * cfg.round_trip_cost_bps() / 10_000.0)
    assert worst_loss <= 10.0 + 1e-6
