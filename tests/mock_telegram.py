"""Telegram Bot API simulat (doar teste locale). Rulează: uvicorn tests.mock_telegram:app --port 9103"""
import asyncio

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
TOKEN = "TESTTOKEN"
Q: list[dict] = []        # update-uri de livrat
SENT: list[dict] = []     # tot ce a făcut botul (metodă + parametri)
N = {"uid": 0, "mid": 1000}


@app.post("/_push")
async def push(request: Request):
    u = await request.json()
    N["uid"] += 1
    u["update_id"] = N["uid"]
    if "message" in u:
        N["mid"] += 1
        u["message"].setdefault("message_id", N["mid"])
    Q.append(u)
    return {"ok": True}


@app.get("/_sent")
def sent():
    return SENT


@app.post("/_reset")
def reset():
    SENT.clear()
    return {"ok": True}


@app.post("/bot{token}/{method}")
async def api(token: str, method: str, request: Request):
    if token != TOKEN:
        return JSONResponse({"ok": False, "description": "Unauthorized"}, status_code=401)
    p = await request.json() if (await request.body()) else {}
    if method == "getMe":
        return {"ok": True, "result": {"id": 1, "is_bot": True, "username": "salus_test_bot"}}
    if method == "getUpdates":
        off = p.get("offset") or 0
        Q[:] = [u for u in Q if u["update_id"] >= off]
        for _ in range(int(min(p.get("timeout", 0), 3) / 0.2)):
            if Q:
                break
            await asyncio.sleep(0.2)
        return {"ok": True, "result": list(Q)}
    SENT.append({"method": method, **p})
    if method == "editMessageText" and p.get("text") == "__same__":
        return JSONResponse({"ok": False, "description": "Bad Request: message is not modified"}, status_code=400)
    return {"ok": True, "result": {"message_id": 5000 + len(SENT)} if method == "sendMessage" else True}
