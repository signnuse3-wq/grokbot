"""EToroBroker — eToro Public API implementation.

eToro's retail API uses specific routes with x-api-key + x-user-key auth.
See references/etoro-api.md for verified endpoint details.

This implementation uses the correct eToro Public API endpoints.
"""
from __future__ import annotations

import time
import uuid
from typing import Dict, List, Optional

import requests

from .broker import Broker, Order, redact_secrets


# eToro uses numeric instrument IDs (e.g., AAPL=1001, TSLA=1111)
# This map will be populated from live watchlist data
_INSTRUMENT_IDS: Dict[str, int] = {}


def _resolve_instrument_id(symbol: str) -> Optional[int]:
    """Resolve a symbol to eToro's numeric instrument ID."""
    if symbol in _INSTRUMENT_IDS:
        return _INSTRUMENT_IDS[symbol]
    return None  # Will be populated from live data


class EToroBroker(Broker):
    def __init__(self, api_key: str, user_key: str, base_url: str = "https://public-api.etoro.com/api/v1",
                 env: str = "demo"):
        self.api_key = api_key
        self.user_key = user_key
        self.base_url = base_url.rstrip("/")
        self.env = env.lower()  # "real" or "demo"
        self.session = requests.Session()
        self._ready = bool(api_key and user_key)
        self._request_count = 0
        self._last_request_time = 0.0

    def ready(self) -> bool:
        return self._ready

    def _headers(self) -> Dict[str, str]:
        return {
            "x-api-key": self.api_key,
            "x-user-key": self.user_key,
            "x-request-id": str(uuid.uuid4()),
            "Content-Type": "application/json",
        }

    def _rate_limit(self) -> None:
        """Enforce eToro's rate limit: 20 req/min rolling window, space requests >= 3 seconds."""
        now = time.time()
        elapsed = now - self._last_request_time
        if elapsed < 3.0:
            time.sleep(3.0 - elapsed)

    def _instrument_id(self, symbol: str) -> int:
        """Get instrument ID, using known map or searching."""
        if symbol in _INSTRUMENT_IDS:
            return _INSTRUMENT_IDS[symbol]
        
        # Try to search for the instrument
        try:
            resp = self.session.get(
                f"{self.base_url}/market-data/search?internalSymbolFull={symbol}",
                headers=self._headers(),
                timeout=10
            )
            if resp.status_code == 200:
                data = resp.json()
                if "instrumentId" in data:
                    _INSTRUMENT_IDS[symbol] = int(data["instrumentId"])
                    return _INSTRUMENT_IDS[symbol]
        except Exception:
            pass
        
        # Fallback to a default mapping for common symbols
        defaults = {
            "AAPL": 1001, "META": 1003, "MSFT": 1004, "AMZN": 1005,
            "TSLA": 1111, "NVDA": 1137, "GOOGL": 6434,
            "BTC": 100000, "ETH": 100001,
        }
        if symbol in defaults:
            _INSTRUMENT_IDS[symbol] = defaults[symbol]
            return defaults[symbol]
        
        raise ValueError(f"Unknown instrument: {symbol}")

    def place(self, order: Order) -> Order:
        if not self._ready:
            order.status = "rejected"
            order.reason = "eToro credentials not configured"
            return order

        try:
            self._rate_limit()
            instrument_id = self._instrument_id(order.symbol)
            
            if order.order_type == "market":
                # Market order: POST to market-open-orders/by-amount
                endpoint = f"{self.base_url}/trading/execution/{self.env}/market-open-orders/by-amount"
                payload = {
                    "InstrumentId": instrument_id,
                    "Amount": round(order.notional, 2),
                    "Leverage": 1,
                }
            else:
                # Limit order: POST to limit-orders
                endpoint = f"{self.base_url}/trading/execution/{self.env}/limit-orders"
                payload = {
                    "InstrumentId": instrument_id,
                    "Amount": round(order.notional, 2),
                    "Price": round(order.price, 5),
                    "IsStopLoss": False,
                }

            resp = self.session.post(
                endpoint,
                json=payload,
                headers=self._headers(),
                timeout=15
            )
            self._last_request_time = time.time()

            if resp.status_code in (200, 201):
                data = resp.json()
                order_id = data.get("orderId", data.get("positionId", ""))
                if not order_id and "data" in data:
                    order_id = data["data"].get("orderId", "")
                
                order.order_id = str(order_id) if order_id else ""
                order.status = "filled" if order.order_type == "market" else "new"
            else:
                order.status = "rejected"
                safe_body = redact_secrets(resp.text[:200], extra_secrets=(self.api_key, self.user_key))
                order.reason = f"eToro API error {resp.status_code}: {safe_body}"

        except Exception as e:
            order.status = "rejected"
            safe_exc = redact_secrets(str(e), extra_secrets=(self.api_key, self.user_key))
            order.reason = f"eToro API request failed: {safe_exc}"

        return order

    def cancel(self, order_id: str) -> bool:
        if not self._ready:
            return False
        
        try:
            self._rate_limit()
            resp = self.session.delete(
                f"{self.base_url}/trading/execution/{self.env}/orders/{order_id}",
                headers=self._headers(),
                timeout=10
            )
            return resp.status_code in (200, 204)
        except Exception:
            return False

    def positions(self) -> Dict[str, float]:
        if not self._ready:
            return {}
        
        try:
            self._rate_limit()
            resp = self.session.get(
                f"{self.base_url}/trading/info/{self.env}/pnl",
                headers=self._headers(),
                timeout=10
            )
            if resp.status_code == 200:
                data = resp.json()
                positions = {}
                client_portfolio = data.get("clientPortfolio", {})
                for pos in client_portfolio.get("positions", []):
                    symbol = str(pos.get("instrumentId", ""))
                    qty = float(pos.get("units", 0.0))
                    if pos.get("action") == "Sell":
                        qty = -qty
                    positions[symbol] = positions.get(symbol, 0.0) + qty
                return {k: v for k, v in positions.items() if abs(v) > 1e-12}
        except Exception:
            pass
        return {}

    def balance(self) -> float:
        if not self._ready:
            return 0.0
        
        try:
            self._rate_limit()
            resp = self.session.get(
                f"{self.base_url}/trading/info/{self.env}/pnl",
                headers=self._headers(),
                timeout=10
            )
            if resp.status_code == 200:
                data = resp.json()
                cp = data.get("clientPortfolio", {})
                credit = float(cp.get("credit", cp.get("availCash", 0.0)) or 0.0)
                open_manual = sum(
                    float(o.get("amount", 0.0) or 0.0)
                    for o in (cp.get("ordersForOpen") or [])
                    if int(o.get("mirrorID", 0) or 0) == 0
                )
                orders_sum = sum(float(o.get("amount", 0.0) or 0.0) for o in (cp.get("orders") or []))
                return max(0.0, credit - open_manual - orders_sum)
        except Exception:
            pass
        return 0.0

    def open_orders(self) -> List[Order]:
        if not self._ready:
            return []
        
        try:
            self._rate_limit()
            resp = self.session.get(
                f"{self.base_url}/trading/info/{self.env}/pnl",
                headers=self._headers(),
                timeout=10
            )
            if resp.status_code == 200:
                data = resp.json()
                orders = []
                client_portfolio = data.get("clientPortfolio", {})
                for o in client_portfolio.get("orders", []):
                    orders.append(Order(
                        symbol=str(o.get("instrumentId", "")),
                        side="buy" if o.get("action") == "Buy" else "sell",
                        qty=float(o.get("units", 0.0)),
                        price=float(o.get("rate", 0.0)),
                        order_type="limit",
                        order_id=str(o.get("orderId", "")),
                        status="new"
                    ))
                return orders
        except Exception:
            pass
        return []