"""Keeps the generated parts of docs/SYSTEM.md exact (3.93).

docs/SYSTEM.md explains the whole app for a developer or another AI. Its appendices - every code module with its own
first docstring sentence, every rules file with its own `about`, every web route with its handler - are generated from
the code by this script, so they can never drift from it. The hand-written chapters above them are kept up to date by
whoever changes the system (CLAUDE.md asks for it in every change).

    python3 tools/system_doc.py           # rewrite the generated blocks in docs/SYSTEM.md
    python3 tools/system_doc.py --check   # exit 1 if they are out of date (tests/test_system_doc.py runs this)

Reads source files only (ast / json); imports nothing from the app, touches no data, no network."""
from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "SYSTEM.md"
FOLDERS = ("live", "lab", "radar", "webapp", "tools")
ROUTE_FILES = ("webapp/server.py", "webapp/live_api.py")


def short(text: str, cap: int = 240) -> str:
    """The first sentence (at least 40 characters), or the text cut at a word near `cap`."""
    d = " ".join(str(text).split()).replace("|", "/")
    m = re.match(r"(.{40,%d}?\.)(\s|$)" % cap, d)
    if m:
        return m.group(1)
    if len(d) <= cap:
        return d
    return d[:cap].rsplit(" ", 1)[0] + " ..."


def _doc_of(p: Path) -> str:
    try:
        return short(ast.get_docstring(ast.parse(p.read_text())) or "")
    except Exception:
        return ""


def modules_block() -> str:
    out = []
    for f in FOLDERS:
        out.append(f"#### `{f}/`\n\n| File | What it is (its own first sentence) |\n|---|---|")
        for p in sorted((ROOT / f).glob("*.py")):
            if p.name == "__init__.py" or p.name.endswith("_pb2.py"):
                continue
            out.append(f"| `{f}/{p.name}` | {_doc_of(p) or '-'} |")
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def rules_block() -> str:
    rows = ["| File | Valid from | What it controls (its own `about`, first sentence) |", "|---|---|---|"]
    for p in sorted((ROOT / "rules").glob("*.json")):
        try:
            d = json.loads(p.read_text())
        except Exception:
            rows.append(f"| `rules/{p.name}` | - | (not readable as JSON) |")
            continue
        if isinstance(d, dict):
            ab = d.get("about") or d.get("why") or d.get("_about") or ""
            if isinstance(ab, list):
                ab = " ".join(map(str, ab))
            vf = d.get("valid_from") or d.get("since") or "-"
            rows.append(f"| `rules/{p.name}` | {vf} | {short(ab) or '-'} |")
        else:
            rows.append(f"| `rules/{p.name}` | - | (a JSON {type(d).__name__}) |")
    for s in sorted(x for x in (ROOT / "rules").iterdir() if x.is_dir()):
        rows.append(f"| `rules/{s.name}/` | - | a folder of {sum(1 for _ in s.iterdir())} files |")
    return "\n".join(rows) + "\n"


def routes_block() -> str:
    rows = []
    for f in ROUTE_FILES:
        tree = ast.parse((ROOT / f).read_text())
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for dec in node.decorator_list:
                if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute) \
                        and dec.func.attr in ("get", "post", "put", "delete", "websocket") \
                        and dec.args and isinstance(dec.args[0], ast.Constant):
                    rows.append((dec.args[0].value, dec.func.attr.upper(), f.split("/")[-1], node.name,
                                 short(ast.get_docstring(node) or "", 160)))
    rows.sort()
    out = [f"{len(rows)} routes.\n", "| Method | Path | Handler | Note |", "|---|---|---|---|"]
    out += [f"| {m} | `{p}` | `{f}:{fn}` | {d or '-'} |" for p, m, f, fn, d in rows]
    return "\n".join(out) + "\n"


BLOCKS = {"modules": modules_block, "rules": rules_block, "routes": routes_block}


def render(text: str) -> str:
    for name, fn in BLOCKS.items():
        a, b = f"<!-- BEGIN generated:{name} -->", f"<!-- END generated:{name} -->"
        i, j = text.find(a), text.find(b)
        if i < 0 or j < i:
            raise SystemExit(f"docs/SYSTEM.md has no {a} ... {b} block")
        text = text[:i + len(a)] + "\n" + fn() + text[j:]
    return text


def main(argv: list) -> int:
    old = DOC.read_text()
    new = render(old)
    if "--check" in argv:
        if new != old:
            print("docs/SYSTEM.md's generated parts are out of date: run  python3 tools/system_doc.py")
            return 1
        print("docs/SYSTEM.md is up to date")
        return 0
    if new != old:
        DOC.write_text(new)
        print("docs/SYSTEM.md: generated parts rewritten")
    else:
        print("docs/SYSTEM.md: already up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
