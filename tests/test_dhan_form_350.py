"""3.50: the Dhan PIN / TOTP form. Mandeep, 11 Dec 2026 05:42: "when i am saving it disappears" (Save redrew the card
and dropped the typed PIN and key without saving them; the error was a toast that vanished)."""
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
JS = (ROOT / "webapp" / "static" / "live.js").read_text()


def test_refusal_says_what_to_check_and_saves_nothing(monkeypatch):
    import webapp.server as S
    from lab import dhan_auto

    stored = []
    monkeypatch.setattr(S, "_lab_cfg", lambda: {"dhan_client_id": "1100000001"})
    monkeypatch.setattr(dhan_auto, "generate", lambda *a, **k: (_ for _ in ()).throw(dhan_auto.AuthRefused("Invalid TOTP")))
    monkeypatch.setattr(dhan_auto, "store", lambda *a, **k: stored.append(a))
    r = TestClient(S.app).post("/api/lab/dhan/auto", json={"pin": "123456", "secret": "GEZDGNBVGY3TQOJQ"})
    assert r.status_code == 400
    d = r.json()["detail"]
    assert "Invalid TOTP" in d and "Nothing was saved" in d
    assert "10-digit" in d and "new code" in d and "newest key" in d
    assert "123456" not in d and "GEZDGNBVGY3TQOJQ" not in d          # never echo the PIN or the key
    assert stored == []


def test_save_with_pin_typed_runs_the_check_on_both_pages():
    # System & logins: Save with a PIN / key typed goes through the same check as Turn on automatic login
    assert 'act("#sy-dsave", async () => { await saveDhan();' in JS
    assert 'if ($("#sy-pin").value.trim() || $("#sy-totp").value.trim()) { await dhanAuto($("#sy-auto")); return; }' in JS
    assert 'act("#sy-auto", async (b) => { await saveDhan(); await dhanAuto(b); });' in JS
    # Strategy desk: the same
    assert '$("#l-save").onclick = async () => { if (!(await save())) return; if (pinTyped()) { await dhanAuto($("#l-auto-on")); return; } pageDesk(); };' in JS


def test_message_stays_in_the_card_and_a_failure_keeps_what_was_typed():
    assert '<div id="sy-dmsg" class="small" style="flex-basis:100%"></div>' in JS
    assert '<p id="l-dmsg" class="small" style="margin:6px 0 0"></p>' in JS
    # on failure: message in the card, button back, no redraw (a redraw empties the PIN / key boxes)
    assert 'catch (e) { dmsg(e.message, true); b.disabled = false; b.textContent = label; }' in JS
    assert 'catch (err) { dmsg(err.message, true); btn.disabled = false; btn.textContent = "Turn on automatic login"; } };' in JS
    # the old path that redrew in `finally` (dropping the typed PIN / key on a refusal) is gone
    assert 'toast(`Automatic login on: token valid till ${(r.token && r.token.expires) || "tomorrow"}`); } finally { draw(); }' not in JS
    # the 15 s refresh still skips while a PIN / key / token is typed
    assert '["#sy-pin", "#sy-totp", "#sy-tok", "#sy-cid"]' in JS
