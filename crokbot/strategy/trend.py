"""Deterministic crypto day-trading trend/breakout logic + fee-aware sizing.

Long setup (mirror for short, disabled on Coinbase spot by default):
  1. Higher-timeframe macro trend is UP (`close > EMA20 >= EMA50` with slope
     clearing `min_trend_slope_bps`, filtering out bear-market dead-cat bounces).
  2. Signal-timeframe momentum & institutional VWAP aligned (`EMA_fast > EMA_slow`
     and `close >= session_vwap`).
  3. Primary setup — BREAKOUT above prior N-bar high with real volume participation
     (`rvol >= breakout_min_rvol`) and strong candle close (`close_location >=
     min_close_location`, rejecting shooting-star upper-wick stop hunts).
     Optional PULLBACK setup (when `enable_pullback_entries=True`) capped by
     `max_pullback_extension_atr` and `RSI <= 68` so blow-off candles are never chased.
  4. Brackets use Chandelier structural stop breathing room (`stop_atr_mult * ATR`,
     floored at `min_stop_bps` when volatility clears `min_atr_bps`) and `reward_risk`
     delivering true positive after-fee R:R beyond `fee_hurdle_mult * round_trip_cost`.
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
    setup: str             # breakout | pullback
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
    exit_long: bool = False   # higher-timeframe trend broke: flatten open long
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
        btc_dir = str(ctx.get("btc_trend_dir", "")).lower()
        btc_slope = float(ctx.get("btc_trend_slope_bps", 0.0) or 0.0)
        if side == "buy" and btc_dir == "down" and btc_slope <= -20.0:
            return "btc macro downtrend: avoid eth long"
        if side == "sell" and btc_dir == "up" and btc_slope >= 20.0:
            return "btc macro uptrend: avoid eth short"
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

    # Only force-exit an active bracket when the higher-timeframe trend genuinely breaks
    exit_long = f.trend_dir == "down"
    exit_short = f.trend_dir == "up"

    side: Optional[str] = None
    setup = ""
    zone = cfg.pullback_atr * f.atr

    if f.trend_dir == "up" and f.ema_fast > f.ema_slow:
        if f.vwap > 0 and f.close < f.vwap:
            return Decision(None, "below session vwap: no long", exit_long, exit_short)

        if f.close > f.breakout_high:
            if f.close_location < cfg.min_close_location:
                return Decision(
                    None,
                    f"breakout rejected: weak upper-wick close ({f.close_location:.2f} < {cfg.min_close_location:.2f})",
                    exit_long,
                    exit_short,
                )
            if f.rvol < cfg.breakout_min_rvol:
                return Decision(
                    None,
                    f"breakout rejected: low rvol ({f.rvol:.2f} < {cfg.breakout_min_rvol:.2f})",
                    exit_long,
                    exit_short,
                )
            side, setup = "buy", "breakout"
        elif f.high > f.breakout_high and f.close <= f.breakout_high:
            return Decision(
                None,
                "breakout rejected: failed upper-wick sweep closed below breakout high",
                exit_long,
                exit_short,
            )
        elif (
            cfg.enable_pullback_entries
            and f.low <= f.ema_slow + zone
            and f.close > f.ema_slow
            and f.close > f.open
            and f.close_location >= 0.50
            and 0.0 <= f.extension_atr <= cfg.max_pullback_extension_atr
            and f.rsi <= 68.0
        ):
            side, setup = "buy", "pullback"

    elif f.trend_dir == "down" and f.ema_fast < f.ema_slow:
        if f.vwap > 0 and f.close > f.vwap:
            return Decision(None, "above session vwap: no short", exit_long, exit_short)

        if f.close < f.breakdown_low:
            if f.close_location > (1.0 - cfg.min_close_location):
                return Decision(
                    None,
                    f"breakdown rejected: weak lower-wick close ({f.close_location:.2f})",
                    exit_long,
                    exit_short,
                )
            if f.rvol < cfg.breakout_min_rvol:
                return Decision(
                    None,
                    f"breakdown rejected: low rvol ({f.rvol:.2f} < {cfg.breakout_min_rvol:.2f})",
                    exit_long,
                    exit_short,
                )
            side, setup = "sell", "breakout"
        elif (
            cfg.enable_pullback_entries
            and f.high >= f.ema_slow - zone
            and f.close < f.ema_slow
            and f.close < f.open
            and f.close_location <= 0.50
            and -cfg.max_pullback_extension_atr <= f.extension_atr <= 0.0
            and f.rsi >= 32.0
        ):
            side, setup = "sell", "pullback"

    if side is None:
        return Decision(None, f"no setup (trend {f.trend_dir})", exit_long, exit_short)
    if side == "sell" and not cfg.allow_short:
        return Decision(None, "short setup but spot account cannot short", exit_long, exit_short)

    blocked = _context_blocks(side, f.symbol, ctx, cfg)
    if blocked:
        return Decision(None, blocked, exit_long, exit_short)

    if f.atr_bps >= cfg.min_atr_bps:
        stop_d = max(cfg.stop_atr_mult * f.atr, f.close * (cfg.min_stop_bps / 10_000.0))
    else:
        stop_d = cfg.stop_atr_mult * f.atr

    target_d = cfg.reward_risk * stop_d
    target_bps = target_d / f.close * 10_000.0
    hurdle = cfg.fee_hurdle_mult * cfg.round_trip_cost_bps()
    if target_bps < hurdle:
        return Decision(
            None,
            f"{setup} {side} skipped: target {target_bps:.0f} bps < fee hurdle {hurdle:.0f} bps",
            exit_long,
            exit_short,
        )

    sig = Signal(
        symbol=f.symbol,
        side=side,
        setup=setup,
        stop_distance=stop_d,
        target_distance=target_d,
        atr=f.atr,
        target_bps=round(target_bps, 2),
        bar_ts=f.bar_ts,
        reason=(
            f"{setup} {'long' if side == 'buy' else 'short'}: trend {f.trend_dir} "
            f"(rvol {f.rvol:.2f}x), target {target_bps:.0f} bps >= hurdle {hurdle:.0f} bps"
        ),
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
    sess = str(ctx.get("session_window", ""))
    if sess in ("weekend_thin", "crypto_24_7_weekend"):
        if cfg.crypto_24_7:
            mult *= max(0.0, min(1.0, float(cfg.weekend_size_multiplier)))
        else:
            mult *= min(0.75, max(0.0, float(cfg.weekend_size_multiplier)))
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
        # spot: cannot spend more cash than we hold (leave room for entry fee)
        caps.append(cash / (1.0 + max(cfg.maker_fee_bps, cfg.taker_fee_bps) / 10_000.0) * 0.995)
    max_notional = max(0.0, min(caps))
    qty = min(qty, max_notional / entry_price)
    qty = math.floor(qty / lot) * lot
    if qty * entry_price < min_notional:
        return 0.0, f"size {qty * entry_price:.2f} below min notional {min_notional}"
    return round(qty, 8), "ok"
