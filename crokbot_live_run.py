"""
Grok Bot Desk Live Runner
Runs the redesigned Coinbase Day-Trading Desk with a 300 EUR total capital risk limit:
- BTC-EUR & ETH-EUR Coinbase public L2 books + 1h/6h OHLCV candles (EUR quote matches € account)
- Fee-aware PaperBroker (0.25% maker / 0.50% taker EU Coinbase tier, strict trade-through fills)
- Deterministic multi-timeframe trend entries + ATR brackets (`PositionManager`)
- Scheduled US macro blackout (FOMC/NFP) + recency-decayed news + perp funding context
- Live reactive dashboard on http://127.0.0.1:8000
"""

import math
import os
import signal
import sys
import threading
import time
from collections import deque
from typing import Mapping, Optional

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

import uvicorn

from crokbot.config import Config
from crokbot.dashboard.server import create_app
from crokbot.dashboard.store import TradeStore
from crokbot.desk.orchestrator import Desk
from crokbot.desk.trust import STAGES as TRUST_STAGES
from crokbot.execution.broker import redact_secrets
from crokbot.execution.etoro import EToroBroker
from crokbot.execution.factory import build_broker
from crokbot.market.candles import CoinbaseCandleFeed
from crokbot.market.coinbase import CoinbaseFeed
from crokbot.market.external_context import ExternalContextProvider
from crokbot.math.indicators import compute_state
from crokbot.state import BookLevel, OrderBook

MAX_TOTAL_RISK_EUR = float(os.environ.get("MAX_TOTAL_RISK_EUR", "300.0"))
PORT = int(os.environ.get("PORT", "8000"))
HOST = os.environ.get("HOST", "127.0.0.1")
QUOTE_CCY = os.environ.get("QUOTE_CURRENCY", "EUR").upper()
ETORO_API_KEY = os.environ.get("ETORO_API_KEY", os.environ.get("ETORO_APP_KEY", ""))
ETORO_USER_KEY = os.environ.get("ETORO_USER_KEY", os.environ.get("ETORO_USERNAME", ""))


def build_live_runner_config(env: Optional[Mapping[str, str]] = None) -> Config:
    """Build runner Config from env/.env, enforcing 'small' trust stage on live boot unless 'scale' is explicit."""
    source = os.environ if env is None else env
    raw_mode = source.get("EXECUTION_MODE", "paper").strip().lower()
    execution_mode = raw_mode if raw_mode in ("paper", "demo", "live") else "paper"
    broker = source.get("BROKER", "paper").strip().lower() or "paper"
    raw_etoro_env = source.get("ETORO_ENV", "").strip().lower()
    if execution_mode == "demo":
        etoro_env = "demo"
    elif execution_mode == "live":
        etoro_env = raw_etoro_env if raw_etoro_env in ("demo", "real") else "real"
    else:
        etoro_env = raw_etoro_env if raw_etoro_env in ("demo", "real") else "demo"
    quote_ccy = source.get("QUOTE_CURRENCY", "EUR").strip().upper() or "EUR"
    primary_symbol = source.get("PRIMARY_SYMBOL", f"BTC-{quote_ccy}").strip() or f"BTC-{quote_ccy}"
    secondary_symbol = source.get("SECONDARY_SYMBOL", f"ETH-{quote_ccy}").strip() or f"ETH-{quote_ccy}"
    fallback_risk = float(source.get("MAX_TOTAL_RISK_EUR", "300.0"))
    initial_balance = float(source.get("INITIAL_BALANCE", str(fallback_risk)))
    max_position_notional = float(source.get("MAX_POSITION_NOTIONAL", str(fallback_risk)))
    max_order_notional = float(source.get("MAX_ORDER_NOTIONAL", str(fallback_risk)))

    raw_stage = source.get("TRUST_STAGE", "").strip().lower()
    if execution_mode == "live":
        trust_stage = raw_stage if raw_stage in ("small", "scale") else "small"
    else:
        trust_stage = raw_stage if raw_stage in TRUST_STAGES else "paper"

    raw_24_7 = source.get("CRYPTO_24_7")
    crypto_24_7 = True if raw_24_7 is None else raw_24_7.strip().lower() in ("true", "1", "yes", "on")
    weekend_mult = float(source.get("WEEKEND_SIZE_MULTIPLIER", "1.0"))

    return Config(
        execution_mode=execution_mode,
        broker=broker,
        etoro_env=etoro_env,
        primary_symbol=primary_symbol,
        secondary_symbol=secondary_symbol,
        quote_currency=quote_ccy,
        initial_balance=initial_balance,
        max_position_notional=max_position_notional,
        max_order_notional=max_order_notional,
        mm_quote_size=0.001,
        eth_quote_size=0.02,
        trust_stage=trust_stage,
        crypto_24_7=crypto_24_7,
        weekend_size_multiplier=weekend_mult,
    )


cfg = build_live_runner_config()


def main() -> int:
    trade_store = TradeStore()
    trade_store.load_from_jsonl(cfg.events_path)

    if ETORO_API_KEY and ETORO_USER_KEY:
        etoro_broker = EToroBroker(
            api_key=ETORO_API_KEY,
            user_key=ETORO_USER_KEY,
            env=cfg.etoro_env,
            known_symbols=(cfg.primary_symbol, cfg.secondary_symbol),
        )
        try:
            print("[Desk] Checking eToro open orders...")
            for order in etoro_broker.open_orders():
                print(f"[Desk] Open eToro order: {order.order_id} ({order.side} {order.qty} {order.symbol})")
        except Exception as e:
            print(f"[Desk] eToro connection note: {redact_secrets(str(e), extra_secrets=(ETORO_API_KEY, ETORO_USER_KEY))}")

    active_broker, broker_name = build_broker(cfg)
    cfg.broker = broker_name
    ctx_provider = ExternalContextProvider(
        enable_network=cfg.enable_external_context,
        macro_before_min=cfg.macro_blackout_before_min,
        macro_after_min=cfg.macro_blackout_after_min,
        macro_events=cfg.macro_events,
        crypto_24_7=cfg.crypto_24_7,
    )
    cb_feed = CoinbaseFeed(quote=cfg.quote_currency) if cfg.market_data_source == "coinbase" else None
    candle_feed = CoinbaseCandleFeed(quote=cfg.quote_currency) if cfg.market_data_source == "coinbase" else None
    desk = Desk(
        cfg=cfg,
        broker=active_broker,
        trade_store=trade_store,
        context_provider=ctx_provider,
        candle_feed=candle_feed,
        restore_state=True,
    )
    app = create_app(desk=desk, trade_store=trade_store)

    def start_server():
        uvicorn.run(app, host=HOST, port=PORT, log_level="warning")

    server_thread = threading.Thread(target=start_server, daemon=True)
    server_thread.start()
    print(f"[Desk] Pro Day-Trader Dashboard running at: http://{HOST}:{PORT}")

    running = True

    def handle_signal(sig, frame):
        nonlocal running
        print("\n[Desk] Shutting down...")
        running = False

    signal.signal(signal.SIGINT, handle_signal)

    ccy_sym = "£" if cfg.quote_currency == "GBP" else ("€" if cfg.quote_currency == "EUR" else "$")
    schedule_label = "24/7 Crypto" if cfg.crypto_24_7 else "Session-Gated"
    print(f"[Desk] Starting Grok Bot Desk ({cfg.execution_mode.upper()} / trust={cfg.trust_stage} / {schedule_label}) with max risk: {ccy_sym}{cfg.max_position_notional:.2f}")
    print(f"[Desk] Markets: {cfg.primary_symbol} & {cfg.secondary_symbol} (Trend + ATR Brackets, ETH/BTC Filtered)")
    print(
        f"[Desk] Fees: {cfg.maker_fee_bps:.0f} bps maker / {cfg.taker_fee_bps:.0f} bps taker | "
        f"Hurdle >= {cfg.fee_hurdle_mult * cfg.round_trip_cost_bps():.0f} bps"
    )

    tick_count = 0
    btc_history = deque([56000.0], maxlen=20)
    eth_history = deque([1550.0], maxlen=20)
    btc_ref_price = 56000.0
    eth_ref_price = 1550.0

    while running and not desk.risk.killed:
        tick_count += 1
        print(f"\n[Desk] ---------------- Tick {tick_count} ----------------")

        if cb_feed:
            books = cb_feed.fetch_books([cfg.primary_symbol, cfg.secondary_symbol])
            btc_book = books.get(cfg.primary_symbol)
            eth_book = books.get(cfg.secondary_symbol)
            if (
                btc_book is None or eth_book is None
                or not btc_book.best_bid or not btc_book.best_ask
                or not eth_book.best_bid or not eth_book.best_ask
            ):
                print("[Desk] Transient Coinbase L2 quote timeout — holding state (no synthetic fill injection).")
                time.sleep(3)
                continue
            btc_mid = (btc_book.best_bid + btc_book.best_ask) / 2.0
            eth_mid = (eth_book.best_bid + eth_book.best_ask) / 2.0
            btc_history = deque(cb_feed.prices(cfg.primary_symbol) or [btc_mid], maxlen=20)
            eth_history = deque(cb_feed.prices(cfg.secondary_symbol) or [eth_mid], maxlen=20)
            source_label = f"Coinbase L2 ({cfg.quote_currency})"
        else:
            wave = math.sin(tick_count * 0.45)
            btc_mid = round(56000.0 + wave * 95.0, 2)
            eth_mid = round(1550.0 + wave * 4.0, 2)
            btc_history.append(btc_mid)
            eth_history.append(eth_mid)
            btc_book = OrderBook(
                symbol=cfg.primary_symbol,
                bids=[BookLevel(round(btc_mid - 5.0, 2), 0.05)],
                asks=[BookLevel(round(btc_mid + 5.0, 2), 0.05)],
            )
            eth_book = OrderBook(
                symbol=cfg.secondary_symbol,
                bids=[BookLevel(round(eth_mid - 0.5, 2), 1.0)],
                asks=[BookLevel(round(eth_mid + 0.5, 2), 1.0)],
            )
            source_label = "Synthetic Offline"

        # Realistic trade-through fills in Paper mode; Live brokers execute directly against the venue
        filled_btc = 0
        filled_eth = 0
        if hasattr(desk.broker, "set_book"):
            filled_btc = desk.broker.set_book(cfg.primary_symbol, btc_book.best_bid, btc_book.best_ask)  # type: ignore[arg-type]
            filled_eth = desk.broker.set_book(cfg.secondary_symbol, eth_book.best_bid, eth_book.best_ask)  # type: ignore[arg-type]

        btc_state = compute_state(book=btc_book, prices=list(btc_history), reference_price=btc_ref_price)
        eth_state = compute_state(book=eth_book, prices=list(eth_history), reference_price=eth_ref_price)

        orders = desk.tick_pair(btc_state, eth_state)

        ratio = eth_state.extra.get("eth_btc_ratio", 0.0)
        ratio_bps = eth_state.extra.get("eth_btc_change_bps", 0.0)
        regime = eth_state.extra.get("eth_btc_regime", "neutral")
        blackout = bool(btc_state.extra.get("macro_blackout", False))
        ccy_sym = "£" if cfg.quote_currency == "GBP" else ("€" if cfg.quote_currency == "EUR" else "$")
        fees_paid = float(getattr(desk.broker, "fees_paid", 0.0))
        print(f"[Desk] Mode: {desk.cfg.execution_mode.upper()} ({desk.cfg.broker}) | Source: {source_label} | Macro Blackout: {blackout}")
        print(
            f"[Pair] {cfg.primary_symbol}={ccy_sym}{btc_mid:.2f} | "
            f"{cfg.secondary_symbol}={ccy_sym}{eth_mid:.2f} | "
            f"ETH/BTC={ratio:.6f} ({ratio_bps:+.1f} bps, {regime})"
        )
        print(
            f"[Desk] Equity: {ccy_sym}{desk.risk.equity():.2f} (Cash: {ccy_sym}{desk.broker.balance():.2f}, "
            f"Fees: {ccy_sym}{fees_paid:.4f}) | Trades Today: {desk.risk.trades_today}/{cfg.max_trades_per_day}"
        )
        print(f"[Desk] Positions: {desk.broker.positions()} | Orders This Tick: {len(orders)} (Book Fills: {filled_btc + filled_eth})")

        btc_ref_price = btc_state.mid_price
        eth_ref_price = eth_state.mid_price
        time.sleep(3)

    desk.close()
    print("[Desk] Exit complete.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
