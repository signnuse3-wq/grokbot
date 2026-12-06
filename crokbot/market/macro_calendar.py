"""Scheduled US macro release calendar & blackout gate.

Scheduled releases (FOMC rate decisions, US Non-Farm Payrolls, CPI/PCE) create
predictable liquidity vacuums and whipsaws on Coinbase BTC/ETH books. The desk
blocks NEW entries inside ``[-before_min, +after_min]`` around each event while
keeping protective stops active.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import List, Optional, Tuple, Union

TimeLike = Union[datetime, float, int, None]

# Official 2026 Federal Reserve FOMC announcement dates (second day, 14:00 ET)
FOMC_DECISION_DATES: Tuple[Tuple[int, int, int], ...] = (
    (2026, 1, 28),
    (2026, 3, 18),
    (2026, 4, 29),
    (2026, 6, 17),
    (2026, 7, 29),
    (2026, 9, 16),
    (2026, 10, 28),
    (2026, 12, 9),
)


def _to_utc(now: TimeLike = None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if isinstance(now, (int, float)):
        return datetime.fromtimestamp(float(now), tz=timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


def _nth_weekday_of_month(year: int, month: int, weekday: int, n: int) -> date:
    """weekday: Monday=0 .. Sunday=6; n is 1-based."""
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _is_us_dst(d: date) -> bool:
    """US Daylight Saving Time: 2nd Sunday in March through 1st Sunday in November."""
    dst_start = _nth_weekday_of_month(d.year, 3, 6, 2)
    dst_end = _nth_weekday_of_month(d.year, 11, 6, 1)
    return dst_start <= d < dst_end


def _et_to_utc(d: date, hour_et: int, minute_et: int) -> datetime:
    utc_offset_hours = 4 if _is_us_dst(d) else 5
    return datetime(d.year, d.month, d.day, hour_et + utc_offset_hours, minute_et, tzinfo=timezone.utc)


def scheduled_events_near(dt_utc: datetime, extra_events: str = "") -> List[Tuple[datetime, str]]:
    """Return scheduled macro events within +/- 2 days of ``dt_utc``."""
    events: List[Tuple[datetime, str]] = []

    for y, m, day in FOMC_DECISION_DATES:
        d = date(y, m, day)
        if abs((d - dt_utc.date()).days) <= 2:
            events.append((_et_to_utc(d, 14, 0), f"FOMC Rate Decision ({d.isoformat()})"))

    # US Non-Farm Payrolls: first Friday (weekday=4) of each month at 08:30 ET
    for month_shift in (-1, 0, 1):
        y = dt_utc.year
        m = dt_utc.month + month_shift
        if m < 1:
            y -= 1
            m += 12
        elif m > 12:
            y += 1
            m -= 12
        nfp_date = _nth_weekday_of_month(y, m, 4, 1)
        if abs((nfp_date - dt_utc.date()).days) <= 2:
            events.append((_et_to_utc(nfp_date, 8, 30), f"US NFP Payrolls ({nfp_date.isoformat()})"))

    # Operator-supplied ISO-8601 UTC timestamps (e.g. CPI/PCE releases)
    if extra_events.strip():
        for raw in extra_events.split(","):
            tok = raw.strip()
            if not tok:
                continue
            label = "Custom Macro Release"
            if "|" in tok:
                tok, label = [p.strip() for p in tok.split("|", 1)]
            try:
                iso = tok.replace("Z", "+00:00")
                ev_dt = datetime.fromisoformat(iso)
                if ev_dt.tzinfo is None:
                    ev_dt = ev_dt.replace(tzinfo=timezone.utc)
                else:
                    ev_dt = ev_dt.astimezone(timezone.utc)
                events.append((ev_dt, f"{label} ({ev_dt.strftime('%Y-%m-%d %H:%MZ')})"))
            except ValueError:
                continue

    return events


def in_macro_blackout(
    now: TimeLike = None,
    before_min: float = 15.0,
    after_min: float = 30.0,
    extra_events: str = "",
) -> Tuple[bool, str]:
    """Return ``(True, event_label)`` if ``now`` is inside a macro release blackout window."""
    dt = _to_utc(now)
    pre = timedelta(minutes=max(0.0, before_min))
    post = timedelta(minutes=max(0.0, after_min))
    for ev_dt, label in scheduled_events_near(dt, extra_events=extra_events):
        if (ev_dt - pre) <= dt <= (ev_dt + post):
            return True, label
    return False, ""
