"""External world-event news, macro calendar, derivatives funding, and session context.

Automatically ingests live breaking headlines every 60 seconds from redundant,
unauthenticated public RSS feeds (Google Macro/Crypto News, CoinDesk,
Cointelegraph, CNBC World Economy), deduplicates across feeds, applies recency
decay, classifies severity/sentiment, and pushes live context updates to the
desk and WebSocket dashboard.
"""
from __future__ import annotations

import email.utils
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Callable, Dict, List, Optional, Sequence, Tuple, Union

import requests

from .fear_greed import FearGreedState, get_fear_greed_index
from .macro_calendar import in_macro_blackout

LIVE_RSS_FEEDS: Tuple[Tuple[str, str], ...] = (
    (
        "macro_crypto",
        "https://news.google.com/rss/search?q=(Bitcoin+OR+Ethereum+OR+Coinbase+OR+%22Federal+Reserve%22+OR+FOMC+OR+CPI+OR+SEC+crypto+OR+tariff)+when:2h&hl=en-US&gl=US&ceid=US:en",
    ),
    ("coindesk", "https://www.coindesk.com/arc/outboundfeeds/rss/"),
    ("cointelegraph", "https://cointelegraph.com/rss"),
    ("cnbc_econ", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=20910258"),
)

_CRITICAL_BEARISH_KEYWORDS = (
    "hack",
    "hacked",
    "exploit",
    "exploited",
    "depeg",
    "depegs",
    "insolvency",
    "bankrupt",
    "bankruptcy",
    "withdrawals halted",
    "emergency rate hike",
    "exchange halt",
)

_HIGH_BEARISH_KEYWORDS = (
    "sec sues",
    "lawsuit",
    "ban",
    "crackdown",
    "sanction",
    "war",
    "missile",
    "escalation",
    "tariff",
    "crash",
    "liquidation",
    "selloff",
    "hawkish",
    "default",
)

_HIGH_MACRO_KEYWORDS = (
    "fomc",
    "cpi",
    "fed",
    "powell",
    "interest rate",
    "inflation",
    "nonfarm",
    "payroll",
    "ppi",
    "central bank",
)

_BULLISH_KEYWORDS = (
    "etf inflow",
    "etf approved",
    "rate cut",
    "dovish",
    "institutional adoption",
    "strategic reserve",
    "record inflow",
    "rally",
    "surge",
)

_IMPACT_ORDER = ("none", "low", "medium", "high", "critical")
_IMPACT_RANK = {k: i for i, k in enumerate(_IMPACT_ORDER)}


def _compile_word_regex(phrases: Sequence[str]) -> re.Pattern[str]:
    escaped = [re.escape(p) for p in phrases]
    return re.compile(r"\b(?:" + "|".join(escaped) + r")\b", re.IGNORECASE)


_RE_CRITICAL_BEARISH = _compile_word_regex(_CRITICAL_BEARISH_KEYWORDS)
_RE_HIGH_BEARISH = _compile_word_regex(_HIGH_BEARISH_KEYWORDS)
_RE_HIGH_MACRO = _compile_word_regex(_HIGH_MACRO_KEYWORDS)
_RE_BULLISH = _compile_word_regex(_BULLISH_KEYWORDS)
_RE_SECURITY_SUB = _compile_word_regex(("hack", "hacked", "exploit", "exploited", "withdrawals halted"))
_RE_REGULATORY_SUB = _compile_word_regex(("sec", "ban", "crackdown", "lawsuit", "sanction"))
_RE_GEOPOLITICAL_SUB = _compile_word_regex(("war", "missile", "escalation", "tariff"))
_RE_ETF_WORD = _compile_word_regex(("etf", "etfs"))
_RE_ETF_BULL_ACTION = _compile_word_regex(("inflow", "inflows", "approved", "launch", "surge", "surges"))


@dataclass(frozen=True)
class NewsItem:
    title: str
    published_ts: float


@dataclass
class ExternalContext:
    fear_greed_index: Optional[float] = None
    fear_greed_label: str = "unknown"
    news_sentiment: str = "neutral"     # bullish | bearish | neutral
    news_impact: str = "none"           # critical | high | medium | low | none
    news_headlines: List[str] = field(default_factory=list)
    news_event_types: List[str] = field(default_factory=list)
    session_window: str = "us_market_open"
    crypto_24_7: bool = True
    market_schedule: str = "24/7"
    macro_blackout: bool = False
    macro_event: str = ""
    perp_funding_bps: float = 0.0
    perp_crowding: str = "neutral"      # crowded_long | crowded_short | neutral
    updated_at: float = 0.0

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


def parse_rss_feed(xml_bytes: bytes, default_ts: float, max_items: int = 8) -> List[NewsItem]:
    """Parse standard RSS 2.0 XML bytes into timestamped ``NewsItem`` records."""
    if not xml_bytes:
        return []
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return []

    out: List[NewsItem] = []
    for item in root.findall(".//item")[:max_items]:
        title = (item.findtext("title") or "").strip()
        if not title:
            continue
        pub_raw = (item.findtext("pubDate") or "").strip()
        pub_ts = default_ts
        if pub_raw:
            try:
                dt = email.utils.parsedate_to_datetime(pub_raw)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                pub_ts = dt.timestamp()
            except Exception:
                pub_ts = default_ts
        out.append(NewsItem(title=title, published_ts=pub_ts))
    return out


def current_session_window(now: Optional[datetime] = None, crypto_24_7: bool = True) -> str:
    """Classify current UTC time into crypto liquidity windows (24/7 continuous when crypto_24_7=True)."""
    dt = now or datetime.now(timezone.utc)
    if dt.weekday() >= 5:
        return "crypto_24_7_weekend" if crypto_24_7 else "weekend_thin"
    h = dt.hour
    if 13 <= h < 17:
        return "us_market_open"
    if 17 <= h < 21:
        return "us_afternoon"
    if 7 <= h < 13:
        return "eu_session"
    return "asia_session"


def _normalize_headline(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def classify_news_headlines(headlines: Sequence[str]) -> Tuple[str, str, List[str]]:
    """Deterministically classify un-dated headlines into (impact, sentiment, event_types)."""
    if not headlines:
        return "none", "neutral", []

    max_impact = "low"
    bear_score = 0
    bull_score = 0
    event_types: List[str] = []

    def _add_type(t: str) -> None:
        if t not in event_types:
            event_types.append(t)

    for raw in headlines:
        text = raw.lower()
        if _RE_CRITICAL_BEARISH.search(text):
            if _IMPACT_RANK["critical"] > _IMPACT_RANK[max_impact]:
                max_impact = "critical"
            bear_score += 3
            if _RE_SECURITY_SUB.search(text):
                _add_type("security_hack")
            else:
                _add_type("market_shock")

        if _RE_HIGH_BEARISH.search(text):
            if _IMPACT_RANK["high"] > _IMPACT_RANK[max_impact]:
                max_impact = "high"
            bear_score += 2
            if _RE_REGULATORY_SUB.search(text):
                _add_type("regulatory")
            elif _RE_GEOPOLITICAL_SUB.search(text):
                _add_type("geopolitical")

        if _RE_HIGH_MACRO.search(text):
            if _IMPACT_RANK["high"] > _IMPACT_RANK[max_impact]:
                max_impact = "high"
            _add_type("macro_fed")

        has_etf = bool(_RE_ETF_WORD.search(text))
        is_bull_etf = has_etf and bool(_RE_ETF_BULL_ACTION.search(text))
        if is_bull_etf or bool(_RE_BULLISH.search(text)):
            if _IMPACT_RANK["medium"] > _IMPACT_RANK[max_impact]:
                max_impact = "medium"
            bull_score += 2
            if has_etf:
                _add_type("etf_institutional")

    if not event_types:
        event_types.append("general")

    if bear_score > bull_score:
        sentiment = "bearish"
    elif bull_score > bear_score:
        sentiment = "bullish"
    else:
        sentiment = "neutral"

    return max_impact, sentiment, event_types


def _decay_impact(impact: str, age_seconds: float, half_life_sec: float = 1800.0, max_age_sec: float = 7200.0) -> str:
    if age_seconds > max_age_sec:
        return "none"
    idx = _IMPACT_RANK.get(impact, 0)
    if age_seconds > half_life_sec and idx > 0:
        idx = max(0, idx - 1)
    return _IMPACT_ORDER[idx]


def classify_dated_news(
    items: Sequence[NewsItem],
    now_ts: Optional[float] = None,
    half_life_sec: float = 1800.0,
    max_age_sec: float = 7200.0,
) -> Tuple[str, str, List[str], List[NewsItem]]:
    """Deduplicate headlines, apply recency decay, and return (impact, sentiment, types, fresh_items)."""
    now = time.time() if now_ts is None else now_ts
    dedup_map: Dict[str, NewsItem] = {}
    for it in items:
        clean_title = it.title.strip()
        if not clean_title:
            continue
        key = _normalize_headline(clean_title)
        prev = dedup_map.get(key)
        if prev is None or it.published_ts > prev.published_ts:
            dedup_map[key] = NewsItem(title=clean_title, published_ts=it.published_ts)

    fresh: List[NewsItem] = [
        it for it in sorted(dedup_map.values(), key=lambda x: x.published_ts, reverse=True)
        if (now - it.published_ts) <= max_age_sec
    ]
    if not fresh:
        return "none", "neutral", [], []

    best_impact = "none"
    bear_votes = 0
    bull_votes = 0
    types: List[str] = []
    for it in fresh:
        imp, sent, it_types = classify_news_headlines([it.title])
        decayed = _decay_impact(imp, max(0.0, now - it.published_ts), half_life_sec, max_age_sec)
        if _IMPACT_RANK[decayed] > _IMPACT_RANK[best_impact]:
            best_impact = decayed
        if sent == "bearish":
            bear_votes += _IMPACT_RANK[decayed]
        elif sent == "bullish":
            bull_votes += _IMPACT_RANK[decayed]
        for t in it_types:
            if t not in types:
                types.append(t)

    sentiment = "bearish" if bear_votes > bull_votes else ("bullish" if bull_votes > bear_votes else "neutral")
    return best_impact, sentiment, types, fresh


def classify_perp_funding(funding_bps: float, threshold_bps: float = 3.0) -> str:
    if funding_bps >= threshold_bps:
        return "crowded_long"
    if funding_bps <= -threshold_bps:
        return "crowded_short"
    return "neutral"


class ExternalContextProvider:
    """Automatically polls & caches live RSS breaking news, Fear & Greed, macro blackout, and funding."""

    def __init__(
        self,
        enable_network: bool = True,
        ttl_seconds: float = 60.0,
        macro_before_min: float = 15.0,
        macro_after_min: float = 30.0,
        macro_events: str = "",
        crypto_24_7: bool = True,
        session: Optional[requests.Session] = None,
        on_update: Optional[Callable[[ExternalContext], None]] = None,
    ):
        self.enable_network = enable_network
        self.ttl_seconds = ttl_seconds
        self.macro_before_min = macro_before_min
        self.macro_after_min = macro_after_min
        self.macro_events = macro_events
        self.crypto_24_7 = bool(crypto_24_7)
        self._session = session or requests.Session()
        self.on_update = on_update
        self._last_fetch: float = 0.0
        self._manual_items: List[NewsItem] = []
        self._cached_items: List[NewsItem] = []
        self._cached_fg: Optional[FearGreedState] = None
        self._cached_funding_bps: float = 0.0
        self._last_sig: Tuple[str, str, Tuple[str, ...]] = ("none", "neutral", ())

    def inject_news(self, headline: str, published_ts: Optional[float] = None) -> None:
        """Programmatic webhook / test injection hook."""
        clean = headline.strip()
        if clean:
            ts = time.time() if published_ts is None else published_ts
            self._manual_items.insert(0, NewsItem(title=clean, published_ts=ts))
            self._manual_items = self._manual_items[:5]

    def clear_manual_news(self) -> None:
        self._manual_items.clear()

    def _fetch_public_news(self, now_ts: float, timeout: float = 2.5) -> List[NewsItem]:
        collected: List[NewsItem] = []
        headers = {"User-Agent": "Mozilla/5.0 crokbot/0.4"}
        for _, url in LIVE_RSS_FEEDS:
            try:
                resp = self._session.get(url, headers=headers, timeout=timeout)
                if resp.status_code == 200 and resp.content:
                    collected.extend(parse_rss_feed(resp.content, default_ts=now_ts, max_items=6))
            except Exception:
                continue
        return collected

    def _fetch_perp_funding_bps(self, timeout: float = 2.5) -> Optional[float]:
        """Fetch public BTC perpetual 8h funding rate in bps (OKX public endpoint)."""
        try:
            resp = self._session.get(
                "https://www.okx.com/api/v5/public/funding-rate",
                params={"instId": "BTC-USDT-SWAP"},
                timeout=timeout,
            )
            if resp.status_code == 200:
                data = resp.json().get("data", [])
                if data:
                    rate = float(data[0].get("fundingRate", 0.0) or 0.0)
                    return round(rate * 10_000.0, 4)
        except Exception:
            pass
        return None

    def get_context(self, now: Optional[Union[datetime, float]] = None) -> ExternalContext:
        if isinstance(now, datetime):
            dt = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
            now_ts = dt.timestamp()
        elif isinstance(now, (int, float)):
            now_ts = float(now)
            dt = datetime.fromtimestamp(now_ts, tz=timezone.utc)
        else:
            now_ts = time.time()
            dt = datetime.fromtimestamp(now_ts, tz=timezone.utc)

        if self.enable_network and (now_ts - self._last_fetch) >= self.ttl_seconds:
            self._last_fetch = now_ts
            fg = get_fear_greed_index(ttl_seconds=max(self.ttl_seconds, 300.0))
            if fg is not None:
                self._cached_fg = fg
            fetched = self._fetch_public_news(now_ts=now_ts)
            if fetched:
                self._cached_items = fetched
            funding = self._fetch_perp_funding_bps()
            if funding is not None:
                self._cached_funding_bps = funding

        combined = self._manual_items + self._cached_items
        impact, sentiment, types, fresh = classify_dated_news(combined, now_ts=now_ts)
        fg_idx = self._cached_fg.index if self._cached_fg else None
        fg_label = self._cached_fg.classification if self._cached_fg else "unknown"
        blackout, macro_label = in_macro_blackout(
            now=dt,
            before_min=self.macro_before_min,
            after_min=self.macro_after_min,
            extra_events=self.macro_events,
        )

        top_headlines = [it.title for it in fresh[:5]]
        ctx = ExternalContext(
            fear_greed_index=fg_idx,
            fear_greed_label=fg_label,
            news_sentiment=sentiment,
            news_impact=impact,
            news_headlines=top_headlines,
            news_event_types=types,
            session_window=current_session_window(dt, crypto_24_7=self.crypto_24_7),
            crypto_24_7=self.crypto_24_7,
            market_schedule="24/7" if self.crypto_24_7 else "session_gated",
            macro_blackout=blackout,
            macro_event=macro_label,
            perp_funding_bps=self._cached_funding_bps,
            perp_crowding=classify_perp_funding(self._cached_funding_bps),
            updated_at=now_ts,
        )

        new_sig = (impact, sentiment, tuple(top_headlines))
        if new_sig != self._last_sig:
            self._last_sig = new_sig
            if self.on_update is not None:
                try:
                    self.on_update(ctx)
                except Exception:
                    pass

        return ctx
