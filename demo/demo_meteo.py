"""Fake Open-Meteo for the demo: seasonal, synthetic temperatures (no real weather data).

Run: uvicorn demo.demo_meteo:app --port 9102
"""
import math
import random
from datetime import datetime

import tests.mock_meteo as m

m.CITIES[:] = [
    {"name": "Berlin", "latitude": 52.52, "longitude": 13.41, "admin1": "Berlin", "country": "Germany"},
    {"name": "Bucharest", "latitude": 44.43, "longitude": 26.1, "admin1": "Bucharest", "country": "Romania"},
    {"name": "Warsaw", "latitude": 52.23, "longitude": 21.01, "admin1": "Masovia", "country": "Poland"},
]


def temp_at(t: datetime, lat: float) -> float:
    """Annual cycle + a random-looking but deterministic weather offset per day + a daily cycle."""
    doy = t.timetuple().tm_yday
    base = 10.0 - 11.0 * math.cos(2 * math.pi * (doy - 20) / 365)
    def offset(y, d):
        return random.Random(y * 400 + d).uniform(-4.0, 4.0)

    frac = (t.hour + t.minute / 60) / 24
    weather = offset(t.year, doy) * (1 - frac) + offset(t.year, doy + 1) * frac    # smooth day-to-day weather
    daily = 3.5 * math.sin((t.hour - 9) / 24 * 2 * math.pi)
    return round(base + weather + daily - (lat - 50) * 0.3, 1)


m.OFF = 3600  # Berlin, winter time
m.temp_at = temp_at
app = m.app
