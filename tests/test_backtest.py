import pytest

from crokbot.backtest.engine import BacktestReport, aggregate_trend_candles, run_backtest
from crokbot.cli import main as cli_main
from crokbot.config import Config
from crokbot.market.candles import Candle


def _trending_rally_candles(n_bars: int = 240) -> list[Candle]:
    """Generate 1h bars with sustained multi-week uptrend, pullbacks to fill maker limits, and >3x fee moves."""
    bars: list[Candle] = []
    px = 40_000.0
    t0 = 1_760_000_000  # arbitrary aligned epoch divisible by 3600
    t0 -= t0 % 21600
    for i in range(n_bars):
        ts = t0 + i * 3600
        # Steady drift upward with periodic shallow pullbacks so maker limit entries fill and rally to 2R target
        if i % 18 == 10:
            # Breakout bar above recent highs
            o = px
            h = px * 1.022
            l = px * 0.996
            c = px * 1.018
        elif i % 18 == 11:
            # Next bar dips slightly below prior close (fills resting maker bid) then continues up
            o = px
            l = px * 0.997
            h = px * 1.015
            c = px * 1.012
        else:
            o = px
            h = px * 1.012
            l = px * 0.992
            c = px * 1.004
        bars.append(Candle(ts=ts, open=round(o, 2), high=round(h, 2), low=round(l, 2), close=round(c, 2), volume=25.0))
        px = c
    return bars


def _choppy_flat_candles(n_bars: int = 180) -> list[Candle]:
    """Low-volatility tight sideways chop where moves cannot clear the 3x Coinbase fee hurdle."""
    bars: list[Candle] = []
    t0 = 1_760_000_000 - (1_760_000_000 % 21600)
    for i in range(n_bars):
        mid = 50_000.0 + (20.0 if i % 2 == 0 else -20.0)  # tiny 4 bps oscillation
        bars.append(
            Candle(ts=t0 + i * 3600, open=mid - 5, high=mid + 15, low=mid - 15, close=mid + 5, volume=10.0)
        )
    return bars


def test_backtest_profitable_uptrend_accounts_for_fees_and_evaluates_live_gate():
    sig_bars = _trending_rally_candles(240)
    trend_bars = aggregate_trend_candles(sig_bars, trend_granularity=21600)
    cfg = Config(
        initial_balance=1_000.0,
        max_order_notional=1_000.0,
        max_position_notional=1_000.0,
        maker_fee_bps=25.0,
        taker_fee_bps=50.0,
        slippage_bps=2.0,
    )
    rep = run_backtest("BTC-EUR", sig_bars, trend_bars, cfg=cfg, min_trades_for_gate=2)
    assert isinstance(rep, BacktestReport)
    assert rep.total_trades >= 2
    assert rep.fees_paid > 0.0
    assert rep.net_pnl > 0.0
    assert rep.expectancy_per_trade > 0.0
    assert rep.live_gate_passed is True


def test_backtest_refuses_to_churn_in_tight_chop_below_fee_hurdle():
    sig_bars = _choppy_flat_candles(180)
    trend_bars = aggregate_trend_candles(sig_bars, trend_granularity=21600)
    cfg = Config(initial_balance=1_000.0, maker_fee_bps=25.0, taker_fee_bps=50.0, fee_hurdle_mult=3.0)
    rep = run_backtest("BTC-EUR", sig_bars, trend_bars, cfg=cfg)
    assert rep.total_trades == 0
    assert rep.fees_paid == pytest.approx(0.0)
    assert rep.final_equity == pytest.approx(1_000.0)
    assert rep.live_gate_passed is False


def test_cli_backtest_offline_synthetic_smoke(capsys):
    rc = cli_main(["backtest", "--synthetic", "--bars", "200"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "expectancy" in out.lower()
    assert "live gate" in out.lower()
