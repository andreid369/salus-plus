"""Backend Arrayent simulat (doar teste locale). Rulează: uvicorn tests.mock_salus:app --port 9100"""
import hashlib
import threading
import time

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse

app = FastAPI()
PW_MD5 = hashlib.md5(b"salus-real-pw").hexdigest()
S = {"A84": 1900, "A85": 2100, "A87": 0, "A88": 0, "A89": 0, "A92": 0, "A93": 2100, "S09": 500,
     "A90": 0, "A91": 0, "S17": 6, "S03": 0, "S06": 0, "online": 1, "S15": 1, "rfrssi": "-61", "F": 0,
     "rep": int(time.time() * 1000) - 600000, "tok": "TOK123", "log": [], "set500": False}
def _enc(pts, pad="0000"):
    ch = ["".join(chr(48 + v) for v in (int(t[:2]), int(t[3:]), int(temp), int(round((temp % 1) * 10)))) for t, temp in pts]
    return "".join(ch + [pad] * (6 - len(ch)))


_wk = [("06:00", 21.5), ("08:30", 19.0), ("16:30", 21.5), ("22:00", 17.0)]
_we = [("07:30", 21.0), ("23:00", 17.0)]
for _i in range(7):
    S[f"A0{_i}"] = _enc(_wk if _i < 5 else _we)
_ATTR = [k for k in S if k not in ("log", "tok", "set500", "rep")]
S2 = {**{k: S[k] for k in _ATTR}, "A84": 1650, "A85": 1800, "rep": S["rep"]}
S3 = {**{k: S[k] for k in _ATTR}, "A84": 2250, "A85": 2300, "S15": 134, "rep": S["rep"]}
DEV = {"777001": S, "777002": S2, "888001": S3}
USERS = {"user@example.com": (hashlib.md5(b"salus-real-pw").hexdigest(), "42"),
         "friend@example.com": (hashlib.md5(b"friend-pw").hexdigest(), "43")}
FRIEND_TOK = "TOKF"
NS = 'xmlns:ns1="http://arrayent.com/zamapi/"'


def sim():
    while True:
        time.sleep(1)
        for T in (S, S2, S3):
            if T["A89"] == 1:
                T["A87"] = 0
            elif T["A91"] > 0:
                T["A87"] = 1
            elif T["A84"] < T["A85"] - 30:
                T["A87"] = 1
            elif T["A84"] > T["A85"] + 20:
                T["A87"] = 0
            T["A84"] += 12 if T["A87"] else -5


threading.Thread(target=sim, daemon=True).start()


@app.post("/acc/applications/SalusService/sessions")
async def login(request: Request):
    b = await request.json()
    S["logins"] = S.get("logins", 0) + 1
    hdr = request.headers.get("authorization")
    if S.get("need_header") and hdr != "687886-679716122":
        return JSONResponse({"errorCode": 100, "errorMessage": "Unauthorized application"}, status_code=403)
    user = USERS.get(str(b.get("username")))
    if not user or b.get("password") != user[0]:
        return JSONResponse({"errorCode": 101, "errorMessage": "Invalid login name or password."}, status_code=403)
    return {"securityToken": S["tok"] if user[1] == "42" else FRIEND_TOK, "userId": int(user[1])}


@app.post("/_need_header")
async def need_header():
    S["need_header"] = True
    return {}


@app.get("/_logins")
async def logins():
    return S.get("logins", 0)


def _authed(q) -> bool:
    return (q.get("secToken") == S["tok"] and q.get("userId") == "42") or (q.get("secToken") == FRIEND_TOK and q.get("userId") == "43")


async def _params(request: Request) -> dict:
    q = dict(request.query_params)
    if request.method == "POST":
        q.update({k: str(v) for k, v in (await request.form()).items()})
    return q


FAULT = ('<requestFault xmlns="http://arrayent.com/zamapi/"><errorCode>{c}</errorCode>'
         '<errorMsg>{m}</errorMsg></requestFault>')


@app.api_route("/zdk/services/zamapi/getDeviceList", methods=["GET", "POST"])
async def devlist(request: Request):
    q = await _params(request)
    if not _authed(q):
        return PlainTextResponse(FAULT.format(c=106, m="Invalid token"), status_code=401)
    if q.get("userId") == "43":
        return PlainTextResponse(f'<ns1:getDeviceListResponse {NS}><devList><devId>888001</devId><devName>Termostat Ana</devName><typeId>1</typeId></devList></ns1:getDeviceListResponse>')
    return PlainTextResponse(
        f'<ns1:getDeviceListResponse {NS}>'
        '<devList><devId>777000</devId><devName>Gateway</devName><typeId>9</typeId></devList>'
        '<devList><devId>777001</devId><devName>Termostat</devName><typeId>1</typeId></devList>'
        '<devList><devId>777002</devId><devName>Dormitor</devName><typeId>1</typeId></devList>'
        '</ns1:getDeviceListResponse>')


@app.api_route("/zdk/services/zamapi/getDeviceAttributesWithValues", methods=["GET", "POST"])
async def values(request: Request):
    q = await _params(request)
    if not _authed(q):
        return PlainTextResponse(FAULT.format(c=106, m="Invalid token"), status_code=401)
    if S.get("post_only") and request.method == "GET":
        return PlainTextResponse("soap fault", status_code=500)
    if q.get("devId") not in DEV:  # gateway-ul nu are atribute de termostat
        return PlainTextResponse(FAULT.format(c=109, m="Device not found"), status_code=500)
    if S.get("reject_type") and "deviceTypeId" in q:
        return PlainTextResponse(FAULT.format(c=109, m="Device does not exist."), status_code=500)
    if q.get("deviceTypeId") not in (None, "1"):
        return PlainTextResponse(FAULT.format(c=109, m="Device not found"), status_code=500)
    now = int(time.time() * 1000)
    T = DEV[q["devId"]]
    items = "".join(f"<attrList><name>{k}</name><value>{T[k]}</value><updTime>{T['rep'] if k == 'A84' else now}</updTime></attrList>"
                    for k in ("A84", "A85", "A87", "A88", "A89", "A92", "A93", "S09", "A90", "A91", "S17", "S03", "S06", "S15", "online", "rfrssi", *[f"A0{i}" for i in range(7)]))
    return PlainTextResponse(f"<ns1:getDeviceAttributesWithValuesResponse {NS}>{items}</ns1:getDeviceAttributesWithValuesResponse>")


@app.post("/_post_only")
async def post_only():
    S["post_only"] = True
    return {}


@app.get("/zdk/services/zamapi/setMultiDeviceAttributes2")
async def set_(request: Request):
    q = dict(request.query_params)
    if not _authed(q):
        return PlainTextResponse("denied", status_code=401)
    S["log"].append(q)
    T = DEV.get(q.get("devId"), S)
    for i in (1, 2, 3):
        if f"name{i}" in q:
            v = q[f"value{i}"]; T[q[f"name{i}"]] = int(v) if v.lstrip("-").isdigit() and not q[f"name{i}"].startswith("A0") else v
            if q[f"name{i}"] == "F":  # mod refresh: termostatul trezit raportează imediat
                T["rep"] = int(time.time() * 1000)
    # fals negativ cunoscut: scrierea se aplică, dar răspunde 500
    return PlainTextResponse("soap fault", status_code=500 if S["set500"] else 200)


@app.get("/_log")
async def log():
    return S["log"]


@app.post("/_expire")
async def expire():
    S["tok"] = "NEW" + str(time.time())
    return {}


@app.post("/_set500")
async def set500():
    S["set500"] = True
    return {}


@app.post("/_reject_type")
async def reject_type():
    S["reject_type"] = True
    return {}
