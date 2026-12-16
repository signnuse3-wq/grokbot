"""Candle-based technical features. Pure functions, no I/O.

All arithmetic for the trend strategy lives here (models never do math).
Callers must pass CLOSED candles only, so nothing peeks at a forming bar.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

from ..market.candles import Candle
from .indicators import compute_pair_signal


def ema(values: Sequence[float], period: int) -> List[float]:
    """Exponential moving average, seeded with the SMA of the first *period* values.

    Returns a list aligned with *values*; entries before the seed are the seed.
    """
    if period <= 0 or len(values) < period:
        return []
    k = 2.0 / (period + 1.0)
    seed = sum(values[:period]) / period
    out = [seed] * period
    prev = seed
    for v in values[period:]:
        prev = v * k + prev * (1.0 - k)
        out.append(prev)
    return out


def rsi(values: Sequence[float], period: int = 14) -> float:
    """Wilder's smoothed Relative Strength Index (0..100) on the latest bar."""
    if period <= 0 or len(values) < period + 1:
        return 50.0
    avg_gain = sum(max(0.0, values[i] - values[i - 1]) for i in range(1, period + 1)) / period
    avg_loss = sum(max(0.0, values[i - 1] - values[i]) for i in range(1, period + 1)) / period
    for i in range(period + 1, len(values)):
        delta = values[i] - values[i - 1]
        avg_gain = (avg_gain * (period - 1) + max(0.0, delta)) / period
        avg_loss = (avg_loss * (period - 1) + max(0.0, -delta)) / period
    if avg_loss <= 1e-12:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def true_ranges(candles: Sequence[Candle]) -> List[float]:
    out: List[float] = []
    for i, c in enumerate(candles):
        if i == 0:
            out.append(c.high - c.low)
        else:
            pc = candles[i - 1].close
            out.append(max(c.high - c.low, abs(c.high - pc), abs(c.low - pc)))
    return out


def atr(candles: Sequence[Candle], period: int = 14) -> float:
    """Wilder's average true range of the last bar (0.0 if not enough data)."""
    tr = true_ranges(candles)
    if len(tr) < period + 1:
        return 0.0
    val = sum(tr[1:period + 1]) / period
    for x in tr[period + 1:]:
        val = (val * (period - 1) + x) / period
    return val


def session_vwap(candles: Sequence[Candle], day_seconds: int = 86400) -> float:
    """VWAP of bars since the last UTC midnight (typical price weighted)."""
    if not candles:
        return 0.0
    day_start = candles[-1].ts - (candles[-1].ts % day_seconds)
    pv = vol = 0.0
    for c in candles:
        if c.ts < day_start:
            continue
        tp = (c.high + c.low + c.close) / 3.0
        pv += tp * c.volume
        vol += c.volume
    return pv / vol if vol > 0 else candles[-1].close


@dataclass
class TrendFeatures:
    symbol: str
    bar_ts: int
    close: float
    open: float
    high: float
    low: float
    ema_fast: float
    ema_slow: float
    atr: float
    atr_bps: float
    vwap: float
    breakout_high: float
    breakdown_low: float
    trend_close: float
    trend_ema: float
    trend_slope_bps: float
    trend_dir: str            # up | down | flat
    rsi: float = 50.0
    rvol: float = 1.0
    close_location: float = 0.5
    extension_atr: float = 0.0
    trend_ema_slow: float = 0.0

    def as_dict(self) -> Dict[str, object]:
        return dict(self.__dict__)


def compute_trend_features(
    symbol: str,
    signal_candles: Sequence[Candle],
    trend_candles: Sequence[Candle],
    ema_fast_n: int = 9,
    ema_slow_n: int = 21,
    ema_trend_n: int = 20,
    atr_n: int = 14,
    breakout_lookback: int = 20,
    ema_trend_slow_n: int = 50,
    min_trend_slope_bps: float = 0.0,
) -> Optional[TrendFeatures]:
    """Build features from closed signal-timeframe and trend-timeframe candles."""
    need = max(ema_slow_n, atr_n + 1, breakout_lookback + 1)
    if len(signal_candles) < need or len(trend_candles) < ema_trend_n + 3:
        return None
    closes = [c.close for c in signal_candles]
    ef = ema(closes, ema_fast_n)
    es = ema(closes, ema_slow_n)
    a = atr(signal_candles, atr_n)
    r_val = rsi(closes, atr_n)
    last = signal_candles[-1]
    prior = signal_candles[-(breakout_lookback + 1):-1]

    vol_window = prior[-20:] if len(prior) >= 20 else prior
    avg_vol = (sum(c.volume for c in vol_window) / len(vol_window)) if vol_window else 0.0
    rvol = (last.volume / avg_vol) if avg_vol > 1e-12 else 1.0
    bar_range = last.high - last.low
    close_loc = ((last.close - last.low) / bar_range) if bar_range > 1e-12 else 0.5
    ext_atr = ((last.close - es[-1]) / a) if a > 1e-12 else 0.0

    t_closes = [c.close for c in trend_candles]
    te = ema(t_closes, ema_trend_n)
    te_slow = ema(t_closes, ema_trend_slow_n) if len(t_closes) >= ema_trend_slow_n else te
    slope_bps = (te[-1] - te[-4]) / te[-4] * 10_000.0 if te[-4] else 0.0
    t_close = t_closes[-1]

    slope_gate = max(0.0, float(min_trend_slope_bps))
    up_slope_ok = (slope_bps >= slope_gate) if slope_gate > 0 else (slope_bps > 0)
    dn_slope_ok = (slope_bps <= -slope_gate) if slope_gate > 0 else (slope_bps < 0)

    if t_close > te[-1] and te[-1] >= te_slow[-1] and up_slope_ok:
        trend_dir = "up"
    elif t_close < te[-1] and te[-1] <= te_slow[-1] and dn_slope_ok:
        trend_dir = "down"
    else:
        trend_dir = "flat"

    return TrendFeatures(
        symbol=symbol,
        bar_ts=last.ts,
        close=last.close,
        open=last.open,
        high=last.high,
        low=last.low,
        ema_fast=ef[-1],
        ema_slow=es[-1],
        atr=a,
        atr_bps=(a / last.close * 10_000.0) if last.close else 0.0,
        vwap=session_vwap(signal_candles),
        breakout_high=max(c.high for c in prior),
        breakdown_low=min(c.low for c in prior),
        trend_close=t_close,
        trend_ema=te[-1],
        trend_slope_bps=round(slope_bps, 4),
        trend_dir=trend_dir,
        rsi=round(r_val, 2),
        rvol=round(rvol, 4),
        close_location=round(close_loc, 4),
        extension_atr=round(ext_atr, 4),
        trend_ema_slow=te_slow[-1],
    )


def pair_signal_from_candles(
    eth: Sequence[Candle],
    btc: Sequence[Candle],
    window_bars: int = 4,
    drop_threshold_bps: float = -60.0,
    rise_threshold_bps: float = 60.0,
) -> Dict[str, object]:
    """ETH/BTC relative strength over a rolling window of timestamp-aligned bars."""
    btc_by_ts = {c.ts: c.close for c in btc}
    aligned = [(c.close, btc_by_ts[c.ts]) for c in eth if c.ts in btc_by_ts]
    if len(aligned) < 2:
        return {"eth_btc_ratio": 0.0, "eth_btc_change_bps": 0.0, "eth_btc_regime": "neutral"}
    window = aligned[-(window_bars + 1):]
    return compute_pair_signal(
        eth_prices=[e for e, _ in window],
        btc_prices=[b for _, b in window],
        drop_threshold_bps=drop_threshold_bps,
        rise_threshold_bps=rise_threshold_bps,
    )
