"""Bot Telegram: comenzi, butoane și alerte per utilizator.

Securitate:
- răspunde doar conversațiilor PRIVATE legate de un utilizator (lista albă = tabelul tg_links);
- legarea se face cu un cod de unică folosință (10 min) generat din pagina web, păstrat doar ca hash;
- tokenul botului nu se scrie niciodată în log (URL-ul îl conține, deci erorile sunt redactate).
"""
from __future__ import annotations

import asyncio
import hashlib
import html
import json
import logging
import os
import re
import secrets
import time
from collections import defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

from . import i18n
from .salus_client import SalusError

log = logging.getLogger("salus-plus.telegram")

API = os.environ.get("TELEGRAM_API", "https://api.telegram.org")
CODE_TTL = 600
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
MAX_CHATS = 5

# tip -> (activ implicit, valoare implicită | None, minim, maxim)
ALERT_KINDS = {
    "cold": (True, 16.0, 5.0, 30.0),          # °C, sub prag
    "hot": (False, 26.0, 15.0, 35.0),         # °C, peste prag
    "offline": (True, 30, 10, 720),           # minute fără date
    "battery": (True, None, None, None),
    "heating_long": (False, 6.0, 1.0, 24.0),  # ore de cerere continuă de căldură
    "gas": (False, 7, 2, 60),                 # zile de la ultimul index
}
ALIASES = {"frig": "cold", "cold": "cold", "cald": "hot", "hot": "hot", "offline": "offline", "baterie": "battery",
           "battery": "battery", "centrala": "heating_long", "heating": "heating_long", "gaz": "gas", "gas": "gas"}
DEFAULT_PRESETS = {"ro": [("Confort", 22.0), ("Eco", 18.0), ("Absent", 16.0)], "en": [("Comfort", 22.0), ("Eco", 18.0), ("Away", 16.0)]}

# ------------------------------------------------------------------ texte (ro, en)
M = {
    "intro_unlinked": ("👋 Bun venit la Salus Plus.\nCa să controlezi termostatul de aici: în pagina web deschide ⚙ → Telegram → „Generează cod”, apoi trimite aici:\n<code>/leaga COD</code>",
                       "👋 Welcome to Salus Plus.\nTo control your thermostat from here: in the web page open ⚙ → Telegram → “Generate code”, then send:\n<code>/link CODE</code>"),
    "not_linked": ("Această conversație nu este legată de un cont. Trimite /start pentru instrucțiuni.",
                   "This chat is not linked to an account. Send /start for instructions."),
    "link_ok": ("✅ Conectat ca <b>{email}</b>. Trimite /status sau /ajutor.", "✅ Linked as <b>{email}</b>. Send /status or /help."),
    "link_bad": ("❌ Cod invalid sau expirat. Generează unul nou din pagină.", "❌ Invalid or expired code. Generate a new one in the web page."),
    "link_many": ("Prea multe încercări. Mai încearcă peste câteva minute.", "Too many attempts. Try again in a few minutes."),
    "link_full": ("Contul are deja {n} conversații legate. Șterge una din pagină.", "The account already has {n} linked chats. Remove one in the web page."),
    "link_usage": ("Trimite <code>/leaga COD</code> (codul îl generezi din pagină).", "Send <code>/link CODE</code> (generate the code in the web page)."),
    "unlinked": ("Conversația a fost deconectată. Nu voi mai răspunde aici.", "This chat was unlinked. I will not answer here anymore."),
    "no_th": ("Nu ai niciun termostat adăugat în Salus Plus.", "You have no thermostat added in Salus Plus."),
    "no_data": ("Încă nu am date de la <b>{name}</b>.", "No data yet from <b>{name}</b>."),
    "st_head": ("🌡 <b>{name}</b>", "🌡 <b>{name}</b>"),
    "st_temp": ("Cameră: <b>{temp} °C</b> · setat: <b>{sp} °C</b>", "Room: <b>{temp} °C</b> · set: <b>{sp} °C</b>"),
    "st_mode": ("Mod: {mode}", "Mode: {mode}"),
    "st_heat_on": ("Centrala: 🔥 cere căldură", "Boiler: 🔥 calling for heat"),
    "st_heat_off": ("Centrala: ⏸ nu cere căldură", "Boiler: ⏸ not calling for heat"),
    "st_age": ("Date de acum {age}", "Data from {age} ago"),
    "st_old": ("⚠ Date vechi: acum {age}", "⚠ Stale data: {age} ago"),
    "m_auto": ("Program", "Schedule"), "m_manual": ("Manual", "Manual"), "m_off": ("Vară (oprit)", "Summer (off)"),
    "m_winter": ("Iarnă (pornit)", "Winter (on)"),
    "hold": ("menținere temporară", "temporary hold"),
    "boost_on": ("boost {h} h", "boost {h} h"),
    "b_auto": ("📅 Program", "📅 Schedule"), "b_manual": ("✋ Manual", "✋ Manual"),
    "b_off": ("☀ Vară", "☀ Summer"), "b_winter": ("❄ Iarnă (pornește)", "❄ Winter (turn on)"),
    "b_boost": ("⚡ Boost {h} h", "⚡ Boost {h} h"), "b_boost_off": ("✖ Anulează boost", "✖ Cancel boost"),
    "b_refresh": ("🔄 Actualizează", "🔄 Refresh"), "b_th": ("🔀 Alt termostat", "🔀 Other thermostat"),
    "ok_set": ("✅ {name}: setat la <b>{v} °C</b>.", "✅ {name}: set to <b>{v} °C</b>."),
    "ok_set_unconf": ("⏳ {name}: am trimis <b>{v} °C</b>, dar termostatul nu a confirmat încă (pe baterie poate întârzia). Verifică cu /status.",
                      "⏳ {name}: sent <b>{v} °C</b> but the thermostat has not confirmed yet (battery devices can be slow). Check with /status."),
    "ok_mode": ("✅ {name}: mod <b>{mode}</b>.", "✅ {name}: mode <b>{mode}</b>."),
    "ok_mode_unconf": ("⏳ {name}: comandă trimisă ({mode}), fără confirmare încă. Verifică cu /status.", "⏳ {name}: command sent ({mode}), not confirmed yet. Check with /status."),
    "ok_boost": ("✅ {name}: boost {h} h pornit.", "✅ {name}: boost {h} h started."),
    "ok_boost_off": ("✅ {name}: boost anulat.", "✅ {name}: boost cancelled."),
    "err": ("❌ {e}", "❌ {e}"),
    "err_generic": ("❌ Nu am reușit să trimit comanda. Încearcă din nou.", "❌ Could not send the command. Try again."),
    "usage_set": ("Folosește: <code>/set 21.5</code> (între {lo} și {hi} °C)", "Use: <code>/set 21.5</code> (between {lo} and {hi} °C)"),
    "usage_mod": ("Alege modul:", "Choose a mode:"),
    "usage_boost": ("Boost: <code>/boost 2</code> (1–3 ore), <code>/boost 2 24</code> (cu temperatură) sau <code>/boost off</code>.",
                    "Boost: <code>/boost 2</code> (1–3 h), <code>/boost 2 24</code> (with temperature) or <code>/boost off</code>."),
    "presets_head": ("Presetări pentru <b>{name}</b>:", "Presets for <b>{name}</b>:"),
    "presets_none": ("Nu ai presetări pentru <b>{name}</b>. Adaugă-le în pagină, la ⚙ → Telegram.", "No presets for <b>{name}</b>. Add them in the web page under ⚙ → Telegram."),
    "th_pick": ("Alege termostatul (acum: <b>{name}</b>):", "Choose the thermostat (now: <b>{name}</b>):"),
    "th_set": ("✅ Termostat activ: <b>{name}</b>.", "✅ Active thermostat: <b>{name}</b>."),
    "gas_last": ("🧾 <b>{name}</b>: ultimul index <b>{idx}</b> mc, din {d} (acum {days} zile).\nTrimite <code>/gaz INDEX</code> ca să adaugi citirea de azi. Contor nou: <code>/gaz INDEX nou</code>.",
                 "🧾 <b>{name}</b>: last index <b>{idx}</b> m³ on {d} ({days} days ago).\nSend <code>/gas INDEX</code> to add today's reading. New meter: <code>/gas INDEX new</code>."),
    "gas_none": ("🧾 <b>{name}</b>: nu ai nicio citire. Trimite <code>/gaz INDEX</code> (ex.: <code>/gaz 1234.567</code>).",
                 "🧾 <b>{name}</b>: no readings yet. Send <code>/gas INDEX</code> (e.g. <code>/gas 1234.567</code>)."),
    "gas_ok": ("✅ <b>{name}</b>: index {idx} mc salvat pentru {d}.", "✅ <b>{name}</b>: index {idx} m³ saved for {d}."),
    "gas_ok_use": ("✅ <b>{name}</b>: index {idx} mc salvat pentru {d}.\nDin {pd}: {m3} mc în {n} zile (≈ {avg} mc/zi).",
                   "✅ <b>{name}</b>: index {idx} m³ saved for {d}.\nSince {pd}: {m3} m³ in {n} days (≈ {avg} m³/day)."),
    "bo_cur": ("🔥 <b>{name}</b>: setări notate pe centrală\nTur calorifere: {ch}\nApă caldă: {dhw}", "🔥 <b>{name}</b>: boiler settings you noted\nRadiator flow: {ch}\nHot water: {dhw}"),
    "bo_none": ("nenotat", "not noted"),
    "bo_val": ("<b>{v} °C</b> (din {d})", "<b>{v} °C</b> (since {d})"),
    "bo_hint": ("Notează: <code>/centrala tur 55</code>, <code>/centrala apa 48</code> sau ambele: <code>/centrala tur 55 apa 48</code>",
                "Note: <code>/boiler flow 55</code>, <code>/boiler water 48</code> or both: <code>/boiler flow 55 water 48</code>"),
    "bo_ok": ("✅ Notat pentru <b>{name}</b>: {parts}.", "✅ Noted for <b>{name}</b>: {parts}."),
    "bo_p_ch": ("tur calorifere {v} °C", "radiator flow {v} °C"), "bo_p_dhw": ("apă caldă {v} °C", "hot water {v} °C"),
    "bill": ("🧾 <b>{name}</b>: factură estimată\nPerioada {a} – {b} ({n} zile)\nConsum: {m} mc ≈ {k} kWh\n{lines}\nFără TVA: {net} lei · TVA {vp}%: {vat} lei\n<b>Total: {total} lei</b>{est}",
             "🧾 <b>{name}</b>: estimated invoice\nPeriod {a} – {b} ({n} days)\nConsumption: {m} m³ ≈ {k} kWh\n{lines}\nExcl. VAT: {net} lei · VAT {vp}%: {vat} lei\n<b>Total: {total} lei</b>{est}"),
    "bill_line": ("• {a}–{b}: {k} kWh × {u} = {net} lei", "• {a}–{b}: {k} kWh × {u} = {net} lei"),
    "bill_est": ("\n⚠ Estimare: pentru {n} zile nu am încă citire de contor.", "\n⚠ Estimate: no meter reading yet for {n} days."),
    "alerts_head": ("🔔 <b>Alerte</b> (apasă ca să activezi/dezactivezi):", "🔔 <b>Alerts</b> (tap to turn on/off):"),
    "alerts_hint": ("Prag: <code>/alerte frig 15</code> · oprire: <code>/alerte frig off</code>\nTipuri: frig, cald, offline, baterie, centrala, gaz",
                    "Threshold: <code>/alerts cold 15</code> · off: <code>/alerts cold off</code>\nTypes: cold, hot, offline, battery, heating, gas"),
    "alerts_saved": ("✅ Alerta „{kind}” a fost salvată.", "✅ Alert “{kind}” saved."),
    "alerts_bad": ("Valoare invalidă pentru „{kind}”: {lo}–{hi}.", "Invalid value for “{kind}”: {lo}–{hi}."),
    "alerts_unknown": ("Tip de alertă necunoscut.", "Unknown alert type."),
    "al_cold": ("🥶 Frig sub {v} °C", "🥶 Cold below {v} °C"), "al_hot": ("🥵 Cald peste {v} °C", "🥵 Hot above {v} °C"),
    "al_offline": ("📡 Fără date {v} min", "📡 No data {v} min"), "al_battery": ("🪫 Baterie slabă", "🪫 Low battery"),
    "al_heating_long": ("🔥 Centrala cere căldură > {v} h", "🔥 Heat demand > {v} h"), "al_gas": ("🧾 Index gaz la {v} zile", "🧾 Gas index every {v} days"),
    "k_cold": ("frig", "cold"), "k_hot": ("cald", "hot"), "k_offline": ("offline", "offline"), "k_battery": ("baterie", "battery"),
    "k_heating_long": ("centrala", "heating"), "k_gas": ("gaz", "gas"),
    "help": ("<b>Salus Plus</b>\n/status – starea + butoane\n/set 21.5 – setează temperatura\n/preseturi – Confort / Eco / Absent…\n/mod – Program, Manual, Vară, Iarnă\n/boost 2 – încălzire forțată 1–3 h\n/gaz 1234.5 – index contor gaz\n/alerte – notificări\n/termostat – schimbă termostatul activ\n/deslegare – deconectează conversația",
             "<b>Salus Plus</b>\n/status – state + buttons\n/set 21.5 – set temperature\n/presets – Comfort / Eco / Away…\n/mode – Schedule, Manual, Summer, Winter\n/boost 2 – forced heating 1–3 h\n/gas 1234.5 – gas meter index\n/boiler flow 55 water 48 – note the boiler's set temperatures\n/bill – estimated invoice for the last period\n/alerts – notifications\n/thermostat – change active thermostat\n/unlink – disconnect this chat"),
    "unknown": ("Nu am înțeles. Trimite /ajutor.", "I did not understand. Send /help."),
    "test": ("🔔 Mesaj de test de la Salus Plus. Botul funcționează.", "🔔 Test message from Salus Plus. The bot works."),
    # alerte
    "a_cold": ("🥶 <b>{name}</b>: în cameră sunt {temp} °C (sub pragul de {v} °C).", "🥶 <b>{name}</b>: the room is at {temp} °C (below your {v} °C limit)."),
    "a_cold_ok": ("✅ <b>{name}</b>: temperatura a revenit la {temp} °C.", "✅ <b>{name}</b>: temperature is back to {temp} °C."),
    "a_hot": ("🥵 <b>{name}</b>: în cameră sunt {temp} °C (peste pragul de {v} °C).", "🥵 <b>{name}</b>: the room is at {temp} °C (above your {v} °C limit)."),
    "a_hot_ok": ("✅ <b>{name}</b>: temperatura a revenit la {temp} °C.", "✅ <b>{name}</b>: temperature is back to {temp} °C."),
    "a_offline": ("📡 <b>{name}</b>: nu am primit date de {v} min. Verifică termostatul și conexiunea la internet.", "📡 <b>{name}</b>: no data for {v} min. Check the thermostat and its internet connection."),
    "a_offline_ok": ("✅ <b>{name}</b>: datele au revenit.", "✅ <b>{name}</b>: data is flowing again."),
    "a_battery": ("🪫 <b>{name}</b>: bateriile termostatului sunt slabe. Schimbă-le.", "🪫 <b>{name}</b>: the thermostat batteries are low. Replace them."),
    "a_battery_ok": ("✅ <b>{name}</b>: bateriile sunt din nou în regulă.", "✅ <b>{name}</b>: batteries are fine again."),
    "a_heating_long": ("🔥 <b>{name}</b>: centrala cere căldură continuu de {v} h (cameră {temp} °C, setat {sp} °C).", "🔥 <b>{name}</b>: heat demand has been continuous for {v} h (room {temp} °C, set {sp} °C)."),
    "a_heating_long_ok": ("✅ <b>{name}</b>: centrala nu mai cere căldură.", "✅ <b>{name}</b>: heat demand has stopped."),
    "a_gas": ("🧾 <b>{name}</b>: nu ai mai trecut indexul contorului de gaz de {v} zile. Trimite <code>/gaz INDEX</code>.", "🧾 <b>{name}</b>: you have not entered the gas meter index for {v} days. Send <code>/gas INDEX</code>."),
}


def t(lang: str, key: str, **kw) -> str:
    ro, en = M[key]
    return (en if lang == "en" else ro).format(**kw)


def h(x) -> str:
    return html.escape(str(x), quote=False)


def num(lang: str, x: float, nd: int = 1) -> str:
    s = f"{x:.{nd}f}"
    return s.replace(".", ",") if lang != "en" else s


def ago(sec: float) -> str:
    m = int(sec // 60)
    return "&lt;1 min" if m < 1 else f"{m} min" if m < 60 else f"{m // 60} h {m % 60:02d} min"


# ------------------------------------------------------------------ configurări folosite și de pagina web
def load_alerts(db, uid: int) -> dict:
    try:
        raw = json.loads(db.pref(uid, "alerts") or "{}")
    except ValueError:
        raw = {}
    out = {}
    for k, (on, val, lo, hi) in ALERT_KINDS.items():
        r = raw.get(k) if isinstance(raw.get(k), dict) else {}
        v = r.get("value", val)
        try:
            v = None if val is None else min(hi, max(lo, float(v)))
            if isinstance(val, int) and v is not None:
                v = int(round(v))
        except (TypeError, ValueError):
            v = val
        out[k] = {"on": bool(r.get("on", on)), "value": v}
    return out


def save_alerts(db, uid: int, cfg: dict) -> dict:
    """Validează și salvează; alertele oprite își șterg starea (la reactivare pot suna din nou). Ridică ValueError."""
    cur = load_alerts(db, uid)
    for k, (on, val, lo, hi) in ALERT_KINDS.items():
        if k not in cfg:
            continue
        c = cfg[k]
        if not isinstance(c, dict):
            raise ValueError("Valoare în afara limitelor")
        if "on" in c:
            cur[k]["on"] = bool(c["on"])
        if val is not None and c.get("value") is not None:
            try:
                v = float(c["value"])
            except (TypeError, ValueError):
                raise ValueError("Valoare în afara limitelor")
            if not (lo <= v <= hi):
                raise ValueError("Valoare în afara limitelor")
            cur[k]["value"] = int(round(v)) if isinstance(val, int) else round(v, 1)
        if not cur[k]["on"]:
            db.clear_alert_kind(uid, k)
    db.set_pref(uid, "alerts", json.dumps(cur))
    return cur


def get_presets(db, th_id: int, lang: str = "ro") -> list[dict]:
    raw = db.get_meta(th_id, "presets")
    if raw is None:
        return [{"name": n, "temp": v} for n, v in DEFAULT_PRESETS["en" if lang == "en" else "ro"]]
    try:
        return [{"name": str(p["name"])[:14], "temp": float(p["temp"])} for p in json.loads(raw)][:6]
    except (ValueError, KeyError, TypeError):
        return []


def save_presets(db, th_id: int, items: list[dict], lo: float, hi: float) -> list[dict]:
    if len(items) > 6:
        raise ValueError("Valoare în afara limitelor")
    out = []
    for p in items:
        name = str(p.get("name", "")).strip()[:14]
        try:
            temp = round(float(p.get("temp")), 1)
        except (TypeError, ValueError):
            raise ValueError("Valoare în afara limitelor")
        if not name or not (lo <= temp <= hi):
            raise ValueError("Valoare în afara limitelor")
        out.append({"name": name, "temp": temp})
    db.set_meta(th_id, "presets", json.dumps(out))
    return out


def code_hash(code: str) -> str:
    return hashlib.sha256(("salus-plus/tg-link/v1:" + re.sub(r"[^A-Z0-9]", "", code.upper())).encode()).hexdigest()


def new_code(db, uid: int, lang: str) -> str:
    raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
    db.tg_new_code(code_hash(raw), uid, lang, CODE_TTL)
    return raw[:4] + "-" + raw[4:]


# ------------------------------------------------------------------ alerte (calcul fără rețea, testabil)
def compute_alerts(db, reg, tz: ZoneInfo, now: int | None = None) -> list[dict]:
    """Evaluează alertele tuturor utilizatorilor legați la Telegram și întoarce evenimentele de trimis."""
    now = now or int(time.time())
    events: list[dict] = []
    for uid in db.tg_all_users():
        cfg = load_alerts(db, uid)
        for th in db.thermostats(uid):
            w = reg.get(th["id"])
            r = db.last_reading(th["id"])
            if not w or not r:
                continue
            age = now - r["ts"]
            fresh = age <= cfg["offline"]["value"] * 60

            def flip(kind: str, active: bool, **kw) -> None:
                st = db.alert_state(uid, th["id"], kind)
                was = bool(st and st["active"])
                if active and not was:
                    events.append({"uid": uid, "kind": kind, "phase": "fire", "name": th["name"], **kw})
                elif was and not active:
                    events.append({"uid": uid, "kind": kind, "phase": "clear", "name": th["name"], **kw})
                if active != was or not st:
                    db.set_alert_state(uid, th["id"], kind, active, now)

            def was_active(kind: str) -> bool:
                st = db.alert_state(uid, th["id"], kind)
                return bool(st and st["active"])

            if cfg["offline"]["on"]:
                flip("offline", not fresh, v=cfg["offline"]["value"], temp=r["temp"])
            if fresh:   # temperaturile vechi nu spun nimic despre acum
                if cfg["cold"]["on"]:
                    v = cfg["cold"]["value"]
                    flip("cold", r["temp"] < v + (0.5 if was_active("cold") else 0), v=v, temp=r["temp"])
                if cfg["hot"]["on"]:
                    v = cfg["hot"]["value"]
                    flip("hot", r["temp"] > v - (0.5 if was_active("hot") else 0), v=v, temp=r["temp"])
                if cfg["heating_long"]["on"]:
                    start = db.open_cycle_start(th["id"]) if r["heating"] else None
                    hrs = (now - start) / 3600 if start else 0
                    flip("heating_long", hrs >= cfg["heating_long"]["value"], v=round(hrs, 1), temp=r["temp"], sp=r["setpoint"])
                if cfg["battery"]["on"]:
                    flip("battery", w.extra.get("battery_ok") is False)
            if cfg["gas"]["on"]:
                rows = db.gas_list(th["id"])
                days = (datetime.fromtimestamp(now, tz).date() - datetime.strptime(rows[-1]["d"], "%Y-%m-%d").date()).days if rows else 0
                due = bool(rows) and days >= cfg["gas"]["value"]
                st = db.alert_state(uid, th["id"], "gas")
                if due and (not st or not st["active"] or now - st["ts"] >= 7 * 86400):   # reamintire săptămânală
                    events.append({"uid": uid, "kind": "gas", "phase": "fire", "name": th["name"], "v": days})
                    db.set_alert_state(uid, th["id"], "gas", True, now)
                elif not due and st and st["active"]:
                    db.set_alert_state(uid, th["id"], "gas", False, now)   # fără mesaj la revenire
    return events


# ------------------------------------------------------------------ botul
class Bot:
    def __init__(self, token: str | None, db, reg, tz: ZoneInfo, gas_add, boiler_add, bill, lo: float, hi: float, base: str = API):
        self.token = (token or "").strip()
        self.enabled = bool(self.token)
        self.db, self.reg, self.tz, self.gas_add, self.boiler_add, self.bill, self.lo, self.hi, self.base = db, reg, tz, gas_add, boiler_add, bill, lo, hi, base
        self.username: str | None = None
        self.http: httpx.AsyncClient | None = None
        self.fails: dict[int, list[float]] = defaultdict(list)
        self.global_fails: list[float] = []
        self.started = time.time()
        self._tasks: list[asyncio.Task] = []

    # ---- rețea
    def _safe(self, e: Exception) -> str:
        return f"{type(e).__name__}: {str(e)[:120]}".replace(self.token, "***")

    async def call(self, method: str, _t: float = 15, **params):
        res = await self._call(method, _t, **params)
        if res is self._PARSE and params.get("parse_mode"):      # formatarea a fost refuzată: retrimitem ca text simplu
            plain = {k: v for k, v in params.items() if k != "parse_mode"}
            plain["text"] = html.unescape(re.sub(r"<[^>]+>", "", params.get("text", "")))
            res = await self._call(method, _t, **plain)
        return None if res is self._PARSE else res

    _PARSE = object()

    async def _call(self, method: str, _t: float = 15, **params):
        try:
            r = await self.http.post(f"{self.base}/bot{self.token}/{method}", json=params, timeout=_t)
            j = r.json()
        except Exception as e:  # noqa: BLE001
            log.warning("Telegram %s: %s", method, self._safe(e))
            return None
        if not j.get("ok"):
            d = str(j.get("description", ""))
            if "not modified" in d:
                return None
            if "can't parse entities" in d:
                return self._PARSE
            log.warning("Telegram %s: %s %s", method, r.status_code, str(j.get("description", ""))[:100])
            return None
        return j.get("result")

    async def send(self, chat_id: int, text: str, kb: list | None = None):
        p = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
        if kb:
            p["reply_markup"] = {"inline_keyboard": kb}
        return await self.call("sendMessage", **p)

    async def broadcast(self, uid: int, key: str, **kw) -> int:
        n = 0
        for c in self.db.tg_chats(uid):
            if await self.send(c["chat_id"], t(c["lang"], key, **{**kw, **self._fmt(c["lang"], kw)})):
                n += 1
        return n

    @staticmethod
    def _fmt(lang: str, kw: dict) -> dict:
        out = {}
        for k in ("temp", "sp"):
            if isinstance(kw.get(k), (int, float)):
                out[k] = num(lang, kw[k])
        if "name" in kw:
            out["name"] = h(kw["name"])
        if isinstance(kw.get("v"), float):
            out["v"] = num(lang, kw["v"], 1 if kw["v"] % 1 else 0)
        return out

    # ---- pornire
    def start(self) -> None:
        if self.enabled:
            self._tasks = [asyncio.create_task(self.run())]

    async def stop(self) -> None:
        for tk in self._tasks:
            tk.cancel()
        if self.http:
            await self.http.aclose()

    async def run(self) -> None:
        self.http = httpx.AsyncClient()
        while True:
            me = await self.call("getMe")
            if me:
                self.username = me.get("username")
                break
            await asyncio.sleep(30)
        log.info("Bot Telegram pornit: @%s", self.username)
        for lang, desc in (("", "ro"), ("en", "en")):
            cmds = self._commands(desc)
            await self.call("setMyCommands", commands=cmds, **({"language_code": lang} if lang else {}))
        await asyncio.gather(self.poll_loop(), self.alert_loop())

    @staticmethod
    def _commands(lang: str) -> list[dict]:
        ro = [("status", "Starea termostatului"), ("set", "Setează temperatura"), ("preseturi", "Presetări rapide"), ("mod", "Program / Manual / Vară / Iarnă"),
              ("boost", "Încălzire forțată 1–3 h"), ("gaz", "Index contor gaz"), ("centrala", "Notează setările centralei"), ("factura", "Factura estimată"), ("alerte", "Alerte"), ("termostat", "Alege termostatul"), ("ajutor", "Ajutor")]
        en = [("status", "Thermostat state"), ("set", "Set temperature"), ("presets", "Quick presets"), ("mode", "Schedule / Manual / Summer / Winter"),
              ("boost", "Forced heating 1–3 h"), ("gas", "Gas meter index"), ("boiler", "Note boiler settings"), ("bill", "Estimated invoice"), ("alerts", "Alerts"), ("thermostat", "Choose thermostat"), ("help", "Help")]
        return [{"command": c, "description": d} for c, d in (en if lang == "en" else ro)]

    async def poll_loop(self) -> None:
        offset = None
        while True:
            p = {"timeout": 30, "allowed_updates": ["message", "callback_query"]}
            if offset:
                p["offset"] = offset
            ups = await self.call("getUpdates", _t=45, **p)
            if ups is None:
                await asyncio.sleep(5)
                continue
            for u in ups:
                offset = u["update_id"] + 1
                try:
                    if "message" in u:
                        await self.on_message(u["message"])
                    elif "callback_query" in u:
                        await self.on_callback(u["callback_query"])
                except Exception as e:  # noqa: BLE001
                    log.warning("Eroare la procesarea unui mesaj Telegram: %s", self._safe(e))

    async def alert_loop(self) -> None:
        grace = int(os.environ.get("TG_GRACE_SECONDS", "120"))
        every = int(os.environ.get("TG_ALERT_EVERY", "60"))
        await asyncio.sleep(min(90, grace))
        while True:
            try:
                if time.time() - self.started > grace:   # după repornire, lăsăm termostatele să citească înainte să judecăm
                    for ev in await asyncio.to_thread(compute_alerts, self.db, self.reg, self.tz):
                        key = f"a_{ev['kind']}" + ("_ok" if ev["phase"] == "clear" else "")
                        await self.broadcast(ev["uid"], key, **{k: v for k, v in ev.items() if k not in ("uid", "kind", "phase")})
            except Exception as e:  # noqa: BLE001
                log.warning("Eroare la verificarea alertelor: %s", self._safe(e))
            await asyncio.sleep(every)

    # ---- context
    def ctx(self, link):
        """(utilizator, lista termostatelor, termostatul activ | None)."""
        ths = self.db.thermostats(link["user_id"])
        cur = next((x for x in ths if x["id"] == link["th_id"]), ths[0] if ths else None)
        return ths, cur

    # ---- mesaje
    async def on_message(self, m: dict) -> None:
        chat = m.get("chat") or {}
        if chat.get("type") != "private":
            return
        cid, text = chat["id"], (m.get("text") or "").strip()
        if not text:
            return
        guess = "en" if str((m.get("from") or {}).get("language_code", "")).startswith("en") else "ro"
        mm = re.match(r"^/([A-Za-z_]+)(?:@\w+)?(?:\s+(.*))?$", text, re.S)
        cmd, arg = (mm.group(1).lower(), (mm.group(2) or "").strip()) if mm else ("", text)
        link = self.db.tg_chat(cid)
        if cmd in ("leaga", "link"):
            return await self.do_link(m, cid, arg, link, guess)
        if not link:
            return await self.send(cid, t(guess, "intro_unlinked" if cmd == "start" else "not_linked"))
        lang = link["lang"]
        i18n.lang_var.set(lang)
        ths, cur = self.ctx(link)
        if cmd == "deslegare" or cmd == "unlink":
            self.db.tg_unlink(cid)
            return await self.send(cid, t(lang, "unlinked"))
        if cmd in ("ajutor", "help"):
            return await self.send(cid, t(lang, "help"))
        if cmd in ("alerte", "alerts"):
            return await self.cmd_alerts(cid, link, arg)
        if not cmd:
            return await self.send(cid, t(lang, "unknown"))
        if cmd == "start":
            email = (self.db.user(link["user_id"]) or {"email": ""})["email"]
            await self.send(cid, t(lang, "link_ok", email=h(email)))
        if not cur:
            return await self.send(cid, t(lang, "no_th"))
        w = self.reg.get(cur["id"])
        if not w:
            return await self.send(cid, t(lang, "no_th"))
        if cmd in ("status", "start"):
            return await self.send_status(cid, w, lang)
        if cmd == "set":
            return await self.cmd_set(cid, w, lang, arg)
        if cmd in ("mod", "mode"):
            return await self.cmd_mode(cid, w, lang, arg)
        if cmd == "boost":
            return await self.cmd_boost(cid, w, lang, arg)
        if cmd in ("preseturi", "presets", "preset"):
            return await self.send_presets(cid, w, lang)
        if cmd in ("gaz", "gas"):
            return await self.cmd_gas(cid, cur, lang, arg)
        if cmd in ("factura", "bill"):
            return await self.cmd_bill(cid, cur, lang)
        if cmd in ("centrala", "boiler"):
            return await self.cmd_boiler(cid, cur, lang, arg)
        if cmd in ("termostat", "thermostat"):
            return await self.send_th_pick(cid, ths, cur, lang)
        await self.send(cid, t(lang, "unknown"))

    # ---- legare
    async def do_link(self, m, cid, arg, link, guess) -> None:
        lang = link["lang"] if link else guess
        if not arg:
            return await self.send(cid, t(lang, "link_usage"))
        now = time.time()
        self.fails[cid] = [x for x in self.fails[cid] if now - x < 900]
        self.global_fails = [x for x in self.global_fails if now - x < 900]
        if len(self.fails[cid]) >= 5 or len(self.global_fails) >= 30:
            return await self.send(cid, t(lang, "link_many"))
        got = self.db.tg_use_code(code_hash(arg))
        if not got:
            self.fails[cid].append(now)
            self.global_fails.append(now)
            return await self.send(cid, t(lang, "link_bad"))
        uid, clang = got
        u = self.db.user(uid)
        if not u:
            return await self.send(cid, t(lang, "link_bad"))
        mine = self.db.tg_chats(uid)
        if len(mine) >= MAX_CHATS and cid not in {c["chat_id"] for c in mine}:
            return await self.send(cid, t(clang, "link_full", n=MAX_CHATS))
        who = (m.get("from") or {})
        self.db.tg_link(cid, uid, (who.get("first_name") or who.get("username") or "")[:60], clang)
        await self.call("deleteMessage", chat_id=cid, message_id=m["message_id"])   # codul nu rămâne în conversație
        await self.send(cid, t(clang, "link_ok", email=h(u["email"])))

    # ---- stare și butoane
    def state_text(self, w, lang: str) -> str:
        s = w.state_payload()
        head = t(lang, "st_head", name=h(w.name))
        if not s.get("available"):
            return t(lang, "no_data", name=h(w.name))
        mode = t(lang, "m_" + s.get("mode", "auto")) if s.get("mode_on", True) else t(lang, "m_off")
        extra = []
        if s.get("hold") and s.get("mode") == "auto":
            extra.append(t(lang, "hold"))
        if s.get("boost_hours"):
            extra.append(t(lang, "boost_on", h=s["boost_hours"]))
        age = time.time() - s["ts"]
        lines = [head, t(lang, "st_temp", temp=num(lang, s["temp"]), sp=num(lang, s["setpoint"])),
                 t(lang, "st_mode", mode=mode + (" · " + ", ".join(extra) if extra else "")),
                 t(lang, "st_heat_on" if s.get("heating") else "st_heat_off"),
                 t(lang, "st_old" if age > 30 * 60 else "st_age", age=ago(age))]
        return "\n".join(lines)

    def keyboard(self, w, lang: str, multi: bool) -> list:
        s = w.state_payload()
        i = w.th_id
        kb: list[list[dict]] = []
        pr = get_presets(self.db, i, lang)
        row = []
        for p in pr:
            row.append({"text": f"{p['name']} {num(lang, p['temp'], 1 if p['temp'] % 1 else 0)}°", "callback_data": f"t{i}:s:{p['temp']}"})
            if len(row) == 3:
                kb.append(row)
                row = []
        if row:
            kb.append(row)
        kb.append([{"text": "− 0.5", "callback_data": f"t{i}:a:-0.5"}, {"text": "+ 0.5", "callback_data": f"t{i}:a:0.5"}])
        off = s.get("available") and not s.get("mode_on", True)
        kb.append([{"text": t(lang, "b_winter" if off else "b_auto"), "callback_data": f"t{i}:m:{'winter' if off else 'auto'}"}]
                  + ([] if off else [{"text": t(lang, "b_manual"), "callback_data": f"t{i}:m:manual"}, {"text": t(lang, "b_off"), "callback_data": f"t{i}:m:off"}]))
        if s.get("boost_hours"):
            kb.append([{"text": t(lang, "b_boost_off"), "callback_data": f"t{i}:b:0"}])
        else:
            kb.append([{"text": t(lang, "b_boost", h=n), "callback_data": f"t{i}:b:{n}"} for n in (1, 2, 3)])
        last = [{"text": t(lang, "b_refresh"), "callback_data": f"t{i}:r"}]
        if multi:
            last.append({"text": t(lang, "b_th"), "callback_data": f"t{i}:th"})
        kb.append(last)
        return kb

    async def send_status(self, cid, w, lang) -> None:
        multi = len(self.db.thermostats(w.user_id)) > 1
        await self.send(cid, self.state_text(w, lang), self.keyboard(w, lang, multi))

    async def send_presets(self, cid, w, lang) -> None:
        pr = get_presets(self.db, w.th_id, lang)
        if not pr:
            return await self.send(cid, t(lang, "presets_none", name=h(w.name)))
        kb = [[{"text": f"{p['name']} · {num(lang, p['temp'])}°", "callback_data": f"t{w.th_id}:s:{p['temp']}"}] for p in pr]
        await self.send(cid, t(lang, "presets_head", name=h(w.name)), kb)

    async def send_th_pick(self, cid, ths, cur, lang) -> None:
        kb = [[{"text": ("✓ " if x["id"] == cur["id"] else "") + x["name"], "callback_data": f"pick:{x['id']}"}] for x in ths]
        await self.send(cid, t(lang, "th_pick", name=h(cur["name"])), kb)

    # ---- comenzi către termostat
    async def _cmd(self, w, fn, *a):
        async with w.cmd_lock:
            res = await asyncio.to_thread(fn, *a)
            await asyncio.to_thread(w.poll_once)
            return res

    def _err(self, lang: str, e: Exception) -> str:
        if isinstance(e, (ValueError, SalusError)):
            return t(lang, "err", e=h(i18n.tr(str(e))))
        log.warning("Comandă Telegram eșuată: %s", self._safe(e))
        return t(lang, "err_generic")

    async def do_set(self, w, lang, value: float) -> tuple[bool, str]:
        try:
            v, ok = await self._cmd(w, w.client.set_setpoint, value)
        except Exception as e:  # noqa: BLE001
            return False, self._err(lang, e)
        return True, t(lang, "ok_set" if ok else "ok_set_unconf", name=h(w.name), v=num(lang, v))

    async def do_mode(self, w, lang, mode: str) -> tuple[bool, str]:
        try:
            ok = await self._cmd(w, w.client.set_winter if mode == "winter" else w.client.set_mode, *([] if mode == "winter" else [mode]))
        except Exception as e:  # noqa: BLE001
            return False, self._err(lang, e)
        label = t(lang, "m_" + mode)
        return True, t(lang, "ok_mode" if ok else "ok_mode_unconf", name=h(w.name), mode=label)

    async def do_boost(self, w, lang, hours: int, temp: float | None = None) -> tuple[bool, str]:
        try:
            if hours == 0:
                await self._cmd(w, w.client.cancel_boost)
                return True, t(lang, "ok_boost_off", name=h(w.name))
            await self._cmd(w, w.client.boost, hours, temp)
        except Exception as e:  # noqa: BLE001
            return False, self._err(lang, e)
        return True, t(lang, "ok_boost", name=h(w.name), h=hours)

    @staticmethod
    def _float(s: str) -> float | None:
        mm = re.match(r"^\s*(-?\d+(?:[.,]\d+)?)", s or "")
        return float(mm.group(1).replace(",", ".")) if mm else None

    async def cmd_set(self, cid, w, lang, arg) -> None:
        v = self._float(arg)
        if v is None:
            return await self.send(cid, t(lang, "usage_set", lo=num(lang, self.lo), hi=num(lang, self.hi)))
        await self.send(cid, (await self.do_set(w, lang, v))[1])

    async def cmd_mode(self, cid, w, lang, arg) -> None:
        names = {"program": "auto", "auto": "auto", "schedule": "auto", "manual": "manual", "vara": "off", "vară": "off", "summer": "off", "off": "off",
                 "iarna": "winter", "iarnă": "winter", "winter": "winter", "on": "winter"}
        mode = names.get(arg.lower())
        if not mode:
            return await self.send(cid, t(lang, "usage_mod"), [[{"text": t(lang, "b_auto"), "callback_data": f"t{w.th_id}:m:auto"},
                                                                {"text": t(lang, "b_manual"), "callback_data": f"t{w.th_id}:m:manual"}],
                                                               [{"text": t(lang, "b_off"), "callback_data": f"t{w.th_id}:m:off"},
                                                                {"text": t(lang, "b_winter"), "callback_data": f"t{w.th_id}:m:winter"}]])
        await self.send(cid, (await self.do_mode(w, lang, mode))[1])

    async def cmd_boost(self, cid, w, lang, arg) -> None:
        parts = arg.lower().split()
        if not parts:
            return await self.send(cid, t(lang, "usage_boost"), [[{"text": t(lang, "b_boost", h=n), "callback_data": f"t{w.th_id}:b:{n}"} for n in (1, 2, 3)]
                                                                 + [{"text": t(lang, "b_boost_off"), "callback_data": f"t{w.th_id}:b:0"}]])
        if parts[0] in ("off", "stop", "anuleaza", "anulează", "cancel"):
            return await self.send(cid, (await self.do_boost(w, lang, 0))[1])
        hours = self._float(parts[0])
        if hours is None or hours != int(hours):
            return await self.send(cid, t(lang, "usage_boost"))
        temp = self._float(parts[1]) if len(parts) > 1 else None
        await self.send(cid, (await self.do_boost(w, lang, int(hours), temp))[1])

    # ---- gaz
    async def cmd_gas(self, cid, th, lang, arg) -> None:
        parts = arg.split()
        rows = self.db.gas_list(th["id"])
        if not parts:
            if not rows:
                return await self.send(cid, t(lang, "gas_none", name=h(th["name"])))
            last = rows[-1]
            days = (datetime.now(self.tz).date() - datetime.strptime(last["d"], "%Y-%m-%d").date()).days
            return await self.send(cid, t(lang, "gas_last", name=h(th["name"]), idx=num(lang, last["idx"], 3), d=last["d"], days=days))
        idx = self._float(parts[0])
        if idx is None:
            return await self.send(cid, t(lang, "gas_none", name=h(th["name"])))
        reset = len(parts) > 1 and parts[1].lower() in ("nou", "new", "reset")
        today = datetime.now(self.tz).date().isoformat()
        prev = next((r for r in reversed(rows) if r["d"] < today), None)
        try:
            await asyncio.to_thread(self.gas_add, th["id"], today, idx, reset)
        except Exception as e:  # noqa: BLE001
            msg = getattr(e, "detail", None)
            return await self.send(cid, t(lang, "err", e=h(i18n.tr(msg)))) if msg else await self.send(cid, t(lang, "err_generic"))
        if prev and not reset and idx >= prev["idx"]:
            n = max(1, (datetime.now(self.tz).date() - datetime.strptime(prev["d"], "%Y-%m-%d").date()).days)
            m3 = idx - prev["idx"]
            return await self.send(cid, t(lang, "gas_ok_use", name=h(th["name"]), idx=num(lang, idx, 3), d=today, pd=prev["d"],
                                          m3=num(lang, m3, 3), n=n, avg=num(lang, m3 / n, 2)))
        await self.send(cid, t(lang, "gas_ok", name=h(th["name"]), idx=num(lang, idx, 3), d=today))

    # ---- factura estimată
    async def cmd_bill(self, cid, th, lang) -> None:
        try:
            b = await asyncio.to_thread(self.bill, th["id"])
        except Exception as e:  # noqa: BLE001
            msg = getattr(e, "detail", None)
            return await self.send(cid, t(lang, "err", e=h(i18n.tr(msg)))) if msg else await self.send(cid, t(lang, "err_generic"))
        dm = lambda iso: ".".join(reversed(iso.split("-")[1:]))
        lines = "\n".join(t(lang, "bill_line", a=dm(l["from"]), b=dm(l["to"]), k=num(lang, l["kwh"], 3), u=num(lang, l["unit"], 5), net=num(lang, l["net"], 2)) for l in b["lines"])
        full = lambda iso: ".".join(reversed(iso.split("-")))
        await self.send(cid, t(lang, "bill", name=h(th["name"]), a=full(b["from"]), b=full(b["to"]), n=b["days"], m=num(lang, b["m3"], 2), k=num(lang, b["kwh"], 3),
                               lines=lines, net=num(lang, b["net"], 2), vp=num(lang, b["vat_pct"], 0), vat=num(lang, b["vat"], 2), total=num(lang, b["total"], 2),
                               est=t(lang, "bill_est", n=b["missing_days"]) if b["missing_days"] else ""))

    # ---- setări centrală (notate manual)
    async def cmd_boiler(self, cid, th, lang, arg) -> None:
        toks = arg.lower().replace(",", ".").split()
        vals: dict = {}
        keys = {"tur": "ch", "ch": "ch", "calorifere": "ch", "flow": "ch", "apa": "dhw", "apă": "dhw", "acm": "dhw", "dhw": "dhw", "water": "dhw"}
        i, key = 0, None
        free: list[float] = []
        while i < len(toks):
            if toks[i] in keys:
                key = keys[toks[i]]
            else:
                v = self._float(toks[i])
                if v is not None:
                    (vals.__setitem__(key, v) if key else free.append(v))
                    key = None
            i += 1
        if free and not vals:
            vals = {k: v for k, v in zip(("ch", "dhw"), free)}
        if not vals:
            rows = self.db.boiler_list(th["id"])
            cur = {k: next((r for r in rows if r[k] is not None), None) for k in ("ch", "dhw")}
            fmt = lambda r, k: t(lang, "bo_val", v=num(lang, r[k]), d=datetime.fromtimestamp(r["ts"], self.tz).strftime("%d.%m.%Y")) if r else t(lang, "bo_none")
            return await self.send(cid, t(lang, "bo_cur", name=h(th["name"]), ch=fmt(cur["ch"], "ch"), dhw=fmt(cur["dhw"], "dhw")) + "\n\n" + t(lang, "bo_hint"))
        try:
            await asyncio.to_thread(self.boiler_add, th["id"], vals.get("ch"), vals.get("dhw"))
        except Exception as e:  # noqa: BLE001
            msg = getattr(e, "detail", None)
            return await self.send(cid, t(lang, "err", e=h(i18n.tr(msg)))) if msg else await self.send(cid, t(lang, "err_generic"))
        parts = ", ".join(t(lang, "bo_p_" + k, v=num(lang, v)) for k, v in vals.items())
        await self.send(cid, t(lang, "bo_ok", name=h(th["name"]), parts=parts))

    # ---- alerte
    def alerts_kb(self, uid: int, lang: str) -> list:
        cfg = load_alerts(self.db, uid)
        kb = []
        for k, c in cfg.items():
            v = c["value"]
            label = t(lang, "al_" + k, v=num(lang, v, 1 if isinstance(v, float) and v % 1 else 0) if v is not None else "")
            kb.append([{"text": ("🔔 " if c["on"] else "🔕 ") + label, "callback_data": f"al:{k}"}])
        return kb

    async def cmd_alerts(self, cid, link, arg) -> None:
        lang, uid = link["lang"], link["user_id"]
        parts = arg.lower().split()
        if parts:
            kind = ALIASES.get(parts[0])
            if not kind:
                return await self.send(cid, t(lang, "alerts_unknown"))
            _, val, lo, hi = ALERT_KINDS[kind]
            patch: dict = {}
            if len(parts) > 1 and parts[1] in ("off", "oprit", "dezactiveaza"):
                patch = {"on": False}
            elif len(parts) > 1 and parts[1] in ("on", "activ", "activeaza"):
                patch = {"on": True}
            elif len(parts) > 1 and val is not None and self._float(parts[1]) is not None:
                patch = {"on": True, "value": self._float(parts[1])}
            else:
                patch = {"on": not load_alerts(self.db, uid)[kind]["on"]}
            try:
                save_alerts(self.db, uid, {kind: patch})
            except ValueError:
                return await self.send(cid, t(lang, "alerts_bad", kind=t(lang, "k_" + kind), lo=lo, hi=hi))
            await self.send(cid, t(lang, "alerts_saved", kind=t(lang, "k_" + kind)))
        await self.send(cid, t(lang, "alerts_head") + "\n\n" + t(lang, "alerts_hint"), self.alerts_kb(uid, lang))

    # ---- butoane
    async def on_callback(self, q: dict) -> None:
        msg = q.get("message") or {}
        chat = msg.get("chat") or {}
        cid, mid, data = chat.get("id"), msg.get("message_id"), q.get("data") or ""
        link = self.db.tg_chat(cid) if chat.get("type") == "private" else None
        if not link:
            return await self.call("answerCallbackQuery", callback_query_id=q["id"])
        lang = link["lang"]
        i18n.lang_var.set(lang)
        uid = link["user_id"]
        mine = {x["id"] for x in self.db.thermostats(uid)}
        toast = ""
        if data.startswith("al:"):
            kind = data[3:]
            if kind in ALERT_KINDS:
                save_alerts(self.db, uid, {kind: {"on": not load_alerts(self.db, uid)[kind]["on"]}})
            await self.call("answerCallbackQuery", callback_query_id=q["id"])
            return await self.edit(cid, mid, t(lang, "alerts_head") + "\n\n" + t(lang, "alerts_hint"), self.alerts_kb(uid, lang))
        if data.startswith("pick:"):
            tid = int(data[5:]) if data[5:].isdigit() else -1
            if tid in mine:
                self.db.tg_set_th(cid, tid)
                w = self.reg.get(tid)
                await self.call("answerCallbackQuery", callback_query_id=q["id"], text=w.name if w else "")
                if w:
                    await self.edit(cid, mid, self.state_text(w, lang), self.keyboard(w, lang, len(mine) > 1))
            return
        mm = re.match(r"^t(\d+):(\w)(?::(.+))?$", data)
        if not mm or int(mm.group(1)) not in mine or not self.reg.get(int(mm.group(1))):
            return await self.call("answerCallbackQuery", callback_query_id=q["id"])
        w, op, arg = self.reg.get(int(mm.group(1))), mm.group(2), mm.group(3)
        self.db.tg_set_th(cid, w.th_id)
        ok, text = True, ""
        if op == "s":
            ok, text = await self.do_set(w, lang, float(arg))
        elif op == "a":
            r = self.db.last_reading(w.th_id)
            if r:
                ok, text = await self.do_set(w, lang, round(r["setpoint"] + float(arg), 1))
        elif op == "m":
            ok, text = await self.do_mode(w, lang, arg)
        elif op == "b":
            ok, text = await self.do_boost(w, lang, int(arg))
        elif op == "r":
            await asyncio.to_thread(w.poll_once)
        elif op == "th":
            ths = self.db.thermostats(uid)
            await self.call("answerCallbackQuery", callback_query_id=q["id"])
            return await self.send_th_pick(cid, ths, next(x for x in ths if x["id"] == w.th_id), lang)
        toast = re.sub(r"<[^>]+>", "", text)[:150]
        await self.call("answerCallbackQuery", callback_query_id=q["id"], text=toast, show_alert=not ok)
        await self.edit(cid, mid, self.state_text(w, lang), self.keyboard(w, lang, len(mine) > 1))

    async def edit(self, cid, mid, text, kb) -> None:
        await self.call("editMessageText", chat_id=cid, message_id=mid, text=text, parse_mode="HTML",
                        reply_markup={"inline_keyboard": kb})
