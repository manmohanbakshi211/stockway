"""Dhan Data API client (historical expired options, daily index candles).

Needs a Dhan account with the Data API plan (Rs 499 / 30 days) and an access token from
web.dhan.co -> Profile -> Access DhanHQ APIs.
"""
from __future__ import annotations

from live import session_detail as detail

import collections
import threading
import time

import requests
from . import market_limits as limits

API = "https://api.dhan.co/v2"

# Dhan security IDs (verified against Dhan's scrip master)
INDEX_IDS = {"NIFTY": 13, "BANKNIFTY": 25, "FINNIFTY": 27, "MIDCPNIFTY": 442, "INDIAVIX": 21}
FIELDS = ["open", "high", "low", "close", "iv", "volume", "strike", "oi", "spot"]


class DhanError(RuntimeError):
    def __init__(self, msg: str = "", status: int | None = None):
        super().__init__(msg)
        self.sent = True             # 3.95: False = the app's own pause held the call back, Dhan was not asked
        self.status = status          # 2.56.2: Dhan's last HTTP answer (429 = too many calls, 5xx = Dhan's side), None if unknown


class Dhan:
    def __init__(self, client_id: str, token: str, per_sec: float = 5.0):
        self.s = requests.Session()
        self.s.headers.update({"access-token": token, "client-id": str(client_id), "Content-Type": "application/json",
                               "Accept": "application/json"})
        self.client_id = str(client_id)
        self.token = token
        self.gap = 1.0 / per_sec
        self.last = 0.0
        self.lock = threading.Lock()
        self.calls = collections.deque(maxlen=1000)
        self.background = False          # 2.38: background downloads set this: they give way to screens, news and movers
        self.tries = 5                   # 2.56.2: a screen's client sets 2: a busy Dhan falls back to saved bars in seconds, not 30+ s

    def _wait(self, path="/profile"):
        """Own pace (per_sec) and the app-wide Dhan pace (all clients together stay under Dhan's 5 calls a second)."""
        from . import dhan_budget
        with self.lock:
            d = self.gap - (time.time() - self.last)
            if d > 0:
                time.sleep(d)
            dhan_budget.wait(priority=not self.background)
            try:
                dhan_budget.spend(1, path=path, background=self.background)
            except limits.Paused as exc:
                err = DhanError(str(exc), status=429 if "429" in str(exc) else None)
                err.sent = False
                raise err from exc
            self.last = time.time()

    def _fresh_token(self) -> bool:
        """After a renew (or a new paste) the app holds a newer token: switch to it. True if switched."""
        from .dhan_token import latest
        new = latest()
        if new and new != self.token:
            self.token = new
            self.s.headers["access-token"] = new
            return True
        return False

    def post(self, path: str, body: dict, tries: int | None = None) -> dict:
        if path.startswith("/marketfeed/") and sum(len(v) for v in body.values() if isinstance(v, list)) > limits.DHAN["quote_batch"]:
            raise DhanError("Dhan quote batch too large")
        tries = tries or self.tries
        swapped = False
        last, last_txt = None, ""
        for i in range(tries):
            from . import dhan_token
            if not dhan_token.usable(self.token):
                if not self._fresh_token() or not dhan_token.usable(self.token):
                    raise PermissionError("Dhan market data waiting for a valid token")
            self._wait(path)
            if not dhan_token.usable(self.token):
                raise PermissionError("Dhan token expired while waiting")
            try:
                r = self.s.post(API + path, json=body, timeout=60)
                detail.response("dhan", r, path)
            except requests.RequestException as e:
                if i == tries - 1:
                    raise DhanError(f"Network error: {e}")
                time.sleep(2 * (i + 1))
                continue
            self.calls.append(time.time())
            if r.status_code == 429:
                self._throttled(path, r)
            if r.status_code in (500, 502, 503, 504):
                last, last_txt = r.status_code, (r.text or "")[:80].replace("\n", " ")
                if i < tries - 1:
                    time.sleep(3 * (i + 1))
                continue
            try:
                body_json = r.json()
            except ValueError:
                body_json = {}
            data = body_json.get("data")
            if (str(body_json.get("errorCode")) in ("805", "DH-904")
                    or (isinstance(data, dict) and "805" in data and "too many" in str(data["805"]).lower())):
                self._throttled(path, r)
            if r.status_code == 401 or str(body_json.get("errorCode", "")).startswith(("DH-901", "DH-902")):
                if not swapped and self._fresh_token():
                    swapped = True
                    continue
                from .dhan_token import mark_dead
                mark_dead(self.token)
                raise PermissionError("Dhan rejected the access token. Create a new token on web.dhan.co and paste it in Strategy lab settings.")
            if r.status_code >= 400 or body_json.get("status") == "failure" or body_json.get("errorType"):
                msg = body_json.get("errorMessage") or body_json.get("remarks") or r.text[:200]
                raise DhanError(f"Dhan {path}: {msg}")
            return body_json
        raise DhanError(f"Dhan {path}: too many retries (last answer HTTP {last}{': ' + last_txt if last_txt else ''})", status=last)

    @staticmethod
    def _throttled(path, response):
        limits.dhan.pause(limits.dhan_group(path), response)
        if path.startswith("/charts/"):      # 3.95: charts fall back to saved bars quietly, so their refusal is kept here
            from live import errlog
            errlog.note("Dhan charts", f"Dhan refused {path} (HTTP 429): too many calls in one second")
        raise DhanError(f"Dhan {path}: too many retries (HTTP 429, calls paused)", status=429)

    def profile(self) -> dict:
        self._wait()
        r = self.s.get(API + "/profile", timeout=30, headers={"dhanClientId": self.client_id})
        if r.status_code == 401 and self._fresh_token():
            self._wait()
            r = self.s.get(API + "/profile", timeout=30, headers={"dhanClientId": self.client_id})
        if r.status_code == 429:
            self._throttled("/profile", r)
        if r.status_code == 401:
            raise PermissionError("Dhan rejected the access token.")
        r.raise_for_status()
        return r.json()

    def rolling(self, sym: str, flag: str, offset: int, side: str, frm: str, to: str, code: int = 1,
                interval: int = 1, security_id: int | None = None, instrument: str = "OPTIDX") -> dict:
        """1-minute data for a rolling strike (ATM + offset) between frm and to (to exclusive; Dhan serves ONE day per call).
        Index options: ATM ± 10; stock options (instrument OPTSTK, security_id of the stock): ATM ± 3.
        Returns arrays: timestamp, open, high, low, close, iv, volume, strike, oi, spot."""
        strike = "ATM" if offset == 0 else f"ATM{offset:+d}"
        body = {"securityId": str(security_id or INDEX_IDS[sym]), "exchangeSegment": "NSE_FNO", "instrument": instrument,
                "expiryFlag": flag, "expiryCode": code, "strike": strike,
                "drvOptionType": "CALL" if side == "CE" else "PUT", "requiredData": FIELDS,
                "fromDate": frm, "toDate": to, "interval": interval}
        res = self.post("/charts/rollingoption", body)
        data = res.get("data", res) or {}
        key = "ce" if side == "CE" else "pe"
        out = data.get(key) or data.get(key.upper()) or {}
        return out if isinstance(out, dict) else {}

    def daily(self, sym: str, frm: str, to: str, security_id: int | None = None, segment: str = "IDX_I",
              instrument: str = "INDEX") -> dict:
        """Daily candles: an index by name, or any equity with security_id, segment NSE_EQ, instrument EQUITY."""
        body = {"securityId": str(security_id or INDEX_IDS[sym]), "exchangeSegment": segment, "instrument": instrument,
                "expiryCode": 0, "oi": False, "fromDate": frm, "toDate": to}
        res = self.post("/charts/historical", body)
        return res.get("data", res) or {}
