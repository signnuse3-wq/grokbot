"""Coinbase Advanced Trade v3 REST execution adapter (`CoinbaseAdvancedBroker`).

Implements the `Broker` protocol for native Coinbase spot trading (`BTC-EUR`,
`ETH-EUR`, `BTC-USD`, `ETH-USD`) using Coinbase Developer Platform (CDP) ES256
JWT authentication:
- Post-only maker limit entries & take-profits (`limit_limit_gtc` with `post_only=True`)
- Market protective stops (`market_market_ioc`)
- Live resting order reconciliation (`sync_order`) so `PositionManager` detects
  maker fills and immediately arms protective stops/targets
- Strict at-most-once POST semantics with UUID `client_order_id` (never auto-retries
  on timeout or 5xx to prevent duplicate orders)
"""
from __future__ import annotations

from datetime import datetime, timezone
import secrets
import time
import uuid
from typing import Callable, Dict, List, Optional

import requests

from ..market.coinbase import to_coinbase_product
from .broker import Broker, Order, redact_secrets


def build_cdp_jwt(api_key: str, api_secret_pem: str, method: str, request_path: str, host: str = "api.coinbase.com") -> str:
    """Build a Coinbase CDP ES256 Bearer JWT (`PyJWT` + `cryptography` when installed)."""
    try:
        import jwt  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError("Install PyJWT[crypto] to sign live Coinbase CDP requests") from exc

    now = int(time.time())
    uri = f"{method.upper()} {host}{request_path}"
    payload = {
        "sub": api_key,
        "iss": "cdp",
        "nbf": now,
        "exp": now + 120,
        "uri": uri,
    }
    headers = {"kid": api_key, "nonce": secrets.token_hex(16)}
    return str(jwt.encode(payload, api_secret_pem.replace("\\n", "\n"), algorithm="ES256", headers=headers))


class CoinbaseAdvancedBroker(Broker):
    BASE_URL = "https://api.coinbase.com"
    HOST = "api.coinbase.com"

    def __init__(
        self,
        api_key: str,
        api_secret: str,
        quote_currency: str = "EUR",
        timeout: float = 5.0,
        session: Optional[requests.Session] = None,
        token_provider: Optional[Callable[[str, str], str]] = None,
    ):
        self.api_key = api_key
        self.api_secret = api_secret
        self.quote_currency = quote_currency.upper()
        self.timeout = timeout
        self.session = session or requests.Session()
        self._token_provider = token_provider
        self.current_price: Optional[float] = None
        self.market_prices: Dict[str, float] = {}
        self.fees_paid: float = 0.0
        self._fills: List[Dict[str, object]] = []
        self._recorded_fill_ids: set[str] = set()
        self._fill_listeners: List[Callable[[Order, Dict], None]] = []

    def add_fill_listener(self, cb: Callable[[Order, Dict], None]) -> None:
        self._fill_listeners.append(cb)

    def set_market(self, symbol: str, price: float) -> None:
        self.current_price = price
        self.market_prices[symbol] = price
        self.market_prices[to_coinbase_product(symbol, self.quote_currency)] = price

    @property
    def fills(self) -> List[Dict[str, object]]:
        return self._fills

    def _headers(self, method: str, path: str) -> Dict[str, str]:
        if self._token_provider is not None:
            token = self._token_provider(method, path)
        else:
            token = build_cdp_jwt(self.api_key, self.api_secret, method, path, host=self.HOST)
        return {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

    def place(self, order: Order) -> Order:
        path = "/api/v3/brokerage/orders"
        product_id = to_coinbase_product(order.symbol, self.quote_currency)
        client_oid = str(uuid.uuid4())
        side_up = "BUY" if order.is_buy else "SELL"

        if order.order_type == "market" or order.price <= 0:
            order_cfg: Dict[str, object] = {
                "market_market_ioc": {
                    "base_size": str(order.qty),
                }
            }
        else:
            order_cfg = {
                "limit_limit_gtc": {
                    "base_size": str(order.qty),
                    "limit_price": str(order.price),
                    "post_only": bool(order.post_only),
                }
            }

        payload = {
            "client_order_id": client_oid,
            "product_id": product_id,
            "side": side_up,
            "order_configuration": order_cfg,
        }

        # At-most-once POST: never retry on timeout or network error
        try:
            resp = self.session.post(
                f"{self.BASE_URL}{path}",
                headers=self._headers("POST", path),
                json=payload,
                timeout=self.timeout,
            )
            if resp.status_code not in (200, 201):
                order.status = "rejected"
                order.reason = f"coinbase http {resp.status_code}"
                return order
            body = resp.json()
            if not body.get("success", False):
                err = body.get("error_response", {})
                raw_msg = str(err.get("message") or err.get("error") or "coinbase order failed")
                order.status = "rejected"
                order.reason = redact_secrets(raw_msg, extra_secrets=(self.api_key, self.api_secret))
                return order
            succ = body.get("success_response", {})
            order.order_id = str(succ.get("order_id", client_oid))
            order.status = "filled" if order.order_type == "market" else "new"
            if order.status == "filled":
                self.sync_order(order)
            return order
        except Exception as exc:
            order.status = "rejected"
            safe_err = redact_secrets(str(exc), extra_secrets=(self.api_key, self.api_secret))
            order.reason = f"coinbase transport error (no retry): {safe_err}"
            return order

    def sync_order(self, order: Order) -> Order:
        """Poll Coinbase order status and record fill details once when FILLED."""
        if not order.order_id:
            return order
        path = f"/api/v3/brokerage/orders/historical/{order.order_id}"
        try:
            resp = self.session.get(
                f"{self.BASE_URL}{path}",
                headers=self._headers("GET", path),
                timeout=self.timeout,
            )
            if resp.status_code != 200:
                return order
            item = resp.json().get("order") or {}
            raw_status = str(item.get("status", "")).upper()
            if raw_status == "FILLED":
                avg_px = float(item.get("average_filled_price") or order.price or self.market_prices.get(order.symbol, 0.0))
                filled_qty = float(item.get("filled_size") or order.qty)
                fee = float(item.get("total_fees") or 0.0)
                if filled_qty > 0:
                    order.qty = filled_qty
                if avg_px > 0 and order.price <= 0:
                    order.price = avg_px
                order.status = "filled"
                if order.order_id not in self._recorded_fill_ids:
                    self._recorded_fill_ids.add(order.order_id)
                    self.fees_paid += fee
                    rec: Dict[str, object] = {
                        "order_id": order.order_id,
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "symbol": order.symbol,
                        "side": order.side,
                        "qty": order.qty,
                        "price": avg_px if avg_px > 0 else order.price,
                        "notional": order.qty * (avg_px if avg_px > 0 else order.price),
                        "fee": fee,
                        "liquidity": "maker" if order.post_only else "taker",
                        "realized_pnl": 0.0,
                    }
                    self._fills.append(rec)
                    for cb in list(self._fill_listeners):
                        try:
                            cb(order, rec)
                        except Exception:
                            pass
            elif raw_status in ("CANCELLED", "CANCELED", "EXPIRED", "FAILED"):
                order.status = "cancelled"
        except Exception:
            pass
        return order

    def cancel(self, order_id: str) -> bool:
        path = "/api/v3/brokerage/orders/batch_cancel"
        try:
            resp = self.session.post(
                f"{self.BASE_URL}{path}",
                headers=self._headers("POST", path),
                json={"order_ids": [order_id]},
                timeout=self.timeout,
            )
            if resp.status_code == 200:
                results = resp.json().get("results", [])
                return bool(results and results[0].get("success", False))
        except Exception:
            pass
        return False

    def positions(self) -> Dict[str, float]:
        path = "/api/v3/brokerage/accounts"
        out: Dict[str, float] = {}
        try:
            resp = self.session.get(
                f"{self.BASE_URL}{path}",
                headers=self._headers("GET", path),
                timeout=self.timeout,
            )
            if resp.status_code == 200:
                for acct in resp.json().get("accounts", []):
                    ccy = str(acct.get("currency", "")).upper()
                    if ccy in ("BTC", "ETH"):
                        val = float((acct.get("available_balance") or {}).get("value", 0.0) or 0.0)
                        if abs(val) > 1e-12:
                            out[f"{ccy}-{self.quote_currency}"] = val
        except Exception:
            pass
        return out

    def balance(self) -> float:
        path = "/api/v3/brokerage/accounts"
        try:
            resp = self.session.get(
                f"{self.BASE_URL}{path}",
                headers=self._headers("GET", path),
                timeout=self.timeout,
            )
            if resp.status_code == 200:
                for acct in resp.json().get("accounts", []):
                    if str(acct.get("currency", "")).upper() == self.quote_currency:
                        return float((acct.get("available_balance") or {}).get("value", 0.0) or 0.0)
        except Exception:
            pass
        return 0.0

    def open_orders(self) -> List[Order]:
        path = "/api/v3/brokerage/orders/historical/batch"
        orders: List[Order] = []
        try:
            resp = self.session.get(
                f"{self.BASE_URL}{path}",
                headers=self._headers("GET", path),
                params={"order_status": "OPEN"},
                timeout=self.timeout,
            )
            if resp.status_code == 200:
                for item in resp.json().get("orders", []):
                    cfg_block = item.get("order_configuration", {}).get("limit_limit_gtc", {})
                    orders.append(Order(
                        symbol=str(item.get("product_id", "")),
                        side=str(item.get("side", "BUY")).lower(),
                        qty=float(cfg_block.get("base_size", 0.0) or 0.0),
                        price=float(cfg_block.get("limit_price", 0.0) or 0.0),
                        order_type="limit",
                        post_only=bool(cfg_block.get("post_only", False)),
                        order_id=str(item.get("order_id", "")),
                        status="new",
                    ))
        except Exception:
            pass
        return orders
