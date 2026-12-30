"""3.52: the tests of the older paper accounts run with the accounts file as it was before 3.52 (the 45 accounts on,
the five new ones off): the gun and those bullets must keep working, because "on": true brings any of them back.
A test module that checks the real file sets REAL_BOOKS = True (tests/test_five_352.py, tests/test_no_clash.py).

3.57: the history window (lab/histwin.py) cuts research reads to the recorded days; tests built on older synthetic
history run with no cut, unless the module sets REAL_WINDOW = True (tests/test_window_357.py, tests/test_no_clash.py)."""
import copy
import os

import pytest

os.environ["STOCKWAY_NO_DAILY_FILES"] = "1"     # 4.07: a test's engine never downloads NSE's daily files (live/swing.py)


@pytest.fixture(autouse=True)
def _accounts_as_before_352(request, monkeypatch):
    if getattr(request.module, "REAL_BOOKS", False):
        yield
        return
    from live import books

    real = books.cfg
    memo = {}

    def cfg():
        c = real()
        if not c.get("five"):
            return c
        if memo.get("src") is not c:
            d = copy.deepcopy(c)
            # The historical registry predates the two-account policy and the F portfolio.
            d.pop("entry_only", None)
            d.pop("portfolio", None)
            five = set(d["five"]["ids"])
            for k, b in (d.get("books") or {}).items():
                if k in five:
                    b["on"] = False
                elif "3.52" in str(b.get("retired_by") or ""):
                    b["on"] = True
            memo.update(src=c, out=d)
        return memo["out"]

    monkeypatch.setattr(books, "cfg", cfg)
    yield


@pytest.fixture(autouse=True)
def _history_window_open(request, monkeypatch):
    if getattr(request.module, "REAL_WINDOW", False):
        yield
        return
    import datetime as _dt
    from lab import histwin
    monkeypatch.setattr(histwin, "since", lambda: _dt.date(2000, 1, 1))
    monkeypatch.setattr(histwin, "lab_min_days", lambda: 0)          # 3.58: the Lab's minimum, off for the older tests
    monkeypatch.setenv(histwin.TEST_OPEN, "1")                       # 3.58: also in Lab jobs run in a child process
    yield


@pytest.fixture(autouse=True)
def _vault_in_memory(monkeypatch):
    """3.75: tests never touch the real Keychain or a RADAR_* secret env var: each test gets an empty in-memory keyring
    (radar/vault.py). A test that needs a secret sets it with vault.set_secret."""
    from radar import vault
    for name in vault.NAMES:
        monkeypatch.delenv(vault.env_name(name), raising=False)
    monkeypatch.setattr(vault, "_backend", vault.MemoryKeyring())
    vault.forget_cached()
    yield
    vault.forget_cached()
