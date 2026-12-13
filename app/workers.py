"""Un Worker = un termostat: client Salus propriu, buclă de citire, stare, lacăt pentru comenzi."""
from __future__ import annotations

import asyncio
import json
import logging
import random
import threading
import time

from . import crypto, schedule as sched
from .db import DB
from .i18n import tr
from .salus_client import MAX_TEMP, MIN_TEMP, SalusClient

log = logging.getLogger("salus-plus")


class Worker:
    def __init__(self, db: DB, th, base: str, poll: int):
        self.db, self.th_id, self.user_id, self.name = db, th["id"], th["user_id"], th["name"]
        acc = db.account(th["account_id"])
        self.account_email = acc["email"] if acc else ""
        pw = crypto.decrypt(acc["pw_enc"]) if acc else None
        self.client = SalusClient(base, self.account_email, pw or "", th["dev_id"] or "")
        self.poll = poll
        self.status: dict = {"ok": None, "error": None, "last_poll": None, "last_report": None, "devices": []}
        if pw is None:
            self.status.update(ok=False, error="Parola Salus salvată nu poate fi citită (SECRET_KEY schimbat?). Șterge și adaugă din nou termostatul.")
        self.extra: dict = {}
        self.cmd_lock = asyncio.Lock()  # o singură comandă o dată: termostatul pe baterie nu le suportă în paralel
        self.stop_ev = threading.Event()
        self._thread: threading.Thread | None = None
        self._broken = pw is None
        self._dev_saved = bool(th["dev_id"])

    # ---------------------------------------------------------------- citire
    def devs(self):
        return [{"id": d.dev_id, "name": d.name, "type": d.type_id} for d in self.client.devices]

    def poll_once(self) -> None:
        if self._broken:
            return
        try:
            s = self.client.read()
            ts = int(time.time())
            self.db.add_reading(self.th_id, ts, s.temp, s.setpoint, s.heating, s.mode_on)
            self.extra.update(mode=s.mode, hold=s.hold, boost_hours=s.boost_hours, offset=s.offset,
                              battery_ok=s.battery_ok, gateway_online=s.gateway_online,
                              frost_active=s.frost_active, frost=s.frost, differential=s.differential, rssi=s.rssi)
            if not self._dev_saved and self.client.device_id:  # dispozitivul descoperit automat se memorează
                self.db.set_dev_id(self.th_id, self.client.device_id)
                self._dev_saved = True
            self.status.update(ok=True, error=None, last_poll=ts, devices=self.devs(),
                               last_report=s.last_report_ms // 1000 if s.last_report_ms else None)
        except Exception as e:  # noqa: BLE001
            self.status.update(ok=False, error=str(e), devices=self.devs())
            log.warning("poll eșuat (termostat %s): %s", self.th_id, e)

    def _loop(self, jitter: bool) -> None:
        if jitter:
            self.stop_ev.wait(random.uniform(0, min(10, self.poll)))  # la pornire nu interogăm toate termostatele deodată
        while not self.stop_ev.is_set():
            self.poll_once()
            self.stop_ev.wait(self.poll)

    def start(self, jitter: bool = True) -> None:
        self._thread = threading.Thread(target=self._loop, args=(jitter,), daemon=True, name=f"poll-{self.th_id}")
        self._thread.start()

    def stop(self) -> None:
        self.stop_ev.set()

    # ---------------------------------------------------------------- payload-uri
    def state_payload(self) -> dict:
        r = self.db.last_reading(self.th_id)
        st = {**self.status, "error": tr(self.status.get("error"))}
        base = {"thermostat": {"id": self.th_id, "name": self.name, "dev_id": self.client.device_id or ""}}
        if not r:
            return {"available": False, **base, **st}
        return {"available": True, "ts": r["ts"], "temp": r["temp"], "setpoint": r["setpoint"],
                "heating": bool(r["heating"]), "mode_on": bool(r["mode_on"]),
                "min": MIN_TEMP, "max": MAX_TEMP, **base, **self.extra, **st}

    def schedule_payload(self) -> dict:
        raw = self.client.schedule_raw() if self.client._attrs else {k: None for k in sched.KEYS}
        out = sched.analyse(raw)
        out["reason"] = tr(out.get("reason"))
        out["raw"] = raw
        for k in ("original", "backup"):
            b = self.db.get_meta(self.th_id, "schedule_" + k)
            out[k + "_at"] = json.loads(b)["ts"] if b else None
        return out


class Registry:
    def __init__(self, db: DB, base: str, poll: int):
        self.db, self.base, self.poll = db, base, poll
        self.workers: dict[int, Worker] = {}

    def start_all(self) -> None:
        for th in self.db.thermostats():
            self.add(th)

    def add(self, th, jitter: bool = True) -> Worker:
        w = Worker(self.db, th, self.base, self.poll)
        self.workers[w.th_id] = w
        w.start(jitter)
        return w

    def remove(self, tid: int) -> None:
        w = self.workers.pop(tid, None)
        if w:
            w.stop()

    def get(self, tid: int) -> Worker | None:
        return self.workers.get(tid)

    def stop_all(self) -> None:
        for w in self.workers.values():
            w.stop()
