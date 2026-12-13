"""Granularitate pentru grafice: împarte un interval în găleți (15 min ... lună), în fusul local.

Specificația unei găleți e fie un număr de secunde (int), fie 'd' (zi), 'w' (săptămână, de luni) sau 'm' (lună).
"""
from __future__ import annotations

import re
from bisect import bisect_right
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

NAMED = {"15m": 900, "30m": 1800, "1h": 3600, "3h": 10800, "6h": 21600, "12h": 43200, "1d": "d", "1w": "w", "1m": "m"}
MAX_BUCKETS = 3000


def parse_gran(g: str):
    """'1h' -> 3600, '1d' -> 'd', '144s' -> 144. Ridică ValueError dacă nu o cunoaște."""
    if g in NAMED:
        return NAMED[g]
    m = re.fullmatch(r"(\d{2,6})s", g or "")
    if m:
        return int(m.group(1))
    raise ValueError("Granularitate necunoscută: " + str(g))


def gran_name(spec) -> str:
    for k, v in NAMED.items():
        if v == spec:
            return k
    return f"{spec}s"


def auto_history(span: int):
    if span <= 45 * 86400:
        want = span / 600
        return next((n for n in (120, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200) if n >= want), 43200)
    return "d" if span <= 800 * 86400 else "w"


def auto_runtime(span: int, min_day: bool = False):
    spec = 3600 if span <= 2 * 86400 else "d" if span <= 100 * 86400 else "w" if span <= 800 * 86400 else "m"
    return "d" if (min_day and spec == 3600) else spec


def bucket_start(ts: int, spec, tz: ZoneInfo) -> int:
    dt = datetime.fromtimestamp(ts, tz)
    mid = dt.replace(hour=0, minute=0, second=0, microsecond=0)
    if spec == "d":
        return int(mid.timestamp())
    if spec == "w":
        return int((mid - timedelta(days=mid.weekday())).timestamp())
    if spec == "m":
        return int(mid.replace(day=1).timestamp())
    m = int(mid.timestamp())
    return m + ((ts - m) // spec) * spec


def next_start(start: int, spec, tz: ZoneInfo) -> int:
    if isinstance(spec, int):
        return start + spec
    dt = datetime.fromtimestamp(start, tz)
    if spec == "d":
        n = dt + timedelta(days=1)
    elif spec == "w":
        n = dt + timedelta(days=7)
    else:
        n = (dt.replace(day=1) + timedelta(days=32)).replace(day=1)
    return int(n.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())


def plan(t_from: int, t_to: int, spec, tz: ZoneInfo) -> list[tuple[int, int]]:
    """Lista (început, sfârșit) a găleților care acoperă [t_from, t_to]. Ridică ValueError dacă sunt prea multe."""
    out: list[tuple[int, int]] = []
    s = bucket_start(t_from, spec, tz)
    while s < t_to:
        n = next_start(s, spec, tz)
        out.append((s, n))
        if len(out) > MAX_BUCKETS:
            raise ValueError("Prea multe puncte pentru granularitatea aleasă: alege o granularitate mai mare sau un interval mai scurt.")
        s = n
    return out


def heat_by_bucket(cycles: list[dict], buckets: list[tuple[int, int]], now: int) -> tuple[list[int], list[int]]:
    """Secundele de funcționare a centralei și numărul de porniri în fiecare găleată, din cicluri."""
    secs = [0] * len(buckets)
    starts_n = [0] * len(buckets)
    if not buckets:
        return secs, starts_n
    starts = [b[0] for b in buckets]
    for c in cycles:
        s0 = c["start_ts"]
        i0 = bisect_right(starts, s0) - 1
        if 0 <= i0 < len(buckets) and s0 < buckets[i0][1]:
            starts_n[i0] += 1
        s, e = max(s0, starts[0]), min(c["end_ts"] or now, buckets[-1][1])
        if e <= s:
            continue
        i = bisect_right(starts, s) - 1
        while i < len(buckets) and buckets[i][0] < e:
            a, b = max(s, buckets[i][0]), min(e, buckets[i][1])
            secs[i] += max(0, b - a)
            i += 1
    return secs, starts_n
