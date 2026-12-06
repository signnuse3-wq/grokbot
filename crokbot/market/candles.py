"""Coinbase public OHLCV candles (unauthenticated).

``GET https://api.exchange.coinbase.com/products/{product}/candles?granularity=N``
returns ``[[time, low, high, open, close, volume], ...]`` newest-first, max 300
rows per request. Allowed granularities: 60, 300, 900, 3600, 21600, 86400.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

import requests

from .coinbase import to_coinbase_product

ALLOWED_GRANULARITIES = (60, 300, 900, 3600, 21600, 86400)


@dataclass(frozen=True)
class Candle:
    ts: int          # bar open time, unix seconds (UTC)
    open: float
    high: float
    low: float
    close: float
    volume: float


def parse_candles(rows: Sequence[Sequence[float]]) -> List[Candle]:
    """Coinbase rows -> Candles sorted oldest-first, de-duplicated by timestamp."""
    seen: Dict[int, Candle] = {}
    for r in rows:
        if len(r) < 6:
            continue
        ts = int(r[0])
        seen[ts] = Candle(ts=ts, low=float(r[1]), high=float(r[2]), open=float(r[3]),
                          close=float(r[4]), volume=float(r[5]))
    return [seen[k] for k in sorted(seen)]


class CoinbaseCandleFeed:
    """Candle fetcher with a per-(symbol, granularity) TTL cache."""

    BASE_URL = "https://api.exchange.coinbase.com"

    def __init__(self, timeout: float = 5.0, ttl_seconds: float = 30.0, quote: str = "USD"):
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "crokbot-trading/0.3"})
        self.timeout = timeout
        self.ttl = ttl_seconds
        self.quote = quote
        self._cache: Dict[Tuple[str, int], Tuple[float, List[Candle]]] = {}

    def _get(self, product: str, granularity: int, start: Optional[int] = None,
             end: Optional[int] = None) -> List[Candle]:
        params: Dict[str, object] = {"granularity": granularity}
        if start is not None and end is not None:
            params["start"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(start))
            params["end"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(end))
        resp = self.session.get(f"{self.BASE_URL}/products/{product}/candles",
                                params=params, timeout=self.timeout)
        resp.raise_for_status()
        return parse_candles(resp.json())

    def fetch(self, symbol: str, granularity: int) -> List[Candle]:
        """Latest ~300 bars (cached). Returns [] when offline."""
        if granularity not in ALLOWED_GRANULARITIES:
            raise ValueError(f"granularity {granularity} not in {ALLOWED_GRANULARITIES}")
        key = (symbol, granularity)
        now = time.time()
        hit = self._cache.get(key)
        if hit and now - hit[0] < self.ttl:
            return hit[1]
        try:
            candles = self._get(to_coinbase_product(symbol, self.quote), granularity)
        except Exception:
            return hit[1] if hit else []
        self._cache[key] = (now, candles)
        return candles

    def history(self, symbol: str, granularity: int, days: float) -> List[Candle]:
        """Paginated historical bars covering the last *days* days (for backtests)."""
        end = int(time.time())
        start = end - int(days * 86400)
        product = to_coinbase_product(symbol, self.quote)
        out: Dict[int, Candle] = {}
        step = granularity * 300
        cursor = start
        while cursor < end:
            chunk_end = min(cursor + step, end)
            for c in self._get(product, granularity, cursor, chunk_end):
                out[c.ts] = c
            cursor = chunk_end
            time.sleep(0.2)  # stay well under public rate limits
        return [out[k] for k in sorted(out)]


def closed_only(candles: Sequence[Candle], granularity: int, now: Optional[float] = None) -> List[Candle]:
    """Drop the still-forming last bar so signals never peek at incomplete data."""
    now = time.time() if now is None else now
    return [c for c in candles if c.ts + granularity <= now]
