"""Meteo exterior prin Open-Meteo (fără cheie API, date CC BY 4.0, uz necomercial).

Folosește modelul "best match": Open-Meteo alege automat modelul cu rezoluția cea mai bună
pentru locația aleasă (modele ale serviciilor meteo naționale, de ex. DWD ICON și ECMWF).
Date: past_days=10 (valori trecute) + prognoză 10 zile, în fusul orar al locației.
"""
from __future__ import annotations

import calendar
import os
import threading
import time
from datetime import date, datetime, timedelta, timezone

import httpx

FORECAST_URL = os.environ.get("OPEN_METEO_URL", "https://api.open-meteo.com/v1/forecast")
ARCHIVE_URL = os.environ.get("ARCHIVE_URL", "https://archive-api.open-meteo.com/v1/archive")
GEOCODE_URL = os.environ.get("GEOCODING_URL", "https://geocoding-api.open-meteo.com/v1/search")
TTL = 30 * 60
DEFAULT_LOCATION = {"name": "București", "admin1": "", "country": "România", "lat": 44.4268, "lon": 26.1025}

_cache: dict[tuple, tuple[float, dict]] = {}
_lock = threading.Lock()
_http = httpx.Client(timeout=20, headers={"User-Agent": "salus-plus/1.0 (self-hosted thermostat dashboard)"})


class WeatherError(Exception):
    pass


def search_places(q: str) -> list[dict]:
    q = q.strip()
    if len(q) < 2:
        return []
    try:
        r = _http.get(GEOCODE_URL, params={"name": q, "count": 8, "language": "ro", "format": "json"})
        r.raise_for_status()
        results = r.json().get("results") or []
    except (httpx.HTTPError, ValueError) as e:
        raise WeatherError(f"Căutarea locației a eșuat: {e.__class__.__name__}")
    return [{"name": p.get("name", ""), "admin1": p.get("admin1", ""), "country": p.get("country", ""),
             "lat": p["latitude"], "lon": p["longitude"]}
            for p in results if "latitude" in p and "longitude" in p]


def _epoch(local_iso: str, offset: int) -> int:
    return calendar.timegm(datetime.strptime(local_iso, "%Y-%m-%dT%H:%M").timetuple()) - offset


def _fetch(lat: float, lon: float) -> dict:
    params = {
        "latitude": lat, "longitude": lon, "timezone": "auto", "wind_speed_unit": "kmh",
        "past_days": 10, "forecast_days": 11,  # azi + următoarele 10 zile
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m,precipitation",
        "hourly": "temperature_2m",
        "daily": ("weather_code,temperature_2m_max,temperature_2m_min,temperature_2m_mean,"
                  "precipitation_sum,precipitation_probability_max,wind_speed_10m_max"),
    }
    try:
        r = _http.get(FORECAST_URL, params=params)
        r.raise_for_status()
        d = r.json()
        off = int(d.get("utc_offset_seconds", 0))
        h = d["hourly"]
        hourly = [{"t": _epoch(t, off), "temp": v} for t, v in zip(h["time"], h["temperature_2m"]) if v is not None]
        dd = d["daily"]
        today = (d.get("current") or {}).get("time", "")[:10]
        days = []
        for i, date in enumerate(dd["time"]):
            def g(k):
                arr = dd.get(k) or []
                return arr[i] if i < len(arr) else None
            days.append({"date": date, "past": bool(today) and date < today, "code": g("weather_code"),
                         "tmax": g("temperature_2m_max"), "tmin": g("temperature_2m_min"),
                         "tmean": g("temperature_2m_mean"), "precip": g("precipitation_sum"),
                         "pprob": g("precipitation_probability_max"), "wind": g("wind_speed_10m_max")})
        c = d.get("current") or {}
        return {
            "fetched": int(time.time()), "timezone": d.get("timezone", ""), "utc_offset": off,
            "current": {"temp": c.get("temperature_2m"), "feels": c.get("apparent_temperature"),
                        "humidity": c.get("relative_humidity_2m"), "code": c.get("weather_code"),
                        "wind": c.get("wind_speed_10m"), "precip": c.get("precipitation")},
            "hourly": hourly, "daily": days,
        }
    except (httpx.HTTPError, KeyError, ValueError, TypeError) as e:
        raise WeatherError(f"Nu pot obține meteo de la Open-Meteo: {e.__class__.__name__}")


def get_weather(lat: float, lon: float, force: bool = False) -> dict:
    key = (round(lat, 2), round(lon, 2))
    with _lock:
        hit = _cache.get(key)
        if hit and not force and time.time() - hit[0] < TTL:
            return hit[1]
        try:
            data = _fetch(lat, lon)
        except WeatherError:
            if hit:  # cădem pe ultima valoare bună, marcată ca veche
                return {**hit[1], "stale": True}
            raise
        _cache[key] = (time.time(), data)
        return data


def clear_cache() -> None:
    with _lock:
        _cache.clear()


_arch_cache: dict[tuple, tuple[float, list]] = {}


def _archive(lat: float, lon: float, d0: date, d1: date, daily: bool) -> list[dict]:
    """Istoric de la Open-Meteo (reanaliză): orar, sau medie zilnică pentru intervale lungi."""
    key = (round(lat, 2), round(lon, 2), d0, d1, daily)
    with _lock:
        hit = _arch_cache.get(key)
        if hit and time.time() - hit[0] < 24 * 3600:
            return hit[1]
    params = {"latitude": lat, "longitude": lon, "start_date": d0.isoformat(), "end_date": d1.isoformat(), "timezone": "auto"}
    params["daily" if daily else "hourly"] = "temperature_2m_mean" if daily else "temperature_2m"
    try:
        r = _http.get(ARCHIVE_URL, params=params)
        r.raise_for_status()
        d = r.json()
        off = int(d.get("utc_offset_seconds", 0))
        if daily:
            blk = d["daily"]
            pts = [{"t": _epoch(day + "T12:00", off), "temp": v} for day, v in zip(blk["time"], blk["temperature_2m_mean"]) if v is not None]
        else:
            blk = d["hourly"]
            pts = [{"t": _epoch(t, off), "temp": v} for t, v in zip(blk["time"], blk["temperature_2m"]) if v is not None]
    except (httpx.HTTPError, KeyError, ValueError, TypeError) as e:
        raise WeatherError(f"Istoricul meteo nu a putut fi obținut: {e.__class__.__name__}")
    with _lock:
        _arch_cache[key] = (time.time(), pts)
    return pts


def get_outdoor(lat: float, lon: float, t_from: int, t_to: int) -> list[dict]:
    """Temperatura exterioară în [t_from, t_to]: orar (≤ 60 zile) sau medie zilnică (peste).

    Ultimele ~10 zile vin din prognoza Open-Meteo (get_weather), restul din arhivă.
    """
    w = get_weather(lat, lon)
    daily = (t_to - t_from) > 60 * 86400
    recent_h = w["hourly"]
    cut = recent_h[0]["t"] if recent_h else int(time.time()) - 10 * 86400
    pts: list[dict] = []
    if t_from < cut:
        d0 = datetime.fromtimestamp(t_from, timezone.utc).date() - timedelta(days=1)
        d1 = min(datetime.fromtimestamp(t_to, timezone.utc).date(), datetime.fromtimestamp(cut, timezone.utc).date() - timedelta(days=1))
        if d1 >= d0:
            pts += [p for p in _archive(lat, lon, d0, d1, daily) if p["t"] < cut]
    if daily:
        off = int(round((w.get("utc_offset") or 0)))
        for d in w["daily"]:
            if d["tmean"] is not None:
                pts.append({"t": _epoch(d["date"] + "T12:00", off), "temp": d["tmean"]})
    else:
        pts += recent_h
    return [p for p in pts if t_from <= p["t"] <= t_to]

