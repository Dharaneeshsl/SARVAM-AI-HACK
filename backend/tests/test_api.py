import base64
import hashlib
import hmac
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from callpilot import telephony
from callpilot.config import Settings
from callpilot.db import DB
from callpilot.main import create_app

from .conftest import BODY, TZ

TOMORROW = (datetime.now(TZ) + timedelta(days=1)).date().isoformat()
TASK = {**BODY, "current_date": None, "current_time": None, "date_from": TOMORROW, "date_to": TOMORROW}


def app_settings(tmp_path, **kw):
    s = Settings()
    s.sarvam_api_key, s.app_password, s.data_dir = "test", "correct horse", tmp_path
    s.public_url, s.twilio_account_sid, s.twilio_auth_token, s.twilio_from_number = "https://x.test", "AC1", "tok", "+15550001111"
    s.call_hour_start, s.call_hour_end, s.max_calls_per_day = 0, 24, 20
    for k, v in kw.items():
        setattr(s, k, v)
    return s


@pytest.fixture
def client(tmp_path):
    s = app_settings(tmp_path)
    with TestClient(create_app(s, DB(":memory:"), preload=False), base_url="https://x.test") as c:
        c.s = s
        assert c.post("/api/session", json={"password": "correct horse"}).status_code == 200
        yield c


def new(c, **kw):
    r = c.post("/api/tasks", json={**TASK, **kw})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_everything_private_needs_sign_in(client):
    tid = new(client)
    client.cookies.clear()
    for m, u in [("get", "/api/tasks"), ("get", f"/api/tasks/{tid}"), ("get", f"/api/tasks/{tid}/events"), ("post", f"/api/tasks/{tid}/call"),
                 ("post", f"/api/tasks/{tid}/decision"), ("post", f"/api/tasks/{tid}/stop"), ("post", "/api/draft"), ("post", "/api/transcribe"),
                 ("delete", f"/api/tasks/{tid}"), ("post", f"/api/tasks/{tid}/answer"), ("post", "/api/tasks")]:
        assert client.request(m, u).status_code == 401, u
    client.cookies.set("callpilot_session", "9999999999.deadbeef")
    assert client.get("/api/tasks").status_code == 401


def test_password_guessing_is_limited(client):
    codes = [client.post("/api/session", json={"password": "nope nope"}).status_code for _ in range(12)]
    assert codes[0] == 401 and codes[-1] == 429


@pytest.mark.parametrize("bad", [{"date_to": "2020-01-01", "date_from": "2020-01-01"}, {"time_to": "09:00"}, {"phone": "12"}, {"language": "fr"}, {"user_name": ""}])
def test_bad_tasks_are_refused(client, bad):
    assert client.post("/api/tasks", json={**TASK, **bad}).status_code == 422


def test_phone_call_lifecycle(client, monkeypatch):
    dialled = []

    async def dial(s, phone, token, **_):
        dialled.append((phone, token))
        return "CA1"
    monkeypatch.setattr(telephony, "dial", dial)
    tid = new(client)
    assert client.post(f"/api/tasks/{tid}/call", json={"channel": "phone"}).status_code == 422  # no consent
    assert client.post(f"/api/tasks/{tid}/call", json={"channel": "phone", "consent": True}).json()["status"] == "calling"
    assert client.post(f"/api/tasks/{tid}/call", json={"channel": "phone", "consent": True}).status_code == 409
    assert client.delete(f"/api/tasks/{tid}").status_code == 409
    phone, token = dialled[0]
    assert phone == "+919800000001" and len(dialled) == 1
    assert client.get(f"/api/tasks/{tid}").json()["call"]["token"] is None
    url, form = f"/hooks/twilio/{token}", {"CallStatus": "busy", "CallSid": "CA1"}
    assert client.post(url, data=form).status_code == 403
    msg = "https://x.test" + url + "".join(k + form[k] for k in sorted(form))
    sig = base64.b64encode(hmac.new(b"tok", msg.encode(), hashlib.sha1).digest()).decode()
    assert client.post(url, data=form, headers={"X-Twilio-Signature": sig}).status_code == 200
    assert client.get(f"/api/tasks/{tid}").json()["result"]["reason"] == "busy"
    assert client.delete(f"/api/tasks/{tid}").status_code == 200


def test_phone_limits(tmp_path):
    s = app_settings(tmp_path)
    noon = datetime(2026, 12, 24, 12, tzinfo=TZ)
    telephony.check_allowed(s, "+919800000001", 0, noon)
    for phone, n, when, kw in [("+14155550000", 0, noon, {}), ("+919800000001", 20, noon, {}),
                               ("+919800000001", 0, noon.replace(hour=22), {"call_hour_end": 20}), ("+919800000001", 0, noon, {"public_url": "http://x"})]:
        with pytest.raises(telephony.CallNotAllowed):
            telephony.check_allowed(app_settings(tmp_path, **kw), phone, n, when)
    assert telephony.normalise_phone("098000 00001") == "+919800000001"


def test_browser_link(client):
    tid = new(client)
    token = client.post(f"/api/tasks/{tid}/call", json={"channel": "browser"}).json()["call"]["token"]
    assert client.get(f"/api/join/{token}").json()["business"] == "City Dental"
    assert client.get("/api/join/wrong").status_code == 404
    assert client.post(f"/api/tasks/{tid}/decision", json={"proposal_id": "x", "approve": True}).status_code == 409
    client.post(f"/api/tasks/{tid}/stop")
    assert client.get(f"/api/tasks/{tid}").json()["status"] == "cancelled"
    assert client.post(f"/api/join/{token}/offer", json={"sdp": "x", "type": "offer"}).status_code == 409


def test_files_outside_the_web_app_are_not_served(client):
    for p in ("/..%2f..%2f.env", "/%2e%2e/%2e%2e/.env", "/.env"):
        assert "SARVAM" not in client.get(p).text
