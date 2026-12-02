#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build the tasting notebook for every edition (or the ones given) into dist/.

Usage:
    python3 tools/build.py            # all editions found in <year>/edition.json
    python3 tools/build.py 2026 2027  # only these

Output:
    dist/<year>/   index.html, sw.js, manifest.webmanifest, icons  (one installable app per edition)
    dist/index.html  landing page that redirects to the latest edition
    dist/sw.js       retires the service worker of the old single-edition layout (files at the root)

Standard library only. Set REPO_URL (or run inside GitHub Actions) to show a source-code link in the app.
"""
import base64
import html
import json
import os
import re
import struct
import sys
import time
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"
DIST = ROOT / "dist"
COLORS = {"bianco", "rosso", "rosato", "orange"}
STYLES = {"fermo", "frizzante", "spumante", "metodo_classico", "ancestrale", "pet_nat",
          "rifermentato_in_bottiglia", "macerato", "passito", "dolce", "fortificato"}


def fail(msg):
    raise SystemExit(f"build: {msg}")


def editions():
    return sorted(int(p.name) for p in ROOT.iterdir() if re.fullmatch(r"\d{4}", p.name) and (p / "edition.json").is_file())


def load_edition(year):
    folder = ROOT / str(year)
    ed = json.loads((folder / "edition.json").read_text(encoding="utf-8"))
    if ed.get("year") != year:
        fail(f"{year}/edition.json: year is {ed.get('year')!r}, expected {year}")
    if not re.fullmatch(r"[a-z][a-z0-9]{1,15}", ed.get("storage_prefix", "")):
        fail(f"{year}/edition.json: storage_prefix must be short lowercase letters/digits (e.g. ltt{year % 100})")
    data_file = folder / "data.json"
    if not data_file.is_file():
        fail(f"{year}/data.json missing: run python3 tools/scrape.py {year}")
    return ed, json.loads(data_file.read_text(encoding="utf-8"))


def slim(ed, data):
    """Validate, apply manual overrides and convert to the compact keys the app reads."""
    ov = ed.get("overrides", {})
    cats = set(ed["source"].get("categories") or [])
    producers, keep, seen = [], set(), set()
    for p in data["producers"]:
        if p["id"] in seen:
            fail(f"duplicate producer id {p['id']}")
        seen.add(p["id"])
        if cats and p.get("category") not in cats:
            continue
        p = {**p, **ov.get("producers", {}).get(p["id"], {})}
        keep.add(p["id"])
        producers.append({"id": p["id"], "n": p["name"], "r": p.get("region", ""), "l": p.get("location", ""),
                          "u": p.get("url", ""), "c": p.get("details", []), "k": p.get("catalog", [])})
    wines, seen = [], set()
    for w in data["wines"]:
        if w["id"] in seen:
            fail(f"duplicate wine id {w['id']}")
        seen.add(w["id"])
        if w["producer"] not in keep:
            continue
        w = {**w, **ov.get("wines", {}).get(w["id"], {})}
        bad = set(w.get("colors", [])) - COLORS | set(w.get("styles", [])) - STYLES
        if bad:
            fail(f"wine {w['id']}: unknown colour/style {sorted(bad)}")
        wines.append({"id": w["id"], "p": w["producer"], "n": w["name"], "y": w.get("vintage", ""),
                      "g": w.get("grapes", ""), "co": w.get("colors", []), "st": w.get("styles", []),
                      "pr": w.get("price"), "praw": w.get("price_raw", ""), "b": w.get("bottle", ""),
                      "c": w.get("details", []), "cat": bool(w.get("catalog_only"))})
    repo = os.environ.get("REPO_URL") or (
        f"{os.environ['GITHUB_SERVER_URL']}/{os.environ['GITHUB_REPOSITORY']}" if os.environ.get("GITHUB_REPOSITORY") else "")
    src = ed["source"]
    return {
        "edition": {"year": ed["year"], "name": ed["name"], "short": ed["short_name"], "prefix": ed["storage_prefix"],
                    "site": src.get("site", ""), "license": src.get("license", ""), "licenseUrl": src.get("license_url", ""),
                    "repo": repo},
        "event": ed.get("event", {}),
        "producers": producers,
        "wines": wines,
    }


ICON_COLORS = ((33, 36, 42), (233, 197, 113), (169, 179, 155))


def fonts():
    """@font-face rules with the app/fonts/*.woff2 files inlined: offline-safe, no third-party requests."""
    rules = []
    for f in sorted((APP / "fonts").glob("*.woff2")):
        style = "italic" if "Italic" in f.stem else "normal"
        weight = 700 if "Bold" in f.stem else 400
        b64 = base64.b64encode(f.read_bytes()).decode()
        rules.append(f"@font-face{{font-family:\"Old Standard TT\";font-style:{style};font-weight:{weight};font-display:swap;"
                     f"src:url(data:font/woff2;base64,{b64}) format(\"woff2\")}}")
    return "\n".join(rules)


def png(size, path):
    """Tiny dependency-free PNG: charcoal rounded square with an ochre bunch of grapes and a sage leaf."""
    bg, fg, leaf = ICON_COLORS
    s = size
    r_corner = s * 0.22
    grapes = [(0.5, 0.40), (0.38, 0.40), (0.62, 0.40), (0.44, 0.53), (0.56, 0.53), (0.5, 0.66)]
    gr = 0.075 * s
    rows = []
    for y in range(s):
        row = bytearray([0])
        for x in range(s):
            cx = min(max(x, r_corner), s - 1 - r_corner)
            cy = min(max(y, r_corner), s - 1 - r_corner)
            if (x - cx) ** 2 + (y - cy) ** 2 > r_corner ** 2:
                row += bytes((0, 0, 0, 0))
                continue
            col = bg
            if any((x - gx * s) ** 2 + (y - gy * s) ** 2 <= gr ** 2 for gx, gy in grapes):
                col = fg
            elif abs(x - 0.5 * s) < 0.018 * s and 0.2 * s < y < 0.33 * s:
                col = leaf
            elif (x - 0.6 * s) ** 2 / (0.09 * s) ** 2 + (y - 0.25 * s) ** 2 / (0.045 * s) ** 2 <= 1:
                col = leaf
            row += bytes((*col, 255))
        rows.append(bytes(row))
    raw = zlib.compress(b"".join(rows), 9)

    def chunk(tag, body):
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF)

    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", s, s, 8, 6, 0, 0, 0))
                     + chunk(b"IDAT", raw) + chunk(b"IEND", b""))


def icons(out):
    # colours in the cache path, so a palette change regenerates the icons
    cache = ROOT / ".cache" / "icons" / "-".join("%02x%02x%02x" % c for c in ICON_COLORS)
    cache.mkdir(parents=True, exist_ok=True)
    for size in (180, 192, 512):
        c = cache / f"icon-{size}.png"
        if not c.exists():
            png(size, c)
        (out / c.name).write_bytes(c.read_bytes())


def build(year, version):
    ed, data = load_edition(year)
    d = slim(ed, data)
    out = DIST / str(year)
    out.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(d, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    sub = {"__PREFIX__": ed["storage_prefix"], "__BUILD__": version,
           "__SHORT__": html.escape(ed["short_name"]), "__NAME__": html.escape(ed["name"])}
    page = (APP / "index.template.html").read_text(encoding="utf-8").replace("/*__FONTS__*/", fonts()).replace("__DATA__", payload)
    for k, v in sub.items():
        page = page.replace(k, v)
    (out / "index.html").write_text(page, encoding="utf-8")
    sw = (APP / "sw.js").read_text(encoding="utf-8").replace("__PREFIX__", ed["storage_prefix"]).replace("__BUILD__", version)
    (out / "sw.js").write_text(sw, encoding="utf-8")
    man = (APP / "manifest.template.webmanifest").read_text(encoding="utf-8")
    for k in ("__NAME__", "__SHORT__"):
        man = man.replace(k, json.dumps(ed["name" if k == "__NAME__" else "short_name"], ensure_ascii=False)[1:-1])
    (out / "manifest.webmanifest").write_text(man, encoding="utf-8")
    icons(out)
    print(f"build {version} · {year}: {len(d['producers'])} producers, {len(d['wines'])} wines -> dist/{year}/")
    return ed


ROOT_SW = """// The notebook used to live at the site root. Each edition now has its own folder and
// service worker; this one only unregisters the old root worker. Notes are untouched
// (localStorage is shared by the whole origin).
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.registration.unregister()));
"""


def landing(eds):
    latest = max(eds, key=lambda e: e["year"])
    links = "".join(f'<li><a href="{e["year"]}/">{html.escape(e["name"])}</a></li>' for e in sorted(eds, key=lambda e: -e["year"]))
    (DIST / "index.html").write_text(f"""<!doctype html>
<html lang="it"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Taccuino di degustazione</title>
<meta http-equiv="refresh" content="0; url={latest['year']}/">
<style>:root{{color-scheme:light dark}}body{{font:16px/1.5 system-ui,sans-serif;margin:0 auto;max-width:560px;padding:24px 16px;background:Canvas;color:CanvasText}}</style>
</head><body><h1>Taccuino di degustazione</h1><p>Apro <a href="{latest['year']}/">{html.escape(latest['name'])}</a>…</p><ul>{links}</ul>
<script>if('serviceWorker' in navigator)navigator.serviceWorker.getRegistration('./').then(r=>{{if(r&&r.scope===new URL('./',location).href)r.unregister()}}).catch(()=>{{}});location.replace('{latest['year']}/'+location.hash)</script>
</body></html>
""", encoding="utf-8")
    (DIST / "sw.js").write_text(ROOT_SW, encoding="utf-8")


def main(argv):
    found = editions()
    if not found:
        fail("no <year>/edition.json found")
    years = [int(a) for a in argv] or found
    missing = set(years) - set(found)
    if missing:
        fail(f"unknown edition(s): {sorted(missing)}; available: {found}")
    version = time.strftime("%Y%m%d%H%M%S", time.gmtime())
    eds = [build(y, version) for y in years]
    if not argv:
        landing(eds)


if __name__ == "__main__":
    main(sys.argv[1:])
