"""Web API and live call endpoints."""

import asyncio
import hashlib
import hmac
import json
import logging
import secrets
import time
from contextlib import asynccontextmanager
from datetime import date, datetime, time as dtime
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request, Response, UploadFile, WebSocket
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field, field_validator, model_validator

from . import telephony
from .config import ROOT, Settings
from .db import ACTIVE, DB
from .engine import CallEngine
from .sarvam import Sarvam, SarvamError

log = logging.getLogger("callpilot")
COOKIE = "callpilot_session"
SESSION_SECONDS = 14 * 86400
WAIT_FOR_JOIN = 1800


class TaskIn(BaseModel):
    kind: Literal["reschedule", "book"]
    user_name: str = Field(min_length=1, max_length=60)
    business: str = Field(min_length=1, max_length=80)
    phone: str = Field("", max_length=24)
    callback: str = Field("", max_length=24)
    service: str = Field(min_length=1, max_length=60)
    language: Literal["ta", "hi", "en"]
    current_date: date | None = None
    current_time: dtime | None = None
    date_from: date
    date_to: date
    time_from: dtime
    time_to: dtime

    @field_validator("user_name", "business", "service", "callback")
    @classmethod
    def tidy(cls, v):
        return " ".join(v.split())

    @model_validator(mode="after")
    def ordered(self):
        if self.date_to < self.date_from or self.time_to <= self.time_from:
            raise ValueError("The end of the range must be after the start")
        if (self.date_to - self.date_from).days > 60:
            raise ValueError("Choose a range of 60 days or less")
        return self


class Password(BaseModel):
    password: str = Field(max_length=200)


class DraftIn(BaseModel):
    text: str = Field(min_length=3, max_length=1000)


class CallIn(BaseModel):
    channel: Literal["phone", "browser"]
    consent: bool = False


class Decision(BaseModel):
    proposal_id: str
    approve: bool


class AnswerIn(BaseModel):
    text: str = Field(min_length=1, max_length=200)


class Offer(BaseModel):
    sdp: str = Field(max_length=100_000)
    type: Literal["offer"]


def create_app(settings: Settings | None = None, db: DB | None = None, sarvam: Sarvam | None = None, preload: bool = True) -> FastAPI:
    s = settings or Settings()
    if not s.sarvam_api_key:
        raise RuntimeError("SARVAM_API_KEY is missing. Copy .env.example to .env and fill it in")
    if len(s.app_password) < 8:
        raise RuntimeError("Set APP_PASSWORD in .env to at least 8 characters. It protects your calls and credits")
    s.data_dir.mkdir(parents=True, exist_ok=True)
    db = db or DB(s.data_dir / "callpilot.db")
    db.recover()
    ai = sarvam or Sarvam(s.sarvam_api_key)
    sessions: dict[str, object] = {}
    background: set[asyncio.Task] = set()
    fails: list[float] = []

    secret_file = s.data_dir / "session.key"
    if not secret_file.exists():
        secret_file.write_text(secrets.token_hex(32))
    key = (secret_file.read_text() + s.app_password).encode()

    def spawn(coro):
        t = asyncio.create_task(coro)
        background.add(t)
        t.add_done_callback(background.discard)
        return t

    async def janitor():
        while True:
            await asyncio.sleep(30)
            for c in db.rows("SELECT * FROM calls WHERE status='waiting' AND created<?", time.time() - WAIT_FOR_JOIN):
                db.finish_call(c["id"], "failed", "nobody_joined")
            for c in db.rows("SELECT * FROM calls WHERE status='dialing' AND created<?", time.time() - 180):
                db.finish_call(c["id"], "failed", "no_answer")

    @asynccontextmanager
    async def lifespan(_):
        if preload:
            from pipecat.serializers import twilio  # noqa: F401
            from pipecat.transports.smallwebrtc import transport  # noqa: F401
            from pipecat.transports.websocket import fastapi  # noqa: F401

            from .voice import warm_up
            warm_up()
        j = spawn(janitor())
        yield
        j.cancel()
        for sess in list(sessions.values()):
            sess.engine.hung_up("server_restart")
            if sess.worker:
                await sess.worker.cancel(reason="shutdown")
        await ai.close()

    app = FastAPI(title="CallPilot", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.db, app.state.sessions = db, sessions

    # sign-in
    def sign(exp: int) -> str:
        return f"{exp}.{hmac.new(key, str(exp).encode(), hashlib.sha256).hexdigest()}"

    def signed_in(request: Request) -> bool:
        exp, _, _ = request.cookies.get(COOKIE, "").partition(".")
        return exp.isdigit() and int(exp) > time.time() and hmac.compare_digest(sign(int(exp)), request.cookies[COOKIE])

    def owner(request: Request):
        if not signed_in(request):
            raise HTTPException(401, "Please sign in")

    @app.middleware("http")
    async def headers(request: Request, call_next):
        r = await call_next(request)
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["X-Frame-Options"] = "DENY"
        r.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith("/api"):
            r.headers["Cache-Control"] = "no-store"
        return r

    @app.get("/api/session")
    def session(request: Request):
        return {"signed_in": signed_in(request), "phone_ready": s.phone_ready}

    @app.post("/api/session")
    def sign_in(body: Password, request: Request, response: Response):
        now = time.time()
        fails[:] = [t for t in fails if now - t < 300]
        if len(fails) >= 10:
            raise HTTPException(429, "Too many attempts. Try again in five minutes")
        if not hmac.compare_digest(body.password.encode(), s.app_password.encode()):
            fails.append(now)
            raise HTTPException(401, "That password is not right")
        response.set_cookie(COOKIE, sign(int(now) + SESSION_SECONDS), max_age=SESSION_SECONDS, httponly=True,
                            samesite="strict", secure=s.public_url.startswith("https") and request.url.hostname not in ("localhost", "127.0.0.1"))
        return {"signed_in": True}

    @app.delete("/api/session")
    def sign_out(response: Response):
        response.delete_cookie(COOKIE)
        return {}

    # tasks
    def view(t: dict) -> dict:
        call = db.one("SELECT * FROM calls WHERE task_id=? ORDER BY created DESC LIMIT 1", t["id"])
        if call:
            call = {k: call[k] for k in ("id", "channel", "status", "token")}
            if call["channel"] != "browser" or call["status"] not in ACTIVE:
                call["token"] = None
        return {**t, "call": call}

    def get_task(tid: str) -> dict:
        t = db.task(tid)
        if not t:
            raise HTTPException(404, "Task not found")
        return t

    @app.post("/api/transcribe", dependencies=[Depends(owner)])
    async def transcribe(file: UploadFile):
        audio = await file.read(5_000_001)
        if len(audio) > 5_000_000:
            raise HTTPException(413, "That recording is too long")
        try:
            return await ai.transcribe(audio, "request.webm" if "webm" in (file.content_type or "") else file.filename or "request.wav",
                                       (file.content_type or "audio/wav").split(";")[0])
        except SarvamError as e:
            raise HTTPException(502, str(e)) from e

    @app.post("/api/draft", dependencies=[Depends(owner)])
    async def draft(body: DraftIn):
        try:
            return await ai.extract_task(body.text, datetime.now(s.tz).date())
        except SarvamError as e:
            raise HTTPException(502, str(e)) from e

    @app.get("/api/tasks", dependencies=[Depends(owner)])
    def list_tasks():
        return [view(t) for t in db.tasks()]

    @app.post("/api/tasks", dependencies=[Depends(owner)])
    def create_task(body: TaskIn):
        if datetime.combine(body.date_to, body.time_to, s.tz) <= datetime.now(s.tz):
            raise HTTPException(422, "That time has already passed")
        if body.phone:
            try:
                body.phone = telephony.normalise_phone(body.phone)
            except telephony.CallNotAllowed as e:
                raise HTTPException(422, str(e)) from e
        data = body.model_dump(mode="json")
        for k in ("current_time", "time_from", "time_to"):
            data[k] = data[k][:5] if data[k] else None
        return view(db.task(db.create_task(data)))

    @app.get("/api/tasks/{tid}", dependencies=[Depends(owner)])
    def read_task(tid: str):
        return view(get_task(tid))

    @app.delete("/api/tasks/{tid}", dependencies=[Depends(owner)])
    def delete_task(tid: str):
        if get_task(tid)["status"] == "calling":
            raise HTTPException(409, "Stop the call first")
        db.delete_task(tid)
        return {}

    @app.get("/api/tasks/{tid}/events", dependencies=[Depends(owner)])
    async def stream(tid: str, request: Request):
        get_task(tid)
        last = request.headers.get("last-event-id", "0")
        q: asyncio.Queue = asyncio.Queue()
        ears = db.listeners.setdefault(tid, set())
        ears.add(q)

        async def gen():
            seen = int(last) if last.isdigit() else 0
            try:
                for e in db.events(tid, seen):
                    seen = e["id"]
                    yield f"id: {seen}\ndata: {json.dumps(e, ensure_ascii=False)}\n\n"
                while True:
                    try:
                        e = await asyncio.wait_for(q.get(), 15)
                    except TimeoutError:
                        yield ": keepalive\n\n"
                        continue
                    if e["id"] > seen:
                        seen = e["id"]
                        yield f"id: {seen}\ndata: {json.dumps(e, ensure_ascii=False)}\n\n"
            finally:
                ears.discard(q)
        return StreamingResponse(gen(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})

    # calls
    @app.post("/api/tasks/{tid}/call", dependencies=[Depends(owner)])
    async def start_call(tid: str, body: CallIn):
        t = get_task(tid)
        if datetime.combine(date.fromisoformat(t["body"]["date_to"]), dtime.fromisoformat(t["body"]["time_to"]), s.tz) <= datetime.now(s.tz):
            raise HTTPException(422, "The requested time has already passed. Create a new task")
        midnight = datetime.now(s.tz).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        today = db.one("SELECT COUNT(*) n FROM calls WHERE created>=?", midnight)["n"]
        try:
            if body.channel == "phone":
                if not body.consent:
                    raise telephony.CallNotAllowed("Confirm that you are a customer of this business first")
                phone = telephony.normalise_phone(t["body"]["phone"])
                telephony.check_allowed(s, phone, today)
            elif today >= s.max_calls_per_day:
                raise telephony.CallNotAllowed("The daily call limit has been reached")
        except telephony.CallNotAllowed as e:
            raise HTTPException(422, str(e)) from e
        call = db.create_call(tid, body.channel)
        if not call:
            raise HTTPException(409, "A call is already in progress for this task")
        db.event(tid, call["id"], "call", {"channel": body.channel})
        if body.channel == "phone":
            try:
                sid = await telephony.dial(s, phone, call["token"])
            except Exception as e:
                db.finish_call(call["id"], "failed", "could_not_connect")
                raise HTTPException(502, str(e) if isinstance(e, telephony.CallNotAllowed) else "Could not reach Twilio") from e
            db.q("UPDATE calls SET provider_sid=? WHERE id=?", sid, call["id"])
        return view(get_task(tid))

    def live(tid: str):
        for sess in sessions.values():
            if sess.engine.task_id == tid and not sess.engine.ended:
                return sess
        return None

    @app.post("/api/tasks/{tid}/decision", dependencies=[Depends(owner)])
    async def decide(tid: str, body: Decision):
        sess = live(tid)
        out = sess.engine.decide(body.proposal_id, body.approve) if sess else None
        if out is None:
            raise HTTPException(409, "That offer is no longer open, so nothing was confirmed")
        await sess.brain.speak(out)
        return {}

    @app.post("/api/tasks/{tid}/answer", dependencies=[Depends(owner)])
    async def answer(tid: str, body: AnswerIn):
        sess = live(tid)
        out = sess.engine.answer(" ".join(body.text.split())) if sess else None
        if out is None:
            raise HTTPException(409, "The call has moved on from that question")
        await sess.brain.speak(out)
        return {}

    @app.post("/api/tasks/{tid}/stop", dependencies=[Depends(owner)])
    async def stop(tid: str):
        if sess := live(tid):
            await sess.brain.speak(sess.engine.stop())
            return {}
        for c in db.rows("SELECT * FROM calls WHERE task_id=? AND status IN ('dialing','waiting','live')", tid):
            db.finish_call(c["id"], "cancelled", "stopped_by_user")
            if c["provider_sid"]:
                spawn(telephony.hang_up(s, c["provider_sid"]))
        return {}

    async def run_call(call: dict, transport, phone: bool):
        from .voice import CallSession
        engine = CallEngine(db, call["id"], ai.understand, tz=s.tz, approval_timeout=s.approval_timeout, max_seconds=s.max_call_seconds)
        sess = sessions[call["id"]] = CallSession(engine, ai, s)
        try:
            await sess.run(transport, phone)
        except Exception:
            log.exception("call %s failed", call["id"])
            engine.hung_up("internal_error")
        finally:
            sessions.pop(call["id"], None)

    # browser line: the business opens a private link
    def by_token(token: str, channel: str) -> dict:
        c = db.one("SELECT * FROM calls WHERE token=? AND channel=?", token, channel)
        if not c:
            raise HTTPException(404, "This call link is not valid")
        return c

    def ice_servers() -> list[dict]:
        if not s.public_url:
            return []  # same machine: no lookup needed, so the call connects at once
        ice = [{"urls": "stun:stun.l.google.com:19302"}]
        if s.turn_url:
            ice.append({"urls": s.turn_url, "username": s.turn_username, "credential": s.turn_credential})
        return ice

    @app.get("/api/join/{token}")
    def join_info(token: str):
        c = by_token(token, "browser")
        b = db.task(c["task_id"])["body"]
        return {"business": b["business"], "user_name": b["user_name"], "status": c["status"], "ice": ice_servers()}

    @app.post("/api/join/{token}/offer")
    async def join_offer(token: str, body: Offer):
        c = by_token(token, "browser")
        if not db.claim_call(c["id"]):
            raise HTTPException(409, "This call has already been answered or has ended")
        from pipecat.transports.base_transport import TransportParams
        from pipecat.transports.smallwebrtc.connection import IceServer, SmallWebRTCConnection
        from pipecat.transports.smallwebrtc.transport import SmallWebRTCTransport
        try:
            conn = SmallWebRTCConnection(ice_servers=[IceServer(**i) for i in ice_servers()])
            await conn.initialize(sdp=body.sdp, type=body.type)
        except Exception as e:
            db.finish_call(c["id"], "failed", "could_not_connect")
            raise HTTPException(400, "Could not start the audio connection") from e
        transport = SmallWebRTCTransport(conn, TransportParams(audio_in_enabled=True, audio_out_enabled=True))
        spawn(run_call(c, transport, phone=False))
        a = conn.get_answer()
        return {"sdp": a["sdp"], "type": a["type"]}

    # phone line: Twilio streams the audio here
    @app.websocket("/ws/phone/{token}")
    async def phone_audio(ws: WebSocket, token: str):
        c = db.one("SELECT * FROM calls WHERE token=? AND channel='phone'", token)
        if not c or c["status"] != "dialing":
            await ws.close(1008)
            return
        await ws.accept()
        try:
            start = None
            for _ in range(3):
                m = json.loads(await asyncio.wait_for(ws.receive_text(), 10))
                if m.get("event") == "start":
                    start = m["start"]
                    break
            c = db.call(c["id"])
            if not start or start["callSid"] != c["provider_sid"] or not db.claim_call(c["id"]):
                await ws.close(1008)
                return
        except Exception:
            await ws.close(1008)
            return
        from pipecat.serializers.twilio import TwilioFrameSerializer
        from pipecat.transports.websocket.fastapi import FastAPIWebsocketParams, FastAPIWebsocketTransport
        ser = TwilioFrameSerializer(stream_sid=start["streamSid"], call_sid=start["callSid"], account_sid=s.twilio_account_sid,
                                    auth_token=s.twilio_auth_token)
        transport = FastAPIWebsocketTransport(ws, FastAPIWebsocketParams(
            audio_in_enabled=True, audio_out_enabled=True, add_wav_header=False, serializer=ser))
        await run_call(c, transport, phone=True)

    @app.post("/hooks/twilio/{token}")
    async def twilio_status(token: str, request: Request):
        form = {k: str(v) for k, v in (await request.form()).items()}
        if not telephony.signature_ok(s, f"{s.public_url}/hooks/twilio/{token}", form, request.headers.get("x-twilio-signature", "")):
            raise HTTPException(403, "Bad signature")
        c = by_token(token, "phone")
        status = form.get("CallStatus", "")
        if c["id"] in sessions:
            return {}  # the live call reports its own ending
        if status in telephony.UNANSWERED:
            db.finish_call(c["id"], "failed", telephony.UNANSWERED[status])
        elif status == "completed":
            db.finish_call(c["id"], "failed", "hung_up")
        return {}

    @app.get("/api/health")
    def health():
        return {"ok": True}

    dist = ROOT / "frontend" / "dist"

    @app.get("/{path:path}")
    def web(path: str):
        if path.startswith(("api/", "ws/", "hooks/")):
            raise HTTPException(404, "Not found")
        f = (dist / path).resolve()
        if path and f.is_file() and f.is_relative_to(dist.resolve()):
            return FileResponse(f)
        if not (dist / "index.html").exists():
            raise HTTPException(503, "The web app is not built. Run: npm run build in frontend")
        return FileResponse(dist / "index.html", headers={"Cache-Control": "no-cache"})

    return app
