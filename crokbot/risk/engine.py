"""Deterministic risk engine. Runs before EVERY order. No model gets a vote.

This is the layer that keeps the other four honest (article §5): hard-coded,
deterministic, checked first. Whatever Jev, the trend strategy, or the policy
says, these gates are the last word before an order reaches the broker.

Includes:
- UTC midnight rollover (resets daily loss baseline and daily trade counter)
- High-water-mark max drawdown gate
- Max trades per UTC day and consecutive-loss cooldown (for new entries; never
  blocks risk-reducing protective stops/exits)
- Per-order notional, portfolio exposure, open-order count, fat-finger band,
  and self-trade prevention
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Optional, Union

from ..config import Config
from ..execution.broker import Broker, Order

TimeLike = Union[datetime, float, int, None]


def _to_utc_dt(now: TimeLike = None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if isinstance(now, (int, float)):
        return datetime.fromtimestamp(float(now), tz=timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


@dataclass
class RiskDecision:
    ok: bool
    reason: str = ""


class RiskEngine:
    def __init__(self, cfg: Config, broker: Broker, now: TimeLike = None):
        self.cfg = cfg
        self.broker = broker
        self._kill = False
        dt = _to_utc_dt(now)
        self._current_day: date = dt.date()
        self._day_start_balance: float = cfg.initial_balance
        self._high_water_mark: float = cfg.initial_balance
        self._today_realized: float = 0.0
        self.trades_today: int = 0
        self.consecutive_losses: int = 0
        self._cooldown_until: Optional[datetime] = None
        # effective per-position cap; the desk scales it by trust stage
        self.notional_cap = cfg.max_position_notional

    # -- kill switch (only a human or the trust ladder flips this off) --
    def kill(self) -> None:
        self._kill = True

    @property
    def killed(self) -> bool:
        return self._kill

    def equity(self) -> float:
        eq = float(self.broker.balance())
        if hasattr(self.broker, "positions"):
            pos = self.broker.positions()
            market_prices = getattr(self.broker, "market_prices", {}) or {}
            fallback_price = getattr(self.broker, "current_price", None) or 0.0
            for sym, qty in pos.items():
                px = market_prices.get(sym, fallback_price) or 0.0
                if px > 0:
                    eq += qty * px
        if eq > self._high_water_mark:
            self._high_water_mark = eq
        return eq

    @property
    def high_water_mark(self) -> float:
        self.equity()
        return self._high_water_mark

    @property
    def drawdown_pct(self) -> float:
        eq = self.equity()
        if self._high_water_mark <= 0:
            return 0.0
        return max(0.0, (self._high_water_mark - eq) / self._high_water_mark * 100.0)

    def update_day_start(self, balance: float) -> None:
        self._day_start_balance = balance
        if balance > self._high_water_mark:
            self._high_water_mark = balance

    def maybe_roll_day(self, now: TimeLike = None) -> bool:
        """Reset daily loss baseline and trade counter when UTC date advances."""
        dt = _to_utc_dt(now)
        eq = self.equity()
        if dt.date() != self._current_day:
            self._current_day = dt.date()
            self._day_start_balance = eq
            self._today_realized = 0.0
            self.trades_today = 0
            return True
        return False

    def record_entry(self, now: TimeLike = None) -> None:
        if now is not None:
            self.maybe_roll_day(now)
        self.trades_today += 1

    def record_trade_outcome(self, pnl: float, now: TimeLike = None) -> None:
        dt = _to_utc_dt(now)
        self._today_realized += pnl
        if pnl < -1e-9:
            self.consecutive_losses += 1
            if self.consecutive_losses >= self.cfg.max_consecutive_losses:
                self._cooldown_until = dt + timedelta(minutes=self.cfg.loss_cooldown_minutes)
        elif pnl > 1e-9:
            self.consecutive_losses = 0
            self._cooldown_until = None

    def in_cooldown(self, now: TimeLike = None) -> bool:
        if self._cooldown_until is None:
            return False
        dt = _to_utc_dt(now)
        if dt < self._cooldown_until:
            return True
        self._cooldown_until = None
        self.consecutive_losses = 0
        return False

    @property
    def daily_loss_pct(self) -> float:
        if self._day_start_balance <= 0:
            return 0.0
        eq = self.equity()
        return max(0.0, (self._day_start_balance - eq) / self._day_start_balance * 100.0)

    def to_state_dict(self) -> dict:
        return {
            "killed": self._kill,
            "current_day": self._current_day.isoformat(),
            "day_start_balance": self._day_start_balance,
            "high_water_mark": self._high_water_mark,
            "today_realized": self._today_realized,
            "trades_today": self.trades_today,
            "consecutive_losses": self.consecutive_losses,
            "cooldown_until": self._cooldown_until.isoformat() if self._cooldown_until else None,
        }

    def restore_state_dict(self, data: dict) -> None:
        self._kill = bool(data.get("killed", False))
        if data.get("current_day"):
            try:
                self._current_day = date.fromisoformat(str(data["current_day"]))
            except ValueError:
                pass
        if "day_start_balance" in data:
            self._day_start_balance = float(data["day_start_balance"])
        if "high_water_mark" in data:
            self._high_water_mark = float(data["high_water_mark"])
        self._today_realized = float(data.get("today_realized", 0.0))
        self.trades_today = int(data.get("trades_today", 0))
        self.consecutive_losses = int(data.get("consecutive_losses", 0))
        cd_raw = data.get("cooldown_until")
        if cd_raw:
            try:
                dt = datetime.fromisoformat(str(cd_raw))
                self._cooldown_until = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
            except ValueError:
                self._cooldown_until = None
        else:
            self._cooldown_until = None

    def check(
        self,
        order: Order,
        reference_price: Optional[float] = None,
        best_bid: Optional[float] = None,
        best_ask: Optional[float] = None,
        position: float = 0.0,
        now: TimeLike = None,
    ) -> RiskDecision:
        """Gate a single order. Returns the first failing reason, else ok."""
        cfg = self.cfg
        if now is not None:
            self.maybe_roll_day(now)

        if self._kill:
            return RiskDecision(False, "kill switch engaged")

        if order.qty <= 0:
            return RiskDecision(False, "non-positive quantity")

        signed_delta = order.qty if order.is_buy else -order.qty
        new_sym_pos = position + signed_delta
        is_reducing = abs(position) > 1e-12 and abs(new_sym_pos) < abs(position) - 1e-12

        if not is_reducing:
            if self.daily_loss_pct >= cfg.max_daily_loss_pct:
                return RiskDecision(False, f"daily loss limit {cfg.max_daily_loss_pct}% hit")

            if self.drawdown_pct >= cfg.max_drawdown_pct:
                return RiskDecision(False, f"max drawdown {self.drawdown_pct:.1f}% >= {cfg.max_drawdown_pct}%")

            if self.in_cooldown(now):
                return RiskDecision(False, "loss cooldown active after consecutive losses")

            if self.trades_today >= cfg.max_trades_per_day:
                return RiskDecision(False, f"max trades per day ({cfg.max_trades_per_day}) reached")

        market_prices = getattr(self.broker, "market_prices", {}) or {}
        fallback_px = market_prices.get(order.symbol, getattr(self.broker, "current_price", None)) or 0.0
        eff_price = order.price if order.price > 0 else (reference_price if reference_price else fallback_px)
        eff_notional = order.qty * eff_price

        if not is_reducing and eff_notional > cfg.max_order_notional:
            return RiskDecision(False, f"order notional {eff_notional:.0f} > max {cfg.max_order_notional:.0f}")

        if not is_reducing:
            sym_projected = max(abs(new_sym_pos) * eff_price, abs(position) * eff_price + eff_notional) if (
                (position >= 0 and order.is_buy) or (position <= 0 and not order.is_buy)
            ) else abs(new_sym_pos) * eff_price

            pos_map = self.broker.positions() if hasattr(self.broker, "positions") else {}
            other_gross = 0.0
            for sym, q in pos_map.items():
                if sym == order.symbol:
                    continue
                px = market_prices.get(sym, fallback_px) or 0.0
                other_gross += abs(q) * px

            pending_open_notional = 0.0
            for oo in self.broker.open_orders():
                if oo.qty <= 0:
                    continue
                oo_pos = pos_map.get(oo.symbol, 0.0)
                oo_delta = oo.qty if oo.is_buy else -oo.qty
                oo_reducing = abs(oo_pos) > 1e-12 and abs(oo_pos + oo_delta) < abs(oo_pos) - 1e-12
                if oo_reducing:
                    continue
                oo_px = oo.price if oo.price > 0 else (market_prices.get(oo.symbol, fallback_px) or 0.0)
                pending_open_notional += abs(oo.qty) * oo_px

            total_projected = other_gross + sym_projected + pending_open_notional
            worst_projected = max(sym_projected, total_projected)
            if worst_projected > self.notional_cap:
                return RiskDecision(False, f"projected exposure {worst_projected:.0f} > cap {self.notional_cap:.0f}")

        if len(self.broker.open_orders()) >= cfg.max_open_orders and order.status == "new":
            return RiskDecision(False, f"too many open orders ({cfg.max_open_orders} max)")

        # price sanity band: reject a quote that strays adversely from reference
        # (favorable risk-reducing take-profit limits above ref for sells / below ref for buys are allowed)
        if reference_price and order.order_type == "limit" and order.price > 0:
            favorable_tp = is_reducing and (
                (not order.is_buy and order.price >= reference_price)
                or (order.is_buy and order.price <= reference_price)
            )
            if not favorable_tp:
                dev = abs(order.price - reference_price) / reference_price * 100.0
                if dev > cfg.price_band_pct:
                    return RiskDecision(
                        False, f"limit price {order.price:.4f} deviates {dev:.2f}% > {cfg.price_band_pct}%"
                    )

        # self-trade prevention: don't buy above the ask or sell below the bid on limit orders
        if cfg.self_trade_prevention and order.order_type == "limit" and order.price > 0:
            if order.is_buy and best_ask is not None and order.price >= best_ask:
                return RiskDecision(False, "self-trade: buy would cross the ask")
            if not order.is_buy and best_bid is not None and order.price <= best_bid:
                return RiskDecision(False, "self-trade: sell would cross the bid")

        return RiskDecision(True)


def gate_and_place(
    engine: RiskEngine,
    broker: Broker,
    order: Order,
    ref: Optional[float] = None,
    bid: Optional[float] = None,
    ask: Optional[float] = None,
    position: float = 0.0,
    now: TimeLike = None,
) -> Order:
    """The single choke-point: risk-check then place. Returns the (possibly rejected) order."""
    d = engine.check(order, ref, bid, ask, position, now=now)
    if not d.ok:
        order.status = "rejected"
        order.reason = d.reason
        return order
    return broker.place(order)
