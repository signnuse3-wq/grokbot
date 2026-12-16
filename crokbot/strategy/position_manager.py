"""Position & bracket manager (replaces the old House zero-flattening churn).

Lifecycle for every directional trade:
1. Submit a post-only MAKER limit entry at the current touch (bid for buy, ask
   for sell) with a strict TTL (``entry_ttl_seconds``).
   - If ``force_exit`` fires while pending (trend breakdown / critical news),
     cancel the resting order immediately.
   - When TTL elapses on a ``breakout`` setup with ``chase_breakout_on_ttl=True``
     and price held above the breakout without running past ``max_chase_slip_atr``,
     convert cleanly to a continuation market entry so runaway breakouts are not
     lost to passive-limit adverse selection; pullbacks always cancel on TTL.
2. Once filled, arm a full bracket anchored to actual fill price:
   - Protective STOP-LOSS at ``entry -/+ stop_distance`` (executed via market
     order when crossed so stops are guaranteed out).
   - Resting post-only MAKER TAKE-PROFIT limit order at ``entry +/- target_distance``
     so winners pay maker fees instead of taker fees.
   - CHANDELIER TRAILING STOP & BREAKEVEN RATCHET locking in gains cleanly.
   - SMART TIME STOP: flattens stagnant underwater positions after ``time_stop_bars``
     while letting risk-free trailing/breakeven winners ride.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

from ..config import Config
from ..execution.broker import Broker, Order
from ..risk.engine import RiskEngine, gate_and_place
from .trend import Signal


@dataclass
class PendingEntry:
    order: Order
    signal: Signal
    created_ts: float
    ttl_seconds: float
    bar_granularity: int


@dataclass
class BracketPosition:
    symbol: str
    side: str               # "buy" (long) | "sell" (short)
    qty: float
    entry_price: float
    stop_price: float
    target_price: float
    initial_risk: float
    opened_ts: float
    entry_bar_ts: int
    bar_granularity: int
    breakeven_armed: bool = False
    tp_order: Optional[Order] = None
    entry_fee: float = 0.0
    peak_favorable_price: float = 0.0


class PositionManager:
    """Owns open trend positions and their protective stops / targets / time stops."""

    def __init__(self, cfg: Config, broker: Broker, risk: RiskEngine):
        self.cfg = cfg
        self.broker = broker
        self.risk = risk
        self._pending: Dict[str, PendingEntry] = {}
        self._active: Dict[str, BracketPosition] = {}
        self.closed_trades: List[Dict[str, object]] = []

    def pending_entry(self, symbol: str) -> Optional[PendingEntry]:
        return self._pending.get(symbol)

    def active_position(self, symbol: str) -> Optional[BracketPosition]:
        return self._active.get(symbol)

    def has_open_or_pending(self, symbol: str) -> bool:
        return symbol in self._pending or symbol in self._active

    def open_or_pending_side(self, symbol: str) -> Optional[str]:
        if symbol in self._active:
            return self._active[symbol].side
        if symbol in self._pending:
            return self._pending[symbol].signal.side
        return None

    def submit_entry(
        self,
        signal: Signal,
        qty: float,
        bid: float,
        ask: float,
        now_ts: float,
        bar_granularity: Optional[int] = None,
    ) -> Optional[Order]:
        if qty <= 0 or self.has_open_or_pending(signal.symbol):
            return None
        gran = bar_granularity or self.cfg.signal_granularity
        limit_px = bid if signal.side == "buy" else ask
        mid = (bid + ask) / 2.0
        if hasattr(self.broker, "set_market"):
            self.broker.set_market(signal.symbol, mid)
        cur_pos = self.broker.positions().get(signal.symbol, 0.0)
        order = Order(
            symbol=signal.symbol,
            side=signal.side,
            qty=qty,
            price=limit_px,
            order_type="limit",
            post_only=True,
            reason=signal.reason,
            bot_name="trend_entry",
        )
        placed = gate_and_place(
            self.risk, self.broker, order,
            ref=mid, bid=bid, ask=ask, position=cur_pos, now=now_ts,
        )
        if placed.status == "new":
            self._pending[signal.symbol] = PendingEntry(
                order=placed,
                signal=signal,
                created_ts=now_ts,
                ttl_seconds=self.cfg.entry_ttl_seconds,
                bar_granularity=gran,
            )
        elif placed.status == "filled":
            self._promote_filled_entry(
                PendingEntry(order=placed, signal=signal, created_ts=now_ts,
                             ttl_seconds=self.cfg.entry_ttl_seconds, bar_granularity=gran),
                bid=bid, ask=ask, now_ts=now_ts,
            )
        return placed

    def _latest_fill_for(self, order_id: str) -> Dict[str, object]:
        fills = getattr(self.broker, "fills", None) or []
        for f in reversed(fills):
            if f.get("order_id") == order_id:
                return f
        return {}

    def _promote_filled_entry(
        self, pending: PendingEntry, bid: float, ask: float, now_ts: float
    ) -> Dict[str, object]:
        sig = pending.signal
        fill = self._latest_fill_for(pending.order.order_id)
        default_px = pending.order.price if pending.order.price > 0 else (ask if sig.side == "buy" else bid)
        entry_px = float(fill.get("price", default_px))
        fee_bps = self.cfg.maker_fee_bps if pending.order.post_only else self.cfg.taker_fee_bps
        entry_fee = float(fill.get("fee", entry_px * pending.order.qty * fee_bps / 10_000.0))
        if sig.side == "buy":
            stop_px = entry_px - sig.stop_distance
            target_px = entry_px + sig.target_distance
            exit_side = "sell"
        else:
            stop_px = entry_px + sig.stop_distance
            target_px = entry_px - sig.target_distance
            exit_side = "buy"

        self.risk.record_entry(now=now_ts)

        mid = (bid + ask) / 2.0
        cur_pos = self.broker.positions().get(sig.symbol, 0.0)
        tp_order = Order(
            symbol=sig.symbol,
            side=exit_side,
            qty=pending.order.qty,
            price=round(target_px, 8),
            order_type="limit",
            post_only=True,
            reason="bracket take_profit",
            bot_name="position_manager",
        )
        tp_placed = gate_and_place(
            self.risk, self.broker, tp_order,
            ref=mid, bid=bid, ask=ask, position=cur_pos, now=now_ts,
        )
        pos = BracketPosition(
            symbol=sig.symbol,
            side=sig.side,
            qty=pending.order.qty,
            entry_price=entry_px,
            stop_price=stop_px,
            target_price=target_px,
            initial_risk=sig.stop_distance,
            opened_ts=now_ts,
            entry_bar_ts=sig.bar_ts,
            bar_granularity=pending.bar_granularity,
            tp_order=tp_placed if tp_placed.status in ("new", "filled") else None,
            entry_fee=entry_fee,
            peak_favorable_price=entry_px,
        )
        self._active[sig.symbol] = pos
        return {
            "event": "entry_filled",
            "symbol": sig.symbol,
            "side": sig.side,
            "qty": pos.qty,
            "entry_price": entry_px,
            "stop_price": stop_px,
            "target_price": target_px,
        }

    def _record_close(
        self, pos: BracketPosition, exit_price: float, exit_fee: float, event_name: str, now_ts: float
    ) -> Dict[str, object]:
        gross = (exit_price - pos.entry_price) * pos.qty if pos.side == "buy" else (pos.entry_price - exit_price) * pos.qty
        net_pnl = round(gross - pos.entry_fee - exit_fee, 6)
        self.risk.record_trade_outcome(net_pnl, now=now_ts)
        self._active.pop(pos.symbol, None)
        rec: Dict[str, object] = {
            "event": event_name,
            "symbol": pos.symbol,
            "side": pos.side,
            "qty": pos.qty,
            "entry_price": pos.entry_price,
            "exit_price": exit_price,
            "pnl": net_pnl,
            "fees": round(pos.entry_fee + exit_fee, 6),
            "opened_ts": pos.opened_ts,
            "closed_ts": now_ts,
        }
        self.closed_trades.append(rec)
        return rec

    def _flatten_market(
        self, pos: BracketPosition, bid: float, ask: float, event_name: str, now_ts: float
    ) -> Optional[Dict[str, object]]:
        if pos.tp_order is not None and pos.tp_order.status == "new":
            self.broker.cancel(pos.tp_order.order_id)
        exit_side = "sell" if pos.side == "buy" else "buy"
        cur_pos = self.broker.positions().get(pos.symbol, 0.0)
        if abs(cur_pos) <= 1e-12:
            self._active.pop(pos.symbol, None)
            return None
        exit_qty = min(pos.qty, abs(cur_pos))
        mkt = Order(
            symbol=pos.symbol,
            side=exit_side,
            qty=exit_qty,
            price=0.0,
            order_type="market",
            reason=f"bracket {event_name}",
            bot_name="position_manager",
        )
        mid = (bid + ask) / 2.0
        placed = gate_and_place(
            self.risk, self.broker, mkt,
            ref=mid, bid=bid, ask=ask, position=cur_pos, now=now_ts,
        )
        if placed.status != "filled":
            return None
        fill = self._latest_fill_for(placed.order_id)
        exit_px = float(fill.get("price", bid if exit_side == "sell" else ask))
        exit_fee = float(fill.get("fee", exit_px * exit_qty * self.cfg.taker_fee_bps / 10_000.0))
        return self._record_close(pos, exit_px, exit_fee, event_name, now_ts)

    def _can_chase_breakout(self, pending: PendingEntry, bid: float, ask: float) -> bool:
        if not self.cfg.chase_breakout_on_ttl or pending.signal.setup != "breakout":
            return False
        max_slip = self.cfg.max_chase_slip_atr * max(pending.signal.atr, 1e-9)
        lim = pending.order.price
        if pending.signal.side == "buy":
            return lim <= ask <= lim + max_slip
        return lim - max_slip <= bid <= lim

    def step_symbol(
        self,
        symbol: str,
        bid: float,
        ask: float,
        now_ts: float,
        bar_low: Optional[float] = None,
        bar_high: Optional[float] = None,
        force_exit: bool = False,
        force_reason: str = "signal_exit",
    ) -> List[Dict[str, object]]:
        events: List[Dict[str, object]] = []
        if hasattr(self.broker, "set_market"):
            self.broker.set_market(symbol, (bid + ask) / 2.0)

        # 1. Manage pending maker entry (reconciling live broker status first)
        pending = self._pending.get(symbol)
        if pending is not None:
            if pending.order.status == "new" and hasattr(self.broker, "sync_order"):
                self.broker.sync_order(pending.order)
            st = pending.order.status
            if st == "filled":
                self._pending.pop(symbol, None)
                events.append(self._promote_filled_entry(pending, bid=bid, ask=ask, now_ts=now_ts))
            elif st in ("cancelled", "rejected"):
                self._pending.pop(symbol, None)
            elif force_exit:
                self.broker.cancel(pending.order.order_id)
                self._pending.pop(symbol, None)
                events.append({
                    "event": "entry_cancelled",
                    "symbol": symbol,
                    "order_id": pending.order.order_id,
                    "reason": force_reason,
                })
            elif now_ts - pending.created_ts >= pending.ttl_seconds:
                self.broker.cancel(pending.order.order_id)
                self._pending.pop(symbol, None)
                if self._can_chase_breakout(pending, bid=bid, ask=ask):
                    mid = (bid + ask) / 2.0
                    cur_pos = self.broker.positions().get(symbol, 0.0)
                    chase_ord = Order(
                        symbol=symbol,
                        side=pending.signal.side,
                        qty=pending.order.qty,
                        price=0.0,
                        order_type="market",
                        post_only=False,
                        reason=f"{pending.signal.reason} (ttl breakout continuation)",
                        bot_name="trend_entry",
                    )
                    placed = gate_and_place(
                        self.risk, self.broker, chase_ord,
                        ref=mid, bid=bid, ask=ask, position=cur_pos, now=now_ts,
                    )
                    if placed.status == "filled":
                        chased_pending = PendingEntry(
                            order=placed,
                            signal=pending.signal,
                            created_ts=now_ts,
                            ttl_seconds=pending.ttl_seconds,
                            bar_granularity=pending.bar_granularity,
                        )
                        events.append(self._promote_filled_entry(chased_pending, bid=bid, ask=ask, now_ts=now_ts))
                    else:
                        events.append({
                            "event": "entry_expired",
                            "symbol": symbol,
                            "order_id": pending.order.order_id,
                        })
                else:
                    events.append({
                        "event": "entry_expired",
                        "symbol": symbol,
                        "order_id": pending.order.order_id,
                    })

        # 2. Manage active bracket position
        pos = self._active.get(symbol)
        if pos is None:
            return events

        # 2a. Resting maker TP already filled? (sync live status first)
        if pos.tp_order is not None and pos.tp_order.status == "new" and hasattr(self.broker, "sync_order"):
            self.broker.sync_order(pos.tp_order)
        if pos.tp_order is not None and pos.tp_order.status == "filled":
            fill = self._latest_fill_for(pos.tp_order.order_id)
            exit_px = float(fill.get("price", pos.tp_order.price))
            exit_fee = float(fill.get("fee", exit_px * pos.qty * self.cfg.maker_fee_bps / 10_000.0))
            events.append(self._record_close(pos, exit_px, exit_fee, "take_profit", now_ts))
            return events

        # 2b. Pessimistic stop-loss check BEFORE intrabar target or breakeven lift
        adverse = (bar_low if bar_low is not None else bid) if pos.side == "buy" else (bar_high if bar_high is not None else ask)
        stop_hit = (pos.side == "buy" and adverse <= pos.stop_price) or (pos.side == "sell" and adverse >= pos.stop_price)
        if stop_hit:
            closed = self._flatten_market(pos, bid=bid, ask=ask, event_name="stop_loss", now_ts=now_ts)
            if closed:
                events.append(closed)
            return events

        # 2c. Fallback target check if no resting TP order was active
        favorable = (bar_high if bar_high is not None else bid) if pos.side == "buy" else (bar_low if bar_low is not None else ask)
        if pos.tp_order is None:
            tp_hit = (pos.side == "buy" and favorable >= pos.target_price) or (pos.side == "sell" and favorable <= pos.target_price)
            if tp_hit:
                closed = self._flatten_market(pos, bid=bid, ask=ask, event_name="take_profit", now_ts=now_ts)
                if closed:
                    events.append(closed)
                return events

        # 2d. Breakeven ratchet (+breakeven_at_r * R) & Chandelier trailing stop (+trail_start_r * R)
        if pos.initial_risk > 0:
            if pos.side == "buy":
                pos.peak_favorable_price = max(pos.peak_favorable_price or pos.entry_price, favorable)
                fav_move = pos.peak_favorable_price - pos.entry_price
            else:
                pos.peak_favorable_price = min(pos.peak_favorable_price or pos.entry_price, favorable)
                fav_move = pos.entry_price - pos.peak_favorable_price

            if not pos.breakeven_armed and fav_move >= self.cfg.breakeven_at_r * pos.initial_risk:
                fee_buf = pos.entry_price * (self.cfg.round_trip_cost_bps() / 10_000.0)
                if pos.side == "buy":
                    pos.stop_price = max(pos.stop_price, round(pos.entry_price + fee_buf, 8))
                else:
                    pos.stop_price = min(pos.stop_price, round(pos.entry_price - fee_buf, 8))
                pos.breakeven_armed = True
                events.append({
                    "event": "breakeven_armed",
                    "symbol": symbol,
                    "new_stop_price": pos.stop_price,
                })

            if self.cfg.trail_start_r > 0 and self.cfg.trail_distance_r > 0 and fav_move >= self.cfg.trail_start_r * pos.initial_risk:
                trail_dist = self.cfg.trail_distance_r * pos.initial_risk
                if pos.side == "buy":
                    candidate_stop = round(pos.peak_favorable_price - trail_dist, 8)
                    if candidate_stop > pos.stop_price + 1e-8:
                        pos.stop_price = candidate_stop
                        events.append({
                            "event": "trailing_stop_updated",
                            "symbol": symbol,
                            "new_stop_price": pos.stop_price,
                        })
                else:
                    candidate_stop = round(pos.peak_favorable_price + trail_dist, 8)
                    if candidate_stop < pos.stop_price - 1e-8:
                        pos.stop_price = candidate_stop
                        events.append({
                            "event": "trailing_stop_updated",
                            "symbol": symbol,
                            "new_stop_price": pos.stop_price,
                        })

        # 2e. Smart time stop (only exits stagnant/underwater positions; lets risk-free runners ride)
        max_age = self.cfg.time_stop_bars * pos.bar_granularity
        if now_ts - pos.opened_ts >= max_age:
            mark_px = bid if pos.side == "buy" else ask
            cur_move = (mark_px - pos.entry_price) if pos.side == "buy" else (pos.entry_price - mark_px)
            fee_hurdle_px = pos.entry_price * (2.0 * self.cfg.round_trip_cost_bps() / 10_000.0)
            if not pos.breakeven_armed and cur_move < fee_hurdle_px:
                closed = self._flatten_market(pos, bid=bid, ask=ask, event_name="time_stop", now_ts=now_ts)
                if closed:
                    events.append(closed)
                return events

        if force_exit:
            closed = self._flatten_market(pos, bid=bid, ask=ask, event_name=force_reason, now_ts=now_ts)
            if closed:
                events.append(closed)
            return events

        return events

    def to_state_dict(self) -> Dict[str, object]:
        return {
            "active": {
                sym: {
                    "symbol": p.symbol,
                    "side": p.side,
                    "qty": p.qty,
                    "entry_price": p.entry_price,
                    "stop_price": p.stop_price,
                    "target_price": p.target_price,
                    "initial_risk": p.initial_risk,
                    "opened_ts": p.opened_ts,
                    "entry_bar_ts": p.entry_bar_ts,
                    "bar_granularity": p.bar_granularity,
                    "breakeven_armed": p.breakeven_armed,
                    "tp_order_id": p.tp_order.order_id if p.tp_order else "",
                    "entry_fee": p.entry_fee,
                    "peak_favorable_price": p.peak_favorable_price or p.entry_price,
                }
                for sym, p in self._active.items()
            },
            "pending": {
                sym: {
                    "order_id": pe.order.order_id,
                    "symbol": pe.signal.symbol,
                    "side": pe.signal.side,
                    "setup": pe.signal.setup,
                    "stop_distance": pe.signal.stop_distance,
                    "target_distance": pe.signal.target_distance,
                    "atr": pe.signal.atr,
                    "target_bps": pe.signal.target_bps,
                    "bar_ts": pe.signal.bar_ts,
                    "reason": pe.signal.reason,
                    "created_ts": pe.created_ts,
                    "ttl_seconds": pe.ttl_seconds,
                    "bar_granularity": pe.bar_granularity,
                }
                for sym, pe in self._pending.items()
            },
        }

    def restore_state_dict(self, data: Dict[str, object]) -> None:
        self._active.clear()
        self._pending.clear()
        open_by_id = {o.order_id: o for o in self.broker.open_orders() if o.order_id}

        for sym, raw in (data.get("active") or {}).items():  # type: ignore[union-attr]
            tp_id = str(raw.get("tp_order_id") or "")
            tp_ord = open_by_id.get(tp_id)
            ep = float(raw["entry_price"])
            self._active[str(sym)] = BracketPosition(
                symbol=str(raw["symbol"]),
                side=str(raw["side"]),
                qty=float(raw["qty"]),
                entry_price=ep,
                stop_price=float(raw["stop_price"]),
                target_price=float(raw["target_price"]),
                initial_risk=float(raw.get("initial_risk", abs(ep - float(raw["stop_price"])))),
                opened_ts=float(raw.get("opened_ts", 0.0)),
                entry_bar_ts=int(raw.get("entry_bar_ts", 0)),
                bar_granularity=int(raw.get("bar_granularity", self.cfg.signal_granularity)),
                breakeven_armed=bool(raw.get("breakeven_armed", False)),
                tp_order=tp_ord,
                entry_fee=float(raw.get("entry_fee", 0.0)),
                peak_favorable_price=float(raw.get("peak_favorable_price", ep)),
            )

        for sym, raw in (data.get("pending") or {}).items():  # type: ignore[union-attr]
            oid = str(raw.get("order_id") or "")
            ord_obj = open_by_id.get(oid)
            if ord_obj is None:
                continue
            sig = Signal(
                symbol=str(raw["symbol"]),
                side=str(raw["side"]),
                setup=str(raw.get("setup", "pullback")),
                stop_distance=float(raw["stop_distance"]),
                target_distance=float(raw["target_distance"]),
                atr=float(raw.get("atr", 0.0)),
                target_bps=float(raw.get("target_bps", 0.0)),
                bar_ts=int(raw.get("bar_ts", 0)),
                reason=str(raw.get("reason", "")),
            )
            self._pending[str(sym)] = PendingEntry(
                order=ord_obj,
                signal=sig,
                created_ts=float(raw.get("created_ts", 0.0)),
                ttl_seconds=float(raw.get("ttl_seconds", self.cfg.entry_ttl_seconds)),
                bar_granularity=int(raw.get("bar_granularity", self.cfg.signal_granularity)),
            )
