"""When to send: pure functions over UTC instants and India Standard Time.

India has no daylight saving, so IST is a fixed +05:30 and every local time exists
exactly once: no skipped or doubled hours to handle.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
DAY_MIN = 24 * 60
# Retries after a failed send (then the delivery is marked failed).
_BACKOFF_MIN = (1, 5, 30, 120)
# A delivery being sent is claimed for this long; a crashed sender's claim then lapses.
CLAIM = timedelta(minutes=10)
DIGEST_WEEKDAY = 0  # Monday
DIGEST_HOUR = 9
DIGEST_DAYS = 14


def ist(t: datetime) -> datetime:
    return t.astimezone(IST)


def today_ist(now: datetime) -> date:
    return ist(now).date()


def remind_at(due: date, days_before: int, hour: int) -> datetime:
    """``days_before`` days before ``due``, at ``hour``:00 IST, as UTC."""
    local = datetime.combine(due - timedelta(days=days_before), time(hour), IST)
    return local.astimezone(UTC)


def in_quiet(t: datetime, start: int, end: int) -> bool:
    """Quiet hours are minutes after midnight IST. start > end spans midnight
    (21:00–08:00); start == end means no quiet hours."""
    if start == end:
        return False
    m = ist(t).hour * 60 + ist(t).minute
    return start <= m < end if start < end else (m >= start or m < end)


def next_allowed(t: datetime, start: int, end: int) -> datetime:
    """``t`` if it is outside quiet hours, else the end of this quiet period."""
    if not in_quiet(t, start, end):
        return t
    local = ist(t)
    end_today = datetime.combine(local.date(), time(end // 60, end % 60), IST)
    nxt = end_today if end_today > local else end_today + timedelta(days=1)
    return nxt.astimezone(UTC)


def first_send(
    now: datetime, due: date, days_before: int, hour: int, start: int, end: int
) -> datetime | None:
    """The first send time, or None if the due date has passed or no allowed time is left
    before the end of the due day."""
    if due < today_ist(now):
        return None
    t = max(remind_at(due, days_before, hour), now)
    t = next_allowed(t, start, end)
    last = datetime.combine(due, time(23, 59), IST).astimezone(UTC)
    return t if t <= last else None


def backoff(attempts: int) -> timedelta | None:
    """Delay before retry number ``attempts`` (1-based), or None when out of retries."""
    if attempts < 1 or attempts > len(_BACKOFF_MIN):
        return None
    return timedelta(minutes=_BACKOFF_MIN[attempts - 1])


def digest_due(now: datetime, last: date | None) -> bool:
    """The weekly digest goes on Monday from 09:00 IST, once."""
    local = ist(now)
    return local.weekday() == DIGEST_WEEKDAY and local.hour >= DIGEST_HOUR and last != local.date()


def parse_hhmm(v: str) -> int:
    hh, mm = v.split(":")
    h, m = int(hh), int(mm)
    if not (0 <= h < 24 and 0 <= m < 60):
        raise ValueError("time out of range")
    return h * 60 + m


def hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"
