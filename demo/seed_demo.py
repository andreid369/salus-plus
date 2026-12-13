"""Fill a demo database with synthetic data: heating history, cycles, gas meter readings, boiler log.

Everything here is random/simulated. No real household data is involved.
Usage: python -m demo.seed_demo /path/to/demo.db
"""
import json
import math
import random
import sqlite3
import sys
import time
from datetime import date, datetime, timedelta

from demo.demo_meteo import temp_at

DAYS = 21          # days of heating history
STEP = 300         # seconds between simulated readings
SCHEDULE_WD = [(6 * 60, 21.5), (8 * 60 + 30, 19.0), (16 * 60 + 30, 21.5), (22 * 60, 17.0)]
SCHEDULE_WE = [(7 * 60 + 30, 21.0), (23 * 60, 17.0)]


def target(dt: datetime) -> float:
    pts = SCHEDULE_WD if dt.weekday() < 5 else SCHEDULE_WE
    m = dt.hour * 60 + dt.minute
    cur = pts[-1][1]
    for start, t in pts:
        if m >= start:
            cur = t
    return cur


def wait_for_thermostat(cx, timeout=60):
    for _ in range(timeout * 2):
        try:
            r = cx.execute("SELECT id FROM thermostats ORDER BY id LIMIT 1").fetchone()
        except sqlite3.OperationalError:     # app has not created the tables yet
            r = None
        if r:
            return r[0]
        time.sleep(0.5)
    raise SystemExit("no thermostat found in the database; start the app first")


def seed_heating(cx, th, rnd):
    now = int(time.time()) - 900
    t0 = now - DAYS * 86400
    room = 19.5
    heating = 0
    rows, cycles = [], []
    open_start = None
    boost_until = 0
    for ts in range(t0, now, STEP):
        dt = datetime.fromtimestamp(ts)
        out = temp_at(datetime.utcfromtimestamp(ts), 52.5)
        sp = target(dt)
        if rnd.random() < 0.0015:          # occasional manual boost
            boost_until = ts + 3600
        if ts < boost_until:
            sp = max(sp, 23.0)
        # simple on/off controller with +-0.25 hysteresis
        if room < sp - 0.25:
            heating = 1
        elif room > sp + 0.25:
            heating = 0
        room += (0.26 if heating else 0.0) - 0.0042 * (room - out) + rnd.uniform(-0.02, 0.02)
        rows.append((th, ts, round(room, 1), sp, heating, 1))
        if heating and open_start is None:
            open_start = ts
        if not heating and open_start is not None:
            cycles.append((th, open_start, ts))
            open_start = None
    cx.executemany("INSERT OR IGNORE INTO readings VALUES (?,?,?,?,?,?)", rows)
    cx.executemany("INSERT INTO cycles (th_id,start_ts,end_ts) VALUES (?,?,?)", cycles)
    if open_start is not None:
        cx.execute("INSERT INTO cycles (th_id,start_ts,end_ts) VALUES (?,?,?)", (th, open_start, now))


def seed_gas(cx, th, rnd):
    today = date.today()
    # one reading around the 21st of each month (+-1 day), plus a recent one
    days = []
    y, mth = today.year, today.month
    for k in range(10, -1, -1):
        mm = mth - k
        yy = y
        while mm <= 0:
            mm += 12
            yy -= 1
        d = date(yy, mm, 21) + timedelta(days=rnd.choice([-1, 0, 0, 1]))
        if d < today - timedelta(days=3):
            days.append(d)
    days.append(today - timedelta(days=5))
    idx = 18240.3
    cx.execute("INSERT OR REPLACE INTO gas_readings (th_id,d,idx,reset) VALUES (?,?,?,0)", (th, (days[0] - timedelta(days=30)).isoformat(), idx))
    prev = days[0] - timedelta(days=30)
    for d in days:
        used = 0.0
        x = prev + timedelta(days=1)
        while x <= d:
            tm = temp_at(datetime(x.year, x.month, x.day, 12), 52.5) - 3.5   # ~ daily mean
            used += (0.9 + 0.42 * max(0.0, 15.0 - tm)) * rnd.uniform(0.92, 1.08)
            x += timedelta(days=1)
        idx = round(idx + used, 1)
        cx.execute("INSERT OR REPLACE INTO gas_readings (th_id,d,idx,reset) VALUES (?,?,?,0)", (th, d.isoformat(), idx))
        prev = d


def month_start(back):
    d = date.today().replace(day=1)
    for _ in range(back):
        d = (d - timedelta(days=1)).replace(day=1)
    return d


def seed_meta(cx, th):
    meta = {
        "gas_cfg": {"price": 3.2, "kwh": 10.5, "hdd_base": 15.0},
        "gas_bill": {"vat": 21.0, "bill_day": 21, "tariffs": [
            {"from": month_start(2).isoformat(), "contract": 240.0, "cap": 280.0},
            {"from": month_start(1).isoformat(), "contract": 275.0, "cap": 255.0}]},
        "location": {"name": "Berlin", "admin1": "Berlin", "country": "Germany", "lat": 52.52, "lon": 13.41},
    }
    for k, v in meta.items():
        cx.execute("INSERT OR REPLACE INTO th_meta VALUES (?,?,?)", (th, k, json.dumps(v)))
    cx.execute("UPDATE thermostats SET name=? WHERE id=?", ("Living room (demo)", th))


def seed_boiler(cx, th):
    now = int(time.time())
    for days_ago, ch, dhw in ((70, 60, 50), (41, 55, 48), (12, 52, 48), (3, 50, 46)):
        cx.execute("INSERT INTO boiler_settings (th_id,ts,ch,dhw) VALUES (?,?,?,?)", (th, now - days_ago * 86400, ch, dhw))


def main(path):
    rnd = random.Random()          # intentionally unseeded: every demo run gets different data
    cx = sqlite3.connect(path, timeout=30)
    cx.execute("PRAGMA journal_mode=WAL")
    th = wait_for_thermostat(cx)
    cx.execute("DELETE FROM cycles WHERE th_id=?", (th,))
    seed_heating(cx, th, rnd)
    seed_gas(cx, th, rnd)
    seed_meta(cx, th)
    seed_boiler(cx, th)
    cx.commit()
    print("demo data written for thermostat", th)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "/tmp/salus-plus-demo/demo.db")
