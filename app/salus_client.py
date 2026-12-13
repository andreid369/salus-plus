"""Client pentru backend-ul Arrayent "App API" folosit de aplicația mobilă Salus iT500 / iT500 Plus.

Portalul salus-it500.com a căzut în octombrie 2026; aplicația și gateway-ul folosesc acest backend.
API neoficial, nedocumentat: poate fi schimbat oricând. Fluxul și atributele vin din integrările
comunitare ZaBug/salus-it500 (testată pe un iT500 real), ladamczyk-it/salus-it500 și Kosztyk/salusfy.

Atribute (temperaturi în sutimi de grad):
  A84 temperatura camerei | A85 temperatura setată | A87 releu centrală (1 = pornit)
  A89 1 = zona oprită (are prioritate) | A92 1 = mod manual | A88 1 = menținere temporară peste program
  A93 setpoint manual | A90 anti-îngheț activ | A91 ore boost rămase (scrie 1-3 pornește, 0 anulează)
  S17 calibrare temperatură (0..12 = -3..+3 °C, pași de 0,5; 6 = 0) | S09 anti-îngheț
  S03 baterie (0 = ok) | online, rfrssi = gateway / semnal | F = "mod refresh" N secunde (trezește termostatul)
"""
from __future__ import annotations

import collections
import hashlib
import logging
import threading
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass

import httpx

log = logging.getLogger("salus")

MIN_TEMP = 5.0
MAX_TEMP = 34.5
TOKEN_TTL = 30 * 60
AUTH_COOLDOWN = 600  # secunde: după un login respins nu mai încercăm, ca să nu blocăm contul
CONFIRM_WAIT = 20    # secunde cât așteptăm ca termostatul să raporteze valoarea nouă
HOST = "https://sal-emea-p01-api.arrayent.com"
# Identifică tenant-ul Salus pe Arrayent; aceeași valoare publică o trimite aplicația mobilă.
APP_AUTHORIZATION = "687886-679716122"
MODES = ("auto", "manual", "off")


class SalusError(Exception):
    pass


class SalusAuthError(SalusError):
    """Salus a respins emailul/parola (sau tenant-ul)."""


# S15: codurile observate pe termostat (aplicația mobilă). 4 (±2 °C) e dedus, neconfirmat.
HYSTERESIS_CODES = (1, 0, 2, 3, 4, 134, 137)


@dataclass
class State:
    temp: float
    setpoint: float
    frost: float | None
    heating: bool               # releul centralei e pornit acum
    mode_on: bool               # zona e activă (nu e oprită = "mod iarnă")
    last_report_ms: int | None  # ultima raportare a termostatului către cloud (epoch ms)
    mode: str = "auto"          # auto = program | manual | off
    hold: bool = False          # menținere temporară peste program
    boost_hours: int = 0
    offset: float | None = None
    battery_ok: bool | None = None
    gateway_online: bool | None = None
    frost_active: bool = False
    differential: int | None = None  # cod brut S15 (vezi HYSTERESIS_CODES)
    rssi: str | None = None


@dataclass
class Device:
    dev_id: str
    name: str
    type_id: str


def _local(tag: str) -> str:
    return tag.rpartition("}")[2]


def _fault(text: str) -> str | None:
    """Mesajul unui <requestFault> Arrayent (ex. cod 106 token invalid, 109 dispozitiv negăsit)."""
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return None
    if _local(root.tag) != "requestFault":
        return None
    code = next((e.text for e in root.iter() if _local(e.tag) == "errorCode"), "") or ""
    msg = next((e.text for e in root.iter() if _local(e.tag) == "errorMsg"), "") or ""
    return f"{msg.strip()[:100]} (cod {code.strip()})"


def _int(v: str | None) -> int | None:
    try:
        return int(v)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


class SalusClient:
    def __init__(self, base_url: str, username: str, password: str, device_id: str = ""):
        self.base = (base_url or HOST).rstrip("/")
        self.username = username
        self._pw_md5 = hashlib.md5(password.encode("utf-8")).hexdigest()  # cerut de API, nu e hash de securitate
        self.device_id = device_id
        self.write_log: collections.deque = collections.deque(maxlen=30)
        self._token: str | None = None
        self._user_id: str | None = None
        self._token_time = 0.0
        self._auth_failed_at = 0.0
        self._auth_msg = ""
        self._use_app_auth: bool | None = None  # None = încă nu știm dacă antetul Authorization e necesar
        self._attrs: dict[str, str] = {}
        self._times: dict[str, str] = {}    # updTime (epoch ms) pe atribut = momentul raportării de la termostat
        self.devices: list[Device] = []     # dispozitivele din cont (pentru diagnostic)
        self._type_id = ""                  # typeId din lista de dispozitive
        self._send_type: bool | None = None  # None = încă nu știm dacă serverul vrea deviceTypeId
        self._lock = threading.Lock()
        self._http = httpx.Client(timeout=30, follow_redirects=True)

    # --- sesiune -------------------------------------------------------
    def _login(self) -> None:
        since = time.monotonic() - self._auth_failed_at
        if self._auth_failed_at and since < AUTH_COOLDOWN:
            raise SalusAuthError(f"{self._auth_msg} (nu mai încerc login încă {int(AUTH_COOLDOWN - since)} s, ca să nu blochez contul)")
        # Unele integrări trimit antetul Authorization al tenant-ului, altele nu. Încercăm fără, apoi cu.
        variants = [self._use_app_auth] if self._use_app_auth is not None else [False, True]
        last_status, last_body = 0, ""
        for with_header in variants:
            headers = {"Accept": "application/json", "Content-Type": "application/json"}
            if with_header:
                headers["Authorization"] = APP_AUTHORIZATION
            try:
                r = self._http.post(f"{self.base}/acc/applications/SalusService/sessions",
                                    json={"username": self.username, "password": self._pw_md5}, headers=headers)
            except httpx.HTTPError as e:
                raise SalusError(f"Nu pot contacta Salus: {e.__class__.__name__}")
            last_status, last_body = r.status_code, r.text
            try:
                d = r.json()
            except ValueError:
                d = {}
            if r.status_code == 200 and isinstance(d, dict) and d.get("securityToken") and d.get("userId"):
                self._token, self._user_id = d["securityToken"], str(d["userId"])
                self._token_time = time.monotonic()
                self._use_app_auth = with_header
                self._auth_failed_at = 0.0
                return
            if r.status_code >= 500:
                raise SalusError(f"Salus indisponibil (HTTP {r.status_code})")
        detail = ""
        try:
            d = httpx.Response(200, text=last_body).json()
            if isinstance(d, dict):
                detail = " – " + str(d.get("errorMessage") or d.get("message") or "")[:120] + (
                    f" (cod {d['errorCode']})" if "errorCode" in d else "")
        except ValueError:
            pass
        self._auth_msg = f"Salus a respins login-ul (HTTP {last_status}){detail.rstrip(' –')}"
        self._auth_failed_at = time.monotonic()
        raise SalusAuthError(self._auth_msg)

    def _ensure(self) -> None:
        if not self._token or time.monotonic() - self._token_time > TOKEN_TTL:
            self._login()
        if not self.device_id:
            self._choose_device()

    def _call(self, method: str, params: dict, verbs: tuple[str, ...] = ("GET",)) -> str:
        """Apelează zamapi. Încearcă verbele în ordine; la eșec ridică eroarea cu mesajul real al serverului."""
        q = {**params, "secToken": self._token, "userId": self._user_id}
        last = ""
        for verb in verbs:
            url = f"{self.base}/zdk/services/zamapi/{method}"
            r = self._http.get(url, params=q) if verb == "GET" else self._http.post(url, data=q)
            fault = _fault(r.text)
            if method == "setMultiDeviceAttributes2" and r.status_code == 500 and not fault:
                return r.text  # fals negativ cunoscut: scrierea se aplică de obicei
            if r.status_code < 400 and not fault:
                return r.text
            cur = f"HTTP {r.status_code}" + (f", {fault}" if fault else "")
            if fault or not last:
                last = cur  # păstrăm mesajul cu detaliul serverului, nu pe cel generic
            if r.status_code in (401, 403) or (fault and "(cod 106)" in fault):
                break  # token respins: nu are rost să încercăm alt verb
        raise SalusError(f"{method}: {last}")

    # --- dispozitive ---------------------------------------------------
    def _fetch_attrs(self, dev_id: str, type_id: str = "") -> str:
        """Cere atributele. Integrarea confirmată pe un iT500 real trimite doar devId; tipul rămâne rezervă."""
        variants = [False, True] if type_id else [False]
        if self._send_type is not None and (self._send_type is False or type_id):
            variants = [self._send_type]
        best: SalusError | None = None
        for with_type in variants:
            params: dict = {"devId": dev_id}
            if with_type:
                params["deviceTypeId"] = type_id
            try:
                text = self._call("getDeviceAttributesWithValues", params, verbs=("POST", "GET"))
                self._send_type = with_type
                return text
            except SalusError as e:
                if best is None or "(cod" in str(e):
                    best = e
        raise best  # type: ignore[misc]

    def _list_devices(self) -> list[Device]:
        text = self._call("getDeviceList", {}, verbs=("POST", "GET"))
        out = []
        for el in ET.fromstring(text).iter():
            if _local(el.tag) != "devList":
                continue
            kid = {_local(c.tag): (c.text or "").strip() for c in el}
            dev_id = kid.get("devId") or kid.get("deviceId")
            if dev_id:
                out.append(Device(dev_id, kid.get("devName") or kid.get("deviceName") or dev_id,
                                  kid.get("typeId") or kid.get("deviceTypeId") or ""))
        if not out:  # format neașteptat: cădem pe orice <devId>
            out = [Device((e.text or "").strip(), "", "") for e in ET.fromstring(text).iter()
                   if _local(e.tag) == "devId" and (e.text or "").strip()]
        return out

    def discover(self) -> list[dict]:
        """Se loghează și întoarce dispozitivele din cont; `thermostat` = expune temperatura camerei (A84) și setpoint-ul (A85)."""
        with self._lock:
            if not self._token or time.monotonic() - self._token_time > TOKEN_TTL:
                self._login()
            out = []
            for d in self._list_devices():
                ok = False
                try:
                    attrs, _ = self._parse(self._fetch_attrs(d.dev_id, d.type_id))
                    ok = "A84" in attrs and "A85" in attrs
                except (ET.ParseError, SalusError):
                    pass
                out.append({"dev_id": d.dev_id, "name": d.name or d.dev_id, "thermostat": ok})
            return out

    def _choose_device(self) -> None:
        self.devices = self._list_devices()
        if not self.devices:
            raise SalusError("Nu am găsit niciun dispozitiv în contul Salus")
        for d in self.devices:  # alege dispozitivul care expune temperatura camerei (A84) și setpoint-ul (A85)
            try:
                attrs, _ = self._parse(self._fetch_attrs(d.dev_id, d.type_id))
            except (ET.ParseError, SalusError):
                continue
            if "A84" in attrs and "A85" in attrs:
                self.device_id, self._type_id = d.dev_id, d.type_id
                return
        listing = ", ".join(f"{d.dev_id} ({d.name or '?'}, tip {d.type_id or '?'})" for d in self.devices)
        raise SalusError(f"Niciun dispozitiv din cont nu expune temperatura camerei. Dispozitive: {listing}")

    # --- citire --------------------------------------------------------
    @staticmethod
    def _parse(text: str) -> tuple[dict[str, str], dict[str, str]]:
        attrs, times = {}, {}
        for el in ET.fromstring(text).iter():
            if _local(el.tag) != "attrList":
                continue
            name = el.findtext("name")
            if name:
                attrs[name] = (el.findtext("value") or "").strip()
                times[name] = (el.findtext("updTime") or "").strip()
        return attrs, times

    @staticmethod
    def _state(attrs: dict[str, str], times: dict[str, str]) -> State:
        temp, sp = int(attrs["A84"]) / 100, int(attrs["A85"]) / 100
        if temp == 32.0 and sp == 32.0:
            raise ValueError("citire 32/32: sesiune stricată")  # cunoscută din raportările comunității
        off = attrs.get("A89", "0") == "1"
        manual = attrs.get("A92", "0") == "1"
        t = times.get("A84", "")
        s17 = _int(attrs.get("S17"))
        return State(
            temp=temp, setpoint=sp,
            frost=int(attrs["S09"]) / 100 if attrs.get("S09") else None,
            heating=attrs.get("A87", "0") == "1",
            mode_on=not off,
            last_report_ms=int(t) if t.isdigit() and t != "0" else None,
            mode="off" if off else "manual" if manual else "auto",
            hold=(not off) and (not manual) and attrs.get("A88", "0") == "1",
            boost_hours=_int(attrs.get("A91")) or 0,
            offset=(s17 - 6) / 2 if s17 is not None and 0 <= s17 <= 12 else None,
            battery_ok=(attrs["S03"] == "0") if attrs.get("S03") not in (None, "") else None,
            gateway_online=(attrs["online"] == "1") if attrs.get("online") not in (None, "") else None,
            frost_active=attrs.get("A90", "0") == "1",
            differential=int(attrs["S15"]) if (attrs.get("S15") or "").isdigit() else None,
            rssi=attrs.get("rfrssi") or None,
        )

    def read(self) -> State:
        with self._lock:
            last: Exception | None = None
            for _ in range(2):
                try:
                    self._ensure()
                    if self.device_id and not self.devices:
                        self.devices = self._list_devices()
                    if self.device_id and not self._type_id:
                        self._type_id = next((d.type_id for d in self.devices if d.dev_id == self.device_id), "")
                    attrs, times = self._parse(self._fetch_attrs(self.device_id, self._type_id))
                    st = self._state(attrs, times)
                    self._attrs, self._times = attrs, times
                    return st
                except SalusAuthError:
                    raise
                except (KeyError, ValueError, ET.ParseError, httpx.HTTPError, SalusError) as e:
                    last = e
                    self._token = None  # forțează re-login la următoarea încercare
            raise SalusError(f"Nu pot citi datele de la Salus: {last}")

    # --- comenzi -------------------------------------------------------
    def _write(self, pairs: dict[str, int]) -> None:
        items = list(pairs.items())
        self.write_log.append({"ts": int(time.time()), "pairs": dict(pairs)})  # jurnal: ce am scris și când
        log.info("scriu către termostat: %s", dict(pairs))
        with self._lock:
            for attempt in range(2):
                try:
                    self._ensure()
                    params: dict = {"devId": self.device_id}
                    for i, (name, value) in enumerate(items, start=1):  # max 3 perechi / apel
                        params[f"name{i}"], params[f"value{i}"] = name, str(value)
                    self._call("setMultiDeviceAttributes2", params)
                    return
                except SalusAuthError:
                    raise
                except (httpx.HTTPError, SalusError) as e:
                    self._token = None
                    if attempt == 1:
                        raise SalusError(f"Scrierea către Salus a eșuat: {e}")

    def _command(self, groups: list[dict], expect: dict, need_report: bool = True) -> bool:
        """Trezește termostatul (F), scrie grupurile pe rând, apoi așteaptă confirmarea lui.

        Întoarce True dacă termostatul a raportat valorile noi; False dacă doar cloud-ul le-a primit.
        Comenzile trezesc oricum termostatul; trezirea consumă baterie, deci nu o facem la fiecare citire.
        """
        t0_ms = int(time.time() * 1000)
        try:
            self._write({"F": 60})
        except SalusAuthError:
            raise
        except SalusError:
            pass  # trezirea e opțională; comanda propriu-zisă contează
        for g in groups:
            self._write(g)
        deadline = time.monotonic() + CONFIRM_WAIT
        want = {k: str(v) for k, v in expect.items()}
        while time.monotonic() < deadline:
            time.sleep(2)
            try:
                self.read()
            except SalusAuthError:
                raise
            except SalusError:
                continue
            reported = _int(self._times.get("A84")) or 0  # termostatul a raportat DUPĂ comandă = confirmare reală
            if all(self._attrs.get(k) == v for k, v in want.items()) and (not need_report or reported >= t0_ms - 2000):
                return True
        return False

    def _current(self) -> dict[str, str]:
        if not self._attrs:
            self.read()
        return self._attrs

    def set_setpoint(self, value: float) -> tuple[float, bool]:
        value = round(float(value), 1)
        if not (MIN_TEMP <= value <= MAX_TEMP):
            raise ValueError(f"Temperatura trebuie să fie între {MIN_TEMP} și {MAX_TEMP}")
        sp = int(round(value * 100))
        if self._current().get("A92") == "1":
            # mod manual: schimbă setpoint-ul manual, ca aplicația
            return value, self._command([{"A85": sp, "A93": sp}], {"A85": sp})
        # mod program: menține temperatura până la următoarea schimbare programată
        return value, self._command([{"A88": 1, "A85": sp}], {"A85": sp})

    def set_mode(self, mode: str) -> bool:
        """auto = program, manual, off = vară. A89 (oprit) se scrie ultimul la ieșirea din oprit."""
        if mode not in MODES:
            raise ValueError("Mod necunoscut")
        cur = self._current()
        if mode == "off":
            if cur.get("A89", "0") == "1":
                return True
            groups, expect = [{"A89": 1}], {"A89": 1}
        else:
            want = {"A92": 1 if mode == "manual" else 0, "A88": 0, "A89": 0}
            groups = [{k: v} for k, v in want.items() if cur.get(k, "0") != str(v)]  # doar ce diferă, A89 ultimul
            expect = want
            if not groups:
                return True
        return self._command(groups, expect)

    def set_winter(self) -> bool:
        """Iese din oprit scriind doar A89=0: termostatul revine la modul de dinainte (program sau manual)."""
        if self._current().get("A89", "0") != "1":
            return True
        return self._command([{"A89": 0}], {"A89": 0})

    def boost(self, hours: int, temperature: float | None = None) -> bool:
        if hours not in (1, 2, 3):
            raise ValueError("Boost: 1, 2 sau 3 ore")
        groups: list[dict[str, int]] = []
        if temperature is not None:
            if not (MIN_TEMP <= temperature <= MAX_TEMP):
                raise ValueError(f"Temperatura trebuie să fie între {MIN_TEMP} și {MAX_TEMP}")
            groups.append({"A85": int(round(round(temperature, 1) * 100))})
        groups.append({"A91": hours})
        return self._command(groups, {"A91": hours})

    def cancel_boost(self) -> bool:
        return self._command([{"A91": 0}], {"A91": 0})

    def set_offset(self, value: float) -> bool:
        if not (-3.0 <= value <= 3.0):
            raise ValueError("Calibrarea: între -3 și +3 °C")
        idx = int(round(value * 2)) + 6
        if self._current().get("S17") == str(idx):
            return True
        return self._command([{"S17": idx}], {"S17": idx})

    def set_differential(self, code: int) -> bool:
        """Histerezis / mod de comutare (S15): cod, nu temperatură.
        0=±0,5  1=±0,25  2=±1  3=±1,5  4=±2 (°C)  134=TPI 6 cicluri/oră  137=TPI 9 cicluri/oră."""
        if code not in HYSTERESIS_CODES:
            raise ValueError("Histerezis: valoare necunoscută")
        if self._current().get("S15") == str(code):
            return True
        return self._command([{"S15": code}], {"S15": code}, need_report=False)

    def schedule_raw(self) -> dict[str, str]:
        from .schedule import KEYS
        cur = self._current()
        return {k: cur.get(k) for k in KEYS}

    def set_schedule(self, new_raw: dict[str, str]) -> bool:
        """Scrie zilele modificate (câte un atribut pe apel) și așteaptă ca termostatul să le raporteze înapoi."""
        cur = self._current()
        changed = {k: v for k, v in new_raw.items() if cur.get(k) != v}
        if not changed:
            return True
        return self._command([{k: v} for k, v in changed.items()], changed, need_report=False)

    def refresh(self) -> None:
        """Trezește termostatul ca să raporteze acum (consumă baterie; folosește rar)."""
        self._write({"F": 60})
