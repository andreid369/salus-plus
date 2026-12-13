from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections import defaultdict
from contextlib import asynccontextmanager
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.sessions import SessionMiddleware

from . import buckets, crypto, gas, schedule as sched, telegram_bot, weather
from .db import DB
from .i18n import lang_var, tr
from .salus_client import MAX_TEMP, MIN_TEMP, SalusClient, SalusError
from .secrets_util import get as cfg, hash_password, verify_password
from .workers import Registry, Worker

log = logging.getLogger("salus-plus")
logging.basicConfig(level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)  # URL-urile conțin token-ul de sesiune Salus

BASE = os.environ.get("SALUS_BASE", "https://sal-emea-p01-api.arrayent.com")
SECRET = cfg("SECRET_KEY", required=True)
if len(SECRET) < 24:
    raise RuntimeError("SECRET_KEY trebuie să aibă minim 24 de caractere")
POLL = int(os.environ.get("POLL_SECONDS", "60"))
TZ = ZoneInfo(os.environ.get("TZ", "Europe/Bucharest"))
MIN_PASSWORD = 8

crypto.init(SECRET)
db = DB(os.environ.get("DB_PATH", "/data/salus.db"))
reg = Registry(db, BASE, POLL)
DUMMY_HASH = hash_password("dummy-password-for-timing")


def _tg_token() -> str | None:
    try:
        return cfg("TELEGRAM_TOKEN") or None
    except OSError:      # fișierul de secret lipsește: botul rămâne oprit
        return None


def bootstrap() -> None:
    """Prima pornire după trecerea la mai mulți utilizatori: creează adminul și termostatul din vechea configurație
    (APP_USER / APP_PASSWORD_HASH / SALUS_USER / SALUS_PASS) și mută istoricul existent pe el."""
    if db.count_users():
        return
    salus_user, salus_pass = cfg("SALUS_USER"), cfg("SALUS_PASS")
    email, pw_hash = cfg("APP_USER") or salus_user, cfg("APP_PASSWORD_HASH")
    if not (email and pw_hash):
        log.warning("Nu există niciun utilizator. Creează adminul: docker compose exec salus-plus python -m app.admin create-admin EMAIL")
        return
    uid = db.add_user(email, pw_hash, is_admin=True)
    log.info("Administrator creat din configurația existentă: %s", email)
    if salus_user and salus_pass:
        aid = db.add_account(uid, salus_user, crypto.encrypt(salus_pass))
        tid = db.add_thermostat(uid, aid, cfg("SALUS_DEVICE_ID") or "", "Termostat")
        n = db.import_legacy(tid)
        log.info("Termostat creat; istoric importat: %s citiri", n)


@asynccontextmanager
async def lifespan(_: FastAPI):
    bootstrap()
    reg.start_all()
    tg.start()
    log.info("Pornit: doar citesc de la termostate; nu scriu nimic până nu apeși un buton.")
    yield
    await tg.stop()
    reg.stop_all()


app = FastAPI(lifespan=lifespan, title="Salus Plus")
app.add_middleware(SessionMiddleware, secret_key=SECRET, max_age=60 * 60 * 24 * 90,
                   same_site="lax", https_only=os.environ.get("HTTPS_ONLY") == "1")


# ---------------------------------------------------------------- autentificare
def current_user(request: Request):
    uid, pv = request.session.get("uid"), request.session.get("pv")
    u = db.user(uid) if uid else None
    if not u or u["pw_ver"] != pv:
        raise HTTPException(401, "Neautentificat")
    return u


def need_admin(u=Depends(current_user)):
    if not u["is_admin"]:
        raise HTTPException(403, "Doar administratorul poate face asta")
    return u


def get_worker(request: Request, u=Depends(current_user)) -> Worker:
    """Termostatul cerut prin antetul X-Th (sau ?th=); implicit primul al utilizatorului. Doar termostatele proprii."""
    mine = db.thermostats(u["id"])
    if not mine:
        raise HTTPException(404, "Niciun termostat adăugat")
    raw = request.headers.get("x-th") or request.query_params.get("th")
    tid = int(raw) if raw and raw.isdigit() and int(raw) in {t["id"] for t in mine} else mine[0]["id"]  # invalid -> primul al lui
    w = reg.get(tid)
    if not w:
        raise HTTPException(404, "Termostat inexistent")
    return w


FAILS: dict[str, list[float]] = defaultdict(list)   # IP -> momentele încercărilor eșuate


@app.post("/login")
async def login(request: Request, email: str = Form(...), password: str = Form(...)):
    ip = request.client.host if request.client else "?"
    now = time.time()
    FAILS[ip] = [t for t in FAILS[ip] if now - t < 900]
    if len(FAILS[ip]) >= 10:
        await asyncio.sleep(2)
        return RedirectResponse("/login.html?err=2", status_code=303)
    u = db.user_by_email(email)
    # verificarea parolei rulează mereu (și pentru utilizator inexistent), ca să nu dezvăluim dacă emailul există
    ok = await asyncio.to_thread(verify_password, password, u["pw_hash"] if u else DUMMY_HASH)
    if not (u and ok):
        FAILS[ip].append(now)
        await asyncio.sleep(1.5)
        return RedirectResponse("/login.html?err=1", status_code=303)
    request.session.clear()
    request.session.update(uid=u["id"], pv=u["pw_ver"])
    return RedirectResponse("/", status_code=303)


@app.post("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login.html", status_code=303)


def _check_password(pw: str) -> None:
    if len(pw) < MIN_PASSWORD:
        raise HTTPException(422, f"Parola trebuie să aibă cel puțin {MIN_PASSWORD} caractere")


# ---------------------------------------------------------------- cont, termostate, administrare
@app.get("/api/me")
def me(u=Depends(current_user)):
    ths = []
    for t in db.thermostats(u["id"]):
        w = reg.get(t["id"])
        acc = db.account(t["account_id"])
        ths.append({"id": t["id"], "name": t["name"], "account": acc["email"] if acc else "",
                    "ok": w.status.get("ok") if w else None})
    return {"id": u["id"], "email": u["email"], "is_admin": bool(u["is_admin"]), "thermostats": ths,
            "accounts": [{"id": a["id"], "email": a["email"]} for a in db.accounts(u["id"])]}


class PwBody(BaseModel):
    current: str
    new: str


@app.post("/api/me/password")
async def change_password(b: PwBody, request: Request, u=Depends(current_user)):
    ok = await asyncio.to_thread(verify_password, b.current, u["pw_hash"])
    if not ok:
        await asyncio.sleep(1.5)
        raise HTTPException(403, "Parola curentă este greșită")
    _check_password(b.new)
    db.set_password(u["id"], await asyncio.to_thread(hash_password, b.new))
    request.session["pv"] = db.user(u["id"])["pw_ver"]   # rămâne autentificată doar această sesiune
    return {"ok": True}


class AcctBody(BaseModel):
    account_id: int | None = None
    email: str | None = None
    password: str | None = None
    user_id: int | None = None      # doar administratorul: pentru alt utilizator


class DevPick(BaseModel):
    dev_id: str
    name: str = ""


class AddThBody(AcctBody):
    devices: list[DevPick]


def _target(u, user_id: int | None) -> int:
    if user_id is None or user_id == u["id"]:
        return u["id"]
    if not u["is_admin"]:
        raise HTTPException(403, "Doar administratorul poate face asta")
    if not db.user(user_id):
        raise HTTPException(404, "Utilizator inexistent")
    return user_id


def _credentials(uid: int, b: AcctBody):
    """(email, parolă, rând-cont-existent|None) din contul salvat sau din datele introduse."""
    if b.account_id:
        acc = db.account(b.account_id)
        if not acc or acc["user_id"] != uid:
            raise HTTPException(404, "Cont Salus inexistent")
        pw = crypto.decrypt(acc["pw_enc"])
        if pw is None:
            raise HTTPException(409, "Parola Salus salvată nu poate fi citită. Introdu din nou emailul și parola.")
        return acc["email"], pw, acc
    if not (b.email and b.password):
        raise HTTPException(422, "Completează emailul și parola contului Salus")
    return b.email.strip(), b.password, db.find_account(uid, b.email)


@app.post("/api/salus/discover")
async def salus_discover(b: AcctBody, u=Depends(current_user)):
    """Se loghează în contul Salus și listează dispozitivele (termostate vs. gateway)."""
    uid = _target(u, b.user_id)
    email, pw, acc = _credentials(uid, b)
    try:
        devs = await asyncio.to_thread(SalusClient(BASE, email, pw).discover)
    except SalusError as e:
        raise HTTPException(502, str(e))
    for d in devs:
        d["added"] = bool(acc and db.find_thermostat(acc["id"], d["dev_id"]))
    return {"devices": devs, "account": email}


@app.post("/api/thermostats")
async def add_thermostats(b: AddThBody, u=Depends(current_user)):
    uid = _target(u, b.user_id)
    if not b.devices or len(b.devices) > 20:
        raise HTTPException(422, "Alege cel puțin un dispozitiv")
    email, pw, acc = _credentials(uid, b)
    if acc:
        if not b.account_id and b.password and crypto.decrypt(acc["pw_enc"]) != b.password:
            db.update_account_password(acc["id"], crypto.encrypt(b.password))   # parola Salus s-a schimbat
        aid = acc["id"]
    else:
        aid = db.add_account(uid, email, crypto.encrypt(pw))
    created = []
    for d in b.devices:
        if db.find_thermostat(aid, d.dev_id):
            continue
        tid = db.add_thermostat(uid, aid, d.dev_id, d.name.strip() or d.dev_id)
        reg.add(db.thermostat(tid), jitter=False)  # termostat nou: prima citire imediat
        created.append(tid)
    return {"created": created}


def _owned_th(u, tid: int):
    t = db.thermostat(tid)
    if not t or (t["user_id"] != u["id"] and not u["is_admin"]):
        raise HTTPException(404, "Termostat inexistent")
    return t


class RenameBody(BaseModel):
    name: str


@app.patch("/api/thermostats/{tid}")
def rename_thermostat(tid: int, b: RenameBody, u=Depends(current_user)):
    _owned_th(u, tid)
    name = b.name.strip()[:60]
    if not name:
        raise HTTPException(422, "Numele nu poate fi gol")
    db.rename_thermostat(tid, name)
    if reg.get(tid):
        reg.get(tid).name = name
    return {"ok": True}


@app.delete("/api/thermostats/{tid}")
def delete_thermostat(tid: int, u=Depends(current_user)):
    _owned_th(u, tid)
    reg.remove(tid)
    db.delete_thermostat(tid)
    return {"ok": True}


class NewUser(BaseModel):
    email: str
    password: str
    is_admin: bool = False


@app.get("/api/admin/users")
def admin_users(_=Depends(need_admin)):
    out = []
    for x in db.users():
        ths = [{"id": t["id"], "name": t["name"], "account": (db.account(t["account_id"]) or {"email": ""})["email"]}
               for t in db.thermostats(x["id"])]
        out.append({"id": x["id"], "email": x["email"], "is_admin": bool(x["is_admin"]), "created": x["created_ts"], "thermostats": ths})
    return {"users": out}


@app.post("/api/admin/users")
async def admin_add_user(b: NewUser, _=Depends(need_admin)):
    email = b.email.strip()
    if len(email) < 3 or len(email) > 120 or any(c.isspace() for c in email):
        raise HTTPException(422, "Email invalid")
    _check_password(b.password)
    if db.user_by_email(email):
        raise HTTPException(409, "Există deja un utilizator cu acest email")
    uid = db.add_user(email, await asyncio.to_thread(hash_password, b.password), b.is_admin)
    return {"id": uid}


class AdminPw(BaseModel):
    password: str


@app.post("/api/admin/users/{uid}/password")
async def admin_reset_password(uid: int, b: AdminPw, _=Depends(need_admin)):
    if not db.user(uid):
        raise HTTPException(404, "Utilizator inexistent")
    _check_password(b.password)
    db.set_password(uid, await asyncio.to_thread(hash_password, b.password))   # sesiunile lui vechi se invalidează
    return {"ok": True}


class AdminFlag(BaseModel):
    is_admin: bool


@app.patch("/api/admin/users/{uid}")
def admin_set_flag(uid: int, b: AdminFlag, me_=Depends(need_admin)):
    x = db.user(uid)
    if not x:
        raise HTTPException(404, "Utilizator inexistent")
    if x["is_admin"] and not b.is_admin and db.count_admins() <= 1:
        raise HTTPException(409, "Trebuie să rămână cel puțin un administrator")
    db.set_admin(uid, b.is_admin)
    return {"ok": True}


@app.delete("/api/admin/users/{uid}")
def admin_delete_user(uid: int, me_=Depends(need_admin)):
    x = db.user(uid)
    if not x:
        raise HTTPException(404, "Utilizator inexistent")
    if uid == me_["id"]:
        raise HTTPException(409, "Nu te poți șterge pe tine")
    for tid in db.delete_user(uid):
        reg.remove(tid)
    return {"ok": True}


# ---------------------------------------------------------------- API per termostat
@app.get("/api/state")
def get_state(w: Worker = Depends(get_worker)):
    return w.state_payload()


class SetPoint(BaseModel):
    value: float


class ModeBody(BaseModel):
    mode: str | None = None   # auto = program | manual | off = vară | winter = iese din oprit, revine la modul dinainte
    on: bool | None = None    # compatibilitate: true = iarnă (revine la modul dinainte), false = vară


class BoostBody(BaseModel):
    hours: int
    temperature: float | None = None


class OffsetBody(BaseModel):
    value: float


class DiffBody(BaseModel):
    value: int


async def run_cmd(w: Worker, fn, *args):
    """Rulează o comandă către Salus, apoi reîmprospătează starea."""
    async with w.cmd_lock:
        try:
            res = await asyncio.to_thread(fn, *args)
        except ValueError as e:
            raise HTTPException(422, str(e))
        except SalusError as e:
            raise HTTPException(502, str(e))
        await asyncio.to_thread(w.poll_once)
        return res


@app.post("/api/setpoint")
async def set_setpoint(body: SetPoint, w: Worker = Depends(get_worker)):
    v, confirmed = await run_cmd(w, w.client.set_setpoint, body.value)
    return {"requested": v, "confirmed": confirmed, **w.state_payload()}


@app.post("/api/mode")
async def set_mode(body: ModeBody, w: Worker = Depends(get_worker)):
    mode = body.mode
    if mode is None and body.on is None:
        raise HTTPException(422, "Lipsește 'mode' sau 'on'")
    if mode == "winter" or (mode is None and body.on):
        confirmed = await run_cmd(w, w.client.set_winter)   # iarnă = scrie doar A89=0: revine la modul dinainte
    else:
        confirmed = await run_cmd(w, w.client.set_mode, "off" if mode is None else mode)
    return {"confirmed": confirmed, **w.state_payload()}


@app.post("/api/boost")
async def boost(body: BoostBody, w: Worker = Depends(get_worker)):
    confirmed = await run_cmd(w, w.client.boost, body.hours, body.temperature)
    return {"confirmed": confirmed, **w.state_payload()}


@app.post("/api/boost/cancel")
async def boost_cancel(w: Worker = Depends(get_worker)):
    confirmed = await run_cmd(w, w.client.cancel_boost)
    return {"confirmed": confirmed, **w.state_payload()}


@app.post("/api/offset")
async def offset(body: OffsetBody, w: Worker = Depends(get_worker)):
    confirmed = await run_cmd(w, w.client.set_offset, body.value)
    return {"confirmed": confirmed, **w.state_payload()}


@app.post("/api/differential")
async def differential(body: DiffBody, w: Worker = Depends(get_worker)):
    confirmed = await run_cmd(w, w.client.set_differential, body.value)
    return {"confirmed": confirmed, **w.state_payload()}


# ---------------------------------------------------------------- program orar
@app.get("/api/schedule")
def get_schedule(w: Worker = Depends(get_worker)):
    return w.schedule_payload()


class SchedBody(BaseModel):
    days: dict[str, list[dict]]   # "0".."6" (luni..duminică) -> [{time, temp}]


def _save_backup(w: Worker, raw: dict) -> None:
    snap = json.dumps({"ts": int(time.time()), "raw": raw})
    if w.db.get_meta(w.th_id, "schedule_original") is None:
        w.db.set_meta(w.th_id, "schedule_original", snap)
    w.db.set_meta(w.th_id, "schedule_backup", snap)


@app.post("/api/schedule")
async def set_schedule(body: SchedBody, w: Worker = Depends(get_worker)):
    cur = w.schedule_payload()
    if not cur["editable"]:
        raise HTTPException(409, cur["reason"] or "Programul nu poate fi editat în siguranță")
    pad = sched.learn_pad(cur["raw"])
    new_raw = dict(cur["raw"])
    try:
        for idx, pts in body.days.items():
            if idx not in {str(i) for i in range(7)}:
                raise sched.ScheduleError("Zi invalidă")
            new_raw[sched.KEYS[int(idx)]] = sched.encode_day(pts, pad)
    except sched.ScheduleError as e:
        raise HTTPException(422, str(e))
    if new_raw == cur["raw"]:
        return {"confirmed": True, "unchanged": True, **w.schedule_payload()}
    _save_backup(w, cur["raw"])
    confirmed = await run_cmd(w, w.client.set_schedule, new_raw)
    return {"confirmed": confirmed, **w.schedule_payload()}


class RestoreBody(BaseModel):
    which: str = "backup"   # backup = înainte de ultima salvare | original = cum era la prima salvare


@app.post("/api/schedule/restore")
async def restore_schedule(body: RestoreBody, w: Worker = Depends(get_worker)):
    if body.which not in ("backup", "original"):
        raise HTTPException(422, "which = backup|original")
    snap = w.db.get_meta(w.th_id, "schedule_" + body.which)
    if not snap:
        raise HTTPException(404, "Nu există o copie salvată")
    raw = json.loads(snap)["raw"]
    cur = w.schedule_payload()
    if not cur["days"]:
        raise HTTPException(409, cur["reason"])
    for k in sched.KEYS:  # restaurăm doar valori pe care le-am citit noi de la termostat
        if sched.decode_day(raw.get(k) or "") is None:
            raise HTTPException(422, "Copia salvată e coruptă")
    w.db.set_meta(w.th_id, "schedule_backup", json.dumps({"ts": int(time.time()), "raw": cur["raw"]}))
    confirmed = await run_cmd(w, w.client.set_schedule, raw)
    return {"confirmed": confirmed, **w.schedule_payload()}


@app.post("/api/refresh")
async def refresh(w: Worker = Depends(get_worker)):
    """Trezește termostatul și așteaptă (max ~20 s) o raportare nouă de la el."""
    before = w.status.get("last_report") or 0
    async with w.cmd_lock:
        try:
            await asyncio.to_thread(w.client.refresh)
        except SalusError as e:
            raise HTTPException(502, str(e))
        reported = False
        for _ in range(7):
            await asyncio.sleep(3)
            await asyncio.to_thread(w.poll_once)
            if (w.status.get("last_report") or 0) > before:
                reported = True
                break
    return {"reported": reported, **w.state_payload()}


@app.get("/api/diag")
def diag(w: Worker = Depends(get_worker)):
    """Atributele brute raportate de dispozitiv (fără secrete): ajută la diagnostic."""
    now = int(time.time())
    out = {}
    for k, v in sorted(w.client._attrs.items()):
        t = w.client._times.get(k, "")
        out[k] = {"value": v, "age_s": now - int(t) // 1000 if t.isdigit() and t != "0" else None}
    return {"device": w.client.device_id, "devices": w.devs(), "attrs": out, "writes": list(w.client.write_log)}


def _range(t_from: int | None, t_to: int | None, hours: int = 24):
    now = int(time.time())
    t_to = t_to or now
    t_from = t_from or t_to - hours * 3600
    if t_from >= t_to:
        raise HTTPException(422, "Interval invalid")
    return t_from, t_to


def _spec(gran: str, auto):
    try:
        return auto() if gran == "auto" else buckets.parse_gran(gran)
    except ValueError as e:
        raise HTTPException(422, str(e))


def _plan(t_from: int, t_to: int, spec):
    try:
        return buckets.plan(t_from, t_to, spec, TZ)
    except ValueError as e:
        raise HTTPException(422, str(e))


@app.get("/api/history")
def history(t_from: int | None = None, t_to: int | None = None, gran: str = "auto", w: Worker = Depends(get_worker)):
    """Temperatură, setpoint și timpul real de funcționare a centralei, pe găleți (granularitate la alegere)."""
    t_from, t_to = _range(t_from, t_to)
    now = int(time.time())
    spec = _spec(gran, lambda: buckets.auto_history(t_to - t_from))
    plan = _plan(t_from, t_to, spec)
    base = spec if isinstance(spec, int) and spec < 900 else 900
    acc: dict[int, list] = {}
    for r in db.history_base(w.th_id, t_from, t_to, base):
        a = acc.setdefault(buckets.bucket_start(r["t"], spec, TZ), [0.0, 0.0, 0])
        a[0] += r["st"]; a[1] += r["ss"]; a[2] += r["n"]
    heat, _ = buckets.heat_by_bucket(db.cycles(w.th_id, t_from, t_to), plan, now)
    rows = []
    for (s, e), h in zip(plan, heat):
        a = acc.get(s)
        if not a or not a[2]:
            continue
        span = max(1, min(e, t_to, now) - max(s, t_from))
        rows.append({"t": s, "end": e, "temp": a[0] / a[2], "setpoint": a[1] / a[2],
                     "heat_s": h, "heating": min(1.0, h / span)})
    return {"from": t_from, "to": t_to, "gran": buckets.gran_name(spec), "rows": rows}


@app.get("/api/cycles")
def cycles(t_from: int | None = None, t_to: int | None = None, limit: int = 200, w: Worker = Depends(get_worker)):
    t_from, t_to = _range(t_from, t_to, 24 * 7)
    now = int(time.time())
    out = []
    for c in db.cycles(w.th_id, t_from, t_to)[-limit:]:
        end = c["end_ts"] or now
        out.append({"start": c["start_ts"], "end": c["end_ts"], "seconds": end - c["start_ts"],
                    "running": c["end_ts"] is None})
    return {"cycles": list(reversed(out))}


@app.get("/api/runtime")
def runtime(t_from: int | None = None, t_to: int | None = None, gran: str = "auto", min_day: bool = False, w: Worker = Depends(get_worker)):
    """Timpul de funcționare a centralei pe oră / zi / săptămână / lună, din ciclurile salvate."""
    t_from, t_to = _range(t_from, t_to, 24 * 30)
    now = int(time.time())
    spec = _spec(gran, lambda: buckets.auto_runtime(t_to - t_from, min_day))
    plan = _plan(t_from, t_to, spec)
    first = db.first_ts(w.th_id)
    if first is not None:
        plan = [b for b in plan if b[1] > first]  # fără găleți dinaintea primei citiri
    else:
        plan = []
    secs, n = buckets.heat_by_bucket(db.cycles(w.th_id, t_from, t_to), plan, now)
    rows = [{"t": s, "end": e, "seconds": sec, "hours": round(sec / 3600, 2), "cycles": c,
             "span": max(1, min(e, now) - max(s, first or s))}
            for (s, e), sec, c in zip(plan, secs, n)]
    return {"gran": buckets.gran_name(spec), "rows": rows}


@app.get("/api/outdoor")
async def outdoor(t_from: int, t_to: int, gran: str = "auto", w: Worker = Depends(get_worker)):
    """Temperatura exterioară (Open-Meteo) pentru același interval, agregată pe aceeași granularitate."""
    t_from, t_to = _range(t_from, t_to)
    spec = _spec(gran, lambda: buckets.auto_history(t_to - t_from))
    loc = current_location(w)
    try:
        pts = await asyncio.to_thread(weather.get_outdoor, loc["lat"], loc["lon"], t_from, t_to)
    except weather.WeatherError as e:
        raise HTTPException(502, str(e))
    if not (isinstance(spec, int) and spec < 3600):  # găleți ≥ 1 h: media pe găleată
        acc: dict[int, list] = {}
        for p in pts:
            a = acc.setdefault(buckets.bucket_start(p["t"], spec, TZ), [0.0, 0])
            a[0] += p["temp"]; a[1] += 1
        pts = [{"t": t, "temp": v[0] / v[1]} for t, v in sorted(acc.items())]
    return {"gran": buckets.gran_name(spec), "rows": pts}


# ---------------------------------------------------------------- meteo
def current_location(w: Worker) -> dict:
    raw = db.get_meta(w.th_id, "location")
    if raw:
        try:
            return {**json.loads(raw), "default": False}
        except ValueError:
            pass
    return {**weather.DEFAULT_LOCATION, "default": True}


class Place(BaseModel):
    name: str
    lat: float
    lon: float
    admin1: str = ""
    country: str = ""


@app.get("/api/places")
async def places(q: str = "", _=Depends(current_user)):
    try:
        return {"results": await asyncio.to_thread(weather.search_places, q)}
    except weather.WeatherError as e:
        raise HTTPException(502, str(e))


@app.get("/api/location")
def get_location(w: Worker = Depends(get_worker)):
    return current_location(w)


@app.post("/api/location")
def set_location(p: Place, w: Worker = Depends(get_worker)):
    if not (-90 <= p.lat <= 90 and -180 <= p.lon <= 180):
        raise HTTPException(422, "Coordonate invalide")
    db.set_meta(w.th_id, "location", json.dumps({"name": p.name[:80], "admin1": p.admin1[:80],
                                                 "country": p.country[:80], "lat": p.lat, "lon": p.lon}))
    return current_location(w)


@app.get("/api/weather")
async def get_weather(refresh: bool = False, w: Worker = Depends(get_worker)):
    loc = current_location(w)
    try:
        data = await asyncio.to_thread(weather.get_weather, loc["lat"], loc["lon"], refresh)
    except weather.WeatherError as e:
        raise HTTPException(502, str(e))
    return {"location": loc, **data}


# ---------------------------------------------------------------- contor de gaz (index introdus manual)
GAS_DAYS = 30


def gas_cfg(w: Worker) -> dict:
    return gas_cfg_id(w.th_id)


def gas_cfg_id(th_id: int) -> dict:
    try:
        raw = json.loads(db.get_meta(th_id, "gas_cfg") or "{}")
    except ValueError:
        raw = {}
    return {"price": raw.get("price"), "kwh": raw.get("kwh"), "hdd_base": raw.get("hdd_base") or 15.0}


def _heat_hours_by_day(w: Worker, d0, d1) -> dict:
    """Ore de funcționare cerută de termostat pe fiecare zi locală, din cicluri."""
    from datetime import datetime, time as dtime, timedelta
    t0 = int(datetime.combine(d0, dtime(0, 0), tzinfo=TZ).timestamp())
    t1 = int(datetime.combine(d1 + timedelta(days=1), dtime(0, 0), tzinfo=TZ).timestamp())
    plan = buckets.plan(t0, t1, "d", TZ)
    secs, _ = buckets.heat_by_bucket(db.cycles(w.th_id, t0, t1), plan, int(time.time()))
    return {datetime.fromtimestamp(b[0], TZ).date(): sec / 3600 for b, sec in zip(plan, secs)}


def _outdoor_mean_by_day(w: Worker, d0, d1) -> dict | None:
    """Temperatura exterioară medie pe zi; None dacă meteo nu răspunde."""
    from datetime import datetime, time as dtime, timedelta
    loc = current_location(w)
    t0 = int(datetime.combine(d0, dtime(0, 0), tzinfo=TZ).timestamp())
    t1 = int(datetime.combine(d1 + timedelta(days=1), dtime(0, 0), tzinfo=TZ).timestamp()) - 1
    try:
        pts = weather.get_outdoor(loc["lat"], loc["lon"], t0, t1)
    except weather.WeatherError:
        return None
    acc: dict = {}
    for p in pts:
        a = acc.setdefault(datetime.fromtimestamp(p["t"], TZ).date(), [0.0, 0])
        a[0] += p["temp"]; a[1] += 1
    return {d: v[0] / v[1] for d, v in acc.items()}


SCATTER_DAYS = 180


def gas_payload(w: Worker) -> dict:
    from datetime import datetime, timedelta
    rows = db.gas_list(w.th_id)
    cfg = gas_cfg(w)
    today = datetime.now(TZ).date()
    first = db.first_ts(w.th_id)
    first_day = datetime.fromtimestamp(first, TZ).date() + timedelta(days=1) if first else None
    start = today - timedelta(days=GAS_DAYS + 400)
    heat = _heat_hours_by_day(w, start, today) if rows else {}
    temps = _outdoor_mean_by_day(w, today - timedelta(days=SCATTER_DAYS - 1), today) if rows else None
    hdd = {d: max(0.0, cfg["hdd_base"] - v) for d, v in temps.items()} if temps is not None else None
    out = gas.summarize(rows, today, GAS_DAYS, heat, first_day, hdd, cfg, temps, SCATTER_DAYS)
    ivs = {iv["d1"].isoformat(): iv for iv in gas.intervals(rows)}
    out["readings"] = [{"id": r["id"], "d": r["d"], "idx": r["idx"], "reset": bool(r["reset"]),
                        "m3": round(ivs[r["d"]]["m3"], 3) if r["d"] in ivs else None,
                        "days": ivs[r["d"]]["n"] if r["d"] in ivs else None} for r in reversed(rows[-60:])]
    out["cfg"] = cfg
    out["days"] = GAS_DAYS
    return out


@app.get("/api/gas")
async def get_gas(w: Worker = Depends(get_worker)):
    return await asyncio.to_thread(gas_payload, w)


class GasReading(BaseModel):
    date: str
    index: float
    reset: bool = False


def gas_add(th_id: int, date: str, index: float, reset: bool = False) -> None:
    """Validează și salvează o citire de contor (folosită de pagină și de botul Telegram). Ridică HTTPException."""
    from datetime import datetime, timedelta
    try:
        day = gas.parse_day(date)
    except ValueError:
        raise HTTPException(422, "Dată invalidă")
    if day > datetime.now(TZ).date() + timedelta(days=1):
        raise HTTPException(422, "Data nu poate fi în viitor")
    if not (0 <= index < 10_000_000):
        raise HTTPException(422, "Index invalid")
    idx = round(index, 3)
    rows = [r for r in db.gas_list(th_id) if r["d"] != day.isoformat()]
    prev = max((r for r in rows if r["d"] < day.isoformat()), key=lambda r: r["d"], default=None)
    nxt = min((r for r in rows if r["d"] > day.isoformat()), key=lambda r: r["d"], default=None)
    if not reset and prev and idx < prev["idx"]:
        raise HTTPException(409, "Indexul e mai mic decât citirea dinainte. Dacă ai schimbat contorul, bifează „contor nou”.")
    if nxt and not nxt["reset"] and idx > nxt["idx"]:
        raise HTTPException(409, "Indexul e mai mare decât citirea de după această dată")
    db.gas_upsert(th_id, day.isoformat(), idx, reset)


@app.post("/api/gas")
async def add_gas(b: GasReading, w: Worker = Depends(get_worker)):
    gas_add(w.th_id, b.date, b.index, b.reset)
    return await asyncio.to_thread(gas_payload, w)


@app.delete("/api/gas/{rid}")
async def del_gas(rid: int, w: Worker = Depends(get_worker)):
    if not db.gas_delete(w.th_id, rid):
        raise HTTPException(404, "Citire inexistentă")
    return await asyncio.to_thread(gas_payload, w)


class GasCfg(BaseModel):
    price: float | None = None     # lei/mc
    kwh: float | None = None       # kWh/mc (puterea calorifică din factură)
    hdd_base: float | None = None  # °C, temperatura de la care se socotesc grade-zile


@app.post("/api/gas/config")
async def gas_config(b: GasCfg, w: Worker = Depends(get_worker)):
    for v, lo, hi in ((b.price, 0, 1000), (b.kwh, 1, 20), (b.hdd_base, 5, 25)):
        if v is not None and not (lo < v <= hi):
            raise HTTPException(422, "Valoare în afara limitelor")
    db.set_meta(w.th_id, "gas_cfg", json.dumps({"price": b.price, "kwh": b.kwh, "hdd_base": b.hdd_base}))
    return await asyncio.to_thread(gas_payload, w)


# ---------------------------------------------------------------- factura estimată de gaz
def bill_cfg(th_id: int) -> dict:
    try:
        raw = json.loads(db.get_meta(th_id, "gas_bill") or "{}")
    except ValueError:
        raw = {}
    ts = []
    for t in raw.get("tariffs") or []:
        try:
            ts.append({"from": gas.parse_day(t["from"]).isoformat(), "contract": float(t["contract"]),
                       "cap": None if t.get("cap") in (None, "") else float(t["cap"])})
        except (KeyError, TypeError, ValueError):
            continue
    return {"vat": raw.get("vat", 21.0), "bill_day": raw.get("bill_day"), "tariffs": sorted(ts, key=lambda t: t["from"])}


def default_bill_period(day_of_bill, today, reading_days=()):
    """Ultima perioadă încheiată: de la ziua de după citirea anterioară până la ultima zi de facturare trecută
    (fără zi de facturare: luna calendaristică trecută). Furnizorii nu sunt exacți la zi, așa că dacă ai trecut
    un index la cel mult 3 zile de data așteptată, perioada începe și se termină la acel index."""
    from datetime import timedelta
    if not day_of_bill:
        end = today.replace(day=1) - timedelta(days=1)
        return end.replace(day=1), end
    end = today if today.day >= day_of_bill else (today.replace(day=1) - timedelta(days=1))
    end = end.replace(day=day_of_bill)
    prev = (end.replace(day=1) - timedelta(days=1)).replace(day=day_of_bill)

    def snap(target):
        near = [d for d in reading_days if abs((d - target).days) <= 3]
        return min(near, key=lambda d: abs((d - target).days)) if near else target
    return snap(prev) + timedelta(days=1), snap(end)


def gas_bill(th_id: int, d_from: str | None = None, d_to: str | None = None) -> dict:
    """Factura estimată (folosită de pagină și de botul Telegram). Ridică HTTPException."""
    from datetime import datetime
    cfg, pc = bill_cfg(th_id), gas_cfg_id(th_id)
    if not pc["kwh"]:
        raise HTTPException(422, "Setează puterea calorifică (kWh/mc) din factură, la Setări.")
    if not cfg["tariffs"]:
        raise HTTPException(422, "Adaugă cel puțin un tarif (preț în lei/MWh) la Setări factură.")
    today = datetime.now(TZ).date()
    try:
        a, b = (gas.parse_day(d_from), gas.parse_day(d_to)) if d_from and d_to else default_bill_period(cfg["bill_day"], today, [gas.parse_day(r["d"]) for r in db.gas_list(th_id)])
    except ValueError:
        raise HTTPException(422, "Dată invalidă")
    if b < a or (b - a).days > 400:
        raise HTTPException(422, "Perioadă invalidă")
    res = gas.bill(gas.daily_map(gas.intervals(db.gas_list(th_id))), a, b, pc["kwh"], cfg["tariffs"], cfg["vat"])
    if res is None:
        raise HTTPException(409, "Nu am consum pentru această perioadă. Treci indexurile contorului de la începutul și sfârșitul ei.")
    return res


@app.get("/api/gas/bill")
async def get_gas_bill(date_from: str | None = None, date_to: str | None = None, w: Worker = Depends(get_worker)):
    return await asyncio.to_thread(gas_bill, w.th_id, date_from, date_to)


@app.get("/api/gas/bill-config")
def get_bill_cfg(w: Worker = Depends(get_worker)):
    from datetime import datetime
    c = bill_cfg(w.th_id)
    a, b = default_bill_period(c["bill_day"], datetime.now(TZ).date(), [gas.parse_day(r["d"]) for r in db.gas_list(w.th_id)])
    return {**c, "default_from": a.isoformat(), "default_to": b.isoformat(), "pcs": gas_cfg_id(w.th_id)["kwh"]}


class BillCfg(BaseModel):
    vat: float = 21.0
    bill_day: int | None = None
    tariffs: list[dict] = []


@app.post("/api/gas/bill-config")
def set_bill_cfg(b: BillCfg, w: Worker = Depends(get_worker)):
    if not (0 <= b.vat <= 100) or (b.bill_day is not None and not (1 <= b.bill_day <= 28)) or len(b.tariffs) > 24:
        raise HTTPException(422, "Valoare în afara limitelor")
    ts = []
    for t in b.tariffs:
        try:
            d = gas.parse_day(str(t.get("from"))).isoformat()
            c = float(t.get("contract"))
            cap = None if t.get("cap") in (None, "") else float(t["cap"])
        except (TypeError, ValueError):
            raise HTTPException(422, "Valoare în afara limitelor")
        if not (0 < c <= 5000) or (cap is not None and not (0 < cap <= 5000)):
            raise HTTPException(422, "Valoare în afara limitelor")
        ts.append({"from": d, "contract": c, "cap": cap})
    if len({t["from"] for t in ts}) != len(ts):
        raise HTTPException(422, "Două tarife au aceeași dată de început")
    db.set_meta(w.th_id, "gas_bill", json.dumps({"vat": b.vat, "bill_day": b.bill_day, "tariffs": ts}))
    return get_bill_cfg(w)


# ---------------------------------------------------------------- aranjarea cardurilor (per utilizator)
CARD_IDS = ["now", "boostcard", "schedcard", "setcard", "wcard", "c_temp", "c_run", "c_cmp", "c_dep", "c_cyc",
            "gascard", "boilercard", "diagcard", "acctcard", "tgcard"]
NO_HIDE = {"acctcard"}      # prin Cont se administrează totul: nu se poate ascunde


def clean_layout(raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    ids = lambda k: [i for i in dict.fromkeys(raw.get(k) or []) if i in CARD_IDS] if isinstance(raw.get(k), list) else []
    order = ids("order")
    order += [i for i in CARD_IDS if i not in order]
    size = raw.get("size") if isinstance(raw.get("size"), dict) else {}
    return {"order": order, "hidden": [i for i in ids("hidden") if i not in NO_HIDE], "min": ids("min"),
            "half": ids("half"), "size": {k: v for k, v in size.items() if k in CARD_IDS and v in ("s", "l")}}


@app.get("/api/layout")
def get_layout(u=Depends(current_user)):
    try:
        return clean_layout(json.loads(db.pref(u["id"], "layout") or "{}"))
    except ValueError:
        return clean_layout({})


class LayoutBody(BaseModel):
    layout: dict


@app.post("/api/layout")
def set_layout(b: LayoutBody, u=Depends(current_user)):
    lay = clean_layout(b.layout)
    db.set_pref(u["id"], "layout", json.dumps(lay))
    return lay


@app.delete("/api/layout")
def reset_layout(u=Depends(current_user)):
    db.set_pref(u["id"], "layout", "{}")
    return clean_layout({})


# ---------------------------------------------------------------- setări centrală (manual)
BOILER_LIMITS = {"ch": (20.0, 85.0), "dhw": (30.0, 70.0)}


def boiler_payload(th_id: int) -> dict:
    rows = db.boiler_list(th_id)
    cur = {k: next(({"v": r[k], "ts": r["ts"]} for r in rows if r[k] is not None), None) for k in ("ch", "dhw")}
    return {"current": cur, "history": rows, "limits": {k: {"min": v[0], "max": v[1]} for k, v in BOILER_LIMITS.items()}}


def boiler_add(th_id: int, ch, dhw) -> None:
    """Notează temperaturile setate pe centrală (folosit de pagină și de botul Telegram). Ridică HTTPException."""
    if ch is None and dhw is None:
        raise HTTPException(422, "Completează cel puțin o temperatură")
    for k, v in (("ch", ch), ("dhw", dhw)):
        lo, hi = BOILER_LIMITS[k]
        if v is not None and not (lo <= v <= hi):
            raise HTTPException(422, f"Temperatura trebuie să fie între {lo:g} și {hi:g} °C")
    db.boiler_add(th_id, int(time.time()), None if ch is None else round(ch, 1), None if dhw is None else round(dhw, 1))


class BoilerBody(BaseModel):
    ch: float | None = None
    dhw: float | None = None


@app.get("/api/boiler")
def get_boiler(w: Worker = Depends(get_worker)):
    return boiler_payload(w.th_id)


@app.post("/api/boiler")
def set_boiler(b: BoilerBody, w: Worker = Depends(get_worker)):
    boiler_add(w.th_id, b.ch, b.dhw)
    return boiler_payload(w.th_id)


@app.delete("/api/boiler/{rid}")
def del_boiler(rid: int, w: Worker = Depends(get_worker)):
    if not db.boiler_delete(w.th_id, rid):
        raise HTTPException(404, "Înregistrare inexistentă")
    return boiler_payload(w.th_id)


# ---------------------------------------------------------------- Telegram
def gas_add_for_bot(th_id: int, date: str, index: float, reset: bool) -> None:
    gas_add(th_id, date, index, reset)


tg = telegram_bot.Bot(_tg_token(), db, reg, TZ, gas_add_for_bot, boiler_add, gas_bill, MIN_TEMP, MAX_TEMP,
                      base=os.environ.get("TELEGRAM_API", telegram_bot.API))


def _tg_info(u) -> dict:
    ths = {t["id"]: t["name"] for t in db.thermostats(u["id"])}
    return {"enabled": tg.enabled, "bot": tg.username,
            "chats": [{"chat_id": c["chat_id"], "name": c["name"], "th": ths.get(c["th_id"]) or ""} for c in db.tg_chats(u["id"])],
            "alerts": telegram_bot.load_alerts(db, u["id"]),
            "limits": {k: {"min": v[2], "max": v[3]} for k, v in telegram_bot.ALERT_KINDS.items() if v[1] is not None}}


@app.get("/api/telegram")
def telegram_get(u=Depends(current_user)):
    return _tg_info(u)


@app.post("/api/telegram/code")
def telegram_code(u=Depends(current_user)):
    if not tg.enabled:
        raise HTTPException(409, "Botul Telegram nu este configurat. Administratorul trebuie să pună tokenul botului.")
    code = telegram_bot.new_code(db, u["id"], lang_var.get())
    return {"code": code, "ttl": telegram_bot.CODE_TTL, "bot": tg.username}


@app.delete("/api/telegram/chats/{chat_id}")
def telegram_unlink(chat_id: int, u=Depends(current_user)):
    if not db.tg_unlink(chat_id, u["id"]):
        raise HTTPException(404, "Conversație inexistentă")
    return _tg_info(u)


class TgAlerts(BaseModel):
    alerts: dict


@app.post("/api/telegram/alerts")
def telegram_alerts(b: TgAlerts, u=Depends(current_user)):
    try:
        telegram_bot.save_alerts(db, u["id"], b.alerts)
    except ValueError as e:
        raise HTTPException(422, str(e))
    return _tg_info(u)


@app.post("/api/telegram/test")
async def telegram_test(u=Depends(current_user)):
    if not tg.enabled or not tg.http:
        raise HTTPException(409, "Botul Telegram nu este configurat. Administratorul trebuie să pună tokenul botului.")
    if not await tg.broadcast(u["id"], "test"):
        raise HTTPException(409, "Nicio conversație Telegram legată")
    return {"ok": True}


class PresetsBody(BaseModel):
    presets: list[dict]


@app.get("/api/presets")
def get_presets(w: Worker = Depends(get_worker)):
    return {"presets": telegram_bot.get_presets(db, w.th_id, lang_var.get())}


@app.post("/api/presets")
def set_presets(b: PresetsBody, w: Worker = Depends(get_worker)):
    try:
        return {"presets": telegram_bot.save_presets(db, w.th_id, b.presets, MIN_TEMP, MAX_TEMP)}
    except ValueError as e:
        raise HTTPException(422, str(e))


@app.get("/api/health")
def health():
    return {"ok": True}


# ---------------------------------------------------------------- frontend
STATIC = os.path.join(os.path.dirname(__file__), "..", "static")


BUILD = str(int(max(os.path.getmtime(os.path.join(STATIC, f)) for f in os.listdir(STATIC))))


@app.middleware("http")
async def set_lang(request: Request, call_next):
    lang_var.set("en" if request.headers.get("x-lang") == "en" else "ro")
    return await call_next(request)


@app.exception_handler(HTTPException)
async def http_exc(request: Request, exc: HTTPException):
    return JSONResponse({"detail": tr(exc.detail)}, status_code=exc.status_code)


@app.middleware("http")
async def no_stale_cache(request: Request, call_next):
    """Fișierele statice nu se păstrează în cache: după un update browserul ia mereu codul nou."""
    resp = await call_next(request)
    if not request.url.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp


@app.get("/")
def index(request: Request):
    try:
        current_user(request)
    except HTTPException:
        return RedirectResponse("/login.html")
    html = open(os.path.join(STATIC, "index.html"), encoding="utf-8").read().replace("__BUILD__", BUILD)
    return HTMLResponse(html)


app.mount("/", StaticFiles(directory=STATIC), name="static")
