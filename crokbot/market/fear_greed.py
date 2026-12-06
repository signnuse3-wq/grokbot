"""Fear & Greed Index integration for crypto market timing.

The Fear & Greed Index helps time market entries/exits by 
identifying overbought/oversold conditions in crypto markets.
"""
from __future__ import annotations

import time
from typing import Dict, Optional
from dataclasses import dataclass


# Fear & Greed Index thresholds
FEAR = 0.0
NEUTRAL = 50.0
GREED = 100.0

EXTREME_FEAR_MIN = 0.0
EXTREME_FEAR_MAX = 20.0

HIGH_FEAR_MIN = 20.0
HIGH_FEAR_MAX = 40.0

HIGH_GREED_MIN = 60.0
HIGH_GREED_MAX = 80.0

EXTREME_GREED_MIN = 80.0
EXTREME_GREED_MAX = 100.0


@dataclass
class FearGreedState:
    """Current fear/greed market sentiment."""
    index: float
    timestamp: float
    classification: str
    previous_index: Optional[float] = None
    
    @property
    def is_extreme_fear(self) -> bool:
        return EXTREME_FEAR_MIN <= self.index <= EXTREME_FEAR_MAX
    
    @property
    def is_extreme_greed(self) -> bool:
        return EXTREME_GREED_MIN <= self.index <= EXTREME_GREED_MAX
    
    @property
    def is_high_fear(self) -> bool:
        return HIGH_FEAR_MIN <= self.index <= HIGH_FEAR_MAX
    
    @property
    def is_high_greed(self) -> bool:
        return HIGH_GREED_MIN <= self.index <= HIGH_GREED_MAX


_FG_CACHE: Dict[str, object] = {"state": None, "ts": 0.0}


def get_fear_greed_index(ttl_seconds: float = 300.0, timeout: float = 3.0) -> Optional[FearGreedState]:
    """Fetch current Crypto Fear & Greed Index from Alternative.me with TTL cache.

    Returns cached FearGreedState or None if unavailable.
    """
    now = time.time()
    cached = _FG_CACHE.get("state")
    if cached is not None and (now - float(_FG_CACHE.get("ts", 0.0))) < ttl_seconds:
        return cached  # type: ignore[return-value]

    try:
        import requests

        resp = requests.get("https://api.alternative.me/fng/?limit=2", timeout=timeout)
        if resp.status_code == 200:
            rows = resp.json().get("data", [])
            if rows:
                idx = float(rows[0]["value"])
                prev = float(rows[1]["value"]) if len(rows) > 1 else None
                state = FearGreedState(
                    index=idx,
                    timestamp=now,
                    classification=classify_sentiment(idx),
                    previous_index=prev,
                )
                _FG_CACHE["state"] = state
                _FG_CACHE["ts"] = now
                return state
    except Exception:
        pass
    return cached  # type: ignore[return-value]


def classify_sentiment(index: float) -> str:
    """Classify sentiment based on index value."""
    if EXTREME_FEAR_MIN <= index <= EXTREME_FEAR_MAX:
        return "extreme_fear"
    elif HIGH_FEAR_MIN <= index <= HIGH_FEAR_MAX:
        return "high_fear"
    elif NEUTRAL - 10 <= index <= NEUTRAL + 10:
        return "neutral"
    elif HIGH_GREED_MIN <= index <= HIGH_GREED_MAX:
        return "high_greed"
    elif EXTREME_GREED_MIN <= index <= EXTREME_GREED_MAX:
        return "extreme_greed"
    else:
        return "unknown"


def sentiment_adjusted_policy(base_policy: Dict, index: float) -> Dict:
    """Adjust trading policy based on market sentiment.
    
    Args:
        base_policy: Current policy parameters
        index: Fear & Greed Index value (0-100)
        
    Returns:
        Adjusted policy
    """
    adjusted = base_policy.copy()
    
    if EXTREME_FEAR_MIN <= index <= EXTREME_FEAR_MAX:
        # Extreme fear = buying opportunity
        adjusted["position_multiplier"] = adjusted.get("position_multiplier", 1.0) * 1.2
        adjusted["confidence_floor"] = adjusted.get("confidence_floor", 0.6) - 0.1
    elif EXTREME_GREED_MIN <= index <= EXTREME_GREED_MAX:
        # Extreme greed = reduce exposure
        adjusted["position_multiplier"] = adjusted.get("position_multiplier", 1.0) * 0.7
        adjusted["confidence_floor"] = adjusted.get("confidence_floor", 0.6) + 0.1
    elif HIGH_FEAR_MIN <= index <= HIGH_FEAR_MAX:
        # High fear = cautious buying
        adjusted["position_multiplier"] = adjusted.get("position_multiplier", 1.0) * 1.1
    elif HIGH_GREED_MIN <= index <= HIGH_GREED_MAX:
        # High greed = tighten risk
        adjusted["position_multiplier"] = adjusted.get("position_multiplier", 1.0) * 0.85
    
    return adjusted


def generate_sentiment_alert(index: Optional[float]) -> Optional[str]:
    """Generate alert message for extreme sentiment levels.
    
    Args:
        index: Current Fear & Greed Index
        
    Returns:
        Alert message or None
    """
    if index is None:
        return None
    
    if EXTREME_FEAR_MIN <= index <= EXTREME_FEAR_MAX:
        return f"🚨 EXTREME FEAR: Index {index:.0f} - Potential buying opportunity"
    elif EXTREME_GREED_MIN <= index <= EXTREME_GREED_MAX:
        return f"🔥 EXTREME GREED: Index {index:.0f} - Consider reducing exposure"
    elif HIGH_FEAR_MIN <= index <= HIGH_FEAR_MAX:
        return f"⚠️ HIGH FEAR: Index {index:.0f} - Accumulating opportunities"
    elif HIGH_GREED_MIN <= index <= HIGH_GREED_MAX:
        return f"💰 HIGH GREED: Index {index:.0f} - Market euphoria, cautious trades"
    
    return None


# Mock implementation for testing
def mock_fear_greed_source() -> float:
    """Generate mock sentiment index for testing.
    
    Uses price momentum to simulate sentiment.
    """
    # In production, this would be real market data
    # For testing, return neutral
    return 50.0