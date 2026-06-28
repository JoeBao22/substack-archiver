# -*- coding: utf-8 -*-
"""
Fetch a publication's official Recommendations (other publications the author cross-promotes
in the sidebar) -> data/<publication>/recommendations.json

Substack endpoint:
  GET /api/v1/recommendations/from/{publication_id}?limit=100
  No login required; returns the list of other publications this one "recommends"
  (name / subdomain / custom domain / author handle / blurb).
publication_id is taken from the publication_id field of the first archive post (no extra lookup needed).

== Command line ==
  python lib/pull_recommendations.py platformer
  python lib/pull_recommendations.py platformer 123456   # you can also pass the pub id manually
"""
import sys, json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import substack_client as sc

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
OUT_BASE = ROOT / "data"


def get_pub_id(target: str, cookie: str) -> int:
    """Get publication_id from the first archive post."""
    posts = sc.archive(target, cookie, limit=1)
    if not posts:
        raise RuntimeError("archive is empty, cannot get publication_id")
    pid = posts[0].get("publication_id")
    if not pid:
        raise RuntimeError("no publication_id in the post metadata")
    return pid


def fetch_recommendations(host: str, pid: int, cookie: str = "") -> list:
    """Fetch the publications this pub recommends, normalized into compact records.

    Gotcha: when a login cookie is sent, the endpoint filters results by login state
    (it only returns the ones you have NOT subscribed to). To get the full public list
    you must fetch *without* a cookie. That's why we force cookie="" and ignore the
    passed-in value here."""
    raw = sc.api_get(host, f"/api/v1/recommendations/from/{pid}", "")
    out = []
    for r in raw if isinstance(raw, list) else []:
        rp = r.get("recommendedPublication") or {}
        au = rp.get("author") or {}
        sub = rp.get("subdomain") or ""
        # Prefer <subdomain>.substack.com (our scraper can consume it directly); fall back to the custom domain
        url = f"https://{sub}.substack.com" if sub else (
            f"https://{rp.get('custom_domain')}" if rp.get("custom_domain") else "")
        out.append({
            "name": rp.get("name") or "",
            "subdomain": sub,
            "custom_domain": rp.get("custom_domain") or "",
            "handle": au.get("handle") or "",
            "author": au.get("name") or "",
            "hero_text": rp.get("hero_text") or "",
            "blurb": r.get("description") or "",          # author-written recommendation note (often empty)
            "logo_url": rp.get("logo_url") or "",
            "url": url,
            "created_at": (r.get("created_at") or "")[:10],
        })
    return out


def pull(target: str, pid: int = None):
    host = sc.resolve_host(target)
    cookie = sc.load_cookie(host)
    if pid is None:
        pid = get_pub_id(target, cookie)
    print(f"{host}  publication_id={pid}")
    recs = fetch_recommendations(host, pid, cookie)
    name = host.replace(".substack.com", "")
    outdir = OUT_BASE / sc.safe_name(name)
    outdir.mkdir(parents=True, exist_ok=True)
    outf = outdir / "recommendations.json"
    outf.write_text(json.dumps(
        {"publication_id": pid, "host": host, "recommendations": recs},
        ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"=== {len(recs)} official recommendations -> {outf} ===")
    for r in recs:
        print(f"  - {r['name']}  ({r['subdomain'] or r['custom_domain']})  {r['hero_text'][:50]}")
    return recs


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__); sys.exit()
    pid = int(sys.argv[2]) if len(sys.argv) > 2 else None
    pull(sys.argv[1], pid)
