"""Deterministic trend-following entry logic + fee-aware sizing.

Long setup (mirror for short, which is disabled on Coinbase spot by default):
  1. Higher-timeframe trend is UP (close > EMA and EMA rising).
  2. Signal-timeframe EMA fast > EMA slow (momentum aligned).
  3. Either a PULLBACK (bar dipped to within ``pullback_atr`` ATR of the slow EMA
     and closed bullish back above it) or a BREAKOUT (close above the prior
     N-bar high).
Exits are brackets: stop = ``stop_atr_mult`` x ATR, target = ``reward_risk`` x stop,
plus a time stop. A trade is only taken when the target distance clears
``fee_hurdle_mult`` x the worst-case round-trip cost - otherwise the expected
value is negative after Coinbase fees and the desk stands aside.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

from ..config import Config
from ..market.fear_greed import sentiment_adjusted_policy
from ..math.ta import TrendFeatures


@dataclass
class Signal:
    symbol: str
    side: str              # buy (long) | sell (short)
    setup: str             # pullback | breakout
    stop_distance: float   # absolute price distance entry -> stop
    target_distance: float
    atr: float
    target_bps: float
    bar_ts: int
    reason: str


@dataclass
class Decision:
    signal: Optional[Signal]
    reason: str
    exit_long: bool = False   # trend broke: flatten any open long
    exit_short: bool = False


def _context_blocks(side: str, symbol: str, ctx: Dict[str, object], cfg: Config) -> Optional[str]:
    if bool(ctx.get("macro_blackout", False)):
        ev = str(ctx.get("macro_event", "scheduled release"))
        return f"macro blackout active ({ev}): no new entries"
    impact = str(ctx.get("news_impact", "none")).lower()
    sentiment = str(ctx.get("news_sentiment", "neutral")).lower()
    if cfg.halt_on_critical_news and impact == "critical":
        return "critical world/news event: no new entries"
    if side == "buy" and impact == "high" and sentiment == "bearish":
        return "bearish high-impact news: no new longs"
    if side == "sell" and impact == "high" and sentiment == "bullish":
        return "bullish high-impact news: no new shorts"
    if symbol.upper().startswith("ETH"):
        regime = str(ctx.get("eth_btc_regime", "neutral")).lower()
        if side == "buy" and regime == "falling_sharply":
            return "eth/btc falling sharply: avoid eth long"
        if side == "sell" and regime == "rising_sharply":
            return "eth/btc rising sharply: avoid eth short"
    return None


def evaluate(f: TrendFeatures, cfg: Config, ctx: Optional[Dict[str, object]] = None) -> Decision:
    """Turn closed-bar features (+ external context) into an entry signal or a stand-aside."""
    ctx = ctx or {}
    if f.atr <= 0 or f.close <= 0:
        return Decision(None, "insufficient data")

    exit_long = f.trend_dir == "down" or f.ema_fast < f.ema_slow and f.close < f.ema_slow
    exit_short = f.trend_dir == "up" or f.ema_fast > f.ema_slow and f.close > f.ema_slow

    side: Optional[str] = None
    setup = ""
    zone = cfg.pullback_atr * f.atr
    if f.trend_dir == "up" and f.ema_fast > f.ema_slow:
        if f.low <= f.ema_slow + zone and f.close > f.ema_slow and f.close > f.open:
            side, setup = "buy", "pullback"
        elif f.close > f.breakout_high:
            side, setup = "buy", "breakout"
    elif f.trend_dir == "down" and f.ema_fast < f.ema_slow:
        if f.high >= f.ema_slow - zone and f.close < f.ema_slow and f.close < f.open:
            side, setup = "sell", "pullback"
        elif f.close < f.breakdown_low:
            side, setup = "sell", "breakout"

    if side is None:
        return Decision(None, f"no setup (trend {f.trend_dir})", exit_long, exit_short)
    if side == "sell" and not cfg.allow_short:
        return Decision(None, "short setup but spot account cannot short", exit_long, exit_short)

    blocked = _context_blocks(side, f.symbol, ctx, cfg)
    if blocked:
        return Decision(None, blocked, exit_long, exit_short)

    stop_d = cfg.stop_atr_mult * f.atr
    target_d = cfg.reward_risk * stop_d
    target_bps = target_d / f.close * 10_000.0
    hurdle = cfg.fee_hurdle_mult * cfg.round_trip_cost_bps()
    if target_bps < hurdle:
        return Decision(
            None,
            f"{setup} {side} skipped: target {target_bps:.0f} bps < fee hurdle {hurdle:.0f} bps",
            exit_long, exit_short,
        )

    sig = Signal(
        symbol=f.symbol, side=side, setup=setup, stop_distance=stop_d, target_distance=target_d,
        atr=f.atr, target_bps=round(target_bps, 2), bar_ts=f.bar_ts,
        reason=f"{setup} {'long' if side == 'buy' else 'short'}: trend {f.trend_dir}, "
               f"target {target_bps:.0f} bps >= hurdle {hurdle:.0f} bps",
    )
    return Decision(sig, sig.reason, exit_long, exit_short)


def size_multiplier(side: str, ctx: Dict[str, object], cfg: Config) -> float:
    """Slow-moving sentiment/session tilt on position size (never increases risk > 1x)."""
    mult = 1.0
    fg = ctx.get("fear_greed_index")
    if fg is not None:
        adj = sentiment_adjusted_policy({"confidence_floor": cfg.jev_confidence_floor,
                                         "position_multiplier": 1.0}, float(fg))  # type: ignore[arg-type]
        mult = min(1.0, float(adj.get("position_multiplier", 1.0)))
        if side == "buy" and float(fg) >= 80:  # type: ignore[arg-type]
            mult = min(mult, 0.75)
    if str(ctx.get("session_window", "")) == "weekend_thin":
        mult *= 0.75
    crowding = str(ctx.get("perp_crowding", "neutral")).lower()
    if (side == "buy" and crowding == "crowded_long") or (side == "sell" and crowding == "crowded_short"):
        mult *= 0.65
    return max(0.0, mult)


def position_size(
    equity: float,
    cash: float,
    entry_price: float,
    stop_distance: float,
    cfg: Config,
    notional_cap: float,
    multiplier: float = 1.0,
    side: str = "buy",
    lot: float = 1e-8,
    min_notional: float = 1.0,
) -> Tuple[float, str]:
    """Risk-per-trade sizing: lose at most ``risk_per_trade_pct`` of equity (incl. fees) at the stop."""
    if equity <= 0 or entry_price <= 0 or stop_distance <= 0:
        return 0.0, "invalid sizing inputs"
    risk_cash = equity * cfg.risk_per_trade_pct / 100.0 * multiplier
    per_unit_loss = stop_distance + entry_price * cfg.round_trip_cost_bps() / 10_000.0
    qty = risk_cash / per_unit_loss
    caps = [notional_cap, cfg.max_order_notional, cfg.max_position_notional]
    if side == "buy":
        # spot: cannot spend more cash than we hold (leave room for the maker fee)
        caps.append(cash / (1.0 + cfg.maker_fee_bps / 10_000.0) * 0.995)
    max_notional = max(0.0, min(caps))
    qty = min(qty, max_notional / entry_price)
    qty = math.floor(qty / lot) * lot
    if qty * entry_price < min_notional:
        return 0.0, f"size {qty * entry_price:.2f} below min notional {min_notional}"
    return round(qty, 8), "ok"
