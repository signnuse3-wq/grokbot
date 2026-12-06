from datetime import datetime, timezone

import pytest

from crokbot.config import Config
from crokbot.market.candles import Candle
from crokbot.market.external_context import ExternalContextProvider, NewsItem, classify_dated_news
from crokbot.market.macro_calendar import in_macro_blackout
from crokbot.math.ta import compute_trend_features
from crokbot.strategy.trend import evaluate, size_multiplier


def test_macro_calendar_detects_2026_fomc_and_nfp_blackout_windows():
    # Official 2026 December FOMC decision: Dec 9, 2026 at 19:00 UTC (2:00 PM EST)
    # 10 minutes before -> inside [-15m, +30m] blackout
    pre_fomc = datetime(2026, 12, 9, 18, 50, tzinfo=timezone.utc)
    active, label = in_macro_blackout(now=pre_fomc, before_min=15.0, after_min=30.0)
    assert active is True
    assert "fomc" in label.lower()

    # 20 minutes after -> still inside blackout
    post_fomc = datetime(2026, 12, 9, 19, 20, tzinfo=timezone.utc)
    active2, _ = in_macro_blackout(now=post_fomc, before_min=15.0, after_min=30.0)
    assert active2 is True

    # 45 minutes after -> blackout over
    clear_fomc = datetime(2026, 12, 9, 19, 45, tzinfo=timezone.utc)
    active3, _ = in_macro_blackout(now=clear_fomc, before_min=15.0, after_min=30.0)
    assert active3 is False

    # First Friday of December 2026 is Dec 4, 2026 -> US NFP at 13:30 UTC (8:30 AM EST)
    nfp_time = datetime(2026, 12, 4, 13, 25, tzinfo=timezone.utc)
    nfp_active, nfp_label = in_macro_blackout(now=nfp_time, before_min=15.0, after_min=30.0)
    assert nfp_active is True
    assert "nfp" in nfp_label.lower() or "payroll" in nfp_label.lower()


def test_macro_calendar_custom_iso_events_and_trend_entry_block():
    custom_ts = "2026-12-10T13:30:00Z"  # e.g. US CPI release
    t_check = datetime(2026, 12, 10, 13, 20, tzinfo=timezone.utc)
    active, label = in_macro_blackout(now=t_check, before_min=15.0, after_min=30.0, extra_events=custom_ts)
    assert active is True

    # Trend strategy refuses new entries when macro_blackout is True in context
    trend_bars = [
        Candle(ts=21600 * i, open=50_000 + i * 300, high=50_400 + i * 300,
               low=49_900 + i * 300, close=50_300 + i * 300, volume=50.0)
        for i in range(26)
    ]
    sig_bars = [
        Candle(ts=3600 * i, open=55_000 + i * 120, high=55_900 + i * 120,
               low=54_300 + i * 120, close=55_150 + i * 120, volume=20.0)
        for i in range(25)
    ]
    prev_high = max(c.high for c in sig_bars[-20:])
    sig_bars.append(
        Candle(ts=3600 * 25, open=prev_high - 100, high=prev_high + 600,
               low=prev_high - 500, close=prev_high + 450, volume=35.0)
    )
    feats = compute_trend_features("BTCUSDT", sig_bars, trend_bars)
    assert feats is not None
    cfg = Config()
    dec = evaluate(feats, cfg, ctx={"macro_blackout": True, "macro_event": label})
    assert dec.signal is None
    assert "blackout" in dec.reason.lower() or "macro" in dec.reason.lower()


def test_news_recency_decay_and_deduplication():
    now_ts = 1_700_000_000.0
    # Fresh (<30m) critical headline + duplicate -> critical
    fresh = [
        NewsItem(title="Major exchange suffers hack, withdrawals halted", published_ts=now_ts - 600),
        NewsItem(title="  major exchange suffers hack, withdrawals halted ", published_ts=now_ts - 500),
    ]
    imp_fresh, sent_fresh, _, deduped = classify_dated_news(fresh, now_ts=now_ts)
    assert len(deduped) == 1
    assert imp_fresh == "critical"
    assert sent_fresh == "bearish"

    # Aging (75m old) critical headline decays one tier -> high (no longer halts desk forever)
    aging = [NewsItem(title="Major exchange suffers hack, withdrawals halted", published_ts=now_ts - 4_500)]
    imp_aging, _, _, _ = classify_dated_news(aging, now_ts=now_ts)
    assert imp_aging == "high"

    # Stale (>3h old) headline expires -> none
    stale = [NewsItem(title="Major exchange suffers hack, withdrawals halted", published_ts=now_ts - 12_000)]
    imp_stale, _, _, _ = classify_dated_news(stale, now_ts=now_ts)
    assert imp_stale == "none"


def test_perp_funding_crowding_dampens_position_size():
    cfg = Config()
    # Crowded long perp funding (>= +3 bps/8h) dampens new long size
    mult_crowded = size_multiplier("buy", {"perp_crowding": "crowded_long", "perp_funding_bps": 4.5}, cfg)
    mult_neutral = size_multiplier("buy", {"perp_crowding": "neutral", "perp_funding_bps": 0.5}, cfg)
    assert mult_crowded < mult_neutral
    assert mult_crowded == pytest.approx(0.65)

    # Provider exposes macro blackout & perp fields cleanly offline
    prov = ExternalContextProvider(enable_network=False)
    ctx = prov.get_context(now=datetime(2026, 12, 9, 18, 55, tzinfo=timezone.utc))
    assert ctx.macro_blackout is True
    assert "fomc" in ctx.macro_event.lower()
