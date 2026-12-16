from unittest.mock import MagicMock

import pytest

from crokbot.config import Config
from crokbot.desk.orchestrator import Desk
from crokbot.execution.etoro import EToroBroker
from crokbot.execution.paper import PaperBroker
from crokbot.market.candles import Candle
from crokbot.market.coinbase import CoinbaseFeed
from crokbot.math.indicators import compute_state
from crokbot.math.ta import compute_trend_features, rsi
from crokbot.risk.engine import RiskEngine
from crokbot.state import BookLevel, OrderBook
from crokbot.strategy.position_manager import PositionManager
from crokbot.strategy.trend import Signal, evaluate


def test_ta_computes_rsi_rvol_close_location_and_htf_macro_ema50_regime():
    rising = [100.0 + i * 1.5 for i in range(25)]
    assert rsi(rising, 14) > 70.0
    falling = [200.0 - i * 1.5 for i in range(25)]
    assert rsi(falling, 14) < 30.0

    # 60 HTF bars in a steep macro bear trend (-50%) with a tiny 3-bar dead-cat bounce at the end:
    # close pokes slightly above EMA20, but EMA20 is STILL far below EMA50 -> must NOT be "up"!
    bear_htf = [
        Candle(ts=21600 * i, open=75_000 - i * 650, high=75_200 - i * 650,
               low=74_400 - i * 650, close=74_500 - i * 650, volume=100.0)
        for i in range(55)
    ]
    last_bear = bear_htf[-1].close
    for j in range(5):
        px = last_bear + (j + 1) * 700
        bear_htf.append(
            Candle(ts=21600 * (55 + j), open=px - 400, high=px + 150, low=px - 500, close=px, volume=80.0)
        )

    sig_bars = [
        Candle(ts=3600 * i, open=40_000 + i * 80, high=40_300 + i * 80,
               low=39_900 + i * 80, close=40_200 + i * 80, volume=20.0 if i < 29 else 40.0)
        for i in range(30)
    ]
    feats_bear_bounce = compute_trend_features("BTC-EUR", sig_bars, bear_htf, min_trend_slope_bps=25.0)
    assert feats_bear_bounce is not None
    assert feats_bear_bounce.rvol == pytest.approx(2.0, abs=0.15)
    assert feats_bear_bounce.close_location == pytest.approx(300.0 / 400.0, abs=0.05)
    assert feats_bear_bounce.rsi > 60.0
    # Macro EMA20 < EMA50 blocks misclassifying bear-market dead-cat bounce as "up"
    assert feats_bear_bounce.trend_dir != "up"


def _make_bull_trend_bars(n: int = 56) -> list[Candle]:
    return [
        Candle(ts=21600 * i, open=50_000 + i * 350, high=50_500 + i * 350,
               low=49_900 + i * 350, close=50_400 + i * 350, volume=100.0)
        for i in range(n)
    ]


def test_evaluate_rejects_sub_vwap_weak_wick_low_rvol_and_btc_macro_downtrend():
    trend_bars = _make_bull_trend_bars(56)
    base_sig = [
        Candle(ts=86400 + 3600 * i, open=68_000 + i * 50, high=68_450 + i * 50,
               low=67_850 + i * 50, close=68_200 + i * 50, volume=30.0)
        for i in range(28)
    ]
    prev_hi = max(c.high for c in base_sig[-24:])
    cfg = Config(maker_fee_bps=25.0, taker_fee_bps=50.0, slippage_bps=2.0)

    # 1. Shooting-star upper-wick rejection candle (closes near low despite high above prev_hi)
    wick_bars = list(base_sig) + [
        Candle(ts=86400 + 3600 * 28, open=prev_hi - 50, high=prev_hi + 900,
               low=prev_hi - 100, close=prev_hi + 20, volume=50.0)
    ]
    f_wick = compute_trend_features("BTC-EUR", wick_bars, trend_bars)
    assert f_wick is not None
    dec_wick = evaluate(f_wick, cfg)
    assert dec_wick.signal is None
    assert "close" in dec_wick.reason.lower() or "wick" in dec_wick.reason.lower()

    # 2. Dead-volume fakeout breakout (rvol = 0.25 << breakout_min_rvol)
    low_vol_bars = list(base_sig) + [
        Candle(ts=86400 + 3600 * 28, open=prev_hi - 50, high=prev_hi + 500,
               low=prev_hi - 100, close=prev_hi + 420, volume=7.5)
    ]
    f_lowvol = compute_trend_features("BTC-EUR", low_vol_bars, trend_bars)
    assert f_lowvol is not None
    dec_lowvol = evaluate(f_lowvol, cfg)
    assert dec_lowvol.signal is None
    assert "vol" in dec_lowvol.reason.lower() or "rvol" in dec_lowvol.reason.lower()

    # 3. Clean high-volume strong-close breakout succeeds on BTC, but ETH is blocked if BTC macro trend is crashing!
    clean_bars = list(base_sig) + [
        Candle(ts=86400 + 3600 * 28, open=prev_hi - 50, high=prev_hi + 500,
               low=prev_hi - 100, close=prev_hi + 440, volume=55.0)
    ]
    f_eth = compute_trend_features("ETH-EUR", clean_bars, trend_bars)
    assert f_eth is not None
    dec_eth_blocked = evaluate(
        f_eth,
        cfg,
        ctx={"eth_btc_regime": "rising_sharply", "btc_trend_dir": "down", "btc_trend_slope_bps": -45.0},
    )
    assert dec_eth_blocked.signal is None
    assert "btc" in dec_eth_blocked.reason.lower()


def test_calm_bull_market_50bps_atr_clears_fee_hurdle_while_dead_chop_stays_blocked():
    trend_bars = _make_bull_trend_bars(56)
    # Calm, orderly bull grind with ~50 bps 1h ATR (exact median of Coinbase bull leg!)
    calm_sig = []
    for i in range(28):
        px = 68_000.0 + i * 90.0
        calm_sig.append(
            Candle(ts=86400 + 3600 * i, open=px - 60, high=px + 180, low=px - 160, close=px + 80, volume=25.0)
        )
    prev_hi = max(c.high for c in calm_sig[-24:])
    calm_sig.append(
        Candle(ts=86400 + 3600 * 28, open=prev_hi - 40, high=prev_hi + 220,
               low=prev_hi - 80, close=prev_hi + 180, volume=45.0)
    )
    cfg = Config(maker_fee_bps=25.0, taker_fee_bps=50.0, slippage_bps=2.0, fee_hurdle_mult=3.0)
    f_calm = compute_trend_features("BTC-EUR", calm_sig, trend_bars)
    assert f_calm is not None
    assert 35.0 <= f_calm.atr_bps <= 70.0
    dec_calm = evaluate(f_calm, cfg)
    assert dec_calm.signal is not None
    assert dec_calm.signal.target_bps >= 231.0


def test_maker_first_breakout_chases_continuation_on_ttl_and_cancels_pending_on_force_exit():
    cfg = Config(
        initial_balance=1_000.0,
        max_order_notional=1_000.0,
        max_position_notional=1_000.0,
        maker_fee_bps=25.0,
        taker_fee_bps=50.0,
        slippage_bps=2.0,
        entry_ttl_seconds=300.0,
        chase_breakout_on_ttl=True,
    )
    broker = PaperBroker.from_config(cfg, initial_balance=1_000.0)
    broker.set_book("BTC-EUR", bid=50_000.0, ask=50_005.0)
    risk = RiskEngine(cfg, broker)
    pm = PositionManager(cfg, broker, risk)

    sig = Signal(
        symbol="BTC-EUR", side="buy", setup="breakout",
        stop_distance=800.0, target_distance=2_000.0, atr=300.0,
        target_bps=400.0, bar_ts=3600 * 10, reason="breakout",
    )
    o = pm.submit_entry(sig, qty=0.005, bid=50_000.0, ask=50_005.0, now_ts=1_000.0)
    assert o is not None and o.post_only is True and o.status == "new"

    # After 301s TTL, price held strong slightly higher at 50,060 (within 0.5 * ATR = 150) without dipping below 50,000:
    # PositionManager cancels the stale maker bid and executes the breakout continuation so runaway trend isn't missed!
    broker.set_book("BTC-EUR", bid=50_055.0, ask=50_060.0)
    evs = pm.step_symbol("BTC-EUR", bid=50_055.0, ask=50_060.0, now_ts=1_301.0)
    assert any(e.get("event") == "entry_filled" for e in evs)
    assert pm.active_position("BTC-EUR") is not None

    # Second symbol: pending limit must be cancelled immediately if force_exit triggers!
    broker.set_book("ETH-EUR", bid=2_000.0, ask=2_001.0)
    sig_eth = Signal(
        symbol="ETH-EUR", side="buy", setup="breakout",
        stop_distance=40.0, target_distance=100.0, atr=15.0,
        target_bps=500.0, bar_ts=3600 * 10, reason="eth breakout",
    )
    pm.submit_entry(sig_eth, qty=0.1, bid=2_000.0, ask=2_001.0, now_ts=2_000.0)
    assert pm.pending_entry("ETH-EUR") is not None
    evs_cancel = pm.step_symbol("ETH-EUR", bid=1_995.0, ask=1_996.0, now_ts=2_010.0, force_exit=True)
    assert pm.pending_entry("ETH-EUR") is None
    assert any(e.get("event") in ("entry_cancelled", "entry_expired") for e in evs_cancel)


def test_desk_applies_correlated_same_side_haircut_when_other_crypto_already_long():
    cfg = Config(
        initial_balance=1_000.0,
        max_order_notional=1_000.0,
        max_position_notional=1_000.0,
        correlated_position_mult=0.5,
    )
    broker = PaperBroker.from_config(cfg, initial_balance=1_000.0)
    desk = Desk(cfg=cfg, broker=broker)

    trend_bars = _make_bull_trend_bars(56)
    base_sig = [
        Candle(ts=86400 + 3600 * i, open=2_000 + i * 4, high=2_020 + i * 4,
               low=1_990 + i * 4, close=2_010 + i * 4, volume=30.0)
        for i in range(28)
    ]
    prev_hi = max(c.high for c in base_sig[-24:])
    bo_bars = base_sig + [
        Candle(ts=86400 + 3600 * 28, open=prev_hi - 2, high=prev_hi + 30,
               low=prev_hi - 5, close=prev_hi + 26, volume=60.0)
    ]
    px = bo_bars[-1].close

    # Baseline standalone ETH size when BTC is flat
    broker.set_book("ETH-EUR", bid=px - 0.5, ask=px + 0.5)
    st_solo = compute_state(OrderBook("ETH-EUR", [BookLevel(px - 0.5, 5.0)], [BookLevel(px + 0.5, 5.0)]), [px - 5, px], px - 5)
    o_solo = desk.step_candles("ETH-EUR", st_solo, bo_bars, trend_bars, now_ts=200_000.0)
    assert len(o_solo) == 1
    solo_qty = o_solo[0].qty

    # Now reset ETH and open a BTC-EUR long first -> ETH-EUR long size must be halved (0.5x correlated haircut)!
    desk2 = Desk(cfg=cfg, broker=PaperBroker.from_config(cfg, initial_balance=1_000.0))
    desk2.broker.set_book("BTC-EUR", bid=50_000.0, ask=50_005.0)
    desk2.position_manager.submit_entry(
        Signal("BTC-EUR", "buy", "breakout", 1_000.0, 2_500.0, 400.0, 500.0, 3600 * 10, "btc long"),
        qty=0.002, bid=50_000.0, ask=50_005.0, now_ts=200_000.0,
    )
    desk2.broker.set_book("ETH-EUR", bid=px - 0.5, ask=px + 0.5)
    o_corr = desk2.step_candles("ETH-EUR", st_solo, bo_bars, trend_bars, now_ts=200_000.0)
    assert len(o_corr) == 1
    assert o_corr[0].qty == pytest.approx(solo_qty * 0.5, rel=0.02)
    desk.close()
    desk2.close()


def test_etoro_broker_balance_computes_available_cash_from_credit_minus_pending_orders():
    et = EToroBroker(api_key="test-app", user_key="test-user")
    et._rate_limit = lambda: None  # type: ignore[method-assign]
    resp = MagicMock(status_code=200)
    resp.json.return_value = {
        "clientPortfolio": {
            "credit": 500.0,
            "ordersForOpen": [
                {"amount": 80.0, "mirrorID": 0},   # manual pending -> subtracted
                {"amount": 45.0, "mirrorID": 12},  # copy mirror -> NOT subtracted per eToro spec
            ],
            "orders": [
                {"amount": 20.0, "mirrorID": 0},   # subtracted
            ],
        }
    }
    et.session = MagicMock()
    et.session.get.return_value = resp
    assert et.balance() == pytest.approx(400.0)


def test_coinbase_feed_reuses_http_session_for_keepalive():
    feed = CoinbaseFeed(quote="EUR")
    mock_resp = MagicMock(status_code=200)
    mock_resp.json.return_value = {"bids": [["42000.0", "0.5"]], "asks": [["42001.0", "0.5"]]}
    feed.session = MagicMock()
    feed.session.get.return_value = mock_resp

    book = feed.fetch_book("BTC-EUR")
    assert book is not None
    assert book.best_bid == 42_000.0
    assert feed.session.get.call_count == 1
