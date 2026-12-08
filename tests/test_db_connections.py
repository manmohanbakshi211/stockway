"""3.46: database access stays centralized in live/store.py.

The 3 Dec 2026 incident: live.db's shared WAL index broke while a second process read
it; the app stopped saving alerts and paper trades until restarted. Since then the rule
is one place opens the app's databases: live/store.py. Every other module routes through
store.db_ro (a read-only connection to live.db / bench.db / ...) or store.recording_ro
(read-only, for a day's recording that the Recorder writes in this process). The four
allowed read-write connects below all build brand-new files (a Recorder's day file, a
BenchStore's bench.db, the PathsDB's paths.db, backup.py's output copy) — never the
live engine's main database.

This test pins the full list. A new direct sqlite3.connect anywhere in live/ fails here,
so it gets reviewed and routed through store — it is not shipped silently.
"""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]

# (file, exact stripped line) of every permitted sqlite3.connect( call. Editing any of
# these lines to refactor them fails this test on purpose: come and review it.
ALLOWED = [
    # live/store.py — the central place (writer + per-thread readers + the two ro helpers)
    ("live/store.py", "self.db = sqlite3.connect(str(path), check_same_thread=False, timeout=30)"),
    ("live/store.py", "c = sqlite3.connect(str(self.path), check_same_thread=False, timeout=30)"),
    ("live/store.py", 'c = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)'),
    ("live/store.py", 'c = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30)'),
    # brand-new-file writers (constructors; none of them ever opens live.db)
    ("live/bench.py", "self.db = sqlite3.connect(str(self.path), check_same_thread=False, timeout=30)"),
    ("live/paths.py", "c = sqlite3.connect(str(p), timeout=30)"),
    ("live/record.py", "self.db = sqlite3.connect(str(self.path), check_same_thread=False)"),
    ("live/backup.py", "d = sqlite3.connect(str(tmp))"),
]


def _direct_connects():
    for f in sorted((ROOT / "live").glob("*.py")):
        for i, line in enumerate(f.read_text(errors="ignore").splitlines(), 1):
            if "sqlite3.connect(" in line:
                yield f"live/{f.name}", i, line.strip()


def test_every_direct_connection_is_reviewed():
    seen = {(n, line) for n, line in ALLOWED}
    unreviewed = [f"{n}:{i}: {line[:90]}" for n, i, line in _direct_connects() if (n, line) not in seen]
    assert not unreviewed, (
        "New direct sqlite3.connect in live/ — route it through live/store.py "
        "(db_ro for a database, recording_ro for a recording) and add the store call instead:\n"
        + "\n".join(unreviewed))


def test_ro_helpers_are_opened_read_only():
    """The shared helpers must stay read-only; that is the whole point of them."""
    store = (ROOT / "live" / "store.py").read_text()
    for helper in ("recording_ro", "db_ro"):
        start = store.index(f"def {helper}")
        rest = store[start:]
        try:
            body = rest[:rest.index("def ", 40)]      # up to the next top-level def
        except ValueError:
            body = rest                                 # it is the last function in the module
        assert "?mode=ro" in body and "uri=True" in body, \
            f"{helper} must open its connection read-only (?mode=ro)"
