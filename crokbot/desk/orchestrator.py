"""The desk — the "Grok Bot" orchestrator.

Schedules enabled seats, runs the deterministic multi-timeframe trend + bracket
workflow (`PositionManager`), enriches state with rolling ETH/BTC relative
strength and slow-cadence external context (macro calendar blackouts, decayed
news, perp funding, Fear & Greed), and funnels every order through `RiskEngine`.
"""
from __future__ import annotations

import json
import logging
from logging.handlers import RotatingFileHandler
import os
import time
from datetime import datetime, timezone
from typing import Callable, Dict, List, Optional, Sequence

from ..config import Config
from ..execution.broker import Broker, Intent, Order
from ..execution.factory import build_broker
from ..market.candles import Candle, CoinbaseCandleFeed, closed_only
from ..market.external_context import ExternalContextProvider
from ..math.ta import compute_trend_features, pair_signal_from_candles
from ..risk.engine import RiskEngine, gate_and_place
from ..state import ComputedState, Inventory
from ..strategy.position_manager import PositionManager
from ..strategy.trend import evaluate, position_size, size_multiplier
from .bots import Bot, DirectionalBot, HouseBot, MarketMakerBot
from .trust import next_cap

try:
    from ..dashboard.store import TradeRecord, TradeStore
except ImportError:
    TradeStore = None  # type: ignore
    TradeRecord = None  # type: ignore


def _default_bots(cfg: Config) -> List[Bot]:
    seats: List[Bot] = []
    if cfg.enable_market_maker:
        seats.append(MarketMakerBot(cfg))
    if cfg.enable_house_farm:
        seats.append(HouseBot(cfg))
    if cfg.enable_llm_directional:
        seats.append(DirectionalBot(cfg))
    return seats


class Desk:
    def __init__(
        self,
        cfg: Config,
        broker: Broker,
        bots: Optional[List[Bot]] = None,
        trade_store: Optional[TradeStore] = None,
        event_callback: Optional[Callable[[Dict], None]] = None,
        context_provider: Optional[ExternalContextProvider] = None,
        candle_feed: Optional[CoinbaseCandleFeed] = None,
        restore_state: bool = False,
    ):
        self.cfg = cfg
        self.broker = broker
        self.bots: List[Bot] = list(bots) if bots is not None else _default_bots(cfg)
        self.risk = RiskEngine(cfg, broker)
        self.risk.notional_cap = next_cap(cfg.max_position_notional, cfg.trust_stage)
        self.position_manager = PositionManager(cfg, broker, self.risk)
        self.inventory = Inventory()
        self.trade_store = trade_store
        self.event_callback = event_callback
        self.context_provider = context_provider
        self.candle_feed = candle_feed
        self._last_signal_bar: Dict[str, int] = {}
        self._reject_seq = 0
        os.makedirs(os.path.dirname(os.path.abspath(cfg.events_path)), exist_ok=True)
        self._event_handler = RotatingFileHandler(
            cfg.events_path,
            maxBytes=5_000_000,
            backupCount=3,
            encoding="utf-8",
        )
        self._event_handler.setFormatter(logging.Formatter("%(message)s"))
        self._event_logger = logging.getLogger(f"crokbot.events.{id(self)}")
        self._event_logger.setLevel(logging.INFO)
        self._event_logger.propagate = False
        self._event_logger.handlers = [self._event_handler]
        if hasattr(self.broker, "add_fill_listener"):
            self.broker.add_fill_listener(self._on_broker_fill)
        self._auto_persist = restore_state
        if restore_state:
            self.load_state()

    def _on_broker_fill(self, order: Order, fill_record: Dict) -> None:
        bot_name = getattr(order, "bot_name", "") or "market_maker"
        # Market orders submitted via Desk.apply() are logged synchronously there;
        # PositionManager market stops/exits and all resting limit fills log here.
        if order.order_type == "market" and bot_name not in ("trend_entry", "position_manager"):
            return
        ts = str(fill_record.get("timestamp", datetime.now(timezone.utc).isoformat()))
        self._log({
            "type": "fill",
            "order_id": order.order_id,
            "symbol": order.symbol,
            "side": order.side,
            "qty": order.qty,
            "price": fill_record.get("price", order.price),
            "notional": fill_record.get("notional", order.notional),
            "fee": fill_record.get("fee", 0.0),
            "liquidity": fill_record.get("liquidity", "maker"),
            "realized_pnl": fill_record.get("realized_pnl", 0.0),
            "bot_name": bot_name,
            "status": "filled",
            "timestamp": ts,
        })
        if self.trade_store and TradeRecord:
            self.trade_store.record(TradeRecord(
                trade_id=str(order.order_id),
                timestamp=ts,
                symbol=order.symbol,
                side=order.side,
                qty=order.qty,
                price=float(fill_record.get("price", order.price)),
                notional=float(fill_record.get("notional", order.notional)),
                order_type=order.order_type,
                bot_name=bot_name,
                status="filled",
                reason=order.reason or "order filled",
                realized_pnl=float(fill_record.get("realized_pnl", 0.0)),
            ))
        if self._auto_persist:
            self.save_state()

    def _log(self, event: Dict, persist: bool = True) -> None:
        if "timestamp" not in event:
            event["timestamp"] = datetime.now(timezone.utc).isoformat()
        if persist:
            try:
                self._event_logger.info(json.dumps(event))
            except Exception:
                pass

        if self.event_callback:
            try:
                self.event_callback(event)
            except Exception:
                pass

    def net_qty(self, symbol: str) -> float:
        return self.broker.positions().get(symbol, 0.0)

    def apply(self, intent: Intent, state: ComputedState, bot_name: str = "desk") -> List[Order]:
        """Turn one intent into orders, gate each, place on the broker."""
        placed: List[Order] = []

        if intent.action == "cancel":
            for o in self.broker.open_orders():
                if o.symbol == intent.symbol:
                    if self.broker.cancel(o.order_id):
                        placed.append(o)
                        self._log({
                            "type": "order_cancel",
                            "order_id": o.order_id,
                            "symbol": o.symbol,
                            "side": o.side,
                            "qty": o.qty,
                            "price": o.price,
                            "status": "cancelled",
                            "bot_name": bot_name,
                            "intent": intent.reason,
                        })
            return placed

        order = intent.to_order()
        if order is None:
            return placed
        order.bot_name = bot_name

        result = gate_and_place(
            self.risk, self.broker, order,
            ref=state.reference_price if state.reference_price else state.mid_price,
            bid=state.bid_price, ask=state.ask_price,
            position=self.net_qty(intent.symbol),
        )

        notional = order.qty * (order.price if order.price > 0 else state.mid_price)
        if not order.order_id:
            self._reject_seq += 1
            oid = f"gated-reject-{self._reject_seq}"
        else:
            oid = order.order_id

        event_payload = {
            "type": "order",
            "order_id": oid,
            "symbol": order.symbol,
            "side": order.side,
            "qty": order.qty,
            "price": order.price if order.price > 0 else state.mid_price,
            "notional": notional,
            "order_type": order.order_type,
            "post_only": order.post_only,
            "status": order.status,
            "reason": order.reason,
            "bot_name": bot_name,
            "intent": intent.reason,
            "realized_pnl": 0.0,
        }

        if hasattr(self.broker, "fills") and self.broker.fills:
            latest_fill = self.broker.fills[-1]
            if latest_fill.get("order_id") == order.order_id:
                event_payload["realized_pnl"] = latest_fill.get("realized_pnl", 0.0)

        self._log(event_payload)

        if self.trade_store and TradeRecord:
            trade = TradeRecord(
                trade_id=str(event_payload["order_id"]),
                timestamp=str(event_payload.get("timestamp", datetime.now(timezone.utc).isoformat())),
                symbol=order.symbol,
                side=order.side,
                qty=order.qty,
                price=float(event_payload["price"]),
                notional=float(notional),
                order_type=order.order_type,
                bot_name=bot_name,
                status=order.status,
                reason=order.reason or intent.reason,
                realized_pnl=float(event_payload["realized_pnl"]),
            )
            self.trade_store.record(trade)

        placed.append(result)
        return placed

    def _enrich_external_context(self, state: ComputedState, now_ts: Optional[float] = None) -> None:
        if self.context_provider is not None and self.cfg.enable_external_context:
            ctx = self.context_provider.get_context(now=now_ts)
            state.extra.update({
                "fear_greed_index": ctx.fear_greed_index,
                "fear_greed_label": ctx.fear_greed_label,
                "news_sentiment": ctx.news_sentiment,
                "news_impact": ctx.news_impact,
                "news_headlines": ctx.news_headlines,
                "news_event_types": ctx.news_event_types,
                "session_window": ctx.session_window,
                "crypto_24_7": ctx.crypto_24_7,
                "market_schedule": ctx.market_schedule,
                "macro_blackout": ctx.macro_blackout,
                "macro_event": ctx.macro_event,
                "perp_funding_bps": ctx.perp_funding_bps,
                "perp_crowding": ctx.perp_crowding,
            })

    def step_candles(
        self,
        symbol: str,
        state: ComputedState,
        signal_candles: Sequence[Candle],
        trend_candles: Sequence[Candle],
        now_ts: Optional[float] = None,
    ) -> List[Order]:
        """Manage active brackets on live touch and evaluate closed-bar trend setups once per bar."""
        ts = time.time() if now_ts is None else now_ts
        self.risk.maybe_roll_day(ts)
        self._enrich_external_context(state, now_ts=ts)

        feats = compute_trend_features(
            symbol=symbol,
            signal_candles=signal_candles,
            trend_candles=trend_candles,
            ema_fast_n=self.cfg.ema_fast,
            ema_slow_n=self.cfg.ema_slow,
            ema_trend_n=self.cfg.ema_trend,
            atr_n=self.cfg.atr_period,
            breakout_lookback=self.cfg.breakout_lookback,
            ema_trend_slow_n=self.cfg.ema_trend_slow,
            min_trend_slope_bps=self.cfg.min_trend_slope_bps,
        )
        dec = evaluate(feats, self.cfg, ctx=state.extra) if feats is not None else None

        active = self.position_manager.active_position(symbol)
        pending = self.position_manager.pending_entry(symbol)
        force_exit = False
        if dec is not None:
            pos_side = active.side if active is not None else (pending.signal.side if pending is not None else "")
            if pos_side:
                force_exit = (pos_side == "buy" and dec.exit_long) or (pos_side == "sell" and dec.exit_short)

        pm_events = self.position_manager.step_symbol(
            symbol=symbol,
            bid=state.bid_price,
            ask=state.ask_price,
            now_ts=ts,
            force_exit=force_exit,
            force_reason="trend_reversal",
        )
        for ev in pm_events:
            self._log({"type": "bracket_event", **ev})
        if pm_events and self._auto_persist:
            self.save_state()

        placed: List[Order] = []
        if feats is None or dec is None:
            return placed

        if self._last_signal_bar.get(symbol) == feats.bar_ts:
            return placed
        self._last_signal_bar[symbol] = feats.bar_ts

        if dec.signal is not None and not self.position_manager.has_open_or_pending(symbol):
            entry_px = state.bid_price if dec.signal.side == "buy" else state.ask_price
            mult = size_multiplier(dec.signal.side, state.extra, self.cfg)
            has_correlated = any(
                other_sym != symbol and self.position_manager.open_or_pending_side(other_sym) == dec.signal.side
                for other_sym in (set(self.position_manager._active) | set(self.position_manager._pending))
            )
            if has_correlated:
                mult *= self.cfg.correlated_position_mult
            qty, _ = position_size(
                equity=self.risk.equity(),
                cash=self.broker.balance(),
                entry_price=entry_px,
                stop_distance=dec.signal.stop_distance,
                cfg=self.cfg,
                notional_cap=self.risk.notional_cap,
                multiplier=mult,
                side=dec.signal.side,
            )
            if qty > 0:
                order = self.position_manager.submit_entry(
                    dec.signal, qty=qty, bid=state.bid_price, ask=state.ask_price,
                    now_ts=ts, bar_granularity=self.cfg.signal_granularity,
                )
                if order is not None:
                    placed.append(order)
                    self._log({
                        "type": "order",
                        "order_id": order.order_id or "gated-reject",
                        "symbol": order.symbol,
                        "side": order.side,
                        "qty": order.qty,
                        "price": order.price,
                        "notional": order.notional,
                        "order_type": order.order_type,
                        "post_only": order.post_only,
                        "status": order.status,
                        "reason": order.reason,
                        "bot_name": "trend_entry",
                    })
                    if self.trade_store and TradeRecord and order.order_id:
                        self.trade_store.record(TradeRecord(
                            trade_id=str(order.order_id),
                            timestamp=datetime.now(timezone.utc).isoformat(),
                            symbol=order.symbol,
                            side=order.side,
                            qty=order.qty,
                            price=order.price,
                            notional=order.notional,
                            order_type=order.order_type,
                            bot_name="trend_entry",
                            status=order.status,
                            reason=order.reason or dec.signal.reason,
                            realized_pnl=0.0,
                        ))
        return placed

    def tick(self, state: ComputedState) -> List[Order]:
        """Run bracket management, candle trend strategy (if enabled), and any enabled bots."""
        now_ts = time.time()
        self.risk.maybe_roll_day(now_ts)
        self._enrich_external_context(state, now_ts=now_ts)
        tick_event: Dict[str, object] = {
            "type": "tick",
            "symbol": state.symbol,
            "mid_price": state.mid_price,
            "spread_bps": state.spread_bps,
            "order_imbalance": state.order_imbalance,
            "realized_vol": state.realized_vol,
            "bid_price": state.bid_price,
            "ask_price": state.ask_price,
            "cash_balance": self.broker.balance(),
            "positions": self.broker.positions(),
        }
        if state.extra:
            for k in (
                "eth_btc_ratio",
                "eth_btc_change_bps",
                "eth_btc_regime",
                "fear_greed_index",
                "fear_greed_label",
                "news_sentiment",
                "news_impact",
                "news_headlines",
                "session_window",
                "crypto_24_7",
                "market_schedule",
                "macro_blackout",
                "macro_event",
                "perp_funding_bps",
                "perp_crowding",
            ):
                if k in state.extra:
                    tick_event[k] = state.extra[k]
        # Broadcast tick to live WebSocket listeners only; keep events.jsonl strictly for durable audit records
        self._log(tick_event, persist=False)

        all_orders: List[Order] = []

        if self.cfg.enable_trend_strategy:
            if self.candle_feed is not None:
                sig_c = closed_only(self.candle_feed.fetch(state.symbol, self.cfg.signal_granularity),
                                    self.cfg.signal_granularity, now=now_ts)
                trd_c = closed_only(self.candle_feed.fetch(state.symbol, self.cfg.trend_granularity),
                                    self.cfg.trend_granularity, now=now_ts)
                all_orders.extend(self.step_candles(state.symbol, state, sig_c, trd_c, now_ts=now_ts))
            else:
                pm_events = self.position_manager.step_symbol(
                    state.symbol, bid=state.bid_price, ask=state.ask_price, now_ts=now_ts,
                )
                for ev in pm_events:
                    self._log({"type": "bracket_event", **ev})

        for bot in self.bots:
            if not getattr(bot, "enabled", True):
                continue
            bot_name = getattr(bot, "name", "bot")
            intents = bot.step(state, net_qty=self.net_qty(state.symbol), target_qty=0.0)
            if any(i.action == "quote" for i in intents):
                for existing in list(self.broker.open_orders()):
                    if existing.symbol == state.symbol and getattr(existing, "bot_name", "") == bot_name:
                        if self.broker.cancel(existing.order_id):
                            if self.trade_store and TradeRecord and existing.order_id in self.trade_store._by_id:
                                prev = self.trade_store._by_id[existing.order_id]
                                prev.status = "cancelled"
                                self.trade_store.record(prev)
            for intent in intents:
                all_orders.extend(self.apply(intent, state, bot_name=bot_name))
        return all_orders

    def tick_pair(self, btc_state: ComputedState, eth_state: ComputedState) -> List[Order]:
        """Tick BTC and ETH markets together with multi-bar ETH/BTC signal + external context."""
        from ..math.indicators import compute_pair_signal

        now_ts = time.time()
        pair_sig: Optional[Dict[str, object]] = None
        btc_macro_ctx: Dict[str, object] = {}
        if self.candle_feed is not None:
            btc_sig = closed_only(self.candle_feed.fetch(btc_state.symbol, self.cfg.signal_granularity),
                                  self.cfg.signal_granularity, now=now_ts)
            eth_sig = closed_only(self.candle_feed.fetch(eth_state.symbol, self.cfg.signal_granularity),
                                  self.cfg.signal_granularity, now=now_ts)
            btc_trd = closed_only(self.candle_feed.fetch(btc_state.symbol, self.cfg.trend_granularity),
                                  self.cfg.trend_granularity, now=now_ts)
            if len(btc_sig) >= 2 and len(eth_sig) >= 2:
                pair_sig = pair_signal_from_candles(
                    eth=eth_sig,
                    btc=btc_sig,
                    window_bars=self.cfg.eth_btc_window_bars,
                    drop_threshold_bps=self.cfg.eth_btc_drop_threshold_bps,
                    rise_threshold_bps=self.cfg.eth_btc_rise_threshold_bps,
                )
            btc_feats = compute_trend_features(
                symbol=btc_state.symbol,
                signal_candles=btc_sig,
                trend_candles=btc_trd,
                ema_fast_n=self.cfg.ema_fast,
                ema_slow_n=self.cfg.ema_slow,
                ema_trend_n=self.cfg.ema_trend,
                atr_n=self.cfg.atr_period,
                breakout_lookback=self.cfg.breakout_lookback,
                ema_trend_slow_n=self.cfg.ema_trend_slow,
                min_trend_slope_bps=self.cfg.min_trend_slope_bps,
            )
            if btc_feats is not None:
                btc_macro_ctx = {
                    "btc_trend_dir": btc_feats.trend_dir,
                    "btc_trend_slope_bps": btc_feats.trend_slope_bps,
                }

        if pair_sig is None:
            pair_sig = compute_pair_signal(
                eth_prices=[eth_state.reference_price or eth_state.mid_price, eth_state.mid_price],
                btc_prices=[btc_state.reference_price or btc_state.mid_price, btc_state.mid_price],
                drop_threshold_bps=self.cfg.eth_btc_drop_threshold_bps,
                rise_threshold_bps=self.cfg.eth_btc_rise_threshold_bps,
            )

        btc_state.extra.update(pair_sig)
        eth_state.extra.update(pair_sig)
        eth_state.extra.update(btc_macro_ctx)

        orders: List[Order] = []
        orders.extend(self.tick(btc_state))
        orders.extend(self.tick(eth_state))
        return orders

    def kill(self) -> None:
        self.risk.kill()
        self.broker.cancel_all()
        self._log({
            "type": "kill_switch",
            "status": "engaged",
            "message": "Emergency kill switch engaged: all orders cancelled.",
        })

    def switch_execution_mode(
        self,
        mode: str,
        broker: Optional[str] = None,
        etoro_env: Optional[str] = None,
    ) -> Dict[str, object]:
        """Safely hot-swap the desk between 'paper', 'demo' (eToro Demo), and 'live' execution."""
        target = mode.strip().lower()
        target_etoro_env = (
            "demo"
            if target == "demo"
            else ((etoro_env or "real").strip().lower() if target == "live" else self.cfg.etoro_env)
        )
        cur_etoro_env = getattr(self.broker, "env", None)
        already_matching = (
            target == self.cfg.execution_mode
            and (broker is None or broker.strip().lower() == self.cfg.broker)
            and (
                (target == "paper" and self.cfg.broker == "paper")
                or (target == "demo" and self.cfg.broker == "etoro" and cur_etoro_env == "demo")
                or (
                    target == "live"
                    and (
                        self.cfg.broker == "coinbase"
                        or (self.cfg.broker == "etoro" and cur_etoro_env == target_etoro_env)
                    )
                )
            )
        )
        if already_matching:
            return {
                "execution_mode": self.cfg.execution_mode,
                "broker": self.cfg.broker,
                "etoro_env": cur_etoro_env or self.cfg.etoro_env,
                "trust_stage": self.cfg.trust_stage,
                "notional_cap": self.risk.notional_cap,
            }

        # Build & validate credentials BEFORE modifying active desk state
        new_broker, broker_name = build_broker(
            self.cfg,
            mode_override=target,
            broker_override=broker,
            etoro_env_override=etoro_env,
        )

        try:
            self.broker.cancel_all()
        except Exception:
            pass

        self.broker = new_broker
        self.cfg.execution_mode = target
        self.cfg.broker = broker_name
        if hasattr(new_broker, "env"):
            self.cfg.etoro_env = str(getattr(new_broker, "env"))
        if target == "live" and self.cfg.trust_stage == "paper":
            self.cfg.trust_stage = "small"
        elif target in ("paper", "demo"):
            self.cfg.trust_stage = "paper"

        self.risk.broker = new_broker
        self.risk.notional_cap = next_cap(self.cfg.max_position_notional, self.cfg.trust_stage)
        self.position_manager = PositionManager(self.cfg, new_broker, self.risk)
        if hasattr(new_broker, "add_fill_listener"):
            new_broker.add_fill_listener(self._on_broker_fill)

        payload: Dict[str, object] = {
            "execution_mode": self.cfg.execution_mode,
            "broker": self.cfg.broker,
            "etoro_env": getattr(new_broker, "env", self.cfg.etoro_env),
            "trust_stage": self.cfg.trust_stage,
            "notional_cap": self.risk.notional_cap,
        }
        self._log({"type": "mode_switch", **payload})
        return payload

    def close_position(
        self,
        symbol: str,
        qty: Optional[float] = None,
        position_id: Optional[str] = None,
        reason: str = "manual_close",
    ) -> Dict[str, object]:
        """Close an open position (partial or full) on the active broker and clean up brackets."""
        sym = (symbol or "").strip()
        if not sym and not position_id:
            return {"status": "error", "reason": "symbol or position_id is required"}

        # Cancel any resting pending entry or TP order tracked by PositionManager
        if sym:
            pending = self.position_manager._pending.pop(sym, None)
            if pending is not None and pending.order.order_id:
                try:
                    self.broker.cancel(pending.order.order_id)
                except Exception:
                    pass
            active_bp = self.position_manager._active.get(sym)
            if active_bp is not None and active_bp.tp_order is not None and active_bp.tp_order.status == "new":
                try:
                    self.broker.cancel(active_bp.tp_order.order_id)
                except Exception:
                    pass

        # Native broker close path (e.g. EToroBroker market-close-orders/positions/{id})
        if hasattr(self.broker, "close_symbol"):
            res = self.broker.close_symbol(sym, qty=qty, position_id=position_id)  # type: ignore[attr-defined]
            ok = bool(res.get("success"))
            if ok and sym:
                rem = self.broker.positions().get(sym, 0.0)
                if abs(rem) <= 1e-12:
                    self.position_manager._active.pop(sym, None)
            ev = {"type": "position_closed", "symbol": sym, "reason": reason, **res}
            self._log(ev)
            if ok and self._auto_persist:
                self.save_state()
            return {"status": "ok" if ok else "error", **res}

        # Standard spot/paper close path via risk-reducing market order
        cur_pos = self.broker.positions().get(sym, 0.0)
        if abs(cur_pos) <= 1e-12:
            self.position_manager._active.pop(sym, None)
            return {"status": "noop", "symbol": sym, "reason": f"No open position for {sym}"}

        close_side = "sell" if cur_pos > 0 else "buy"
        close_qty = min(abs(cur_pos), float(qty)) if (qty is not None and float(qty) > 0) else abs(cur_pos)
        market_prices = getattr(self.broker, "market_prices", {}) or {}
        ref_px = float(market_prices.get(sym, getattr(self.broker, "current_price", 0.0) or 0.0))

        order = Order(
            symbol=sym,
            side=close_side,
            qty=close_qty,
            price=0.0,
            order_type="market",
            reason=reason,
            bot_name="manual_close",
        )
        placed = gate_and_place(
            self.risk,
            self.broker,
            order,
            ref=ref_px if ref_px > 0 else None,
            position=cur_pos,
        )
        ok = placed.status == "filled"
        if ok:
            rem = self.broker.positions().get(sym, 0.0)
            if abs(rem) <= 1e-12:
                self.position_manager._active.pop(sym, None)
            if self.trade_store is not None and not hasattr(self.broker, "add_fill_listener"):
                self.trade_store.record_order(placed, bot_name="manual_close")

        payload: Dict[str, object] = {
            "status": "ok" if ok else "error",
            "symbol": sym,
            "side": close_side,
            "closed_qty": close_qty if ok else 0.0,
            "order_id": placed.order_id,
            "order_status": placed.status,
            "reason": placed.reason,
        }
        self._log({"type": "position_closed", **payload})
        if ok and self._auto_persist:
            self.save_state()
        return payload

    def close_all_positions(self, reason: str = "manual_close_all") -> Dict[str, object]:
        """Cancel resting orders and flatten all open positions across the desk."""
        try:
            self.broker.cancel_all()
        except Exception:
            pass
        self.position_manager._pending.clear()

        if hasattr(self.broker, "close_all_positions"):
            res = self.broker.close_all_positions()  # type: ignore[attr-defined]
            if res.get("success"):
                self.position_manager._active.clear()
            payload = {"status": "ok" if res.get("success") else "error", "reason": reason, **res}
            self._log({"type": "positions_closed_all", **payload})
            if res.get("success") and self._auto_persist:
                self.save_state()
            return payload

        pos_map = dict(self.broker.positions())
        results: List[Dict[str, object]] = []
        closed_count = 0
        failed_count = 0
        for sym, qty in pos_map.items():
            if abs(qty) <= 1e-12:
                continue
            r = self.close_position(sym, reason=reason)
            results.append(r)
            if r.get("status") == "ok":
                closed_count += 1
            elif r.get("status") == "error":
                failed_count += 1

        payload = {
            "status": "ok" if failed_count == 0 else "error",
            "closed_count": closed_count,
            "failed_count": failed_count,
            "results": results,
            "reason": reason,
        }
        self._log({"type": "positions_closed_all", **payload})
        if failed_count == 0 and self._auto_persist:
            self.save_state()
        return payload

    def resync(self, purge_paper_trades: bool = False) -> Dict[str, object]:
        """Resync live broker balance/positions/orders, optionally purging paper trade history."""
        removed = 0
        if purge_paper_trades and self.trade_store is not None and hasattr(self.trade_store, "purge_paper_trades"):
            removed = int(self.trade_store.purge_paper_trades(events_path=self.cfg.events_path))

        detailed = (
            self.broker.list_positions_detailed()
            if hasattr(self.broker, "list_positions_detailed")
            else []
        )
        pos_map = self.broker.positions()
        open_orders = self.broker.open_orders()
        cash_bal = float(self.broker.balance())

        # Reconcile active bracket state against live broker positions
        for sym in list(self.position_manager._active.keys()):
            if abs(pos_map.get(sym, 0.0)) <= 1e-12:
                self.position_manager._active.pop(sym, None)

        eq = self.risk.equity()
        if eq > 0:
            self.risk.update_day_start(eq)

        if self._auto_persist:
            self.save_state()

        payload: Dict[str, object] = {
            "status": "ok",
            "execution_mode": self.cfg.execution_mode,
            "broker": self.cfg.broker,
            "etoro_env": getattr(self.broker, "env", self.cfg.etoro_env),
            "cash_balance": cash_bal,
            "positions": pos_map,
            "detailed_positions": detailed,
            "open_orders_count": len(open_orders),
            "paper_trades_removed": removed,
        }
        self._log({"type": "desk_resync", "paper_trades_removed": removed, "positions_count": len(pos_map)})
        return payload

    def save_state(self) -> None:
        """Atomically persist broker, risk, and bracket state to ``cfg.state_path``."""
        try:
            state_path = os.path.abspath(self.cfg.state_path)
            os.makedirs(os.path.dirname(state_path), exist_ok=True)
            payload: Dict[str, object] = {
                "saved_at": datetime.now(timezone.utc).isoformat(),
                "execution_mode": self.cfg.execution_mode,
                "broker_type": self.cfg.broker,
                "trust_stage": self.cfg.trust_stage,
                "last_signal_bar": dict(self._last_signal_bar),
                "risk": self.risk.to_state_dict(),
                "position_manager": self.position_manager.to_state_dict(),
            }
            if hasattr(self.broker, "to_state_dict"):
                payload["broker"] = self.broker.to_state_dict()
            tmp_path = f"{state_path}.tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
            os.replace(tmp_path, state_path)
        except Exception:
            pass

    def load_state(self) -> bool:
        """Restore broker, risk, and active brackets from ``cfg.state_path`` if present."""
        state_path = os.path.abspath(self.cfg.state_path)
        if not os.path.exists(state_path):
            return False
        try:
            with open(state_path, "r", encoding="utf-8") as f:
                payload = json.load(f)
            if "broker" in payload and hasattr(self.broker, "restore_state_dict"):
                self.broker.restore_state_dict(payload["broker"])
            if "risk" in payload:
                self.risk.restore_state_dict(payload["risk"])
            if "position_manager" in payload:
                self.position_manager.restore_state_dict(payload["position_manager"])
            if "last_signal_bar" in payload and isinstance(payload["last_signal_bar"], dict):
                self._last_signal_bar = {str(k): int(v) for k, v in payload["last_signal_bar"].items()}
            return True
        except Exception:
            return False

    def close(self) -> None:
        if self._auto_persist:
            self.save_state()
        try:
            self._event_handler.close()
            self._event_logger.handlers.clear()
        except Exception:
            pass
