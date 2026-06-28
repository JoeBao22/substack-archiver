# -*- coding: utf-8 -*-
"""
Incremental update -- only fetch "new articles" and "new Notes", skip what was already scraped.

For each already-scraped publication under data/ (or the ones given on the command line):
  1. Detect the publication host from the canonical link in existing article HTML (handles
     custom domains); fall back to <dir>.substack.com if it can't be read.
  2. Read the article ids already in index.csv as the "known set".
  3. Page through archive (new->old) and stop at the first known id -- only download articles
     newer than last time.
  4. Download each new article + localize it (download images / rewrite / strip clutter), merge
     into index.csv (re-sorted by date), and rebuild the single-publication index page.
  5. Notes work the same way: read existing ids from notes/notes.json, page the reader feed until
     a known id, merge in new notes, and rewrite the page.
  6. At the end, refresh the master index data/index.html.

Polite sleeps to avoid rate limiting; paywall detection / restack handling match the full scrape
(reuses substack_client.process_post).

== Command line ==
  python lib/update.py                       # update every publication under data/
  python lib/update.py platformer stratechery   # only update the given publications (by dir name)
  python lib/update.py --no-notes            # skip Notes, only update articles
  python lib/update.py --no-master           # don't refresh the master homepage
"""
import sys, csv, json, html, re, urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import substack_client as s
import substack_notes as nt
import localize_assets as loc
import build_index
import build_master_index

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

_CANON = re.compile(r'<link\b[^>]*canonical[^>]*>', re.I)
_HREF = re.compile(r'href="https?://([^/"]+)', re.I)


# ---------------------------------------------------------------- detection / reading
def detect_host(pubdir: Path) -> str:
    """Read the publication host from the canonical link in existing article HTML (supports
    custom domains)."""
    for f in sorted(pubdir.glob("[0-9]*.html")):
        try:
            txt = f.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        m = _CANON.search(txt)
        if m:
            h = _HREF.search(m.group(0))
            if h:
                return h.group(1)
    return f"{pubdir.name}.substack.com"


def read_index_rows(csvf: Path) -> list:
    """Read index.csv -> list of summary tuples (same shape as process_post returns)."""
    rows = []
    if not csvf.exists():
        return rows
    for r in csv.DictReader(open(csvf, encoding="utf-8-sig")):
        try:
            n = int(r.get("body_chars") or 0)
        except ValueError:
            n = 0
        rows.append((r.get("id"), r.get("date"), r.get("slug"), r.get("title"),
                     r.get("audience"), n, r.get("status")))
    return rows


# ---------------------------------------------------------------- incremental discovery
def archive_until_known(host: str, cookie: str, known_ids: set) -> list:
    """Page through archive (new->old), collecting articles outside the known set; stop at the
    first known id (avoids a full re-scrape)."""
    out, offset, seen = [], 0, set()
    while True:
        path = f"/api/v1/archive?sort=new&search=&offset={offset}&limit={s.PAGE}"
        batch = s.api_get(host, path, cookie)
        if not isinstance(batch, list) or not batch:
            break
        hit_known = False
        added = 0
        for p in batch:
            pid = str(p.get("id"))
            if pid in seen:          # archive wrap-around duplicate
                continue
            seen.add(pid)
            if pid in known_ids:     # saw one scraped last time -> everything after is older, stop
                hit_known = True
                continue
            out.append(p); added += 1
        if hit_known or added == 0:  # hit a known id / whole batch already seen (wrap-around)
            break
        offset += len(batch)
        if len(batch) < s.PAGE:
            break
        s._polite_sleep()
    return out


def fetch_notes_until_known(uid: int, known_ids: set) -> list:
    """Page through the reader feed (new->old), stopping at the first known note id. Returns the
    raw items for new notes."""
    out, seen = [], set()
    cursor = None
    while True:
        path = f"/api/v1/reader/feed/profile/{uid}?types%5B%5D=note&limit=20"
        if cursor:
            path += "&cursor=" + urllib.parse.quote(str(cursor))
        data = s.api_get("substack.com", path)
        items = data.get("items") or []
        hit_known = False
        added = 0
        for it in items:
            if (it.get("context") or {}).get("type") != "note":
                continue
            cid = (it.get("comment") or {}).get("id")
            if cid in seen:
                continue
            seen.add(cid)
            if cid in known_ids:
                hit_known = True
                continue
            out.append(it); added += 1
        cursor = data.get("nextCursor")
        if not items or hit_known or added == 0 or not cursor:
            break
        s._polite_sleep()
    return out


# ---------------------------------------------------------------- single-publication update
def update_articles(pubdir: Path) -> int:
    host = detect_host(pubdir)
    cookie = s.load_cookie(host)
    csvf = pubdir / "index.csv"
    existing = read_index_rows(csvf)
    known = {str(r[0]) for r in existing if r[0]}
    print(f"\n=== Articles {pubdir.name} (host={host}, {len(known)} existing) ===")
    try:
        new_posts = archive_until_known(host, cookie, known)
    except Exception as e:
        print(f"  archive failed: {e}")
        return 0
    if not new_posts:
        print("  No new articles.")
        return 0
    print(f"  Found {len(new_posts)} new articles, starting download…")
    new_rows = []
    for idx, meta in enumerate(new_posts, 1):
        row = s.process_post(host, meta, cookie, pubdir, f"  [{idx}/{len(new_posts)}] ")
        new_rows.append(row)
        # Localize this post right away (download images / rewrite / strip clutter)
        date, slug = row[1], row[2]
        if slug:
            f = pubdir / f"{date}_{s.safe_name(slug)}.html"
            if f.exists():
                try:
                    loc.process_dir(f)
                except Exception as e:
                    print(f"      localization failed: {e}")
        if idx < len(new_posts):
            s._polite_sleep()
    # Merge (new overrides old), re-sort by date, rewrite index.csv
    merged = {str(r[0]): r for r in existing}
    for r in new_rows:
        merged[str(r[0])] = r
    rows = sorted(merged.values(), key=lambda r: (r[1] or ""), reverse=True)
    s.write_index_csv(pubdir, rows)
    ok = sum(1 for r in new_rows if r[6] == "ok")
    print(f"  Added {len(new_rows)} articles ({ok} full text); index.csv updated.")
    build_index.build(str(pubdir))
    return len(new_rows)


def update_notes(pubdir: Path) -> int:
    notesdir = pubdir / "notes"
    jf = notesdir / "notes.json"
    known_notes = []
    if jf.exists():
        try:
            known_notes = json.loads(jf.read_text(encoding="utf-8"))
        except Exception:
            known_notes = []
    known_ids = {n.get("id") for n in known_notes}
    print(f"=== Notes {pubdir.name} ({len(known_ids)} existing) ===")
    try:
        uid, disp, handle = nt.resolve_user_id(detect_host(pubdir))
    except SystemExit as e:
        print(f"  failed to resolve author: {e}")
        return 0
    try:
        raw = fetch_notes_until_known(uid, known_ids)
    except Exception as e:
        print(f"  fetch failed: {e}")
        return 0
    if not raw:
        print("  No new Notes.")
        return 0
    fresh = [nt._simplify(it) for it in raw]
    merged = {n["id"]: n for n in known_notes}
    for n in fresh:
        merged[n["id"]] = n
    notes = sorted(merged.values(), key=lambda x: x.get("date") or "", reverse=True)
    notesdir.mkdir(parents=True, exist_ok=True)
    jf.write_text(json.dumps(notes, ensure_ascii=False, indent=1), encoding="utf-8")
    # Make sure the parent has substack.css for ../substack.css references
    css_dst = pubdir / "substack.css"
    if nt.CSS_SRC.exists() and not css_dst.exists():
        css_dst.write_text(nt.CSS_SRC.read_text(encoding="utf-8"), encoding="utf-8")
    body = "\n".join(nt._render_note(n) for n in notes)
    (notesdir / "index.html").write_text(
        nt.PAGE.format(name=html.escape(disp), n=len(notes), notes=body), encoding="utf-8")
    print(f"  Added {len(fresh)} Notes (total {len(notes)}); notes page rewritten.")
    return len(fresh)


# ---------------------------------------------------------------- CLI
def _is_pub(d: Path) -> bool:
    return d.is_dir() and (d / "index.csv").exists()


def main():
    args = sys.argv[1:]
    do_notes = "--no-notes" not in args
    do_master = "--no-master" not in args
    names = [a for a in args if not a.startswith("--")]
    if names:
        pubs = [DATA / n for n in names]
        for p in pubs:
            if not _is_pub(p):
                sys.exit(f"{p} is not a scraped publication (missing index.csv)")
    else:
        pubs = [d for d in sorted(DATA.iterdir()) if _is_pub(d)]
    if not pubs:
        sys.exit(f"no scraped publications under {DATA}")

    print(f"Incrementally updating {len(pubs)} publications" + ("" if do_notes else " (skipping Notes)"))
    tot_a = tot_n = 0
    for pub in pubs:
        tot_a += update_articles(pub)
        if do_notes:
            tot_n += update_notes(pub)
    print(f"\n=== All done: {tot_a} new articles, {tot_n} new Notes ===")
    if do_master and tot_a:
        build_master_index.build(DATA)


if __name__ == "__main__":
    main()
