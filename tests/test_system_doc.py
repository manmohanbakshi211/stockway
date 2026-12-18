"""3.93: docs/SYSTEM.md (the whole system for a developer or another AI) keeps its generated appendices exact: every
module, rules file and web route as the code has them (tools/system_doc.py). Offline, reads source files only."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_system_doc_generated_parts_are_current():
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "system_doc.py"), "--check"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr + "\nRun: python3 tools/system_doc.py"


def test_system_doc_covers_every_module_and_rules_file():
    doc = (ROOT / "docs" / "SYSTEM.md").read_text()
    for folder in ("live", "lab", "radar", "webapp", "tools"):
        for p in (ROOT / folder).glob("*.py"):
            if p.name == "__init__.py" or p.name.endswith("_pb2.py"):
                continue
            assert f"`{folder}/{p.name}`" in doc, f"{folder}/{p.name} missing from docs/SYSTEM.md"
    for p in (ROOT / "rules").glob("*.json"):
        assert f"`rules/{p.name}`" in doc, f"rules/{p.name} missing from docs/SYSTEM.md"


def test_system_doc_names_the_absolute_rules():
    doc = (ROOT / "docs" / "SYSTEM.md").read_text()
    for must in ("No real orders", "Never open the app's live SQLite files", "Keychain", "recorded days only",
                 "Add, don't replace"):
        assert must.lower() in doc.lower(), must
