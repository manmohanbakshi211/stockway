"""3.51: Dhan's "Invalid TOTP" is a refusal whatever the HTTP status, and "Check key" shows the code the app makes
from a TOTP key (Mandeep, 11 Dec 2026 06:06: "Dhan login failed: Invalid TOTP")."""
import base64
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

KEY = base64.b32encode(b"12345678901234567890").decode()          # the RFC 6238 test key
JS = (Path(__file__).resolve().parents[1] / "webapp" / "static" / "live.js").read_text()


class Resp:
    def __init__(self, status, body):
        self.status_code, self._b = status, body

    def json(self):
        return self._b


@pytest.mark.parametrize("status", [200, 500, 502])
def test_invalid_totp_is_a_refusal_whatever_the_status(monkeypatch, status):
    from lab import dhan_auto as A
    monkeypatch.setattr(A.requests, "post", lambda *a, **k: Resp(status, {"status": "error", "message": "Invalid TOTP"}))
    with pytest.raises(A.AuthRefused) as e:
        A.generate("1100000001", "123456", KEY)
    assert "Invalid TOTP" in str(e.value) and "123456" not in str(e.value)


def test_a_plain_server_error_is_still_retried(monkeypatch):
    from lab import dhan_auto as A
    monkeypatch.setattr(A.requests, "post", lambda *a, **k: Resp(500, {"message": "Internal Server Error"}))
    with pytest.raises(RuntimeError) as e:
        A.generate("1100000001", "123456", KEY)
    assert not isinstance(e.value, A.AuthRefused)


def test_background_login_stops_at_once_on_invalid_totp(monkeypatch, tmp_path):
    from lab import dhan_auto as A
    A.setup(tmp_path)
    monkeypatch.setattr(A, "_keyring", lambda: None)
    monkeypatch.setattr(A, "_last_try", 0.0)
    A.store("123456", KEY)
    calls = []

    def fake(*a, **k):
        calls.append(1)
        return Resp(200, {"status": "error", "message": "Invalid TOTP"})
    monkeypatch.setattr(A.requests, "post", fake)
    assert A.login("1100000001", lambda t: None, log=lambda m: None) == "blocked"
    monkeypatch.setattr(A, "_last_try", 0.0)
    assert A.login("1100000001", lambda t: None, log=lambda m: None) == "blocked"
    assert len(calls) == 1                                            # no retry loop that could lock the account
    A.clear()


def test_check_key_matches_rfc6238_and_echoes_nothing():
    from lab import dhan_auto as A
    assert A.check_key(KEY, at=59) == {"code": "287082", "next_in": 1}
    assert A.check_key(" ".join(KEY[i:i + 4] for i in range(0, 32, 4)).lower(), at=1111111109)["code"] == "081804"
    for bad in ("", "234567", "not a key 0189"):
        with pytest.raises(Exception):
            A.check_key(bad)


def test_check_key_endpoint_is_local(monkeypatch):
    import webapp.server as S
    from lab import dhan_auto as A
    monkeypatch.setattr(A.requests, "post", lambda *a, **k: (_ for _ in ()).throw(AssertionError("Dhan called")))
    c = TestClient(S.app)
    r = c.post("/api/lab/dhan/totp-check", json={"secret": KEY})
    assert r.status_code == 200
    j = r.json()
    assert set(j) == {"code", "next_in", "mac_time"} and len(j["code"]) == 6 and 1 <= j["next_in"] <= 30
    assert KEY not in r.text
    r = c.post("/api/lab/dhan/totp-check", json={"secret": "234567"})       # a 6-digit code is not the key
    assert r.status_code == 400 and "not the 6-digit code" in r.json()["detail"]


def test_auto_login_refuses_a_six_digit_code_as_the_key(monkeypatch):
    import webapp.server as S
    from lab import dhan_auto as A
    monkeypatch.setattr(S, "_lab_cfg", lambda: {"dhan_client_id": "1100000001"})
    monkeypatch.setattr(A.requests, "post", lambda *a, **k: (_ for _ in ()).throw(AssertionError("Dhan called")))
    c = TestClient(S.app)
    r = c.post("/api/lab/dhan/auto", json={"pin": "123456", "secret": "234567"})       # a 6-digit code
    assert r.status_code == 400 and "QR" in r.json()["detail"]
    r = c.post("/api/lab/dhan/auto", json={"pin": "123456", "secret": "ABCDEFGH"})     # valid letters, far too short
    assert r.status_code == 400 and "too short" in r.json()["detail"]


def test_page_has_check_key_and_says_login_pin():
    assert 'id="sy-tcheck">Check key</button>' in JS and 'id="l-tcheck">Check key</button>' in JS
    assert '"/api/lab/dhan/totp-check"' in JS and "function keyCheckText(r)" in JS
    assert "Dhan login PIN<input id=\"sy-pin\"" in JS and "Dhan login PIN<input type=\"password\" id=\"l-pin\"" in JS
    assert "Dhan PIN (for TOTP)" not in JS
