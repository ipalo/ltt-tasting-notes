#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Scrape producers and wines of one edition from the official La Terra Trema website.

Usage:
    python3 tools/scrape.py 2027              # writes 2027/data.json
    python3 tools/scrape.py 2027 --dry-run    # only print what would change
    python3 tools/scrape.py 2027 --refresh    # ignore the local page cache (.cache/pages/)

Before running, create <year>/edition.json (copy the previous year and change year, name,
short_name, storage_prefix, event and source.index_url).

What it does:
  * reads the edition index page (source.index_url): <h2> category, <h4> region,
    "<a><strong>Name</strong></a>, Place" entries (several per paragraph, split on <br>);
  * for producers in source.categories, reads their sheet: "Label: <strong>value</strong>" pairs,
    one "IL VINO" block per wine;
  * keeps only a whitelist of farming and winemaking fields. Contact details and people's names
    (address, phone, e-mail, owner, oenologist...) are never stored;
  * keeps IDs stable: if <year>/data.json exists, producers are matched by URL (or name) and wines
    by name and vintage, so users' notes stay attached. New entries get new IDs, IDs are never reused.

Colour and style are guessed only from explicit words ("rosso", "frizzante", "metodo classico"...)
in the wine name, its catalogue line and the producer's description. Fix mistakes in
edition.json -> overrides.wines, not in data.json, so they survive the next scrape.

Be gentle with the site: pages are cached locally and fetched at most one per --delay seconds.
"""
import argparse
import hashlib
import html
import json
import re
import sys
import time
import unicodedata
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / ".cache" / "pages"
UA = "ltt-taccuino-scraper/1.0 (open-source tasting notebook; one request per second, cached)"

# fields copied from the sheets; anything else (people, contacts) is ignored on purpose
PRODUCER_FIELDS = ["Tipo di coltivazione", "Superficie coltivata a vigneto", "Altitudine", "Eventuali società di certificazione"]
WINE_FIELDS = ["Suolo", "Vinificatori in", "Macerazione", "Utilizzo di lieviti selezionati", "Filtraggi", "Chiarifiche",
               "Affinamento in *", "Titolo alcolometrico", "Anidride solforosa totale", "Numero di bottiglie prodotte",
               "Il mio vino è"]
COLOR_WORDS = [("bianco", r"\bbianc[oa]\b"), ("rosso", r"\bross[oa]\b"), ("rosato", r"\brosat[oa]\b|\bcerasuolo\b"),
               ("orange", r"\borange\b")]
STYLE_WORDS = [("frizzante", r"\bfrizzant[ei]\b"), ("spumante", r"\bspumant[ei]\b"), ("metodo_classico", r"\bmetodo classico\b"),
               ("ancestrale", r"\bancestral[ei]\b"), ("pet_nat", r"\bpet[ -]?nat\b"),
               ("rifermentato_in_bottiglia", r"\brifermentat[oa] in bottiglia\b"), ("macerato", r"\bmacerat[oa]\b"),
               ("passito", r"\bpassit[oa]\b")]


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def clean(s):
    return re.sub(r"\s+", " ", html.unescape(s or "").replace("\xa0", " ")).strip()


# ---------- fetching ----------
class Fetcher:
    def __init__(self, delay, refresh):
        self.delay, self.refresh, self.last = delay, refresh, 0.0
        CACHE.mkdir(parents=True, exist_ok=True)

    def get(self, url):
        f = CACHE / (hashlib.sha1(url.encode()).hexdigest()[:16] + ".html")
        if f.exists() and not self.refresh:
            return f.read_text(encoding="utf-8")
        wait = self.last + self.delay - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "it"})
        with urllib.request.urlopen(req, timeout=30) as r:
            text = r.read().decode("utf-8", "replace")
        self.last = time.monotonic()
        f.write_text(text, encoding="utf-8")
        return text


# ---------- HTML -> token stream ----------
class Tokens(HTMLParser):
    """Emits ('h', level, text), ('text', text), ('val', text), ('a', href, text) in document order."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.buf, self.mode, self.level, self.href, self.skip = [], [], "text", 0, None, 0
        self.val_href = None  # link seen inside <strong> (both <a><strong> and <strong><a> occur)

    def flush(self):
        t = "".join(self.buf)
        self.buf = []
        if self.mode == "h":
            self.out.append(("h", self.level, clean(t)))
        elif self.mode == "val":
            if t.strip():
                self.out.append(("val", t))
        elif t.strip():
            self.out.append(("text", t))

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        elif re.fullmatch(r"h[1-6]", tag):
            self.flush(); self.mode, self.level = "h", int(tag[1])
        elif tag in ("strong", "b") and self.mode == "text":
            self.flush(); self.mode, self.val_href = "val", self.href
        elif tag == "br":
            self.buf.append("\n")
        elif tag == "p":
            self.flush(); self.out.append(("p",))
        elif tag == "a":
            self.href = dict(attrs).get("href")
            if self.mode == "val" and not self.val_href:
                self.val_href = self.href

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        elif re.fullmatch(r"h[1-6]", tag) and self.mode == "h":
            self.flush(); self.mode = "text"
        elif tag in ("strong", "b") and self.mode == "val":
            href = self.href or self.val_href
            if href and "".join(self.buf).strip():
                self.out.append(("a", href, clean("".join(self.buf)))); self.buf = []
            self.flush(); self.mode = "text"
        elif tag == "a":
            self.href = None
        elif tag == "p":
            self.flush(); self.out.append(("p",))

    def handle_data(self, data):
        if not self.skip:
            self.buf.append(data)


def tokens(fragment):
    t = Tokens()
    t.feed(fragment)
    t.close()
    t.flush()
    return t.out


# ---------- index page ----------
def parse_index(page):
    start = page.find('id="produttori"')
    if start < 0:
        raise SystemExit('index: section id="produttori" not found; has the page layout changed?')
    ends = [i for i in (page.find(f'id="{x}"', start) for x in ("programma", "cucina", "informazioni")) if i > 0]
    frag = page[start:min(ends) if ends else None]
    out, cat, region, cur = [], "", "", None
    for tok in tokens(frag):
        if tok[0] == "h" and tok[1] == 2:
            cat = tok[2]
        elif tok[0] == "h" and tok[1] == 4:
            region = tok[2]
        elif tok[0] == "a":
            cur = {"name": tok[2], "url": tok[1], "category": cat, "region": region, "location": ""}
            out.append(cur)
        elif tok[0] == "val" and cat and region:  # producer without a link: bold name only
            cur = {"name": clean(tok[1]), "url": "", "category": cat, "region": region, "location": ""}
            out.append(cur)
        elif tok[0] == "text" and cur is not None:
            line = tok[1].split("\n")[0]  # text after the name, up to the next <br>
            loc = clean(line).lstrip(",").strip()
            if loc and not cur["location"]:
                cur["location"] = loc
            if "\n" in tok[1]:
                cur = None
        elif tok[0] in ("p", "h"):
            cur = None
    return [p for p in out if p["name"] and p["category"] and p["region"]]


# ---------- producer sheet ----------
def pairs(page):
    """[(section, label, value)] from the sheet body. Sections: producer, or wine name."""
    start = page.find('class="entry"')
    if start < 0:
        return []
    ends = [i for i in (page.find(x, start) for x in ("Comments are closed", 'id="sidebar"', "<footer")) if i > 0]
    toks = tokens(page[start:min(ends) if ends else None])
    out, section, label, in_wine, want_name = [], "producer", None, False, False
    for tok in toks:
        if tok[0] == "h":
            if tok[1] == 6 and norm(tok[2]) == "il vino":
                in_wine, want_name, label = True, True, None
            elif tok[1] == 2 and want_name and tok[2]:
                section, want_name, label = tok[2], False, None
            continue
        if tok[0] == "text":
            lines = [clean(x) for x in tok[1].split("\n")]
            lines = [x for x in lines if x]
            if lines:
                last = lines[-1]
                label = last[:-1].strip() if last.endswith(":") else None
        elif tok[0] in ("val", "a") and label:
            value = tok[1] if tok[0] == "val" else tok[2]
            vals = [clean(v) for v in value.split("\n") if clean(v)]
            if vals:
                out.append((section, label, vals))
        elif tok[0] == "p":
            label = None
    return out


def field_ok(label, wanted):
    return any(label == w or (w.endswith("*") and label.startswith(w[:-1])) for w in wanted)


def price(raw):
    m = re.fullmatch(r"(?:€\s*)?(\d{1,4}(?:[.,]\d{1,2})?)\s*(?:€|euro|eur)?", raw.strip(), re.I)
    if m and re.search(r"€|euro|eur", raw, re.I):
        return float(m.group(1).replace(",", "."))
    return None


def guess(words, text):
    t = " " + norm(text) + " "
    return [k for k, rx in words if re.search(rx, t)]


def guess_color(*texts):
    """First text (name, then catalogue line, then description) naming exactly one colour wins;
    two colours in the same text (e.g. "Malvasia Bianca" in a red's notes) means unknown."""
    for t in texts:
        found = guess(COLOR_WORDS, t)
        if found:
            return found if len(found) == 1 else []
    return []


def parse_producer(page):
    details, catalog, wines, cur = [], [], [], None
    for section, label, vals in pairs(page):
        if section == "producer":
            if label == "Vini prodotti":
                catalog += vals
            elif field_ok(label, PRODUCER_FIELDS):
                details.append(f"{label}: {' '.join(vals)}")
            continue
        if cur is None or cur["name"] != section:
            cur = {"name": section, "vintage": "", "grapes": "", "bottle": "", "price_raw": "", "details": [], "desc": ""}
            wines.append(cur)
        v = " ".join(vals)
        if label == "Annata":
            cur["vintage"] = v
        elif label == "Vitigno/i":
            cur["grapes"] = v
        elif label == "Tipologia bottiglia":
            cur["bottle"] = v
        elif label.startswith("Prezzo"):
            cur["price_raw"] = v
        if label == "Il mio vino è":
            cur["desc"] = v
        if field_ok(label, WINE_FIELDS):
            cur["details"].append(f"{label}: {v}")
    return details, catalog, wines


def catalog_line(catalog, name):
    n = norm(name)
    return next((c for c in catalog if norm(c.split("(")[0]) == n), "")


# ---------- main ----------
def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("year", type=int)
    ap.add_argument("--dry-run", action="store_true", help="print the changes, write nothing")
    ap.add_argument("--refresh", action="store_true", help="re-download pages even if cached")
    ap.add_argument("--delay", type=float, default=1.0, help="seconds between requests (default 1)")
    ap.add_argument("--out", type=Path, help="write somewhere else instead of <year>/data.json")
    a = ap.parse_args()

    folder = ROOT / str(a.year)
    ed_file = folder / "edition.json"
    if not ed_file.is_file():
        raise SystemExit(f"{ed_file} missing: copy the previous edition.json and update it first")
    ed = json.loads(ed_file.read_text(encoding="utf-8"))
    out_file = a.out or folder / "data.json"
    old = json.loads((folder / "data.json").read_text(encoding="utf-8")) if (folder / "data.json").is_file() else {"producers": [], "wines": []}
    cats = set(ed["source"].get("categories") or [])
    skip = ed["source"].get("exclude_products")  # regex on product names, e.g. vermouth, grape juice

    fetch = Fetcher(a.delay, a.refresh)
    index = parse_index(fetch.get(ed["source"]["index_url"]))
    listed = [p for p in index if not cats or p["category"] in cats]
    print(f"index: {len(index)} entries, {len(listed)} in {sorted(cats) or 'all categories'}", file=sys.stderr)

    # stable IDs
    by_url = {p["url"]: p["id"] for p in old["producers"] if p.get("url")}
    by_name = {norm(p["name"]): p["id"] for p in old["producers"]}
    old_by_p = {}
    for w in old["wines"]:
        old_by_p.setdefault(w["producer"], []).append(w)
    nums = lambda ids, pre: max([int(i[len(pre):]) for i in ids if re.fullmatch(pre + r"\d+", i)] or [0])
    next_p, next_w = nums(by_name.values(), "p"), nums([w["id"] for w in old["wines"]], "w")
    used_w = set()

    def match_wine(pid, name, vintage):
        """Previous ID for this wine: same name and vintage, then same name, then one name
        containing the other with the same vintage ("DOC Rosato" ~ "DOC Rosato “Luisa”")."""
        n = norm(name)
        free = [w for w in old_by_p.get(pid, []) if w["id"] not in used_w]
        for ok in (lambda w: norm(w["name"]) == n and w.get("vintage", "") == vintage,
                   lambda w: norm(w["name"]) == n,
                   lambda w: vintage and w.get("vintage", "") == vintage and n and norm(w["name"])
                   and (norm(w["name"]) in n or n in norm(w["name"]))):
            hit = next((w for w in free if ok(w)), None)
            if hit:
                return hit["id"]
        return None

    producers, wines, warnings = [], [], []
    for i, e in enumerate(listed, 1):
        pid = by_url.get(e["url"]) or by_name.get(norm(e["name"]))
        if not pid:
            next_p += 1; pid = f"p{next_p:03d}"
        details, catalog, sheet = [], [], []
        if e["url"]:
            try:
                details, catalog, sheet = parse_producer(fetch.get(e["url"]))
            except Exception as ex:  # keep last known wines rather than dropping them
                warnings.append(f"{e['name']}: {ex}; kept previous data")
                prev = next((p for p in old["producers"] if p["id"] == pid), None)
                if prev:
                    details, catalog = prev.get("details", []), prev.get("catalog", [])
                wines += [w for w in old["wines"] if w["producer"] == pid]
                used_w.update(w["id"] for w in old["wines"] if w["producer"] == pid)
                sheet = None
        if sheet is not None and not sheet and catalog:  # no technical sheets: list the catalogue
            sheet = [{"name": clean(c.split("(")[0]), "vintage": "", "grapes": clean((re.search(r"\(([^)]*)\)", c) or [None, ""])[1]),
                      "bottle": "", "price_raw": "", "details": [], "desc": "", "catalog_only": True} for c in catalog]
        for w in sheet or []:
            if skip and re.search(skip, w["name"]):
                continue
            wid = match_wine(pid, w["name"], w["vintage"])
            if not wid:
                next_w += 1; wid = f"w{next_w:04d}"
            used_w.add(wid)
            cline = catalog_line(catalog, w["name"])
            text = " ".join([w["name"], cline, w["desc"]])
            wines.append({"id": wid, "producer": pid, "name": w["name"], "vintage": w["vintage"], "grapes": w["grapes"],
                          "colors": guess_color(w["name"], cline, w["desc"]), "styles": guess(STYLE_WORDS, text),
                          "price": price(w["price_raw"]), "price_raw": w["price_raw"], "bottle": w["bottle"],
                          "details": w["details"], "catalog_only": bool(w.get("catalog_only"))})
        producers.append({"id": pid, "name": e["name"], "category": e["category"], "region": e["region"],
                          "location": e["location"], "url": e["url"], "details": details, "catalog": catalog})
        print(f"\r{i}/{len(listed)} {e['name'][:40]:40}", end="", file=sys.stderr)
    print(file=sys.stderr)

    old_p_ids, new_p_ids = {p["id"] for p in old["producers"]}, {p["id"] for p in producers}
    old_w_ids, new_w_ids = {w["id"] for w in old["wines"]}, {w["id"] for w in wines}
    print(f"producers: {len(producers)} (+{len(new_p_ids - old_p_ids)} new, -{len(old_p_ids - new_p_ids)} gone)")
    print(f"wines:     {len(wines)} (+{len(new_w_ids - old_w_ids)} new, -{len(old_w_ids - new_w_ids)} gone)")
    print(f"prices:    {sum(w['price'] is not None for w in wines)} numeric in EUR")
    for w in warnings:
        print("warning:", w)
    if a.dry_run:
        return
    data = {"$comment": f"Base producer and wine data for {ed['name']}. Source: {ed['source'].get('site', '')}, "
                        f"{ed['source'].get('license', '')}. Generated by tools/scrape.py: fix values in edition.json -> overrides. "
                        "IDs are stable keys for users' notes: never renumber them.",
            "retrieved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "producers": producers, "wines": wines}
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {out_file.relative_to(ROOT) if out_file.is_relative_to(ROOT) else out_file}")


if __name__ == "__main__":
    main()
