"""Open-Meteo simulat (doar teste). uvicorn tests.mock_meteo:app --port 9102"""
import math
import time
from datetime import datetime, timedelta, timezone

from fastapi import FastAPI

app = FastAPI()
OFF = 7200
CITIES = [{"name": "Cluj-Napoca", "latitude": 46.77, "longitude": 23.6, "admin1": "Cluj", "country": "România"},
          {"name": "Cluj", "latitude": 46.9, "longitude": 23.5, "admin1": "Cluj", "country": "România"},
          {"name": "București", "latitude": 44.43, "longitude": 26.1, "admin1": "București", "country": "România"}]


@app.get("/v1/search")
def search(name: str, count: int = 8, language: str = "ro", format: str = "json"):
    r = [c for c in CITIES if name.lower() in c["name"].lower()]
    return {"results": r} if r else {"generationtime_ms": 0.1}


def temp_at(t: datetime, lat: float) -> float:
    day = (t - datetime(2026, 12, 1)).total_seconds() / 86400
    base = 2.0 - (lat - 44) * 0.5 + 3 * math.sin(day / 2.2)
    return round(base + 4 * math.sin((t.hour - 9) / 24 * 2 * math.pi), 1)


@app.get("/v1/forecast")
def forecast(latitude: float, longitude: float, past_days: int = 0, forecast_days: int = 7):
    now = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(seconds=OFF)
    start = (now - timedelta(days=past_days)).replace(hour=0, minute=0, second=0, microsecond=0)
    n = (past_days + forecast_days) * 24
    times = [start + timedelta(hours=i) for i in range(n)]
    hourly = {"time": [t.strftime("%Y-%m-%dT%H:%M") for t in times],
              "temperature_2m": [temp_at(t, latitude) for t in times]}
    days = [start + timedelta(days=i) for i in range(past_days + forecast_days)]
    def dayvals(d):
        v = [temp_at(d + timedelta(hours=h), latitude) for h in range(24)]
        return max(v), min(v), round(sum(v) / 24, 1)
    stats = [dayvals(d) for d in days]
    daily = {"time": [d.strftime("%Y-%m-%d") for d in days],
             "weather_code": [[0, 2, 3, 61, 71, 95, 45][i % 7] for i in range(len(days))],
             "temperature_2m_max": [s[0] for s in stats], "temperature_2m_min": [s[1] for s in stats],
             "temperature_2m_mean": [s[2] for s in stats],
             "precipitation_sum": [round((i % 4) * 1.3, 1) for i in range(len(days))],
             "precipitation_probability_max": [None if i < past_days else (i % 5) * 20 for i in range(len(days))],
             "wind_speed_10m_max": [10 + i for i in range(len(days))]}
    cur = {"time": now.strftime("%Y-%m-%dT%H:%M"), "temperature_2m": temp_at(now, latitude), "apparent_temperature": temp_at(now, latitude) - 2.5,
           "relative_humidity_2m": 81, "weather_code": 3, "wind_speed_10m": 14.2, "precipitation": 0.0}
    return {"latitude": latitude, "longitude": longitude, "utc_offset_seconds": OFF, "timezone": "Europe/Bucharest",
            "current": cur, "hourly": hourly, "daily": daily}


@app.get("/v1/archive")
def archive(latitude: float, longitude: float, start_date: str, end_date: str, hourly: str = "", daily: str = "", timezone: str = "auto"):
    d0 = datetime.strptime(start_date, "%Y-%m-%d"); d1 = datetime.strptime(end_date, "%Y-%m-%d")
    days = [d0 + timedelta(days=i) for i in range((d1 - d0).days + 1)]
    if hourly:
        times = [d + timedelta(hours=h) for d in days for h in range(24)]
        return {"utc_offset_seconds": OFF, "timezone": "Europe/Bucharest",
                "hourly": {"time": [t.strftime("%Y-%m-%dT%H:%M") for t in times], "temperature_2m": [temp_at(t, latitude) for t in times]}}
    mean = [round(sum(temp_at(d + timedelta(hours=h), latitude) for h in range(24)) / 24, 1) for d in days]
    return {"utc_offset_seconds": OFF, "timezone": "Europe/Bucharest",
            "daily": {"time": [d.strftime("%Y-%m-%d") for d in days], "temperature_2m_mean": mean}}
