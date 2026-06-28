# -*- coding: utf-8 -*-
"""
Substack article scraper -- reusable fetching tool (works for any publication).

This is the "pull layer": it only discovers/downloads articles and saves each one
as raw HTML. Free articles can be fetched directly; paywalled (paid) articles need
your login cookie (see == Authentication == below).

== Library usage ==
    from substack_client import archive, fetch_post, pull_publication
    posts = archive("platformer")              # list all article metadata for a publication
    p = fetch_post("platformer", "some-slug")  # fetch a single post (includes body_html)
    pull_publication("platformer")             # pull a whole publication -> data/platformer/*.html

== Command line ==
    python lib/substack_client.py list platformer            # only list articles (no download)
    python lib/substack_client.py pull platformer            # pull one or more publications
    python lib/substack_client.py pull https://www.example.com   # custom domains work too
    python lib/substack_client.py test platformer <slug>     # debug: fetch one post and show its length

Publication forms:
    platformer              -> platformer.substack.com (subdomain shorthand)
    https://www.example.com -> a full custom-domain site

== Authentication (required for paid articles) ==
  Free articles need no login. Paywalled articles need your post-login cookie
  (key field: substack.sid), stored per target host in .substack_cookies.json
  (see set_cookie.py).

  Manual copy (most reliable): log in to the publication in your browser -> F12 ->
    Network -> Ctrl+R to refresh -> click the top `document` request -> in Request
    Headers right-click the `cookie:` value -> Copy value -> then:
        Get-Clipboard | python lib/set_cookie.py <publication-host>.substack.com

  Cookies expire; when a paid post falls back to preview (marked CHECK in index.csv),
  just re-fetch it.
  Note: a manually copied substack.sid is a .substack.com domain cookie, so every
    publication you have access to can share the same one -- no need to re-grab it per
    publication (storage is still per host, and load_cookie falls back to the most recent one).

== Output ==
  data/<publication>/<date>_<slug>.html   raw HTML per post (title / subtitle / body_html)
  data/<publication>/index.csv            summary (id,date,slug,title,audience,body_chars,status)
"""
import sys, time, json, random, gzip, zlib, re
from pathlib import Path
from datetime import datetime
import http.client

# Windows consoles default to GBK; printing non-GBK characters (e.g. ö) crashes ->
# force UTF-8 with replacement on errors.
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
COOKIE_FILE = ROOT / "lib" / ".substack_cookie"          # fallback (most recent / manual)
COOKIE_JSON = ROOT / "lib" / ".substack_cookies.json"    # {host: cookie} stored per domain
OUT_BASE = ROOT / "data"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
PAGE = 12  # items per page for the archive endpoint (Substack default is 12)

_ILLEGAL = re.compile(r'[\\/:*?"<>|\r\n\t]+')


# ---------------------------------------------------------------- auth / transport
def load_cookie(host: str = None) -> str:
    """Load the login cookie. Prefer an exact per-host match from .substack_cookies.json
    (each publication subdomain may have a different session!), otherwise fall back to
    .substack_cookie. If neither exists, return an empty string (free articles only)."""
    if host and COOKIE_JSON.exists():
        try:
            store = json.loads(COOKIE_JSON.read_text(encoding="utf-8"))
            if store.get(host):
                return store[host]
        except Exception:
            pass
    if COOKIE_FILE.exists():
        c = COOKIE_FILE.read_text(encoding="utf-8").strip()
        if c:
            return c
    print("  (no cookie: only free articles can be fetched; paywalled articles need a login cookie)")
    return ""


def resolve_host(target: str) -> str:
    """'platformer' -> platformer.substack.com; 'https://x.com/..' -> x.com."""
    t = target.strip()
    if "://" in t:
        t = t.split("://", 1)[1]
    t = t.split("/")[0].strip("/")
    if "." not in t:
        t = f"{t}.substack.com"
    return t


def api_get(host: str, path: str, cookie: str = "") -> dict:
    """GET a /api/v1/... path and return the parsed JSON (auto-decodes gzip/deflate)."""
    headers = [
        ("Host", host), ("Connection", "keep-alive"),
        ("User-Agent", UA),
        ("Accept", "application/json, text/plain, */*"),
        ("Accept-Encoding", "gzip, deflate"),
        ("Accept-Language", "en-US,en;q=0.9"),
        ("Referer", f"https://{host}/"),
    ]
    if cookie:
        headers.append(("Cookie", cookie))
    conn = http.client.HTTPSConnection(host, 443, timeout=30)
    try:
        conn.putrequest("GET", path, skip_host=True, skip_accept_encoding=True)
        for k, v in headers:
            conn.putheader(k, v)
        conn.endheaders()
        resp = conn.getresponse()
        data = resp.read()
        status = resp.status
        enc = (resp.getheader("Content-Encoding") or "").lower()
    finally:
        conn.close()
    if enc == "gzip":
        data = gzip.decompress(data)
    elif enc == "deflate":
        try:
            data = zlib.decompress(data)
        except zlib.error:
            data = zlib.decompress(data, -zlib.MAX_WBITS)
    text = data.decode("utf-8", "replace")
    if status != 200:
        raise RuntimeError(f"HTTP {status}: {text[:200]}")
    return json.loads(text)


# ---------------------------------------------------------------- discovery
def archive(target: str, cookie: str = None, limit: int = None) -> list:
    """Page through the archive endpoint to collect all article metadata (new->old).
    limit caps the number of items (for debugging)."""
    host = resolve_host(target)
    if cookie is None:
        cookie = load_cookie(host)
    out, offset, seen = [], 0, set()
    while True:
        path = f"/api/v1/archive?sort=new&search=&offset={offset}&limit={PAGE}"
        batch = api_get(host, path, cookie)
        if not isinstance(batch, list) or not batch:
            break
        # Dedup: for some publications an out-of-range offset "wraps around" and returns
        # duplicates -> stop once a batch has no new ids (prevents an infinite loop).
        new = [p for p in batch if p.get("id") not in seen]
        for p in new:
            seen.add(p.get("id"))
        if not new:
            break
        out.extend(new)
        offset += len(batch)
        if limit and len(out) >= limit:
            out = out[:limit]
            break
        if len(batch) < PAGE:
            break
        _polite_sleep()
    return out


def fetch_post(target: str, slug: str, cookie: str = None) -> dict:
    """Fetch a single post's full data (includes body_html). Paid posts need a valid
    cookie to return the full body."""
    host = resolve_host(target)
    if cookie is None:
        cookie = load_cookie(host)
    obj = api_get(host, f"/api/v1/posts/{slug}", cookie)
    # Some responses are {post:{...}}, others are the post object directly.
    return obj.get("post", obj) if isinstance(obj, dict) else obj


# ---------------------------------------------------------------- batch pull
def safe_name(s: str) -> str:
    return _ILLEGAL.sub("_", s or "").strip().strip(".")[:80]


def _polite_sleep():
    s = random.uniform(1.5, 4.0)  # mimic paging, avoid rate limiting
    time.sleep(s)


_AUD = {"everyone": "free", "only_paid": "paid", "founding": "founding", "only_free": "subscriber"}


def _build_html(post: dict) -> str:
    """Wrap a post's body_html into a standalone, directly-openable raw HTML document."""
    title = post.get("title") or ""
    subtitle = post.get("subtitle") or ""
    body = post.get("body_html") or ""
    url = post.get("canonical_url") or ""
    date = post.get("post_date") or ""
    author = ", ".join(b.get("name", "") for b in (post.get("publishedBylines") or [])
                       if isinstance(b, dict)) or ""
    head = (
        "<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
        f"<title>{title}</title>\n"
        f"<meta name=\"author\" content=\"{author}\">\n"
        f"<meta name=\"date\" content=\"{date}\">\n"
        f"<link rel=\"canonical\" href=\"{url}\">\n"
        "</head>\n<body>\n"
        f"<h1>{title}</h1>\n"
    )
    if subtitle:
        head += f"<p class=\"subtitle\"><em>{subtitle}</em></p>\n"
    head += f"<p class=\"meta\">{author} · {date} · <a href=\"{url}\">{url}</a></p>\n<hr>\n"
    return head + body + "\n</body>\n</html>\n"


def process_post(target: str, meta: dict, cookie: str, outdir: Path, label: str = "") -> tuple:
    """Process one post: fetch body + detect paywall/restack + write HTML. Returns a
    summary row (id,date,slug,title,audience,body_chars,status). Shared by
    pull_publication and the incremental updater."""
    slug = meta.get("slug") or ""
    pid = meta.get("id")
    title = meta.get("title") or ""
    aud = _AUD.get(meta.get("audience"), meta.get("audience") or "")
    date = (meta.get("post_date") or "")[:10]
    if not slug:
        print(f"{label}(no slug, skipped) {title}")
        return (pid, date, slug, title, aud, 0, "no_slug")
    if meta.get("type") == "restack":
        print(f"{label}reshare (restack), body lives in the original publication, skipped: {title[:40]}")
        return (pid, date, slug, title, aud, 0, "RESTACK(reshare)")
    try:
        post = fetch_post(target, slug, cookie)
    except Exception as e:
        print(f"{label}{slug}  error: {e}")
        return (pid, date, slug, title, aud, 0, "ERR")
    body = post.get("body_html") or ""
    # Paywall detection: wordcount is the "full" word count; an actual body far smaller
    # than it = a truncated preview.
    wc = post.get("wordcount") or 0
    body_words = len(re.findall(r"\w+", re.sub(r"<[^>]+>", " ", body)))
    paid = meta.get("audience") in ("only_paid", "founding")
    if not body:
        status = "EMPTY(no-body)"
    elif paid and wc and body_words < 0.6 * wc:
        status = "BLOCKED(paywalled/preview-only)"
    elif paid and not wc and len(body) < 1500:
        status = "CHECK(maybe-locked/preview-only)"
    else:
        status = "ok"
    fn = outdir / f"{date}_{safe_name(slug)}.html"
    fn.write_text(_build_html(post), encoding="utf-8")
    print(f"{label}{date} [{aud}] {title[:50]}  {len(body)} chars {status}")
    return (pid, date, slug, title, aud, len(body), status)


def write_index_csv(outdir: Path, summary: list):
    """Write the summary rows to index.csv (new->old already sorted by the caller)."""
    with open(Path(outdir) / "index.csv", "w", encoding="utf-8-sig") as f:
        f.write("id,date,slug,title,audience,body_chars,status\n")
        for pid, date, slug, title, aud, n, st in summary:
            t = (title or "").replace('"', "'")
            f.write(f'{pid},{date},{slug},"{t}",{aud},{n},{st}\n')


def pull_publication(target: str, cookie: str = None, outdir: Path = None,
                     limit: int = None) -> list:
    """Discover and download all articles of a publication -> raw HTML. Returns the
    summary list."""
    host = resolve_host(target)
    if cookie is None:
        cookie = load_cookie(host)
    name = host.replace(".substack.com", "")
    outdir = Path(outdir) if outdir else (OUT_BASE / safe_name(name))
    outdir.mkdir(parents=True, exist_ok=True)

    posts = archive(target, cookie, limit=limit)
    print(f"\n=== {host} found {len(posts)} articles -> {outdir} ===")
    summary = []
    for idx, meta in enumerate(posts, 1):
        summary.append(process_post(target, meta, cookie, outdir, f"[{idx}/{len(posts)}] "))
        if idx < len(posts):
            _polite_sleep()
    write_index_csv(outdir, summary)
    ok = sum(1 for s in summary if s[6] == "ok")
    print(f"=== {host} done {ok}/{len(posts)} (index: {outdir / 'index.csv'}) ===")
    return summary


# ---------------------------------------------------------------- CLI
def _cli():
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__); return
    cmd = args[0]
    if cmd == "list":
        if len(args) < 2:
            sys.exit("list needs a publication: e.g. platformer")
        posts = archive(args[1])
        print(f"{resolve_host(args[1])}: {len(posts)} articles")
        for p in posts:
            aud = _AUD.get(p.get("audience"), p.get("audience") or "")
            print(f"  {(p.get('post_date') or '')[:10]} [{aud}] {p.get('slug')}  {p.get('title')}")
    elif cmd == "test":
        if len(args) < 3:
            sys.exit("test needs: <publication> <slug>")
        p = fetch_post(args[1], args[2])
        body = p.get("body_html") or ""
        print(f"{args[2]}: title={p.get('title')!r} audience={p.get('audience')} "
              f"body={len(body)} chars")
        print(f"  body start: {body[:200]!r}")
    elif cmd == "pull":
        if len(args) < 2:
            sys.exit("pull needs a publication: e.g. platformer (multiple allowed)")
        for target in args[1:]:
            pull_publication(target)   # each publication loads its own cookie by host
    else:
        for target in args:
            pull_publication(target)


if __name__ == "__main__":
    _cli()
