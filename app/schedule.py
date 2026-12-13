"""Programul orar săptămânal al iT500 (atributele A00..A06 = luni..duminică, zona 1).

Format (din integrările comunitare): până la 6 puncte de comutare pe zi, fiecare de 4 caractere,
iar fiecare caracter are valoarea ord(c) - 48:  HH MM T t  (oră, minut, grade întregi, zecimi).
Exemplu: "5XE0" = 05:40, 21.0 °C.

Nu știm cum marchează termostatul punctele nefolosite, așa că îl învățăm din programul citit de la el
și scriem doar dacă re-codificarea programului curent reproduce exact valorile originale.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

DAY_NAMES = ["Luni", "Marți", "Miercuri", "Joi", "Vineri", "Sâmbătă", "Duminică"]
KEYS = [f"A{d:02d}" for d in range(7)]
MAX_POINTS = 6
MIN_T, MAX_T = 5.0, 34.5  # intervalul termostatului; sub MIN_T un bloc e considerat „gol"


class ScheduleError(ValueError):
    pass


@dataclass
class Pad:
    mode: str            # 'pad' = completat cu un bloc de 4 caractere | 'short' = fără completare | 'unknown'
    chunk: str = ""


def _val(c: str) -> int:
    return ord(c) - 48


def decode_day(raw: str) -> tuple[list[dict], list[str]] | None:
    """Întoarce (puncte, blocuri goale) sau None dacă formatul nu se potrivește."""
    if raw is None or len(raw) % 4 or len(raw) > 4 * MAX_POINTS:
        return None
    pts, empties = [], []
    for i in range(0, len(raw), 4):
        ch = raw[i:i + 4]
        h, m, t, tt = (_val(c) for c in ch)
        if 0 <= h <= 23 and 0 <= m <= 59 and 0 <= tt <= 9 and t >= MIN_T:
            pts.append({"time": f"{h:02d}:{m:02d}", "temp": t + tt / 10})
        else:
            empties.append(ch)
    return pts, empties


def learn_pad(raws: dict[str, str]) -> Pad:
    vals = [v for v in raws.values() if v is not None]
    if any(len(v) < 4 * MAX_POINTS for v in vals):
        return Pad("short")
    empt = [e for v in vals for e in (decode_day(v) or ([], []))[1]]
    if empt:
        return Pad("pad", Counter(empt).most_common(1)[0][0])
    return Pad("unknown")


def encode_day(points: list[dict], pad: Pad) -> str:
    if not 1 <= len(points) <= MAX_POINTS:
        raise ScheduleError(f"O zi are între 1 și {MAX_POINTS} puncte")
    seen, out = set(), []
    for p in sorted(points, key=lambda p: p["time"]):
        try:
            h, m = (int(x) for x in p["time"].split(":"))
            temp = float(p["temp"])
        except (ValueError, KeyError, AttributeError):
            raise ScheduleError("Punct invalid (ora HH:MM și temperatura)")
        if not (0 <= h <= 23 and 0 <= m <= 59):
            raise ScheduleError(f"Oră invalidă: {p['time']}")
        if p["time"] in seen:
            raise ScheduleError(f"Două puncte la aceeași oră: {p['time']}")
        seen.add(p["time"])
        if not (MIN_T <= temp <= MAX_T) or abs(temp * 2 - round(temp * 2)) > 1e-6:
            raise ScheduleError(f"Temperatura trebuie să fie între {MIN_T:g} și {MAX_T:g} °C, în pași de 0,5 (ai dat {temp:g})")
        t = int(temp)
        tt = int(round((temp - t) * 10))
        out.append("".join(chr(48 + v) for v in (h, m, t, tt)))
    if len(out) < MAX_POINTS:
        if pad.mode == "pad":
            out += [pad.chunk] * (MAX_POINTS - len(out))
        elif pad.mode == "unknown":
            raise ScheduleError("Nu știu cum marchează termostatul punctele nefolosite; folosește exact 6 puncte pe zi")
    return "".join(out)


def analyse(raws: dict[str, str]) -> dict:
    """Programul decodat + dacă e sigur de editat (re-codificarea reproduce exact valorile citite)."""
    missing = [k for k in KEYS if raws.get(k) in (None, "")]
    if missing:
        return {"editable": False, "reason": "Termostatul nu raportează programul (lipsesc " + ", ".join(missing) + "). Vezi panoul de diagnostic.",
                "days": [], "pad": "unknown"}
    pad = learn_pad(raws)
    days, bad = [], []
    for k, name in zip(KEYS, DAY_NAMES):
        dec = decode_day(raws[k])
        if dec is None:
            bad.append(name)
            days.append({"key": k, "name": name, "points": [], "raw": raws[k]})
            continue
        days.append({"key": k, "name": name, "points": dec[0], "raw": raws[k]})
    if bad:
        return {"editable": False, "reason": "Format necunoscut pentru: " + ", ".join(bad) + ". Nu scriu nimic.", "days": days, "pad": pad.mode}
    for d in days:
        try:
            if not d["points"] or encode_day(d["points"], pad) != d["raw"]:
                raise ScheduleError("nepotrivire")
        except ScheduleError:
            return {"editable": False, "pad": pad.mode, "days": days,
                    "reason": f"Nu pot reproduce exact programul din {d['name']} (format neașteptat). Nu scriu nimic, ca să nu stric programul."}
    return {"editable": True, "reason": "", "days": days, "pad": pad.mode}
