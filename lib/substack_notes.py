# -*- coding: utf-8 -*-
"""
Scrape all of a user's Substack Notes (short posts, like tweets) -> local JSON + readable HTML page.

Notes belong to a "user" rather than a "publication". Given a handle or a publication subdomain,
this resolves the user_id automatically, then walks the reader feed endpoint with a cursor to fetch
every note, saving them to data/<name>/notes/.

== Endpoints ==
  GET substack.com/api/v1/user/<handle>/public_profile        -> get user id
  GET substack.com/api/v1/reader/feed/profile/<uid>?types[]=note&limit=20&cursor=<nextCursor>
      Cursor pagination (nextCursor); note content lives in item.comment (body/date/reaction_count/restacks/attachments).

== Command line ==
  python lib/substack_notes.py platformer              # -> data/platformer/notes/
  python lib/substack_notes.py platformer --name foo   # force the output folder name

By default the output folder matches the name `pull` derives from the same target
(the subdomain), so running `pull platformer` and then `substack_notes.py platformer`
puts the Notes under data/platformer/ and the publication's index.html shows a Notes
link. Pass --name to override (e.g. to group several publications by one author).

Output:
  data/<name>/notes/notes.json   all notes as simplified raw records
  data/<name>/notes/index.html   readable note stream (date/body/likes/restacks/attachments), reuses substack.css
"""
import sys, json, html, time, urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import substack_client as s  # reuse api_get / resolve_host / _polite_sleep / UA

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
CSS_SRC = ROOT / "lib" / "substack.css"


def resolve_user_id(target: str):
    """handle or publication subdomain -> (user_id, display name, handle)."""
    name = target.strip().strip("/").split("/")[-1].lstrip("@")
    # Try it as a handle first
    try:
        prof = s.api_get("substack.com", f"/api/v1/user/{name}/public_profile")
        if prof.get("id"):
            return prof["id"], prof.get("name") or name, prof.get("handle") or name
    except Exception:
        pass
    # Fall back: treat it as a publication, take the author from the first post
    host = s.resolve_host(target)
    batch = s.api_get(host, "/api/v1/archive?sort=new&offset=0&limit=1")
    if batch:
        by = (batch[0].get("publishedBylines") or [{}])[0]
        if by.get("id"):
            return by["id"], by.get("name") or name, by.get("handle") or name
    sys.exit(f"Could not resolve user_id: {target} (try giving an @handle)")


def fetch_notes(uid: int, max_notes: int = None) -> list:
    """Walk the cursor pagination to fetch all notes (raw items)."""
    out, seen, cursor = [], set(), None
    while True:
        path = f"/api/v1/reader/feed/profile/{uid}?types%5B%5D=note&limit=20"
        if cursor:
            path += "&cursor=" + urllib.parse.quote(str(cursor))
        data = s.api_get("substack.com", path)
        items = data.get("items") or []
        new = [it for it in items
               if (it.get("comment") or {}).get("id") not in seen
               and (it.get("context") or {}).get("type") == "note"]
        for it in new:
            seen.add((it.get("comment") or {}).get("id"))
        out.extend(new)
        cursor = data.get("nextCursor")
        print(f"  +{len(new)} (total {len(out)})")
        if not items or not new or not cursor:
            break
        if max_notes and len(out) >= max_notes:
            out = out[:max_notes]; break
        s._polite_sleep()
    return out


def _simplify(it: dict) -> dict:
    c = it.get("comment") or {}
    atts = []
    for a in (c.get("attachments") or []):
        t = a.get("type")
        if t == "post":
            post = a.get("post") or {}
            pub = a.get("publication") or {}
            atts.append({"type": "post", "title": post.get("title") or "",
                         "url": post.get("canonical_url") or "",
                         "publication": pub.get("name") or ""})
        elif t == "comment":
            cc = a.get("comment") or {}
            atts.append({"type": "comment", "body": cc.get("body") or "",
                         "author": cc.get("name") or ""})
        elif t in ("image", "imagev2"):
            atts.append({"type": "image",
                         "url": a.get("imageUrl") or a.get("url") or ""})
        elif t == "link":
            atts.append({"type": "link", "url": a.get("url") or "",
                         "title": a.get("title") or ""})
        else:
            atts.append({"type": t or "other"})
    return {
        "id": c.get("id"), "date": c.get("date") or "",
        "body": c.get("body") or "",
        "reaction_count": c.get("reaction_count") or 0,
        "restacks": c.get("restacks") or 0,
        "children_count": c.get("children_count") or 0,
        "attachments": atts,
    }


def _render_note(n: dict) -> str:
    date = (n["date"] or "")[:16].replace("T", " ")
    body = html.escape(n["body"]).replace("\n", "<br>")
    foot = f'♥ {n["reaction_count"]} · 🔄 {n["restacks"]}'
    if n["children_count"]:
        foot += f' · 💬 {n["children_count"]}'
    att_html = ""
    for a in n["attachments"]:
        if a["type"] == "post":
            t = html.escape(a.get("title") or "(post)")
            u = html.escape(a.get("url") or "#")
            pub = html.escape(a.get("publication") or "")
            att_html += f'<div class="att">📎 <a href="{u}">{t}</a>{" · " + pub if pub else ""}</div>'
        elif a["type"] == "comment":
            qt = html.escape((a.get("body") or "")[:280]).replace("\n", "<br>")
            au = html.escape(a.get("author") or "")
            att_html += f'<div class="att quote">💬 <b>{au}</b>: {qt}</div>'
        elif a["type"] == "image" and a.get("url"):
            att_html += f'<div class="att"><img src="{html.escape(a["url"])}" loading="lazy"></div>'
        elif a["type"] == "link" and a.get("url"):
            u = html.escape(a["url"])
            att_html += f'<div class="att">🔗 <a href="{u}">{html.escape(a.get("title") or u)}</a></div>'
    return (f'<div class="note"><div class="ndate">{date}</div>'
            f'<div class="nbody">{body}</div>{att_html}'
            f'<div class="nfoot">{foot}</div></div>')


PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{name} — Notes ({n})</title>
<link rel="stylesheet" href="../substack.css">
<style>
body {{ font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; }}
.wrap {{ max-width:680px; margin:0 auto; padding:16px 18px 60px; }}
h1 {{ font-family:inherit; font-size:1.3rem; }}
.note {{ border:1px solid #e6e6e6; border-radius:12px; padding:13px 16px; margin:12px 0; background:#fff; }}
.ndate {{ color:#888; font-size:.78rem; margin-bottom:6px; }}
.nbody {{ font-size:1.02rem; line-height:1.55; white-space:normal; }}
.nfoot {{ color:#999; font-size:.8rem; margin-top:8px; }}
.att {{ margin-top:9px; font-size:.86rem; background:#f7f7f7; border-radius:8px; padding:7px 10px; }}
.att.quote {{ border-left:3px solid #ddd; background:#fafafa; color:#444; }}
.att img {{ max-width:100%; border-radius:8px; display:block; }}
.att a {{ color:#1a1a1a; }}
</style></head>
<body><div class="wrap">
<p style="margin:4px 0 10px"><a href="../index.html" style="color:#c8553d;text-decoration:none">← Articles</a></p>
<h1>{name} · Notes <span style="color:#999;font-weight:400;font-size:.9rem">{n} notes</span></h1>
{notes}
</div></body></html>
"""


def pull_notes(target: str, name: str = None, max_notes: int = None):
    uid, disp, handle = resolve_user_id(target)
    # Default the output folder to the SAME name `pull` derives from this target
    # (subdomain minus ".substack.com"), so Notes land alongside the articles and the
    # publication's index.html links to them. Override with --name. Falls back to the
    # author handle / uid when the target isn't publication-shaped.
    if not name:
        host = s.resolve_host(target)
        name = s.safe_name(host.replace(".substack.com", "").lstrip("@")) or handle or str(uid)
    outdir = ROOT / "data" / name / "notes"
    outdir.mkdir(parents=True, exist_ok=True)
    print(f"=== {disp} (@{handle}, uid={uid}) fetching Notes -> {outdir} ===")
    raw = fetch_notes(uid, max_notes)
    notes = [_simplify(it) for it in raw]
    notes.sort(key=lambda x: x["date"], reverse=True)
    (outdir / "notes.json").write_text(
        json.dumps(notes, ensure_ascii=False, indent=1), encoding="utf-8")
    if not notes:
        print(f"=== {disp} has no Notes, skipping page generation ===")
        return notes
    # Make sure the parent has a substack.css for ../substack.css to reference
    css_dst = outdir.parent / "substack.css"
    if CSS_SRC.exists() and not css_dst.exists():
        css_dst.write_text(CSS_SRC.read_text(encoding="utf-8"), encoding="utf-8")
    body = "\n".join(_render_note(n) for n in notes)
    (outdir / "index.html").write_text(
        PAGE.format(name=html.escape(disp), n=len(notes), notes=body), encoding="utf-8")
    print(f"=== Done, {len(notes)} Notes -> {outdir / 'index.html'} ===")
    return notes


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args:
        print(__doc__); sys.exit()
    nm = None
    if "--name" in args:
        i = args.index("--name"); nm = args[i + 1]; args = args[:i] + args[i + 2:]
    pull_notes(args[0], name=nm)
