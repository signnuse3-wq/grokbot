"""Walk-forward Coinbase candle backtester (fee-aware, pessimistic intrabar order).

Gates live deployment: the desk should NOT be flipped to real money unless a
walk-forward historical run clears positive after-fee expectancy, profit factor
>= 1.15, and max drawdown within ``cfg.max_drawdown_pct``.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Dict, List, Optional, Sequence

from ..config import Config
from ..execution.paper import PaperBroker
from ..market.candles import Candle
from ..market.macro_calendar import in_macro_blackout
from ..math.ta import compute_trend_features, pair_signal_from_candles
from ..risk.engine import RiskEngine
from ..strategy.position_manager import PositionManager
from ..strategy.trend import evaluate, position_size


@dataclass
class BacktestReport:
    symbol: str
    bars_tested: int
    initial_balance: float
    final_equity: float
    net_return_pct: float
    total_trades: int
    wins: int
    losses: int
    win_rate_pct: float
    gross_pnl: float
    fees_paid: float
    net_pnl: float
    expectancy_per_trade: float
    profit_factor: float
    max_drawdown_pct: float
    live_gate_passed: bool
    live_gate_reason: str

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


def aggregate_trend_candles(candles: Sequence[Candle], trend_granularity: int = 21600) -> List[Candle]:
    """Aggregate fine-grained candles into higher-timeframe OHLCV bars."""
    buckets: Dict[int, List[Candle]] = {}
    for c in candles:
        b_ts = c.ts - (c.ts % trend_granularity)
        buckets.setdefault(b_ts, []).append(c)
    out: List[Candle] = []
    for b_ts in sorted(buckets):
        grp = buckets[b_ts]
        out.append(Candle(
            ts=b_ts,
            open=grp[0].open,
            high=max(x.high for x in grp),
            low=min(x.low for x in grp),
            close=grp[-1].close,
            volume=sum(x.volume for x in grp),
        ))
    return out


def run_backtest(
    symbol: str,
    signal_candles: Sequence[Candle],
    trend_candles: Optional[Sequence[Candle]] = None,
    cfg: Optional[Config] = None,
    btc_signal_candles: Optional[Sequence[Candle]] = None,
    min_trades_for_gate: int = 10,
    min_profit_factor: float = 1.15,
) -> BacktestReport:
    """Replay closed candles bar-by-bar with no lookahead and full Coinbase fees."""
    base_cfg = cfg or Config()
    bt_cfg = base_cfg.model_copy()

    if not signal_candles:
        return BacktestReport(
            symbol=symbol, bars_tested=0, initial_balance=bt_cfg.initial_balance,
            final_equity=bt_cfg.initial_balance, net_return_pct=0.0, total_trades=0,
            wins=0, losses=0, win_rate_pct=0.0, gross_pnl=0.0, fees_paid=0.0,
            net_pnl=0.0, expectancy_per_trade=0.0, profit_factor=0.0, max_drawdown_pct=0.0,
            live_gate_passed=False, live_gate_reason="no candles supplied",
        )

    trd_bars = list(trend_candles) if trend_candles is not None else aggregate_trend_candles(
        signal_candles, bt_cfg.trend_granularity
    )
    btc_trd_bars = (
        aggregate_trend_candles(btc_signal_candles, bt_cfg.trend_granularity)
        if btc_signal_candles is not None
        else None
    )
    broker = PaperBroker.from_config(bt_cfg, initial_balance=bt_cfg.initial_balance)
    risk = RiskEngine(bt_cfg, broker, now=signal_candles[0].ts)
    pm = PositionManager(bt_cfg, broker, risk)

    peak_eq = bt_cfg.initial_balance
    max_dd = 0.0
    gran = bt_cfg.signal_granularity

    for i, bar in enumerate(signal_candles):
        half_sp = max(0.01, bar.close * 0.00005)

        # Intrabar walk in pessimistic order for longs:
        # 1) open (and maker dip fill if bar.low traded through a resting limit within TTL, else TTL check near open)
        # 2) low (adverse, stopping at trigger) -> 3) high (favorable) -> 4) close
        pend = pm.pending_entry(symbol)
        ttl_dt = min(float(gran // 4), float(bt_cfg.entry_ttl_seconds) + 1.0)
        pre_waypoints = [(bar.open, float(bar.ts + 1))]
        if pend is not None:
            if (pend.signal.side == "buy" and bar.low + half_sp < pend.order.price) or (
                pend.signal.side == "sell" and bar.high - half_sp > pend.order.price
            ):
                dip_px = bar.low if pend.signal.side == "buy" else bar.high
                pre_waypoints.append((dip_px, float(bar.ts + max(2.0, ttl_dt * 0.5))))
            else:
                pre_waypoints.append((bar.open, float(bar.ts + max(2.0, ttl_dt))))

        for px, w_ts in pre_waypoints:
            bid = round(px - half_sp, 8)
            ask = round(px + half_sp, 8)
            broker.set_book(symbol, bid, ask)
            pm.step_symbol(symbol, bid=bid, ask=ask, now_ts=w_ts)

        act_pos = pm.active_position(symbol)
        low_waypoint = bar.low
        if act_pos is not None and act_pos.side == "buy" and bar.low <= act_pos.stop_price:
            low_waypoint = min(bar.open, act_pos.stop_price)
        waypoints = (
            (low_waypoint, float(bar.ts + max(3, gran // 3))),
            (bar.high, float(bar.ts + max(4, (2 * gran) // 3))),
            (bar.close, float(bar.ts + gran)),
        )
        for px, w_ts in waypoints:
            bid = round(px - half_sp, 8)
            ask = round(px + half_sp, 8)
            broker.set_book(symbol, bid, ask)
            pm.step_symbol(symbol, bid=bid, ask=ask, now_ts=w_ts)

        bar_close_ts = bar.ts + gran
        risk.maybe_roll_day(bar_close_ts)
        eq = risk.equity()
        if eq > peak_eq:
            peak_eq = eq
        if peak_eq > 0:
            max_dd = max(max_dd, (peak_eq - eq) / peak_eq * 100.0)

        sig_closed = signal_candles[: i + 1]
        trd_closed = [tc for tc in trd_bars if tc.ts + bt_cfg.trend_granularity <= bar_close_ts]

        ctx: Dict[str, object] = {}
        blackout, macro_ev = in_macro_blackout(
            now=bar_close_ts,
            before_min=bt_cfg.macro_blackout_before_min,
            after_min=bt_cfg.macro_blackout_after_min,
            extra_events=bt_cfg.macro_events,
        )
        ctx["macro_blackout"] = blackout
        ctx["macro_event"] = macro_ev
        if symbol.upper().startswith("ETH") and btc_signal_candles is not None:
            btc_closed = [bc for bc in btc_signal_candles if bc.ts + gran <= bar_close_ts]
            ctx.update(pair_signal_from_candles(
                eth=sig_closed,
                btc=btc_closed,
                window_bars=bt_cfg.eth_btc_window_bars,
                drop_threshold_bps=bt_cfg.eth_btc_drop_threshold_bps,
                rise_threshold_bps=bt_cfg.eth_btc_rise_threshold_bps,
            ))
            if btc_trd_bars is not None:
                btc_trd_closed = [tc for tc in btc_trd_bars if tc.ts + bt_cfg.trend_granularity <= bar_close_ts]
                btc_feats = compute_trend_features(
                    symbol="BTC",
                    signal_candles=btc_closed,
                    trend_candles=btc_trd_closed,
                    ema_fast_n=bt_cfg.ema_fast,
                    ema_slow_n=bt_cfg.ema_slow,
                    ema_trend_n=bt_cfg.ema_trend,
                    atr_n=bt_cfg.atr_period,
                    breakout_lookback=bt_cfg.breakout_lookback,
                    ema_trend_slow_n=bt_cfg.ema_trend_slow,
                    min_trend_slope_bps=bt_cfg.min_trend_slope_bps,
                )
                if btc_feats is not None:
                    ctx["btc_trend_dir"] = btc_feats.trend_dir
                    ctx["btc_trend_slope_bps"] = btc_feats.trend_slope_bps

        feats = compute_trend_features(
            symbol=symbol,
            signal_candles=sig_closed,
            trend_candles=trd_closed,
            ema_fast_n=bt_cfg.ema_fast,
            ema_slow_n=bt_cfg.ema_slow,
            ema_trend_n=bt_cfg.ema_trend,
            atr_n=bt_cfg.atr_period,
            breakout_lookback=bt_cfg.breakout_lookback,
            ema_trend_slow_n=bt_cfg.ema_trend_slow,
            min_trend_slope_bps=bt_cfg.min_trend_slope_bps,
        )
        if feats is None:
            continue

        dec = evaluate(feats, bt_cfg, ctx=ctx)
        close_bid = round(bar.close - half_sp, 8)
        close_ask = round(bar.close + half_sp, 8)

        active = pm.active_position(symbol)
        if active is not None:
            rev = (active.side == "buy" and dec.exit_long) or (active.side == "sell" and dec.exit_short)
            if rev:
                pm.step_symbol(
                    symbol, bid=close_bid, ask=close_ask,
                    now_ts=float(bar_close_ts), force_exit=True, force_reason="trend_reversal",
                )
                continue

        if dec.signal is not None and not pm.has_open_or_pending(symbol):
            entry_px = close_bid if dec.signal.side == "buy" else close_ask
            qty, _ = position_size(
                equity=risk.equity(),
                cash=broker.balance(),
                entry_price=entry_px,
                stop_distance=dec.signal.stop_distance,
                cfg=bt_cfg,
                notional_cap=risk.notional_cap,
                side=dec.signal.side,
            )
            if qty > 0:
                pm.submit_entry(
                    dec.signal, qty=qty, bid=close_bid, ask=close_ask,
                    now_ts=float(bar_close_ts), bar_granularity=gran,
                )

    # Clean up any open position or pending order at end of backtest window
    last_bar = signal_candles[-1]
    end_ts = float(last_bar.ts + gran + 1)
    half_sp = max(0.01, last_bar.close * 0.00005)
    for o in list(broker.open_orders()):
        if pm.active_position(symbol) is None or (pm.active_position(symbol).tp_order and o.order_id != pm.active_position(symbol).tp_order.order_id):  # type: ignore[union-attr]
            broker.cancel(o.order_id)
    if pm.active_position(symbol) is not None:
        pm.step_symbol(
            symbol,
            bid=round(last_bar.close - half_sp, 8),
            ask=round(last_bar.close + half_sp, 8),
            now_ts=end_ts,
            force_exit=True,
            force_reason="end_of_window",
        )

    final_eq = round(broker.equity(), 4)
    net_pnl = round(final_eq - bt_cfg.initial_balance, 4)
    fees = round(float(broker.fees_paid), 4)
    gross_pnl = round(net_pnl + fees, 4)
    trades = pm.closed_trades
    n_trades = len(trades)
    wins = sum(1 for t in trades if float(t.get("pnl", 0.0)) > 0)
    losses = sum(1 for t in trades if float(t.get("pnl", 0.0)) <= 0)
    gross_wins = sum(float(t.get("pnl", 0.0)) for t in trades if float(t.get("pnl", 0.0)) > 0)
    gross_losses = abs(sum(float(t.get("pnl", 0.0)) for t in trades if float(t.get("pnl", 0.0)) < 0))
    pf = (gross_wins / gross_losses) if gross_losses > 1e-9 else (99.0 if gross_wins > 0 else 0.0)
    win_rate = (wins / n_trades * 100.0) if n_trades > 0 else 0.0
    expectancy = (net_pnl / n_trades) if n_trades > 0 else 0.0
    ret_pct = (net_pnl / bt_cfg.initial_balance * 100.0) if bt_cfg.initial_balance > 0 else 0.0

    reasons: List[str] = []
    if n_trades < min_trades_for_gate:
        reasons.append(f"trades {n_trades} < min {min_trades_for_gate}")
    if expectancy <= 0:
        reasons.append(f"after-fee expectancy {expectancy:.2f} <= 0")
    if pf < min_profit_factor:
        reasons.append(f"profit factor {pf:.2f} < {min_profit_factor:.2f}")
    if max_dd > bt_cfg.max_drawdown_pct:
        reasons.append(f"max drawdown {max_dd:.1f}% > {bt_cfg.max_drawdown_pct:.1f}%")

    gate_ok = len(reasons) == 0
    gate_reason = "PASS: positive after-fee expectancy & risk bounds met" if gate_ok else "BLOCKED: " + "; ".join(reasons)

    return BacktestReport(
        symbol=symbol,
        bars_tested=len(signal_candles),
        initial_balance=bt_cfg.initial_balance,
        final_equity=final_eq,
        net_return_pct=round(ret_pct, 3),
        total_trades=n_trades,
        wins=wins,
        losses=losses,
        win_rate_pct=round(win_rate, 2),
        gross_pnl=gross_pnl,
        fees_paid=fees,
        net_pnl=net_pnl,
        expectancy_per_trade=round(expectancy, 4),
        profit_factor=round(pf, 3),
        max_drawdown_pct=round(max_dd, 3),
        live_gate_passed=gate_ok,
        live_gate_reason=gate_reason,
    )
