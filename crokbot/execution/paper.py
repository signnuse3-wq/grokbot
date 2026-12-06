"""PaperBroker - an in-memory simulator with a fee-aware, conservative fill model.

* Market orders fill at the touch (buy @ ask, sell @ bid) plus ``slippage_bps``
  and pay the TAKER fee.
* Resting limit orders pay the MAKER fee. With ``trade_through=True`` they only
  fill when the market moves strictly THROUGH the limit (a buy at 100 fills only
  once the ask drops below 100) - a pessimistic proxy for queue position, so
  paper results are not flattered by guaranteed touch fills.
* Monetary values (balance, fees) use ``decimal.Decimal`` internally to avoid
  float artefacts in logs.

Defaults (no fees, touch fills) keep the simulator usable for unit tests of
desk mechanics; the live runner and backtester pass real Coinbase fees.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
import secrets
from typing import Callable, Dict, List, Optional, Tuple

from .broker import Broker, Order


def _d(value: float, places: int = 8) -> Decimal:
    """Convert float to Decimal, rounded to *places* decimal places."""
    quantizer = Decimal(10) ** -places
    return Decimal(str(value)).quantize(quantizer, rounding=ROUND_HALF_UP)


class PaperBroker(Broker):
    def __init__(
        self,
        initial_balance: float = 100_000.0,
        maker_fee_bps: float = 0.0,
        taker_fee_bps: float = 0.0,
        slippage_bps: float = 0.0,
        trade_through: bool = False,
    ):
        self._balance: Decimal = _d(initial_balance, 2)
        self.maker_fee_bps = maker_fee_bps
        self.taker_fee_bps = taker_fee_bps
        self.slippage_bps = slippage_bps
        self.trade_through = trade_through
        self.fees_paid: Decimal = Decimal("0")
        self._session_tag: str = secrets.token_hex(3)
        self._seq: int = 0
        self._orders: Dict[str, Order] = {}
        self._pos: Dict[str, float] = {}
        self._avg: Dict[str, float] = {}
        self._entry_fees: Dict[str, float] = {}
        self._fills: List[Dict[str, object]] = []
        self._fill_listeners: List[Callable[[Order, Dict], None]] = []
        self.current_price: Optional[float] = None
        self.market_prices: Dict[str, float] = {}
        self._touch: Dict[str, Tuple[float, float]] = {}

    @classmethod
    def from_config(cls, cfg: object, initial_balance: Optional[float] = None) -> "PaperBroker":
        """Realistic paper broker using the configured Coinbase fee tier."""
        return cls(
            initial_balance=float(initial_balance if initial_balance is not None
                                  else getattr(cfg, "initial_balance", 100_000.0)),
            maker_fee_bps=float(getattr(cfg, "maker_fee_bps", 0.0)),
            taker_fee_bps=float(getattr(cfg, "taker_fee_bps", 0.0)),
            slippage_bps=float(getattr(cfg, "slippage_bps", 0.0)),
            trade_through=True,
        )

    def add_fill_listener(self, cb: Callable[[Order, Dict], None]) -> None:
        self._fill_listeners.append(cb)

    # ---- market data -------------------------------------------------------
    def set_market(self, symbol: str, price: float) -> None:
        self.current_price = price
        self.market_prices[symbol] = price

    def set_book(self, symbol: str, bid: float, ask: float) -> int:
        """Update the touch for *symbol* and fill any resting limits it trades through."""
        self._touch[symbol] = (bid, ask)
        self.set_market(symbol, (bid + ask) / 2.0)
        filled = 0
        for o in list(self._orders.values()):
            if o.status != "new" or o.symbol != symbol or o.price <= 0:
                continue
            if self.trade_through:
                hit = (o.is_buy and ask < o.price) or (not o.is_buy and bid > o.price)
            else:
                hit = (o.is_buy and ask <= o.price) or (not o.is_buy and bid >= o.price)
            if hit:
                self._apply_fill(o, o.price, maker=True)
                filled += 1
        return filled

    def touch(self, symbol: str) -> Optional[Tuple[float, float]]:
        return self._touch.get(symbol)

    # ---- orders ------------------------------------------------------------
    def _next_order_id(self) -> str:
        self._seq += 1
        return f"paper-{self._session_tag}-{self._seq}"

    def place(self, order: Order) -> Order:
        order.order_id = self._next_order_id()
        self._orders[order.order_id] = order
        if order.order_type == "market" or order.price <= 0:
            px = self._market_fill_price(order)
            if px is None:
                order.status = "rejected"
                order.reason = "no market price"
                return order
            self._apply_fill(order, px, maker=False)
            return order

        touch = self._touch.get(order.symbol)
        if touch is not None:
            bid, ask = touch
            crosses = (order.is_buy and order.price >= ask) or (not order.is_buy and order.price <= bid)
            if crosses:
                if order.post_only:
                    order.status = "rejected"
                    order.reason = "post-only would take liquidity"
                    return order
                self._apply_fill(order, ask if order.is_buy else bid, maker=False)
        return order

    def _market_fill_price(self, order: Order) -> Optional[float]:
        touch = self._touch.get(order.symbol)
        if touch is not None:
            base = touch[1] if order.is_buy else touch[0]
        else:
            base = self.market_prices.get(order.symbol, self.current_price)  # type: ignore[assignment]
        if base is None:
            return None
        slip = base * self.slippage_bps / 10_000.0
        return base + slip if order.is_buy else base - slip

    def _apply_fill(self, order: Order, price: float, maker: bool) -> None:
        cost = _d(order.qty * price, 8)
        fee_bps = self.maker_fee_bps if maker else self.taker_fee_bps
        fee = _d(float(cost) * fee_bps / 10_000.0, 8)
        self.fees_paid += fee
        self._balance += (-cost if order.is_buy else cost) - fee
        qty = order.qty if order.is_buy else -order.qty
        old = self._pos.get(order.symbol, 0.0)
        entry_price = self._avg.get(order.symbol, price)

        realized_pnl = 0.0
        closed_qty = 0.0
        if old > 1e-12 and not order.is_buy:
            closed_qty = min(old, order.qty)
            realized_pnl = (price - entry_price) * closed_qty
        elif old < -1e-12 and order.is_buy:
            closed_qty = min(abs(old), order.qty)
            realized_pnl = (entry_price - price) * closed_qty

        fee_f = float(fee)
        if closed_qty > 1e-12 and abs(old) > 1e-12:
            close_frac = min(1.0, closed_qty / abs(old))
            alloc_entry_fee = self._entry_fees.get(order.symbol, 0.0) * close_frac
            self._entry_fees[order.symbol] = max(0.0, self._entry_fees.get(order.symbol, 0.0) - alloc_entry_fee)
            exit_fee_share = fee_f * (closed_qty / order.qty) if order.qty > 0 else fee_f
            realized_net = round(realized_pnl - alloc_entry_fee - exit_fee_share, 4)
            rem_open_fee = max(0.0, fee_f - exit_fee_share)
            if rem_open_fee > 0:
                self._entry_fees[order.symbol] = self._entry_fees.get(order.symbol, 0.0) + rem_open_fee
        else:
            self._entry_fees[order.symbol] = self._entry_fees.get(order.symbol, 0.0) + fee_f
            realized_net = 0.0

        new = old + qty
        if abs(new) > 1e-12 and abs(old) > 1e-12 and ((old > 0 and new > 0) or (old < 0 and new < 0)):
            self._avg[order.symbol] = (entry_price * old + qty * price) / new
        elif abs(new) > 1e-12:
            self._avg[order.symbol] = price
        else:
            self._avg[order.symbol] = 0.0
            self._entry_fees[order.symbol] = 0.0

        self._pos[order.symbol] = round(new, 10)
        order.status = "filled"
        fill_record: Dict[str, object] = {
            "order_id": order.order_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "symbol": order.symbol,
            "side": order.side,
            "qty": order.qty,
            "price": price,
            "notional": float(cost),
            "fee": fee_f,
            "liquidity": "maker" if maker else "taker",
            "realized_pnl": realized_net,
        }
        self._fills.append(fill_record)
        for cb in list(self._fill_listeners):
            try:
                cb(order, fill_record)
            except Exception:
                pass

    def sweep(self, symbol: str, market_price: float) -> int:
        """Legacy: fill resting limits crossed by a single market price."""
        self.current_price = market_price
        self.market_prices[symbol] = market_price
        filled = 0
        for o in list(self._orders.values()):
            if o.status != "new" or o.symbol != symbol:
                continue
            if self.trade_through:
                hit = (o.is_buy and market_price < o.price) or (not o.is_buy and market_price > o.price)
            else:
                hit = (o.is_buy and o.price >= market_price) or (not o.is_buy and o.price <= market_price)
            if hit:
                self._apply_fill(o, o.price, maker=True)
                filled += 1
        return filled

    def cancel(self, order_id: str) -> bool:
        o = self._orders.get(order_id)
        if o and o.status == "new":
            o.status = "cancelled"
            return True
        return False

    def get_order(self, order_id: str) -> Optional[Order]:
        return self._orders.get(order_id)

    def positions(self) -> Dict[str, float]:
        return {k: v for k, v in self._pos.items() if abs(v) > 1e-12}

    def avg_price(self, symbol: str) -> float:
        return self._avg.get(symbol, 0.0)

    def balance(self) -> float:
        return float(self._balance)

    def equity(self) -> float:
        eq = float(self._balance)
        for sym, q in self.positions().items():
            eq += q * self.market_prices.get(sym, 0.0)
        return eq

    def open_orders(self) -> List[Order]:
        return [o for o in self._orders.values() if o.status == "new"]

    @property
    def fills(self) -> List[Dict[str, object]]:
        return self._fills

    def to_state_dict(self) -> Dict[str, object]:
        return {
            "balance": float(self._balance),
            "fees_paid": float(self.fees_paid),
            "positions": dict(self.positions()),
            "avg_prices": {k: v for k, v in self._avg.items() if abs(self._pos.get(k, 0.0)) > 1e-12},
            "entry_fees": {k: v for k, v in self._entry_fees.items() if v > 0},
            "market_prices": dict(self.market_prices),
            "open_orders": [
                {
                    "order_id": o.order_id,
                    "symbol": o.symbol,
                    "side": o.side,
                    "qty": o.qty,
                    "price": o.price,
                    "order_type": o.order_type,
                    "post_only": o.post_only,
                    "reason": o.reason,
                    "bot_name": o.bot_name,
                }
                for o in self.open_orders()
            ],
        }

    def restore_state_dict(self, data: Dict[str, object]) -> None:
        if "balance" in data:
            self._balance = _d(float(data["balance"]), 8)  # type: ignore[arg-type]
        if "fees_paid" in data:
            self.fees_paid = _d(float(data["fees_paid"]), 8)  # type: ignore[arg-type]
        self._pos = {str(k): float(v) for k, v in (data.get("positions") or {}).items()}  # type: ignore[union-attr]
        self._avg = {str(k): float(v) for k, v in (data.get("avg_prices") or {}).items()}  # type: ignore[union-attr]
        self._entry_fees = {str(k): float(v) for k, v in (data.get("entry_fees") or {}).items()}  # type: ignore[union-attr]
        for k, v in (data.get("market_prices") or {}).items():  # type: ignore[union-attr]
            self.set_market(str(k), float(v))
        self._orders.clear()
        for raw in (data.get("open_orders") or []):  # type: ignore[union-attr]
            o = Order(
                symbol=str(raw["symbol"]),
                side=str(raw["side"]),
                qty=float(raw["qty"]),
                price=float(raw["price"]),
                order_type=str(raw.get("order_type", "limit")),
                post_only=bool(raw.get("post_only", True)),
                order_id=str(raw["order_id"]),
                status="new",
                reason=str(raw.get("reason", "")),
                bot_name=str(raw.get("bot_name", "")),
            )
            self._orders[o.order_id] = o
