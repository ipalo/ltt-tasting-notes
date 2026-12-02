#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sanity checks on dist/ after tools/build.py: placeholders filled, data parses, app script compiles.

Usage: python3 tools/check.py   (uses `node --check` for the script when Node is installed)
"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

DIST = Path(__file__).resolve().parent.parent / "dist"


def main():
    pages = sorted(DIST.glob("[0-9][0-9][0-9][0-9]/index.html"))
    if not pages:
        raise SystemExit("check: no dist/<year>/index.html, run tools/build.py first")
    node = shutil.which("node")
    errors = []
    for page in pages:
        year = page.parent.name
        text = page.read_text(encoding="utf-8")
        for f in [page, page.parent / "sw.js", page.parent / "manifest.webmanifest"]:
            left = set(re.findall(r"__[A-Z]+__", f.read_text(encoding="utf-8")))
            if left:
                errors.append(f"{year}/{f.name}: unfilled placeholders {sorted(left)}")
        json.loads((page.parent / "manifest.webmanifest").read_text(encoding="utf-8"))
        m = re.search(r'<script type="application/json" id="data">(.*?)</script>', text, re.S)
        data = json.loads(m.group(1))
        if str(data["edition"]["year"]) != year:
            errors.append(f"{year}: edition year mismatch")
        if not data["producers"] or not data["wines"]:
            errors.append(f"{year}: no producers or wines")
        if node:
            script = re.findall(r"<script>(.*?)</script>", text, re.S)[-1]
            with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as t:
                t.write(script)
            r = subprocess.run([node, "--check", t.name], capture_output=True, text=True)
            Path(t.name).unlink()
            if r.returncode:
                errors.append(f"{year}: script syntax error\n{r.stderr}")
        print(f"{year}: {len(data['producers'])} producers, {len(data['wines'])} wines" + ("" if node else " (node not found: script not checked)"))
    if errors:
        print("\n".join(errors), file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
