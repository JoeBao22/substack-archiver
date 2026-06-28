# Substack Archiver

Archive any Substack publication for **offline reading** — articles (free **and**
paywalled), images, and Notes — saved as plain, self-contained HTML you can open in
any browser. Comes with a searchable index page per publication and a master index
across everything you've archived, plus an **incremental update** mode that only
fetches what's new.

- **No scraping framework, no headless browser.** Pure Python standard library over
  `http.client`, with one small dependency (`beautifulsoup4`) used only to localize
  images and tidy up the HTML.
- **Cross-platform.** Works on Windows, macOS, and Linux.
- **Polite by default.** Randomized sleeps between requests; paginates the public
  archive API the same way the website does.

> ⚠️ **For personal, offline archival of content you're entitled to read.** Use it on
> your own subscriptions / free posts and respect each publication's terms and
> copyright. Paywalled full text requires *your own* login cookie (see below); without
> it you only get the free preview.

---

## Requirements

- Python 3.8+
- `pip install -r requirements.txt` (just `beautifulsoup4`)

## Quick start

```bash
pip install -r requirements.txt

# 1) List a publication's articles (no download)
python lib/substack_client.py list platformer

# 2) Pull the whole publication -> data/platformer/*.html
python lib/substack_client.py pull platformer
#    custom domain works too:
python lib/substack_client.py pull https://www.example.com

# 3) Localize: download images, rewrite <img> src, strip UI chrome, inject CSS
python lib/localize_assets.py data/platformer

# 4) Build a browsable index for that publication -> data/platformer/index.html
python lib/build_index.py data/platformer

# 5) Build the master index across all publications -> data/index.html
python lib/build_master_index.py

# 6) (optional) Scrape an author's Notes -> data/platformer/notes/index.html
python lib/substack_notes.py platformer
```

Use the **same name** for steps 2 and 6 (here `platformer`) and the Notes land in the
same `data/platformer/` folder, so the publication's index page shows a 📝 Notes link.

Then open `data/index.html` (everything you've archived) or
`data/<publication>/index.html` (one publication) and read any post offline.

A publication is named by its subdomain (`platformer` → `platformer.substack.com`) or
by a full URL for custom domains (`https://www.example.com`). To find someone's
publication from their handle:
`GET https://substack.com/api/v1/user/<handle>/public_profile` →
`primaryPublication.subdomain`.

---

## Incremental updates

`lib/update.py` re-fetches **only what's newer than last time** — it never re-downloads
what you already have:

- **Articles** — reads the existing post ids from `index.csv`, walks the archive
  newest-first, and **stops at the first id it already has**. New posts are downloaded,
  localized, merged into `index.csv` (re-sorted by date), and the per-publication index
  is rebuilt.
- **Notes** — reads known note ids from `notes/notes.json`, walks the feed until a known
  id, and prepends anything new.
- The master index is refreshed at the end.
- The publication host is auto-detected from an existing article's `canonical` link, so
  **custom domains keep working** (e.g. a folder named `honest-broker` whose host is
  `www.honest-broker.com`).

```bash
python lib/update.py                     # update every publication under data/
python lib/update.py platformer stratechery   # only these
python lib/update.py --no-notes          # articles only
python lib/update.py --no-master         # don't rebuild the master index
```

Run it on a cron/Task Scheduler job to keep a living archive.

---

## Paywalled posts: login cookie

Free posts need no auth. Paywalled posts return only a preview unless you send **your
own** login cookie (the key one is `substack.sid`). Copying it from your browser is the
most reliable way:

1. Log into the publication in your browser → open DevTools (F12) → **Network** tab →
   reload (Ctrl/Cmd-R).
2. Click the top `document` request → **Request Headers** → right-click the `cookie:`
   value → **Copy value**.
3. Store it (host = the publication's domain):
   ```bash
   python lib/set_cookie.py platformer.substack.com "<paste the full cookie string>"
   ```
   Or pipe from your clipboard — macOS: `pbpaste | python lib/set_cookie.py platformer.substack.com`,
   Linux: `xclip -o | python lib/set_cookie.py ...`, Windows PowerShell:
   `Get-Clipboard | python lib/set_cookie.py ...`.

**One cookie usually unlocks everything you subscribe to.** The copied `substack.sid` is
a `.substack.com`-domain cookie, so the publications you subscribe to generally unlock
with the same one — no need to re-grab per publication. It's stored per host in
`lib/.substack_cookies.json` with a fallback in `lib/.substack_cookie` (both gitignored).

Cookies expire. When a paywalled post shows up as `CHECK(...)` or `BLOCKED(...)` in
`index.csv`, grab a fresh cookie and re-pull.

See [docs/COOKIE.md](docs/COOKIE.md) for the detailed walkthrough and why automated
cookie grabbing isn't included.

---

## Output layout

```
lib/
  substack_client.py      core pull layer (list / pull / test)
  update.py               incremental update (new articles + new Notes only)
  localize_assets.py      download images, rewrite src, strip chrome, inject CSS
  build_index.py          per-publication index.html (search / filter / sort + Recommends + Notes link)
  build_master_index.py   master data/index.html (publication cards + cross-publication search)
  substack_notes.py       scrape an author's Notes -> data/<name>/notes/
  pull_recommendations.py fetch a publication's official Recommendations
  set_cookie.py           store a login cookie (per host)
  substack.css            reading-view stylesheet (copied into each publication folder)
  .substack_cookies.json  {host: cookie}  ← your login, never committed
data/
  index.html                    master index (all publications + cross-publication search)
  <publication>/<date>_<slug>.html   one raw HTML file per post
  <publication>/index.html      browsable per-publication index
  <publication>/index.csv       summary (id,date,slug,title,audience,body_chars,status)
  <publication>/images/         localized images (originals, hash-named, de-duplicated)
  <publication>/notes/          the author's Notes (notes.json + index.html)
```

The `status` column in `index.csv`:

| status | meaning |
|---|---|
| `ok` | complete full text |
| `BLOCKED(paywalled/preview-only)` | paid post, not unlocked (no/invalid cookie) — preview only |
| `CHECK(maybe-locked/preview-only)` | heuristic flag when word count is unknown (often podcasts) |
| `RESTACK(reshare)` | author reshared another publication's post; no body here |
| `EMPTY(no-body)` / `ERR` | no body / fetch error |

> **Paywall detection:** compare the post's `wordcount` metadata (full-article word
> count) against the words actually present in the body; a ratio below 0.6 means the
> response was truncated → `BLOCKED`.

---

## API endpoints used

- `GET /api/v1/archive?sort=new&offset=N&limit=12` — paginated post metadata (stop on an
  empty/short page).
- `GET /api/v1/posts/{slug}` — a single post incl. `body_html`; returns full paywalled
  text when a valid subscriber cookie is sent.
- `GET https://substack.com/api/v1/user/<handle>/public_profile` — resolve a handle to a
  publication / user id.
- `GET /api/v1/reader/feed/profile/<uid>?types[]=note` — Notes, cursor-paginated via
  `nextCursor`.

## Notes & gotchas

- **One cookie spans subdomains.** A `substack.sid` copied from DevTools unlocks every
  publication you subscribe to; you don't need one per publication.
- Detect the presence of a session by the cookie **key** `substack.sid=`, not a
  substring — other cookie values can contain that text.
- Some publications' archive endpoint **wraps around** past the end (repeating results,
  and may shrink `limit`); the client de-duplicates by id and stops when a page brings
  nothing new.
- Archive entries with `type=restack` are reshares of other publications — there's no
  body to fetch here (the slug 404s), so they're marked `RESTACK(reshare)` and skipped.
- On Windows, the console is GBK by default and printing non-GBK characters can crash;
  every CLI reconfigures stdout to UTF-8 (`errors=replace`).
- Incremental host detection reads the `<link rel="canonical">` of an existing article.
  BeautifulSoup may reorder tag attributes, so the matcher doesn't assume `rel`/`href`
  order; if nothing is found it falls back to `<folder>.substack.com`.

## License

[AGPL-3.0](LICENSE) (GNU Affero General Public License v3.0).

In plain terms: **personal / internal local use is unrestricted**; but if you **distribute it, or run it (including a modified version) as a network service for others** — commercial or not — you **must release your modifications under the AGPL too**. This closes the "take it closed-source into a commercial product / SaaS" loophole and keeps improvements flowing back.
