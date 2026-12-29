"""Telegram alerts, AI explanations / market pulse, and market news from free RSS feeds."""
from __future__ import annotations

from live import session_detail as detail

import collections
import datetime as dt
import html
import json
import queue
import re
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import requests

from .clock import IST

RSS = {
    "ET Markets": "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms",
    "Business Standard": "https://www.business-standard.com/rss/markets-106.rss",
    "Mint": "https://www.livemint.com/rss/markets",
    "Moneycontrol": "https://www.moneycontrol.com/rss/marketreports.xml",
    "RBI": "https://www.rbi.org.in/pressreleases_rss.xml",
}

POS = ("surge", "jump", "rally", "soar", "gain", "rise", "up ", "beat", "record high", "upgrade", "order win", "bags",
       "approval", "buyback", "profit rises", "strong", "outperform", "bullish", "wins", "acquire")
NEG = ("fall", "drop", "slump", "plunge", "crash", "decline", "down ", "miss", "downgrade", "loss", "probe", "penalty",
       "raid", "fraud", "resign", "weak", "bearish", "cut", "selloff", "sell-off", "tumble", "ban", "default", "sebi order")


# ---------------------------------------------------------------- Telegram
class Telegram:
    def __init__(self, get_cfg, log=print):
        self.get_cfg = get_cfg
        self.log = log
        self.q = queue.Queue(maxsize=200)
        self.sent = collections.deque(maxlen=30)
        threading.Thread(target=self._run, daemon=True, name="telegram").start()

    def enabled(self):
        tg = self.get_cfg().get("telegram", {})
        if not (tg.get("bot_token") and tg.get("chat_id")):
            return False
        bad = getattr(self, "bad", None)                  # 3.56: Telegram said this bot token / chat does not exist
        if bad and bad == (str(tg.get("bot_token")), str(tg.get("chat_id"))):
            return False
        return True

    def _refused(self, tg: dict, code: int, text: str) -> None:
        """3.56 (11 Dec 2026: "Telegram failed ... 404 Not Found" after every alert, ~100 times, because the bot token was
        never set up on the new Mac). A 401 / 404 means the token or chat is wrong: sending stops until either changes
        in the settings, with one line saying so. Other failures are logged as before."""
        self.bad = (str(tg.get("bot_token")), str(tg.get("chat_id")))
        self.log(f"Telegram is not set up right (Telegram answered {code}: {_mask(text[:80])}): no more messages until the "
                 f"bot token or chat ID is changed in Data & settings")

    def send(self, text):
        if self.enabled():
            try:
                self.q.put_nowait(text)
            except queue.Full:
                pass

    def _run(self):
        while True:
            text = self.q.get()
            now = time.time()
            while len(self.sent) >= 18 and now - self.sent[-18] < 60:      # stay well under Telegram limits
                time.sleep(2)
                now = time.time()
            tg = self.get_cfg().get("telegram", {})
            url = f"https://api.telegram.org/bot{tg.get('bot_token')}/sendMessage"
            try:
                r = requests.post(url, data={"chat_id": tg["chat_id"], "text": text, "parse_mode": "HTML",
                                             "disable_web_page_preview": "true"}, timeout=20)
                if r.status_code == 400 and "parse entities" in r.text:     # 2.79: a stray "<" in the text: send it plain
                    r = requests.post(url, data={"chat_id": tg["chat_id"], "text": plain(text),
                                                 "disable_web_page_preview": "true"}, timeout=20)
                if r.status_code in (401, 404) or (r.status_code == 400 and "chat not found" in r.text.lower()):
                    self._refused(tg, r.status_code, r.text)
                    while not self.q.empty():             # what was queued for the wrong bot is dropped
                        try:
                            self.q.get_nowait()
                        except queue.Empty:
                            break
                elif r.status_code != 200:
                    self.log(f"Telegram failed: {_mask(r.text[:160])}")
            except requests.exceptions.ConnectionError as e:                 # 2.79: one short line, never the URL
                self.log("Telegram not sent: no internet" if "Resolution" in str(e) or "resolve" in str(e)
                         else f"Telegram not sent: connection problem ({type(e).__name__})")
            except Exception as e:
                self.log(f"Telegram failed: {_mask(str(e))}")
            self.sent.append(time.time())


def _mask(s: str) -> str:
    try:
        from .applog import mask
        return mask(s)
    except Exception:
        return s


def plain(text: str) -> str:
    """2.79: the message without HTML tags, for when Telegram cannot read its HTML."""
    import re
    return html.unescape(re.sub(r"</?(b|i|u|s|code|pre|a)(\s[^>]*)?>", "", text))


def telegram_text(a: dict) -> str:
    icon = {"up": "🟢", "down": "🔴"}.get(a["direction"], "🟡")
    sev = "‼️ " if a["severity"] >= 3 else ""
    t = f"{icon} {sev}<b>{html.escape(a['title'])}</b>\n{html.escape(a['detail'])}"
    o = a.get("option")
    if o:
        t += f"\nIdea: {html.escape(o['label'])} @ ₹{o['ltp']:.2f} (lot {o['lot']})"
    mv = ((a.get("data") or {}).get("mv") or {}).get("best")
    if mv and mv.get("avg") is not None:                 # 2.61: the multiverse's verdict on signals like this one
        t += (f"\nMultiverse: {html.escape(mv['like'])}: {mv['avg']:+.1f}% a trade × {mv['n']} "
              f"(lower bound {mv['lcb']:+.1f}%); best way: {html.escape(mv['how'])}")
    st = (a.get("data") or {}).get("strict")
    if st:                                               # 2.77: this alert type passed the strict test (live/strict.py)
        t += f"\n✅ STRICT: passed the strict test ({html.escape(', '.join(st.get('styles') or []))})"
    t += f"\n<i>{dt.datetime.fromtimestamp(a['ts'], IST):%H:%M:%S}</i>"
    return t


# ---------------------------------------------------------------- AI
CLAUDE_PATHS = ("~/.local/bin/claude", "~/.claude/local/claude", "/opt/homebrew/bin/claude", "/usr/local/bin/claude",
                "~/.npm-global/bin/claude", "~/.volta/bin/claude", "~/.bun/bin/claude")


def find_claude_cli() -> str | None:
    """The Claude Code command on this Mac (it logs in with your Claude Pro or Max account)."""
    import os
    import shutil
    p = shutil.which("claude")
    if p:
        return p
    for c in CLAUDE_PATHS:
        c = os.path.expanduser(c)
        if os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return None


class ModelUnavailable(RuntimeError):
    """2.62: Claude Code refused the model on this plan (the router tries the next one)."""


_AIM: dict = {}


def ai_models() -> dict:
    """rules/ai_models.json (2.62), re-read when it changes."""
    from pathlib import Path as _P
    f = _P(__file__).resolve().parents[1] / "rules" / "ai_models.json"
    mt = f.stat().st_mtime
    if _AIM.get("mt") != mt:
        _AIM.update(mt=mt, cfg=json.loads(f.read_text()))
    return _AIM["cfg"]


class AI:
    """Gemini (free tier), Claude with an API key, or Claude through your Pro/Max plan (Claude Code on this Mac).

    Only market data and public headlines are ever sent. With the Pro plan, Claude Code runs with every tool switched
    off (it cannot read files, run commands or browse), in an empty folder, as a plain question-and-answer.
    One job, the weekly search for new setups (4.00, lab/proof.py), gets the WebSearch tool and nothing else.
    Pro usage is shared with your Claude chats, so automatic notes are capped separately from questions you ask.
    """

    def __init__(self, get_cfg, log=print):
        self.get_cfg = get_cfg
        self.log = log
        self.day = None
        self.used = 0
        self.used_auto = 0
        self.tasks: dict = {}            # 2.62: per job today: calls, seconds, model used, last error
        self.unavailable: dict = {}      # 2.62: model -> day it was refused on this plan (skipped for that day)
        self.budgets: dict = {}          # 2.40: features with their own daily allowance (e.g. the market indication)
        self.last_error = None
        self._cli = None

    def cfg(self):
        return self.get_cfg().get("ai", {}) or {}

    def provider(self):
        return self.cfg().get("provider") or "gemini"

    def cli(self):
        if self._cli is None or not __import__("os").path.exists(self._cli):
            self._cli = find_claude_cli()
        return self._cli

    def enabled(self):
        c = self.cfg()
        if c.get("provider") == "claude_pro":
            return bool(self.cli())
        return bool(c.get("api_key")) and c.get("provider") in ("gemini", "claude")

    def label(self):
        return {"claude_pro": "Claude (your Pro plan)", "claude": "Claude API", "gemini": "Gemini"}.get(self.provider(), "AI")

    def route(self, task: str | None) -> dict | None:
        """2.62: the tier for a job (rules/ai_models.json): {tier, model, effort, timeout, budget, api_model}, or None
        when routing is off (Live setup) or the job is unknown: then the one model you chose is used, as before."""
        c = self.cfg()
        if not task or c.get("routing") is False:
            return None
        try:
            r = ai_models()
            tier = (r.get("tasks") or {}).get(task)
            spec = (r.get("tiers") or {}).get(tier) if tier else None
        except Exception:
            return None
        if not spec:
            return None
        model = spec.get("model") or ""
        fb = r.get("fallback") or {}
        seen = set()
        while model and self.unavailable.get(model) == dt.date.today() and model not in seen:
            seen.add(model)
            model = fb.get(model, "")
        return {"tier": tier, "model": model, "effort": spec.get("effort"), "timeout": spec.get("timeout"),
                "budget": spec.get("budget_per_day"), "api_model": spec.get("api_model"), "fallback": fb}

    def ask(self, prompt: str, max_tokens=400, auto=True, budget: tuple | None = None, task: str | None = None,
            web: bool = False) -> str | None:
        """auto=True for notes the app writes by itself; False when you clicked or asked. budget=(name, per day): a
        feature with its own daily allowance (2.40), counted apart from the other automatic notes (still in the total).
        task (2.62): the job's name; the router picks its model, effort and allowance (rules/ai_models.json).
        web (4.00): with web search, on the Claude plan only; None on the other providers (ask again without it)."""
        if not self.enabled():
            return None
        c = self.cfg()
        if web and c.get("provider") != "claude_pro":
            self.last_error = "Web search needs the Claude plan (Claude Code)"
            return None
        today = dt.date.today()
        if self.day != today:
            self.day, self.used, self.used_auto, self.budgets, self.tasks = today, 0, 0, {}, {}
        pro = c.get("provider") == "claude_pro"
        rt = self.route(task)
        if auto and time.time() < getattr(self, "paused_until", 0):       # 3.21: the plan's limit was hit: rest a while
            self.last_error = ("Your Claude plan's usage limit was reached: automatic AI notes paused until "
                               f"{dt.datetime.fromtimestamp(self.paused_until).strftime('%H:%M')} (questions you ask still try)")
            return None
        if rt and rt.get("budget"):                      # a tier with its own allowance (the fast one): counted apart
            # 2.70: a job on that tier with its own allowance (MindGame) counts only against that, not the tier's
            budget = budget or (f"tier:{rt['tier']}", int(rt["budget"]))
            if self.budgets.get(budget[0], 0) >= int(budget[1]):
                self.last_error = f"The {budget[0].replace('tier:', '')} AI allowance for today is used up"
                return None
            self.budgets[budget[0]] = self.budgets.get(budget[0], 0) + 1
            return self._run(prompt, max_tokens, c, pro, rt, task, web)
        if self.used >= int(c.get("daily_limit") or (80 if pro else 200)):
            self.last_error = "Daily AI limit reached"
            return None
        if budget:
            if self.budgets.get(budget[0], 0) >= int(budget[1]):
                self.last_error = f"The {budget[0]} allowance for today is used up"
                return None
        elif pro and auto and self.used_auto >= int(c.get("pro_auto_per_day") or 12):
            self.last_error = "Automatic notes on the Pro plan are used up for today (questions still work)"
            return None
        self.used += 1
        if budget:
            self.budgets[budget[0]] = self.budgets.get(budget[0], 0) + 1
        else:
            self.used_auto += 1 if auto else 0
        return self._run(prompt, max_tokens, c, pro, rt, task, web)

    def _run(self, prompt, max_tokens, c, pro, rt, task, web=False):
        t0 = time.time()
        used_model = None
        try:
            if pro:
                text, used_model = self._ask_routed(prompt, c, rt, **({"web": True} if web else {}))
            elif c["provider"] == "gemini":
                model = c.get("model") or "gemini-flash-lite-latest"
                r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                                  params={"key": c["api_key"]},
                                  json={"contents": [{"parts": [{"text": prompt}]}],
                                        "generationConfig": {"maxOutputTokens": max_tokens, "temperature": 0.3}},
                                  timeout=40)
                r.raise_for_status()
                parts = r.json()["candidates"][0]["content"]["parts"]
                text = "".join(p.get("text", "") for p in parts)
            else:
                model = (rt or {}).get("api_model") or c.get("model") or "claude-haiku-5-5"
                used_model = model
                r = requests.post("https://api.anthropic.com/v1/messages",
                                  headers={"x-api-key": c["api_key"], "anthropic-version": "2023-06-01",
                                           "content-type": "application/json"},
                                  json={"model": model, "max_tokens": max_tokens,
                                        "messages": [{"role": "user", "content": prompt}]}, timeout=40)
                r.raise_for_status()
                text = "".join(b.get("text", "") for b in r.json()["content"])
            self.last_error = None
            self._note(task, rt, used_model, time.time() - t0, None)
            return text.strip()
        except Exception as e:
            err = str(e)[:300]
            self._note(task, rt, used_model, time.time() - t0, err)
            if "usage limit" in err.lower():                 # 3.21: stop spending tries (and the plan) for an hour
                self.paused_until = time.time() + 3600
            now = time.time()
            if err != self.last_error or now - getattr(self, "_err_logged", 0) > 1800:   # same problem: once per 30 min
                self.log(f"AI request failed: {err}")
                self._err_logged = now
            self.last_error = err
            return None

    def _note(self, task, rt, model, secs, err):
        k = task or "other"
        t = self.tasks.setdefault(k, {"n": 0, "secs": 0.0, "tier": (rt or {}).get("tier"), "model": None, "error": None})
        t["n"] += 1
        t["secs"] += float(secs)
        t["model"] = model or t["model"]
        t["error"] = err

    def _ask_routed(self, prompt: str, c: dict, rt: dict | None, **kw) -> tuple:
        """Claude Code with the router's model and effort; a model your plan refuses is skipped (for the day) and the
        next one in the fallback chain is tried. Returns (text, model used)."""
        if not rt:
            return self._ask_claude_code(prompt, c, **kw), (c.get("pro_model") or "default")
        fb = rt.get("fallback") or {}
        model = rt.get("model") or ""
        tried = []
        while True:
            try:
                text = self._ask_claude_code(prompt, c, model=model, effort=rt.get("effort"), timeout=rt.get("timeout"), **kw)
                return text, (model or "default")
            except ModelUnavailable:
                tried.append(model)
                if model:
                    self.unavailable[model] = dt.date.today()
                nxt = fb.get(model, "") if model else None
                if nxt is None or nxt in tried:
                    raise
                self.log(f"AI: '{model}' is not available on this plan; using {nxt or 'the Claude Code default'} instead")
                model = nxt

    def _ask_claude_code(self, prompt: str, c: dict, model: str | None = None, effort: str | None = None,
                         timeout: int | None = None, web: bool = False) -> str:
        import os
        import subprocess
        import tempfile
        cli = self.cli()
        if not cli:
            raise RuntimeError("Claude Code is not installed on this Mac (see Live setup).")
        env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}  # use the Pro login
        sandbox = os.path.join(tempfile.gettempdir(), "stockway-ai")
        os.makedirs(sandbox, exist_ok=True)
        model = (c.get("pro_model") or "").strip() if model is None else model.strip()
        core = [cli, "-p", "--output-format", "text"] + (["--model", model] if model else [])
        safe = ["--no-session-persistence", "--strict-mcp-config", "--disable-slash-commands", "--tools", ""]
        old = ["--disallowedTools", "Bash", "Edit", "Write", "MultiEdit", "NotebookEdit", "WebFetch",
               "WebSearch", "Task", "Read", "Glob", "Grep"]                                  # older Claude Code
        attempts = ([core + ["--effort", effort] + safe] if effort else []) + [core + safe, core + old]
        if web:                                  # 4.00: the search tool and no other; a version without it gives an error
            only = safe[:-2] + ["--tools", "WebSearch", "--allowedTools", "WebSearch"]
            attempts, timeout = [core + (["--effort", effort] if effort else []) + only], max(900, int(timeout or 0))
        last = ""
        for cmd in attempts:
            r = subprocess.run(cmd, input=prompt, capture_output=True, text=True,
                               timeout=int(timeout or c.get("pro_timeout") or 150), cwd=sandbox, env=env)
            if r.returncode == 0 and r.stdout.strip():
                return r.stdout
            last = (r.stderr or r.stdout or "").strip()
            if "unknown option" not in last.lower() and "error: option" not in last.lower():
                break
        low = last.lower()
        if "login" in low or "log in" in low or "auth" in low:
            raise RuntimeError("Claude Code is not logged in: open Terminal, type claude, and log in with your Claude account.")
        if "model" in low and any(w in low for w in ("not available", "not found", "invalid", "access", "not supported")):
            raise ModelUnavailable(f"The model '{model or 'default'}' isn't available on your Claude plan in Claude Code: "
                                   "choose Sonnet in Live setup → AI.")
        if "limit" in low:
            raise RuntimeError("Your Claude plan's usage limit is reached for now; it resets in a few hours.")
        raise RuntimeError(last[:300] or "Claude Code returned nothing.")


SYSTEM_STYLE = ("You are a sharp Indian F&O market desk analyst. Write in simple English a retail trader understands. "
                "Be specific with levels and numbers from the data. No disclaimers, no hype. ")


def pulse_prompt(snapshot: dict) -> str:
    return (SYSTEM_STYLE + "Here is the live market snapshot as JSON. Write exactly 4 short bullet points: "
            "1) overall mood and why, 2) Nifty view with key levels, 3) Bank Nifty view with key levels, "
            "4) the single most interesting stock or option activity right now and what it suggests. "
            "Each bullet under 30 words.\n\n" + _compact_json(snapshot))


def alert_prompt(alert: dict, metrics: dict | None, news: list) -> str:
    ctx = {"alert": {k: alert.get(k) for k in ("sym", "kind", "direction", "title", "detail", "price", "data")},
           "metrics": _slim_metrics(metrics) if metrics else None,
           "related_news": [n["title"] for n in news[:5]]}
    return (SYSTEM_STYLE + "Explain this live alert in 3 short bullet points: what happened, what is likely driving it "
            "(use the metrics, news and data.bigger: daily / weekly trend and results ahead, if given), and what would confirm "
            "or cancel the move (exact levels). Under 80 words total.\n\n"
            + _compact_json(ctx))


def _slim_metrics(m):
    if not m:
        return None
    keep = ("sym", "spot", "chg_pct", "vwap", "rel_vol", "ret_5m", "ret_15m", "or_high", "or_low", "day_h", "day_l",
            "score", "reasons")
    out = {k: m.get(k) for k in keep}
    f = m.get("fut") or {}
    out["fut"] = {k: f.get(k) for k in ("oi_chg_pct", "buildup_label")}
    o = m.get("opt") or {}
    out["opt"] = {k: o.get(k) for k in ("atm", "atm_iv", "pcr", "max_pain", "resistance", "support", "exp_move_pct",
                                        "iv_chg_15m", "ce_writing", "pe_writing")}
    return out


def _compact_json(x):
    import json

    def r(v):
        if isinstance(v, float):
            return round(v, 2)
        if isinstance(v, dict):
            return {k: r(w) for k, w in v.items() if w is not None}
        if isinstance(v, list):
            return [r(w) for w in v]
        return v
    return json.dumps(r(x), default=str, separators=(",", ":"))


def rule_pulse(indices: list, alerts: list, movers: dict, vix: dict | None) -> list:
    """Plain-language market pulse without AI (always available)."""
    out = []
    ups = sum(1 for m in indices if (m.get("chg_pct") or 0) > 0)
    mood = "positive" if ups > len(indices) / 2 else "negative" if ups < len(indices) / 2 else "mixed"
    v = f" India VIX {vix['ltp']:.2f} ({vix['chg_pct']:+.1f}%)." if vix and vix.get("ltp") and vix.get("chg_pct") is not None else ""
    out.append(f"Mood is {mood}: {ups} of {len(indices)} indices up.{v}")
    for m in indices[:2]:
        o = m.get("opt") or {}
        parts = [f"{m['name']} {m['spot']:,.0f} ({m.get('chg_pct') or 0:+.2f}%)"]
        if m.get("vwap"):
            parts.append("above VWAP" if m["spot"] > m["vwap"] else "below VWAP")
        if o.get("support") and o.get("resistance"):
            parts.append(f"range {o['support']:,.0f}–{o['resistance']:,.0f} by option OI")
        if o.get("pcr") is not None:
            parts.append(f"PCR {o['pcr']:.2f}")
        if m.get("reasons"):
            parts.append(", ".join(m["reasons"][:2]))
        out.append(", ".join(parts) + ".")
    if movers.get("hot"):
        h = movers["hot"][0]
        rv = f" at {h['rel_vol']:.1f}× normal volume" if (h.get("rel_vol") or 0) >= 0.1 else ""
        out.append(f"Most active: {h['sym']} {h.get('chg_pct') or 0:+.2f}%{rv}.")
    if alerts:
        out.append(f"Latest: {alerts[0]['title']}.")
    return out


# ---------------------------------------------------------------- news
class News:
    def __init__(self, log=print, feeds=None):
        self.log = log
        self.feeds = feeds or RSS
        self.items = []          # newest first
        self.seen = set()
        self.last_fetch = 0.0
        self.errors = {}

    def fetch(self, symbols: dict):
        """symbols: SYMBOL -> list of name words to match in headlines."""
        new = []
        for src, url in self.feeds.items():
            try:
                r = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0 (Macintosh) Stockway"})
                detail.response("news.rss", r)
                r.raise_for_status()
                root = ET.fromstring(r.content)
                for it in root.iter("item"):
                    title = html.unescape((it.findtext("title") or "").strip())
                    link = (it.findtext("link") or "").strip()
                    if not title or title in self.seen:
                        continue
                    self.seen.add(title)
                    pub = it.findtext("pubDate") or ""
                    try:
                        from email.utils import parsedate_to_datetime
                        ts = parsedate_to_datetime(pub).timestamp()
                    except Exception:
                        try:      # e.g. "2026-10-28 22:54:37" (UTC)
                            ts = dt.datetime.strptime(pub.strip()[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=dt.timezone.utc).timestamp()
                        except Exception:
                            ts = time.time()
                    new.append({"title": title, "link": link, "source": src, "ts": ts,
                                "syms": match_symbols(title, symbols), "tone": tone(title)})
                self.errors.pop(src, None)
            except Exception as e:
                self.errors[src] = str(e)[:120]
        self.items = sorted(new + self.items, key=lambda x: -x["ts"])[:300]
        self.last_fetch = time.time()
        return new


# 4.03: a word counts only where a word starts: "ban" was found in Bank, "rise" in Enterprises, "up" in Group, "cut" in
# executive, "miss" in commission, "rally" in generally. These would still begin another word (Bandhan, mission, surgery):
_FORMS = {"ban": "bans?|banned|banning", "cut": "cuts?|cutting", "miss": "miss(?:es|ed|ing)?", "surge": "surg(?:es?|ed|ing)",
          "wins": "wins", "bags": "bags", "gain": "gain(?:s|ed|ing|ers?)?", "drop": "drops?|dropped|dropping", "raid": "raid(?:s|ed)?",
          "up ": "up", "down ": "down"}


def _words(words) -> list:
    return [re.compile(r"(?<![a-z])(?:" + (_FORMS[w] + r")(?![a-z])" if w in _FORMS else re.escape(w) + ")")) for w in words]


_POS, _NEG = _words(POS), _words(NEG)


def tone(title: str) -> int:
    t = title.lower()
    p = sum(w.search(t) is not None for w in _POS)
    n = sum(w.search(t) is not None for w in _NEG)
    return (p > n) - (n > p)


def _word_in(w: str, title: str, low: str) -> bool:
    """4.01: a word with a capital letter must stand in the headline exactly so (SAIL, REC, LIC); others in any case."""
    if w != w.lower():
        return re.search(r"(?<![A-Za-z])" + re.escape(w) + r"(?![A-Za-z])", title) is not None
    return re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", low) is not None


def match_symbols(title: str, symbols: dict, most: int = 5) -> list:
    low = title.lower()
    out = []
    for sym, words in symbols.items():
        t, lo = title, low
        for w in words:                              # 4.01: "!State Bank of India" is not about Bank of India
            if w.startswith("!") and w[1:].lower() in lo:
                t = re.sub(re.escape(w[1:]), " ", t, flags=re.I)
                lo = t.lower()
        if any(w and not w.startswith("!") and _word_in(w, t, lo) for w in words):
            out.append(sym)
    return out[:most]


def _name_rules() -> dict:
    """rules/names.json: the companies whose words from the instrument file are wrong or missing (4.01)."""
    try:
        return json.loads((Path(__file__).resolve().parents[1] / "rules" / "names.json").read_text()).get("names") or {}
    except Exception:
        return {}


GENERIC = {"bharat", "state", "power", "national", "indian", "hindustan", "united", "general", "punjab", "union",
           "central", "finance", "motors", "steel", "capital", "energy", "infra", "global", "life", "tata", "bajaj",
           "adani", "mahindra", "reliance", "godrej", "aditya", "jindal", "oil", "bank", "housing", "torrent"}


def symbol_words(universe) -> dict:
    extra = {"NIFTY": ["nifty", "sensex", "market", "stock market", "dalal street"],
             "BANKNIFTY": ["bank nifty", "banking stocks", "psu banks", "rbi"],
             "FINNIFTY": ["fin nifty", "financial stocks"], "MIDCPNIFTY": ["midcap"]}
    out, fixed = {}, _name_rules()
    for sym, u in universe.underlyings.items():
        if sym not in extra and isinstance(fixed.get(sym), list) and fixed[sym]:
            out[sym] = [str(w) for w in fixed[sym]]
            continue
        if sym in extra:
            out[sym] = extra[sym]
            continue
        words = {sym.lower()}
        name = (u.name or "").lower()
        name = re.sub(r"\b(ltd|limited|india|industries|corporation|corp|co|company|of|the|and|&)\b\.?", " ", name)
        name = " ".join(name.split())
        if len(name) >= 4:
            words.add(name)
            first = name.split()[0]
            if len(first) >= 6 and first not in GENERIC:
                words.add(first)
        out[sym] = sorted(words)
    return out
