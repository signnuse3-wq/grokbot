"""Command-line entrypoint.

  python -m crokbot demo       # one desk tick against a synthetic book (offline)
  python -m crokbot demo --live-jev   # same, but call the real Jev via Omniroute
  python -m crokbot jev-ping   # test the Jev connection
"""
from __future__ import annotations

import argparse

from .config import config


def _demo_book():
    from .state import BookLevel, OrderBook

    return OrderBook(
        symbol="BTCUSD",
        bids=[
            BookLevel(100.00, 1.0),
            BookLevel(99.99, 2.0),
            BookLevel(99.98, 3.0),
            BookLevel(99.95, 5.0),
        ],
        asks=[
            BookLevel(100.04, 1.0),
            BookLevel(100.05, 2.0),
            BookLevel(100.07, 3.0),
            BookLevel(100.10, 5.0),
        ],
    )


class FakeJev:
    """Scripted Jev for offline demos/tests — returns a fixed battery."""

    def __init__(self, answer: str):
        self.answer = answer

    def ask(self, prompt: str, max_tokens: int = 0, temperature: float = 0.0,
            timeout: int = 30) -> str:
        return self.answer


MARKETMAKER_YES = (
    "1. normal\n2. balanced\n3. low\n4. quote\n5. neutral\n6. 0.9\n"
)
HOUSE_HOLD = (
    "1. at_target\n2. no\n3. market\n4. yes\n5. 0.9\n"
)
DIRECTIONAL_LONG = (
    "1. trending_up\n2. yes\n3. long\n4. high\n5. 0.9\n"
)


def build_desk(broker, use_fake_jev: bool):
    from .desk.bots import DirectionalBot, HouseBot, MarketMakerBot
    from .desk.orchestrator import Desk

    bots: list = []
    if use_fake_jev:
        bots = [
            MarketMakerBot(config, client=FakeJev(MARKETMAKER_YES)),
            HouseBot(config, client=FakeJev(HOUSE_HOLD)),
            DirectionalBot(config, client=FakeJev(DIRECTIONAL_LONG)),
        ]
    return Desk(config, broker, bots=bots if use_fake_jev else None)


def cmd_demo(args):
    from .execution.paper import PaperBroker
    from .math.indicators import compute_state

    broker = PaperBroker(config.initial_balance)
    book = _demo_book()
    prices = [99.80, 99.85, 99.90, 99.95, 100.00, 100.00, 99.98, 100.01]
    state = compute_state(book, prices, reference_price=100.0)
    broker.set_market(state.symbol, state.mid_price)  # mark before tick so market orders fill

    desk = build_desk(broker, use_fake_jev=not args.live_jev)
    print(f"[desk] trust stage={config.trust_stage} broker={config.broker} mode={config.execution_mode}")
    print(f"[state] mid={state.mid_price} spread={state.spread_bps}bps "
          f"imbalance={state.order_imbalance} vol={state.realized_vol}")
    print(f"[jev ] {'live (Omniroute)' if args.live_jev else 'fake (offline)'} "
          f"model={config.jev_model}")

    orders = desk.tick(state)
    broker.set_market(state.symbol, 100.0)
    broker.sweep(state.symbol, 100.0)

    print(f"[desk] emitted {len(orders)} order(s):")
    for o in orders:
        print(f"   {o.side:4s} qty={o.qty} @ {o.price} post_only={o.post_only} "
              f"-> {o.status} {o.reason or ''}")
    print(f"[pos ] {broker.positions()}")
    print(f"[cash] {broker.balance():.2f}")
    print(f"[fills] {len(broker.fills)}")
    desk.close()
    return 0


def cmd_jev_ping(args):
    from .jev.client import get_client

    if not config.omniroute_api_key:
        print("[jev] OMNIROUTE_API_KEY not set — set it (or copy .env) to enable Jev.")
        return 1
    client = get_client()
    raw = client.ask("Answer exactly one line: what is 2 + 2?")
    print(f"[jev] enabled={client.enabled()} model={client.model} base={client.base_url}")
    if raw:
        print(f"[jev] response: {raw.strip()[:200]}")
        return 0
    print("[jev] no response (Omniroute down, key rejected, or 401).")
    return 1


def cmd_etoro_ping(args):
    from .execution.etoro import EToroBroker

    if not config.etoro_username and not args.api_key:
        print("[etoro] Please provide credentials via .env (ETORO_APP_KEY) or --api-key and --user-key.")
        return 1
        
    # Use args or fall back to env variables
    api_key = args.api_key or config.etoro_app_key
    user_key = args.user_key or config.etoro_username
    
    print(f"Testing eToro connection with API key: {api_key[:10]}...")
    broker = EToroBroker(api_key=api_key, user_key=user_key)
    
    print("Testing balance endpoint...")
    balance = broker.balance()
    print(f"[etoro] Balance: {balance}")
    
    print("Testing positions endpoint...")
    positions = broker.positions()
    print(f"[etoro] Positions: {positions}")
    
    print("Testing open orders endpoint...")
    orders = broker.open_orders()
    print(f"[etoro] Open Orders: {len(orders)}")
    
    return 0


def _synthetic_walk_candles(n_bars: int) -> list:
    from .market.candles import Candle

    bars = []
    px = 45_000.0
    t0 = 1_760_000_000 - (1_760_000_000 % 21600)
    for i in range(n_bars):
        ts = t0 + i * 3600
        if i % 18 == 10:
            o, h, l, c = px, px * 1.022, px * 0.996, px * 1.018
        elif i % 18 == 11:
            o, l, h, c = px, px * 0.997, px * 1.015, px * 1.012
        else:
            o, h, l, c = px, px * 1.012, px * 0.992, px * 1.003
        bars.append(Candle(ts=ts, open=round(o, 2), high=round(h, 2), low=round(l, 2), close=round(c, 2), volume=25.0))
        px = c
    return bars


def cmd_backtest(args):
    from .backtest.engine import aggregate_trend_candles, run_backtest
    from .config import Config
    from .market.candles import CoinbaseCandleFeed

    cfg = Config(
        initial_balance=args.balance,
        max_order_notional=args.balance,
        max_position_notional=args.balance,
        maker_fee_bps=args.maker_fee_bps,
        taker_fee_bps=args.taker_fee_bps,
        quote_currency=args.quote.upper(),
    )
    if args.synthetic:
        sig_bars = _synthetic_walk_candles(args.bars)
        trd_bars = aggregate_trend_candles(sig_bars, cfg.trend_granularity)
        label = f"{args.symbol} (synthetic {args.bars} bars)"
    else:
        feed = CoinbaseCandleFeed(quote=cfg.quote_currency)
        sig_bars = feed.history(args.symbol, cfg.signal_granularity, days=args.days)
        trd_bars = feed.history(args.symbol, cfg.trend_granularity, days=max(args.days + 10.0, 30.0))
        label = f"{args.symbol} ({args.days:.0f}d Coinbase {cfg.quote_currency})"

    rep = run_backtest(args.symbol, sig_bars, trd_bars, cfg=cfg, min_trades_for_gate=args.min_trades)
    print(f"=== GrokBot Walk-Forward Backtest: {label} ===")
    print(f"Bars Tested       : {rep.bars_tested}")
    print(f"Initial Balance   : €{rep.initial_balance:,.2f}")
    print(f"Final Equity      : €{rep.final_equity:,.2f} ({rep.net_return_pct:+.2f}%)")
    print(f"Trades            : {rep.total_trades} ({rep.wins}W / {rep.losses}L, Win Rate {rep.win_rate_pct:.1f}%)")
    print(f"Gross PnL         : €{rep.gross_pnl:+,.2f}")
    print(f"Coinbase Fees     : €{rep.fees_paid:,.2f} ({cfg.maker_fee_bps:.0f} bps maker / {cfg.taker_fee_bps:.0f} bps taker)")
    print(f"Net PnL           : €{rep.net_pnl:+,.2f}")
    print(f"Expectancy/Trade  : €{rep.expectancy_per_trade:+,.4f}")
    print(f"Profit Factor     : {rep.profit_factor:.2f}")
    print(f"Max Drawdown      : {rep.max_drawdown_pct:.2f}%")
    print(f"LIVE GATE         : {rep.live_gate_reason}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="crokbot", description="CrokBotTrading desk")
    sub = ap.add_subparsers(dest="cmd")

    d = sub.add_parser("demo", help="one desk tick against a synthetic book")
    d.add_argument("--live-jev", action="store_true", help="call real Jev via Omniroute")
    d.set_defaults(func=cmd_demo)

    p = sub.add_parser("jev-ping", help="test the Jev connection")
    p.set_defaults(func=cmd_jev_ping)
    
    e = sub.add_parser("etoro-ping", help="test the eToro connection")
    e.add_argument("--api-key", type=str, help="eToro x-api-key")
    e.add_argument("--user-key", type=str, help="eToro x-user-key")
    e.set_defaults(func=cmd_etoro_ping)

    bt = sub.add_parser("backtest", help="walk-forward Coinbase candle backtest & live-readiness gate")
    bt.add_argument("--symbol", type=str, default="BTC-EUR", help="symbol to backtest (default BTC-EUR)")
    bt.add_argument("--quote", type=str, default="EUR", help="Coinbase quote currency (EUR or USD)")
    bt.add_argument("--days", type=float, default=60.0, help="days of historical Coinbase candles")
    bt.add_argument("--balance", type=float, default=300.0, help="starting capital")
    bt.add_argument("--maker-fee-bps", type=float, default=25.0, help="Coinbase maker fee in bps")
    bt.add_argument("--taker-fee-bps", type=float, default=50.0, help="Coinbase taker fee in bps")
    bt.add_argument("--min-trades", type=int, default=5, help="minimum trades required for live gate")
    bt.add_argument("--synthetic", action="store_true", help="run against offline synthetic bars")
    bt.add_argument("--bars", type=int, default=240, help="bar count when --synthetic is set")
    bt.set_defaults(func=cmd_backtest)

    args = ap.parse_args(argv)
    if not getattr(args, "func", None):
        ap.print_help()
        return 0
    return args.func(args)