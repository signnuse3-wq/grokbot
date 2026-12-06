"""Coinbase Exchange public L2 order-book & ticker adapter.

Uses Coinbase's unauthenticated public market-data endpoints
(`https://api.exchange.coinbase.com/products/{product_id}/book?level=2`)
with concurrent multi-symbol polling (`fetch_books`) so `BTC-EUR` and `ETH-EUR`
are fetched in parallel without sequential I/O latency.
"""
from __future__ import annotations

from collections import deque
from concurrent.futures import ThreadPoolExecutor
import threading
from typing import Deque, Dict, List, Optional, Sequence

import requests

from ..state import BookLevel, OrderBook


def to_coinbase_product(symbol: str, quote: str = "USD") -> str:
    """Map internal symbols (BTCUSDT, BTCUSD, BTC-EUR) to Coinbase product IDs."""
    s = symbol.strip().upper().replace("/", "-")
    if "-" in s:
        return s
    q = (quote or "USD").upper()
    if s.startswith("BTC"):
        return f"BTC-{q}"
    if s.startswith("ETH"):
        return f"ETH-{q}"
    return s


def parse_coinbase_book(symbol: str, payload: Dict, depth: int = 5) -> OrderBook:
    """Convert Coinbase `/book?level=2` JSON into a crokbot OrderBook."""
    raw_bids = payload.get("bids", [])[:depth]
    raw_asks = payload.get("asks", [])[:depth]
    bids = [BookLevel(price=float(lvl[0]), qty=float(lvl[1])) for lvl in raw_bids if len(lvl) >= 2]
    asks = [BookLevel(price=float(lvl[0]), qty=float(lvl[1])) for lvl in raw_asks if len(lvl) >= 2]
    return OrderBook(symbol=symbol, bids=bids, asks=asks)


class CoinbaseFeed:
    """Lightweight public Coinbase L2 order book poller with parallel multi-symbol fetch."""

    BASE_URL = "https://api.exchange.coinbase.com"

    def __init__(self, history_len: int = 20, timeout: float = 2.5, quote: str = "USD"):
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "crokbot-trading/0.4"})
        self.timeout = timeout
        self.quote = quote
        self._history: Dict[str, Deque[float]] = {}
        self._history_len = history_len
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=2)

    def fetch_book(self, symbol: str, depth: int = 5) -> Optional[OrderBook]:
        product = to_coinbase_product(symbol, self.quote)
        try:
            resp = requests.get(
                f"{self.BASE_URL}/products/{product}/book",
                params={"level": 2},
                headers={"User-Agent": "crokbot-trading/0.4"},
                timeout=self.timeout,
            )
            if resp.status_code != 200:
                return None
            book = parse_coinbase_book(symbol, resp.json(), depth=depth)
            if book.best_bid is None or book.best_ask is None:
                return None
            mid = (book.best_bid + book.best_ask) / 2.0
            with self._lock:
                hist = self._history.setdefault(symbol, deque(maxlen=self._history_len))
                hist.append(mid)
            return book
        except Exception:
            return None

    def fetch_books(self, symbols: Sequence[str], depth: int = 5) -> Dict[str, Optional[OrderBook]]:
        """Fetch L2 order books for multiple symbols concurrently."""
        futs = {sym: self._pool.submit(self.fetch_book, sym, depth) for sym in symbols}
        out: Dict[str, Optional[OrderBook]] = {}
        for sym, fut in futs.items():
            try:
                out[sym] = fut.result(timeout=self.timeout + 1.0)
            except Exception:
                out[sym] = None
        return out

    def prices(self, symbol: str) -> List[float]:
        with self._lock:
            return list(self._history.get(symbol, ()))
