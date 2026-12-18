"""Wall-clock <-> absolute-instant conversion that follows IANA DST rules.

A local time that is skipped (spring forward) resolves to ``None``. A local time
that occurs twice (fall back) resolves to the first occurrence (fold=0), which is
the one before the clocks change.
"""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo


def resolve_local(naive, tz_name):
    """Return an aware UTC datetime for a naive wall-clock time, or ``None``."""
    tz = ZoneInfo(tz_name)
    earlier = naive.replace(tzinfo=tz, fold=0)
    utc = earlier.astimezone(timezone.utc)
    if utc.astimezone(tz).replace(tzinfo=None) != naive:
        return None
    return utc


def resolve_local_pushing_forward(naive, tz_name):
    """Return the UTC instant for a wall-clock time that may not exist.

    Ambiguous times resolve to the first occurrence (fold=0). A skipped time is
    pushed forward by the size of the gap, matching how zoneinfo maps fold=0.
    This is the rule used for a day's closing instant.
    """
    tz = ZoneInfo(tz_name)
    return naive.replace(tzinfo=tz, fold=0).astimezone(timezone.utc)


def render_local(utc_dt, tz_name):
    """Render an instant as RFC 3339 in the restaurant's zone, e.g. +02:00."""
    return utc_dt.astimezone(ZoneInfo(tz_name)).isoformat()
