# LTT Taccuino · tasting notebook for La Terra Trema

A mobile-first, offline-capable tasting notebook for the wine producers at
[La Terra Trema](https://www.laterratrema.org/), the natural-wine fair in Milan.
It is one static HTML page per edition. There is no server and no database, and notes stay on the phone.

- Producers and wines from the official sheets, searchable and filterable by region, colour and type
- Tasting notes (sight, nose, palate, finish) with quick chips, stars, aging (*affinamento*)
- Purchases: Forse → Prenotato → Pagato → Ritirato, with totals, amount still to pay, bottles still to collect and a budget
- Sharing with friends by link (notes are compressed into the URL after `#`, so the host never sees them)
- Backup/restore as JSON, CSV export, light/dark theme, installable on the Home Screen

The interface is in Italian.

## Layout

```
app/                    the app (single template, service worker, manifest, fonts), shared by all editions
tools/build.py          builds every edition into dist/
tools/scrape.py         scrapes producers and wines of one edition from laterratrema.org
tools/check.py          sanity checks on dist/ (also run in CI)
2026/edition.json       edition settings: name, dates, storage prefix, source URL, manual overrides
2026/data.json          base producer and wine data (CC BY-NC-SA, see DATA-LICENSE.md)
.github/workflows/      build on every push/PR, FTP deploy from main
```

## Build and run locally

Requires Python 3.10+ (standard library only). Node is optional and only used by `check.py`.

```sh
python3 tools/build.py          # all editions -> dist/
python3 tools/check.py
cd dist && python3 -m http.server 8765    # open http://localhost:8765
```

`dist/` contains `index.html` (redirects to the latest edition), `sw.js`, and one folder per year,
each with its own installable app.

## A new edition

1. Copy the previous folder's `edition.json` into a new `<year>/` folder and update `year`, `name`,
   `short_name`, `storage_prefix` (e.g. `ltt27`: notes, caches and share links are kept apart per
   year), `event` and `source.index_url`. Empty `overrides`.
2. Scrape:
   ```sh
   python3 tools/scrape.py 2027 --dry-run   # what would be written
   python3 tools/scrape.py 2027             # writes 2027/data.json
   ```
3. Review `data.json`. Fix wrong values in `edition.json → overrides` (e.g.
   `"wines": {"w0042": {"colors": ["rosato"]}}`), so they survive the next scrape.
4. Commit and push to `main`. CI builds and deploys. The landing page now opens the new year, and
   older years stay at `/<year>/`.

### About the scraper

- It reads the edition index (category → region → producer) and each producer sheet
  ("Label: **value**" pairs, one "IL VINO" block per wine).
- It keeps a whitelist of farming and winemaking fields only. Addresses, phone numbers, e-mails and
  people's names are discarded.
- **IDs are stable.** Re-running it matches producers by URL and wines by name and vintage, so
  users' notes stay attached. Never renumber IDs in a published edition, because notes are stored
  by ID on the phones. Once a fair has started, prefer `overrides` to re-scraping.
- Colour and style are best-effort guesses from explicit words, so check them.
- It is gentle: pages are cached in `.cache/pages/` and fetched at most one per second (`--delay`).
  The site layout can change from year to year. If the scraper finds nothing, update the parsing in
  `tools/scrape.py`.

The 2026 data is a snapshot from 4 Nov 2026, taken before the fair. It is kept as is, so notes
made at the fair keep matching.

## Deploy (GitHub Actions → FTP)

`.github/workflows/deploy.yml` builds on every push and pull request. On `main` it uploads `dist/`
with [FTP-Deploy-Action](https://github.com/SamKirkland/FTP-Deploy-Action), which only sends
changed files.

Under Settings → Secrets and variables → Actions:

| Kind | Name | Example |
|---|---|---|
| secret | `FTP_SERVER` | `ftp.example.com` |
| secret | `FTP_USERNAME` | |
| secret | `FTP_PASSWORD` | |
| variable | `FTP_SERVER_DIR` | `./public_html/ltt/` (must end with `/`, default `./`) |
| variable | `FTP_PROTOCOL` | `ftps` (default). Use plain `ftp` only if the host offers nothing else: it sends the password unencrypted |
| variable | `FTP_PORT` | `21` |

The site must be served over **HTTPS**, because the offline service worker needs it. The job runs in
the `production` environment, where you can add required reviewers.

**Coming from the old single-folder layout** (files at the site root): the app now lives at
`/<year>/`. Notes are not lost, because browser storage belongs to the whole site, not to the folder.
The new root `index.html` redirects there (keeping share links), and the root `sw.js` retires the
old service worker. Home Screen installs keep working through the redirect. Reinstalling from
`/<year>/` gives the cleanest result.

## Data and privacy

- Notes live in the browser's `localStorage` (`<prefix>.taccuino.v1`), on that device only. Back
  them up from the ⋯ menu.
- Share links carry your notes, prices and purchases. Anyone with the link can read them.
- No analytics, no third-party requests.

## Licence

Copyright (C) 2026 The LTT Taccuino contributors.

**Code** (`app/`, `tools/`, `.github/`): [GNU Affero General Public License v3.0 or later](LICENSE)
(`AGPL-3.0-or-later`). You can use, change and redistribute it, as long as your changes stay under the same
licence. If you host a modified version, you must offer its users the corresponding source code. The app's
⋯ page links to the source when `REPO_URL` is set at build time (CI sets it automatically).

**Producer and wine data** (`<year>/data.json`): CC BY-NC-SA 3.0 IT from laterratrema.org, see
[DATA-LICENSE.md](DATA-LICENSE.md). It is not covered by the AGPL, and its non-commercial terms also apply to
the built pages in `dist/`, which embed it. This project is not affiliated with La Terra Trema.

Font: [Old Standard TT](https://github.com/google/fonts/tree/main/ofl/oldstandardtt) by The Old Standard
Project Authors, SIL Open Font License 1.1 ([app/fonts/OFL.txt](app/fonts/OFL.txt)). It is inlined in the page
at build time, so the app makes no third-party requests.

The look (serif titles, ochre pills, terracotta and charcoal) is inspired by the fair's website. The
project does not use La Terra Trema's logo or other marks.
