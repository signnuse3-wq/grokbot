"""EToroBroker — eToro Public API v1 implementation with Demo/Real & Close paths.

Uses x-api-key + x-user-key authentication and supports:
- Demo (`env="demo"`) vs Real (`env="real"`) execution URL routing:
  - Demo: `/trading/execution/demo/market-open-orders/by-amount`,
          `/trading/execution/demo/limit-orders`,
          `/trading/execution/demo/market-close-orders/positions/{positionId}`
  - Real: `/trading/execution/market-open-orders/by-amount`,
          `/trading/execution/limit-orders`,
          `/trading/execution/market-close-orders/positions/{positionId}`
- Crypto pair symbol normalization (`BTC-EUR`, `BTC-USD`, `BTCUSDT` <-> `BTC` / `100000`)
- Native single-lot, partial (`UnitsToDeduct`), symbol-wide, and close-all position paths
- Automatic opposite-side market close routing inside `place()` so PositionManager exits
  close existing eToro lots instead of opening opposite short CFDs.
"""
from __future__ import annotations

from datetime import datetime, timezone
import time
import uuid
from typing import Callable, Dict, Iterable, List, Optional

import requests

from .broker import Broker, Order, redact_secrets


_DEFAULT_INSTRUMENT_IDS: Dict[str, int] = {
    # Equities
    "AAPL": 1001,
    "META": 1003,
    "MSFT": 1004,
    "AMZN": 1005,
    "TSLA": 1111,
    "NVDA": 1137,
    "GOOGL": 6434,
    # Crypto (eToro instrument IDs >= 100000)
    "BTC": 100000,
    "ETH": 100001,
    "BCH": 100002,
    "XRP": 100003,
    "DASH": 100004,
    "LTC": 100005,
    "ETC": 100007,
    "ADA": 100017,
    "XLM": 100020,
    "EOS": 100022,
    "NEO": 100023,
    "TRX": 100025,
    "LINK": 100040,
    "DOT": 100041,
    "DOGE": 100043,
    "MATIC": 100046,
    "SOL": 100063,
    "AVAX": 100069,
}

# Module-level cache shared across lookups
_INSTRUMENT_IDS: Dict[str, int] = dict(_DEFAULT_INSTRUMENT_IDS)


def normalize_etoro_symbol(symbol: str) -> str:
    """Normalize a crypto/equity pair symbol (e.g. 'BTC-EUR', 'ETHUSDT') to eToro's base ticker."""
    s = (symbol or "").strip().upper()
    if not s:
        return ""
    for sep in ("-", "/", "_"):
        if sep in s:
            base = s.split(sep, 1)[0].strip()
            if base:
                return base
    for quote in ("USDT", "USDC", "EUR", "USD", "GBP"):
        if s.endswith(quote) and len(s) > len(quote) + 1:
            base = s[: -len(quote)]
            if base in _DEFAULT_INSTRUMENT_IDS:
                return base
    return s


def _resolve_instrument_id(symbol: str) -> Optional[int]:
    """Resolve a symbol to eToro's numeric instrument ID if cached."""
    raw = (symbol or "").strip().upper()
    if raw in _INSTRUMENT_IDS:
        return _INSTRUMENT_IDS[raw]
    base = normalize_etoro_symbol(raw)
    if base in _INSTRUMENT_IDS:
        return _INSTRUMENT_IDS[base]
    return None


_CRYPTO_QUOTES = ("-USD", "-EUR", "-GBP", "-USDT", "-USDC", "/USD", "/EUR", "/GBP", "USDT", "USDC")


def is_crypto_symbol(symbol: str) -> bool:
    """Return True if ``symbol`` is a 24/7 crypto instrument on eToro (instrument ID >= 100000 or crypto pair)."""
    raw = (symbol or "").strip().upper()
    if not raw:
        return False
    iid = _resolve_instrument_id(raw)
    if iid is not None:
        return iid >= 100_000
    return any(raw.endswith(q) and len(raw) > len(q) + 1 for q in _CRYPTO_QUOTES)


class EToroBroker(Broker):
    supports_24_7_crypto: bool = True
    def __init__(
        self,
        api_key: str,
        user_key: str,
        base_url: str = "https://public-api.etoro.com/api/v1",
        env: str = "demo",
        session: Optional[requests.Session] = None,
        timeout: float = 15.0,
        min_request_interval: float = 3.0,
        known_symbols: Iterable[str] = (),
    ):
        self.api_key = api_key
        self.user_key = user_key
        self.base_url = base_url.rstrip("/")
        norm_env = (env or "demo").strip().lower()
        self.env = "real" if norm_env in ("real", "live") else "demo"
        self.session = session if session is not None else requests.Session()
        self.timeout = float(timeout)
        self.min_request_interval = max(0.0, float(min_request_interval))
        self._ready = bool(api_key and user_key)
        self._request_count = 0
        self._last_request_time = 0.0

        # Market price & fill tracking (matches CoinbaseAdvancedBroker interface)
        self.market_prices: Dict[str, float] = {}
        self.current_price: Optional[float] = None
        self.fees_paid: float = 0.0
        self._fills: List[Dict[str, object]] = []
        self._fill_listeners: List[Callable[[Order, Dict[str, object]], None]] = []
        self._recorded_fill_ids: set[str] = set()

        # Symbol <-> instrumentId mapping so positions() returns GrokBot's configured pair names
        self._symbol_to_id: Dict[str, int] = dict(_DEFAULT_INSTRUMENT_IDS)
        self._id_to_symbol: Dict[int, str] = {v: k for k, v in _DEFAULT_INSTRUMENT_IDS.items()}
        self._id_to_name: Dict[int, str] = {}
        self._failed_lookup_ids: set[int] = set()
        for sym in known_symbols:
            s = (sym or "").strip().upper()
            if not s:
                continue
            iid = _resolve_instrument_id(s)
            if iid is not None:
                self._symbol_to_id[s] = iid
                self._id_to_symbol[iid] = s

    @property
    def _exec_prefix(self) -> str:
        """eToro v1 real execution routes omit '/real/'; demo routes use 'demo/'."""
        return "demo/" if self.env == "demo" else ""

    @property
    def fills(self) -> List[Dict[str, object]]:
        return list(self._fills)

    def add_fill_listener(self, cb: Callable[[Order, Dict[str, object]], None]) -> None:
        self._fill_listeners.append(cb)

    def set_market(self, symbol: str, price: float) -> None:
        if price > 0:
            self.market_prices[symbol] = float(price)
            self.current_price = float(price)

    def ready(self) -> bool:
        return self._ready

    def is_24_7_symbol(self, symbol: str) -> bool:
        """eToro crypto markets (instrument ID >= 100000) trade 24/7 continuously."""
        raw = (symbol or "").strip().upper()
        if raw in self._symbol_to_id:
            return self._symbol_to_id[raw] >= 100_000
        return is_crypto_symbol(raw)

    def trading_schedule(self, symbol: str) -> str:
        """Return '24/7' for crypto instruments on eToro, or 'market_hours' for equities."""
        return "24/7" if self.is_24_7_symbol(symbol) else "market_hours"

    def _headers(self) -> Dict[str, str]:
        return {
            "x-api-key": self.api_key,
            "x-user-key": self.user_key,
            "x-request-id": str(uuid.uuid4()),
            "Content-Type": "application/json",
        }

    def _rate_limit(self) -> None:
        """Enforce eToro's rate limit: 20 req/min rolling window, space requests >= min_request_interval."""
        if self.min_request_interval <= 0:
            return
        now = time.time()
        elapsed = now - self._last_request_time
        if self._last_request_time > 0 and elapsed < self.min_request_interval:
            time.sleep(self.min_request_interval - elapsed)

    def _emit_fill(self, order: Order, price: float, fee: float = 0.0, realized_pnl: float = 0.0) -> None:
        fill_key = order.order_id or f"{order.symbol}:{order.side}:{time.time()}"
        if fill_key in self._recorded_fill_ids:
            return
        self._recorded_fill_ids.add(fill_key)
        self.fees_paid += fee
        fill_px = price if price > 0 else (order.price or self.market_prices.get(order.symbol, 0.0))
        rec: Dict[str, object] = {
            "order_id": order.order_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "symbol": order.symbol,
            "side": order.side,
            "qty": order.qty,
            "price": fill_px,
            "notional": order.qty * fill_px,
            "fee": fee,
            "liquidity": "maker" if order.post_only else "taker",
            "realized_pnl": realized_pnl,
        }
        self._fills.append(rec)
        for cb in list(self._fill_listeners):
            try:
                cb(order, rec)
            except Exception:
                pass

    def _instrument_id(self, symbol: str) -> int:
        """Resolve a ticker or pair ('BTC-EUR', 'ETHUSDT', 'BTC') to eToro's numeric instrument ID."""
        raw = (symbol or "").strip().upper()
        if raw.isdigit():
            return int(raw)
        if raw in self._symbol_to_id:
            iid = self._symbol_to_id[raw]
            self._id_to_symbol.setdefault(iid, raw)
            return iid
        base = normalize_etoro_symbol(raw)
        if base in self._symbol_to_id:
            iid = self._symbol_to_id[base]
            self._symbol_to_id[raw] = iid
            if iid not in self._id_to_symbol or self._id_to_symbol[iid] == base:
                self._id_to_symbol[iid] = raw
            return iid

        # Live lookup fallback for non-default symbols
        try:
            resp = self.session.get(
                f"{self.base_url}/market-data/search?internalSymbolFull={base or raw}",
                headers=self._headers(),
                timeout=min(self.timeout, 10.0),
            )
            if resp.status_code == 200:
                data = resp.json()
                iid_val = None
                if isinstance(data, dict):
                    if "instrumentId" in data:
                        iid_val = data["instrumentId"]
                    elif isinstance(data.get("items"), list) and data["items"]:
                        first = data["items"][0]
                        iid_val = first.get("instrumentId") or first.get("instrumentID")
                if iid_val is not None:
                    iid = int(iid_val)
                    self._symbol_to_id[raw] = iid
                    self._symbol_to_id[base] = iid
                    _INSTRUMENT_IDS[raw] = iid
                    self._id_to_symbol[iid] = raw
                    return iid
        except Exception:
            pass

        raise ValueError(f"Unknown eToro instrument: {symbol}")

    def _fetch_pnl_payload(self) -> Dict[str, object]:
        """Fetch eToro portfolio/PnL payload from `/trading/info/{env}/pnl`."""
        self._rate_limit()
        resp = self.session.get(
            f"{self.base_url}/trading/info/{self.env}/pnl",
            headers=self._headers(),
            timeout=min(self.timeout, 10.0),
        )
        self._last_request_time = time.time()
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, dict):
                return data
        return {}

    def _resolve_instrument_metadata(self, instrument_ids: Iterable[int]) -> None:
        """Batch-resolve unknown eToro instrument IDs into real ticker symbols via `/market-data/instruments`."""
        missing = sorted(
            {
                int(iid)
                for iid in instrument_ids
                if iid is not None
                and int(iid) not in self._id_to_symbol
                and int(iid) not in self._failed_lookup_ids
            }
        )
        if not missing or not self._ready:
            return
        try:
            ids_csv = ",".join(str(i) for i in missing)
            resp = self.session.get(
                f"{self.base_url}/market-data/instruments?instrumentIds={ids_csv}",
                headers=self._headers(),
                timeout=min(self.timeout, 10.0),
            )
            if resp.status_code == 200:
                data = resp.json()
                items = (
                    data.get("instrumentDisplayDatas")
                    or data.get("items")
                    or (data if isinstance(data, list) else [])
                ) if isinstance(data, (dict, list)) else []
                resolved_ids: set[int] = set()
                for it in items:
                    if not isinstance(it, dict):
                        continue
                    raw_iid = it.get("instrumentID", it.get("instrumentId"))
                    if raw_iid is None or not str(raw_iid).isdigit():
                        continue
                    iid = int(raw_iid)
                    sym = str(
                        it.get("symbolFull")
                        or it.get("internalSymbolFull")
                        or it.get("symbol")
                        or ""
                    ).strip().upper()
                    disp = str(it.get("instrumentDisplayName") or it.get("name") or "").strip()
                    if sym:
                        self._id_to_symbol[iid] = sym
                        self._symbol_to_id[sym] = iid
                        _INSTRUMENT_IDS[sym] = iid
                        resolved_ids.add(iid)
                    if disp:
                        self._id_to_name[iid] = disp
                for iid in missing:
                    if iid not in resolved_ids:
                        self._failed_lookup_ids.add(iid)
        except Exception:
            pass

    def list_positions_detailed(self) -> List[Dict[str, object]]:
        """Return open eToro position lots with position_id, instrument_id, resolved ticker symbol, side, and units."""
        if not self._ready:
            return []
        try:
            data = self._fetch_pnl_payload()
            cp = data.get("clientPortfolio") if isinstance(data, dict) else None
            if not isinstance(cp, dict):
                return []
            raw_positions = [p for p in (cp.get("positions") or []) if isinstance(p, dict)]
            # Batch-resolve any unknown eToro instrument IDs into real tickers before formatting
            raw_iids = []
            for pos in raw_positions:
                iid_raw = pos.get("instrumentID", pos.get("instrumentId"))
                if iid_raw is not None and str(iid_raw).isdigit():
                    raw_iids.append(int(iid_raw))
            if raw_iids:
                self._resolve_instrument_metadata(raw_iids)

            detailed: List[Dict[str, object]] = []
            for pos in raw_positions:
                pid = pos.get("positionID", pos.get("positionId", pos.get("id", "")))
                iid_raw = pos.get("instrumentID", pos.get("instrumentId"))
                iid = int(iid_raw) if iid_raw is not None and str(iid_raw).isdigit() else None
                units = abs(float(pos.get("units", 0.0) or 0.0))
                if units <= 1e-12:
                    continue
                if "isBuy" in pos:
                    is_buy = bool(pos.get("isBuy"))
                else:
                    is_buy = str(pos.get("action", "Buy")).strip().lower() != "sell"
                sym = (
                    self._id_to_symbol.get(iid)
                    if iid is not None
                    else str(pos.get("symbol", "")).upper()
                ) or (str(iid) if iid is not None else "")
                detailed.append(
                    {
                        "position_id": str(pid),
                        "instrument_id": iid,
                        "symbol": sym,
                        "display_name": self._id_to_name.get(iid, "") if iid is not None else "",
                        "side": "buy" if is_buy else "sell",
                        "units": units,
                        "amount": float(pos.get("amount", 0.0) or 0.0),
                        "open_rate": float(pos.get("openRate", 0.0) or 0.0),
                        "pnl": float(pos.get("netProfit", pos.get("pnl", 0.0)) or 0.0),
                    }
                )
            return detailed
        except Exception:
            return []

    def close_position(
        self,
        position_id: str,
        units: Optional[float] = None,
        instrument_id: Optional[int] = None,
        symbol: Optional[str] = None,
    ) -> Dict[str, object]:
        """Close a specific eToro position lot (full close if units is None, partial via UnitsToDeduct)."""
        if not self._ready:
            return {
                "success": False,
                "position_id": str(position_id),
                "error": "eToro credentials not configured",
            }
        pid = str(position_id).strip()
        if not pid:
            return {"success": False, "position_id": "", "error": "Missing position_id"}

        iid = instrument_id
        if iid is None and symbol:
            try:
                iid = self._instrument_id(symbol)
            except Exception:
                iid = None

        payload: Dict[str, object] = {}
        if iid is not None:
            payload["InstrumentId"] = int(iid)
        if units is not None and float(units) > 0:
            payload["UnitsToDeduct"] = round(float(units), 8)

        endpoint = f"{self.base_url}/trading/execution/{self._exec_prefix}market-close-orders/positions/{pid}"
        try:
            self._rate_limit()
            resp = self.session.post(
                endpoint,
                json=payload,
                headers=self._headers(),
                timeout=self.timeout,
            )
            self._last_request_time = time.time()
            if resp.status_code in (200, 201, 202, 204):
                data = {}
                try:
                    data = resp.json() if resp.status_code != 204 else {}
                except Exception:
                    data = {}
                order_id = ""
                if isinstance(data, dict):
                    order_id = str(
                        data.get("orderId")
                        or data.get("orderForClose", {}).get("orderID", "")
                        or data.get("data", {}).get("orderId", "")
                        or pid
                    )
                return {
                    "success": True,
                    "position_id": pid,
                    "instrument_id": iid,
                    "status_code": resp.status_code,
                    "order_id": order_id or pid,
                    "units_closed": float(units) if units is not None else None,
                }
            safe_body = redact_secrets(resp.text[:200], extra_secrets=(self.api_key, self.user_key))
            return {
                "success": False,
                "position_id": pid,
                "status_code": resp.status_code,
                "error": f"eToro close error {resp.status_code}: {safe_body}",
            }
        except Exception as exc:
            safe_exc = redact_secrets(str(exc), extra_secrets=(self.api_key, self.user_key))
            return {
                "success": False,
                "position_id": pid,
                "error": f"eToro close request failed: {safe_exc}",
            }

    def close_symbol(
        self,
        symbol: str,
        qty: Optional[float] = None,
        position_id: Optional[str] = None,
        side_filter: Optional[str] = None,
    ) -> Dict[str, object]:
        """Close open eToro lot(s) for ``symbol`` (full close or partial up to ``qty`` units)."""
        if not self._ready:
            return {"success": False, "symbol": symbol, "closed_count": 0, "error": "eToro credentials not configured"}

        if position_id:
            single = self.close_position(position_id=position_id, units=qty, symbol=symbol)
            return {
                "success": bool(single.get("success")),
                "symbol": symbol,
                "closed_count": 1 if single.get("success") else 0,
                "failed_count": 0 if single.get("success") else 1,
                "order_ids": [single["order_id"]] if single.get("success") and single.get("order_id") else [],
                "units_closed": float(qty) if qty is not None else 0.0,
                "results": [single],
                "error": "" if single.get("success") else str(single.get("error", "")),
            }

        try:
            target_iid = self._instrument_id(symbol)
        except ValueError as exc:
            return {"success": False, "symbol": symbol, "closed_count": 0, "error": str(exc)}

        target_norm = normalize_etoro_symbol(symbol)
        lots = [
            lot
            for lot in self.list_positions_detailed()
            if (
                lot.get("instrument_id") == target_iid
                or normalize_etoro_symbol(str(lot.get("symbol", ""))) == target_norm
            )
            and (side_filter is None or lot.get("side") == side_filter)
        ]
        if not lots:
            return {
                "success": False,
                "symbol": symbol,
                "closed_count": 0,
                "failed_count": 0,
                "order_ids": [],
                "units_closed": 0.0,
                "results": [],
                "error": f"No open eToro position found for {symbol}",
            }

        remaining = float(qty) if (qty is not None and float(qty) > 0) else None
        results: List[Dict[str, object]] = []
        order_ids: List[str] = []
        units_closed = 0.0
        closed_count = 0
        failed_count = 0
        errors: List[str] = []

        for lot in lots:
            lot_units = float(lot["units"])
            if remaining is not None and remaining <= 1e-12:
                break
            if remaining is not None and remaining < lot_units - 1e-9:
                deduct: Optional[float] = remaining
                expected_closed = remaining
            else:
                deduct = None  # full close of this lot
                expected_closed = lot_units

            res = self.close_position(
                position_id=str(lot["position_id"]),
                units=deduct,
                instrument_id=lot.get("instrument_id") or target_iid,  # type: ignore[arg-type]
                symbol=symbol,
            )
            results.append(res)
            if res.get("success"):
                closed_count += 1
                units_closed += expected_closed
                if res.get("order_id"):
                    order_ids.append(str(res["order_id"]))
                if remaining is not None:
                    remaining = max(0.0, remaining - expected_closed)
            else:
                failed_count += 1
                if res.get("error"):
                    errors.append(str(res["error"]))

        return {
            "success": closed_count > 0 and failed_count == 0,
            "symbol": symbol,
            "closed_count": closed_count,
            "failed_count": failed_count,
            "order_ids": order_ids,
            "units_closed": round(units_closed, 8),
            "results": results,
            "error": "; ".join(errors),
        }

    def close_all_positions(self) -> Dict[str, object]:
        """Close every open lot on the connected eToro account."""
        if not self._ready:
            return {"success": False, "closed_count": 0, "failed_count": 0, "results": [], "error": "eToro credentials not configured"}
        lots = self.list_positions_detailed()
        if not lots:
            return {"success": True, "closed_count": 0, "failed_count": 0, "results": [], "error": ""}

        results: List[Dict[str, object]] = []
        closed_count = 0
        failed_count = 0
        errors: List[str] = []
        for lot in lots:
            res = self.close_position(
                position_id=str(lot["position_id"]),
                units=None,
                instrument_id=lot.get("instrument_id"),  # type: ignore[arg-type]
                symbol=str(lot.get("symbol", "")),
            )
            results.append(res)
            if res.get("success"):
                closed_count += 1
            else:
                failed_count += 1
                if res.get("error"):
                    errors.append(str(res["error"]))
        return {
            "success": failed_count == 0,
            "closed_count": closed_count,
            "failed_count": failed_count,
            "results": results,
            "error": "; ".join(errors),
        }

    def place(self, order: Order) -> Order:
        if not self._ready:
            order.status = "rejected"
            order.reason = "eToro credentials not configured"
            return order

        try:
            instrument_id = self._instrument_id(order.symbol)

            # Route opposite-side market orders to eToro's market-close-orders endpoint
            if order.order_type == "market":
                opp_side = "buy" if order.side == "sell" else "sell"
                target_norm = normalize_etoro_symbol(order.symbol)
                opp_lots = [
                    lot
                    for lot in self.list_positions_detailed()
                    if lot.get("side") == opp_side
                    and (
                        lot.get("instrument_id") == instrument_id
                        or normalize_etoro_symbol(str(lot.get("symbol", ""))) == target_norm
                    )
                ]
                if opp_lots:
                    total_opp_units = sum(float(l["units"]) for l in opp_lots)
                    close_qty = min(float(order.qty), total_opp_units) if order.qty > 0 else total_opp_units
                    close_res = self.close_symbol(
                        order.symbol,
                        qty=close_qty if close_qty < total_opp_units - 1e-9 else None,
                        side_filter=opp_side,
                    )
                    if close_res.get("success"):
                        oids = close_res.get("order_ids") or []
                        order.order_id = str(oids[0]) if oids else f"etoro-close-{uuid.uuid4().hex[:8]}"
                        order.status = "filled"
                        ref_px = order.price if order.price > 0 else self.market_prices.get(order.symbol, 0.0)
                        if ref_px > 0 and order.price <= 0:
                            order.price = ref_px
                        self._emit_fill(order, price=ref_px)
                    else:
                        order.status = "rejected"
                        order.reason = str(close_res.get("error") or "eToro position close failed")
                    return order

            self._rate_limit()
            ref_px = self.market_prices.get(order.symbol)
            notional = order.effective_notional(ref_px)
            if notional <= 0:
                order.status = "rejected"
                order.reason = "Order notional must be positive; provide price or call set_market()"
                return order

            if order.order_type == "market":
                endpoint = f"{self.base_url}/trading/execution/{self._exec_prefix}market-open-orders/by-amount"
                payload: Dict[str, object] = {
                    "InstrumentID": instrument_id,
                    "IsBuy": bool(order.is_buy),
                    "Amount": round(notional, 2),
                    "Leverage": 1,
                    "IsNoStopLoss": True,
                    "IsNoTakeProfit": True,
                    "IsTslEnabled": False,
                }
            else:
                endpoint = f"{self.base_url}/trading/execution/{self._exec_prefix}limit-orders"
                payload = {
                    "InstrumentID": instrument_id,
                    "IsBuy": bool(order.is_buy),
                    "Amount": round(notional, 2),
                    "Rate": round(order.price, 5),
                    "Price": round(order.price, 5),
                    "Leverage": 1,
                    "IsStopLoss": False,
                }

            resp = self.session.post(
                endpoint,
                json=payload,
                headers=self._headers(),
                timeout=self.timeout,
            )
            self._last_request_time = time.time()

            if resp.status_code in (200, 201, 202):
                data = resp.json()
                order_id = data.get("orderId", data.get("orderID", data.get("positionId", "")))
                if not order_id and isinstance(data.get("orderForOpen"), dict):
                    order_id = data["orderForOpen"].get("orderID", "")
                if not order_id and isinstance(data.get("data"), dict):
                    order_id = data["data"].get("orderId", "")

                order.order_id = str(order_id) if order_id else ""
                order.status = "filled" if order.order_type == "market" else "new"
                if order.status == "filled":
                    fill_px = order.price if order.price > 0 else (ref_px or 0.0)
                    if fill_px > 0 and order.price <= 0:
                        order.price = fill_px
                    self._emit_fill(order, price=fill_px)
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
        if not self._ready or not order_id:
            return False

        try:
            self._rate_limit()
            resp = self.session.delete(
                f"{self.base_url}/trading/execution/{self._exec_prefix}orders/{order_id}",
                headers=self._headers(),
                timeout=min(self.timeout, 10.0),
            )
            self._last_request_time = time.time()
            return resp.status_code in (200, 204)
        except Exception:
            return False

    def sync_order(self, order: Order) -> Order:
        """Refresh a resting eToro limit order's status against open orders and positions."""
        if not self._ready or not order.order_id or order.status != "new":
            return order
        try:
            pending_ids = {o.order_id for o in self.open_orders() if o.order_id}
            if order.order_id in pending_ids:
                return order
            # No longer pending: check if a matching position now exists
            pos_map = self.positions()
            cur = pos_map.get(order.symbol, 0.0)
            if (order.is_buy and cur > 0) or ((not order.is_buy) and cur < 0):
                order.status = "filled"
                self._emit_fill(order, price=order.price or self.market_prices.get(order.symbol, 0.0))
        except Exception:
            pass
        return order

    def positions(self) -> Dict[str, float]:
        if not self._ready:
            return {}
        positions: Dict[str, float] = {}
        for lot in self.list_positions_detailed():
            sym = str(lot["symbol"])
            qty = float(lot["units"])
            if lot["side"] == "sell":
                qty = -qty
            positions[sym] = positions.get(sym, 0.0) + qty
        return {k: v for k, v in positions.items() if abs(v) > 1e-12}

    def balance(self) -> float:
        if not self._ready:
            return 0.0

        try:
            data = self._fetch_pnl_payload()
            cp = data.get("clientPortfolio", {}) if isinstance(data, dict) else {}
            if not isinstance(cp, dict):
                return 0.0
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
            data = self._fetch_pnl_payload()
            cp = data.get("clientPortfolio", {}) if isinstance(data, dict) else {}
            if not isinstance(cp, dict):
                return []
            raw_orders = [o for o in (cp.get("orders") or []) if isinstance(o, dict)]
            raw_iids = [
                int(o.get("instrumentID", o.get("instrumentId")))
                for o in raw_orders
                if o.get("instrumentID", o.get("instrumentId")) is not None
                and str(o.get("instrumentID", o.get("instrumentId"))).isdigit()
            ]
            if raw_iids:
                self._resolve_instrument_metadata(raw_iids)

            orders: List[Order] = []
            for o in raw_orders:
                iid_raw = o.get("instrumentID", o.get("instrumentId"))
                iid = int(iid_raw) if iid_raw is not None and str(iid_raw).isdigit() else None
                sym = self._id_to_symbol.get(iid, str(iid_raw or "")) if iid is not None else str(o.get("symbol", ""))
                is_buy = bool(o.get("isBuy")) if "isBuy" in o else (str(o.get("action", "Buy")).strip().lower() != "sell")
                orders.append(
                    Order(
                        symbol=sym,
                        side="buy" if is_buy else "sell",
                        qty=float(o.get("units", 0.0) or 0.0),
                        price=float(o.get("rate", 0.0) or 0.0),
                        order_type="limit",
                        order_id=str(o.get("orderId", o.get("orderID", ""))),
                        status="new",
                    )
                )
            return orders
        except Exception:
            pass
        return []
