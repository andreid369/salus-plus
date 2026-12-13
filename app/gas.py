"""Consumul de gaz din indexurile de contor introduse manual.

Între două citiri consumul se împarte egal pe zilele dintre ele (zilele d0+1 … d1). Zilele fără citire
ulterioară rămân „fără date": nu se extrapolează nimic.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal


def parse_day(s: str) -> date:
    return date.fromisoformat(s)


def intervals(readings: list[dict]) -> list[dict]:
    """[{d0, d1, m3, n}] între citiri consecutive; sare peste citirea marcată „contor nou"."""
    out = []
    for a, b in zip(readings, readings[1:]):
        if b["reset"]:
            continue
        d0, d1 = parse_day(a["d"]), parse_day(b["d"])
        m3 = b["idx"] - a["idx"]
        if d1 > d0 and m3 >= 0:
            out.append({"d0": d0, "d1": d1, "m3": m3, "n": (d1 - d0).days})
    return out


def daily_map(ivs: list[dict]) -> dict[date, tuple[float, int]]:
    """zi -> (mc în ziua respectivă, nr. de zile ale intervalului din care vine)."""
    out: dict[date, tuple[float, int]] = {}
    for iv in ivs:
        for k in range(1, iv["n"] + 1):
            out[iv["d0"] + timedelta(days=k)] = (iv["m3"] / iv["n"], iv["n"])
    return out


def fit_split(ivs: list[dict], heat_h: dict[date, float], first_day: date | None) -> dict | None:
    """Împarte consumul în „apă caldă și gătit" (a, mc/zi) și „încălzire" (b, mc pe oră de funcționare cerută de termostat):
    cele mai mici pătrate pe intervale, c = a·zile + b·ore. None dacă datele nu ajung."""
    rows = []
    for iv in ivs:
        if first_day and iv["d0"] < first_day:
            continue  # nu avem ciclurile termostatului pentru tot intervalul
        h = sum(heat_h.get(iv["d0"] + timedelta(days=k), 0.0) for k in range(1, iv["n"] + 1))
        rows.append((iv["n"], h, iv["m3"]))
    if len(rows) < 3 or sum(r[0] for r in rows) < 14:
        return None
    saa = sum(n * n for n, _, _ in rows); sbb = sum(h * h for _, h, _ in rows); sab = sum(n * h for n, h, _ in rows)
    sca = sum(c * n for n, _, c in rows); scb = sum(c * h for _, h, c in rows)
    det = saa * sbb - sab * sab
    if det <= 1e-9 or sbb <= 1e-9:
        return None
    a, b = (sca * sbb - scb * sab) / det, (scb * saa - sca * sab) / det
    if a < 0:
        a, b = 0.0, scb / sbb
    elif b < 0:
        a, b = sca / saa, 0.0
    return {"hot_per_day": a, "heat_per_hour": b, "intervals": len(rows)}


def scatter(ivs: list[dict], temps: dict[date, float], base: float, since: date) -> dict:
    """Puncte „consum mediu pe zi vs. temperatura exterioară medie”, câte unul pe interval între citiri
    (nu pe zi, ca să nu numărăm de mai multe ori același consum distribuit), și dreapta de tendință
    y = c0 + k·max(0, base − T) ajustată prin cele mai mici pătrate ponderate cu lungimea intervalului."""
    pts = []
    for iv in ivs:
        if iv["d1"] < since:
            continue
        tv = [temps[iv["d0"] + timedelta(days=k)] for k in range(1, iv["n"] + 1) if iv["d0"] + timedelta(days=k) in temps]
        if len(tv) < max(1, 0.7 * iv["n"]):
            continue
        pts.append({"d": iv["d1"].isoformat(), "n": iv["n"], "t": round(sum(tv) / len(tv), 1), "m3": round(iv["m3"] / iv["n"], 3)})
    fit = None
    if len(pts) >= 3:
        sw = sum(p["n"] for p in pts)
        h = [max(0.0, base - p["t"]) for p in pts]
        sh = sum(p["n"] * x for p, x in zip(pts, h))
        sy = sum(p["n"] * p["m3"] for p in pts)
        shh = sum(p["n"] * x * x for p, x in zip(pts, h))
        shy = sum(p["n"] * x * p["m3"] for p, x in zip(pts, h))
        var = shh - sh * sh / sw
        if var > 1e-6 * sw:
            k = (shy - sh * sy / sw) / var
            c0 = (sy - k * sh) / sw
            if k > 0:
                fit = {"c0": round(max(0.0, c0), 3), "k": round(k, 4), "base": base}
    return {"points": pts, "fit": fit}


def summarize(readings: list[dict], today: date, days: int, heat_h: dict[date, float], first_day: date | None,
              hdd: dict[date, float] | None, cfg: dict, temps: dict[date, float] | None = None, scatter_days: int = 180) -> dict:
    ivs = intervals(readings)
    dm = daily_map(ivs)
    window = [today - timedelta(days=days - 1 - i) for i in range(days)]
    series = [{"d": d.isoformat(), "m3": round(dm[d][0], 3) if d in dm else None, "est": bool(d in dm and dm[d][1] > 1)} for d in window]
    cov = [d for d in window if d in dm]
    total = sum(dm[d][0] for d in cov)
    out: dict = {"series": series, "covered_days": len(cov), "total_m3": round(total, 2),
                 "avg_m3_day": round(total / len(cov), 3) if cov else None,
                 "last_date": readings[-1]["d"] if readings else None,
                 "days_since_last": (today - parse_day(readings[-1]["d"])).days if readings else None}
    price, kwh = cfg.get("price"), cfg.get("kwh")
    if cov and price:
        out["cost"] = round(total * price, 2)
    if cov and kwh:
        out["kwh"] = round(total * kwh, 1)
    if hdd is not None and cov:
        s = sum(hdd.get(d, 0.0) for d in cov)
        if s > 1:
            out["m3_per_hdd"] = round(total / s, 3)
            out["hdd"] = round(s, 1)
    fit = fit_split(ivs, heat_h, first_day)
    if fit and cov:
        hot = min(total, fit["hot_per_day"] * len(cov))
        out["split"] = {"hot_m3": round(hot, 2), "heat_m3": round(total - hot, 2), "hot_per_day": round(fit["hot_per_day"], 3),
                        "heat_per_hour": round(fit["heat_per_hour"], 3), "intervals": fit["intervals"]}
    if temps:
        out["scatter"] = scatter(ivs, temps, cfg.get("hdd_base", 15.0), today - timedelta(days=scatter_days))
    # estimare pentru luna curentă
    first_m = today.replace(day=1)
    in_month = [d for d in cov if d >= first_m]
    dim = ((first_m + timedelta(days=32)).replace(day=1) - first_m).days
    if in_month or cov:
        used = in_month if len(in_month) >= 3 else cov
        avg = sum(dm[d][0] for d in used) / len(used)
        so_far = sum(dm[d][0] for d in in_month)
        est = {"so_far_m3": round(so_far, 2), "month_m3": round(avg * dim, 1), "days_in_month": dim, "basis_days": len(used)}
        if price:
            est["month_cost"] = round(avg * dim * price, 2)
        out["month"] = est
    return out


def _dec(x, nd: int) -> Decimal:
    return Decimal(repr(float(x))).quantize(Decimal(1).scaleb(-nd), rounding=ROUND_HALF_UP)


def final_price(t: dict) -> tuple[float, str]:
    """Preț final lei/MWh fără TVA: cel mai mic dintre prețul contractual (cu tarife) și cel plafonat (dacă există)."""
    c, cap = t["contract"], t.get("cap")
    return (cap, "cap") if cap is not None and cap < c else (c, "contract")


def bill(dm: dict, d_from: date, d_to: date, pcs: float, tariffs: list[dict], vat: float) -> dict | None:
    """Factura estimată pentru perioada [d_from, d_to], în felul în care o face furnizorul: consumul zilnic (mc) se
    transformă în kWh cu PCS, se grupează pe perioadele de preț, iar fiecare linie se rotunjește ca pe factură
    (cantitate la 3 zecimale, preț la 5, valori la 2). Zilele fără citire ulterioară se completează cu media
    zilelor cunoscute și rezultatul e marcat ca estimare. None dacă nu e nicio zi cu date."""
    days = [d_from + timedelta(days=i) for i in range((d_to - d_from).days + 1)]
    known = [d for d in days if d in dm]
    if not known:
        return None
    avg = sum(dm[d][0] for d in known) / len(known)
    ts = sorted(tariffs, key=lambda t: t["from"])
    groups: list[tuple[int, list[date]]] = []
    for d in days:
        i = max((k for k, t in enumerate(ts) if parse_day(t["from"]) <= d), default=0)
        if groups and groups[-1][0] == i:
            groups[-1][1].append(d)
        else:
            groups.append((i, [d]))
    lines, tot = [], {"net": Decimal(0), "vat": Decimal(0), "m3": 0.0, "kwh": Decimal(0)}
    for i, ds in groups:
        m3 = sum(dm[d][0] if d in dm else avg for d in ds)
        kwh = _dec(m3 * pcs, 3)
        mwh, basis = final_price(ts[i])
        unit = _dec(mwh / 1000, 5)
        net = (kwh * unit).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        v = (net * Decimal(str(vat)) / 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        lines.append({"from": ds[0].isoformat(), "to": ds[-1].isoformat(), "days": len(ds), "kwh": float(kwh), "unit": float(unit),
                      "net": float(net), "vat": float(v), "total": float(net + v), "basis": basis,
                      "contract": ts[i]["contract"], "cap": ts[i].get("cap")})
        tot["net"] += net; tot["vat"] += v; tot["m3"] += m3; tot["kwh"] += kwh
    return {"from": d_from.isoformat(), "to": d_to.isoformat(), "days": len(days), "missing_days": len(days) - len(known),
            "m3": round(tot["m3"], 3), "kwh": float(tot["kwh"]), "pcs": pcs, "vat_pct": vat, "lines": lines,
            "net": float(tot["net"]), "vat": float(tot["vat"]), "total": float(tot["net"] + tot["vat"])}
