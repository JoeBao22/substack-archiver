# -*- coding: utf-8 -*-
"""
Generate a local index page data/<publication>/index.html -- double-click to browse the
whole publication.

Reads index.csv and lists every article (date / title / audience badge / char count), with
a top bar that has:
  - a search box (live filter by title)
  - an audience filter (all / free / paid / ...)
  - default sort by date, new->old
Pure local JS, no server needed.

== Command line ==
  python lib/build_index.py data/platformer
"""
import sys, csv, html, json, re
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

PAGE_TMPL = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{pub} — Article index ({n})</title>
<style>
:root {{ --fg:#242424; --muted:#7a7a7a; --rule:#ececec; --accent:#c8553d; }}
* {{ box-sizing: border-box; }}
body {{ margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,"PingFang SC","Microsoft YaHei",sans-serif; color:var(--fg); background:#fff; font-size:15px; }}
header {{ position:sticky; top:0; z-index:5; background:rgba(255,255,255,.92); backdrop-filter:saturate(150%) blur(6px); border-bottom:1px solid var(--rule); }}
.bar {{ display:flex; gap:8px; align-items:center; max-width:1080px; margin:0 auto; padding:8px 20px; }}
.brand {{ font-weight:700; font-size:.95rem; white-space:nowrap; flex:none; }}
.brand .count {{ color:var(--muted); font-weight:400; font-size:.82rem; margin-left:4px; }}
#q {{ flex:1; min-width:0; padding:6px 11px; font-size:.9rem; border:1px solid #dcdcdc; border-radius:7px; outline:none; }}
#q:focus {{ border-color:#b9b9b9; }}
select, button {{ padding:6px 9px; font-size:.85rem; border:1px solid #dcdcdc; border-radius:7px; background:#fff; cursor:pointer; color:var(--fg); flex:none; }}
button:hover, select:hover {{ background:#fafafa; }}
main {{ max-width:1080px; margin:0 auto; padding:4px 20px 60px; }}
a.row {{ display:flex; gap:12px; align-items:baseline; text-decoration:none; color:inherit; padding:9px 6px; border-bottom:1px solid var(--rule); }}
a.row:hover {{ background:#f7f7f7; }}
.date {{ color:var(--muted); font-variant-numeric:tabular-nums; font-size:.8rem; white-space:nowrap; width:84px; flex:none; }}
.title {{ flex:1; line-height:1.35; }}
.badge {{ font-size:.68rem; padding:1px 7px; border-radius:10px; white-space:nowrap; flex:none; align-self:center; }}
.b-free {{ background:#e7f3e7; color:#2e7d32; }}
.b-paid {{ background:#fbe9e6; color:#c8553d; }}
.b-other {{ background:#eee; color:#555; }}
.chars {{ color:#bbb; font-size:.75rem; width:52px; text-align:right; flex:none; }}
.hidden {{ display:none; }}
/* —— recommendations panel —— */
#recPanel {{ border:1px solid var(--rule); border-radius:10px; padding:14px 16px; margin:12px 0 18px; background:#fcfbfa; }}
#recPanel h2 {{ font-size:.92rem; margin:2px 0 10px; color:var(--fg); }}
#recPanel h2 .n {{ color:var(--muted); font-weight:400; }}
#recPanel .sub {{ color:var(--muted); font-size:.78rem; margin:0 0 8px; }}
.recgrid {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(290px,1fr)); gap:10px; margin-bottom:6px; }}
.rec {{ display:flex; gap:10px; padding:9px 10px; border:1px solid var(--rule); border-radius:9px; background:#fff; text-decoration:none; color:inherit; }}
.rec:hover {{ border-color:#cfcfcf; background:#fafafa; }}
.rec img {{ width:38px; height:38px; border-radius:7px; object-fit:cover; flex:none; background:#eee; }}
.rec .body {{ min-width:0; }}
.rec .nm {{ font-weight:600; font-size:.86rem; line-height:1.25; }}
.rec .hero {{ color:var(--muted); font-size:.74rem; line-height:1.3; margin-top:2px;
  display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; }}
.rec .tag {{ display:inline-block; margin-top:4px; font-size:.68rem; padding:1px 7px; border-radius:9px; background:#e7f3e7; color:#2e7d32; }}
.rec .tag.body {{ background:#eef3fb; color:#2c5aa0; }}
.recsec {{ margin-top:14px; }}
.shout {{ font-size:.8rem; padding:6px 4px; border-bottom:1px solid var(--rule); }}
.shout .nm {{ font-weight:600; }}
.shout .where {{ color:var(--muted); }}
.shout a {{ color:var(--accent); text-decoration:none; }}
.shout a:hover {{ text-decoration:underline; }}
#recBtn.on {{ background:#f1ece9; border-color:#d8cdc7; }}
a.navbtn {{ padding:6px 10px; font-size:.85rem; border:1px solid #dcdcdc; border-radius:7px; background:#fff; color:var(--fg); text-decoration:none; white-space:nowrap; flex:none; }}
a.navbtn:hover {{ background:#fafafa; }}
</style>
</head>
<body>
<header>
  <div class="bar">
    <span class="brand">{pub}<span class="count"><span id="shown">{n}</span>/{n}</span></span>
    <input id="q" type="search" placeholder="Search titles…" autocomplete="off">
    <select id="aud">{aud_opts}</select>
    <button id="sort" data-dir="desc" title="Sort by date">↓</button>
    <button id="recBtn" title="Who it recommends">★ Recommends {rec_count}</button>
    {notes_btn}
  </div>
</header>
<main>
{recs_panel}
<div id="list"></div>
</main>
<script>
const data = {data_json};
const list = document.getElementById('list');
const q = document.getElementById('q');
const aud = document.getElementById('aud');
const sortBtn = document.getElementById('sort');
const shown = document.getElementById('shown');
function render() {{
  const term = q.value.trim().toLowerCase();
  const a = aud.value;
  let rows = data.filter(d =>
    (!term || d.title.toLowerCase().includes(term)) &&
    (a === '*' || d.aud === a));
  const dir = sortBtn.dataset.dir;
  rows.sort((x,y) => dir==='desc' ? (x.date<y.date?1:-1) : (x.date>y.date?1:-1));
  list.innerHTML = rows.map(d => {{
    const cls = (d.aud==='free'||d.aud==='subscriber') ? 'b-free' : (d.aud==='paid'||d.aud==='founding' ? 'b-paid' : 'b-other');
    return `<a class="row" href="${{encodeURI(d.file)}}">`+
      `<span class="date">${{d.date}}</span>`+
      `<span class="title">${{d.title.replace(/</g,'&lt;')}}</span>`+
      `<span class="badge ${{cls}}">${{d.aud}}</span>`+
      `<span class="chars">${{d.chars}}</span></a>`;
  }}).join('');
  shown.textContent = rows.length;
}}
q.addEventListener('input', render);
aud.addEventListener('change', render);
const recBtn = document.getElementById('recBtn');
const recPanel = document.getElementById('recPanel');
if (recBtn && recPanel) recBtn.addEventListener('click', () => {{
  const show = recPanel.classList.toggle('hidden') === false;
  recBtn.classList.toggle('on', show);
}});
sortBtn.addEventListener('click', () => {{
  sortBtn.dataset.dir = sortBtn.dataset.dir==='desc' ? 'asc' : 'desc';
  sortBtn.textContent = sortBtn.dataset.dir==='desc' ? '↓' : '↑';
  render();
}});
render();
</script>
</body>
</html>
"""


# —— body shout-outs: scan each post's HTML for links pointing to "other publications/authors" ——
_ANCHOR = re.compile(r'<a\b[^>]*href="([^"]+)"[^>]*>(.*?)</a>', re.I | re.S)
_TAG = re.compile(r'<[^>]+>')
# noise subdomains (Substack's own feature pages, not someone else's publication)
_NOISE_SUB = {"www", "substack", "on", "open", "email", "support", "help", "api"}


def _clean_text(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(_TAG.sub("", s))).strip()


def extract_shoutouts(base: Path, filemap: dict, self_sub: str) -> list:
    """Scan each post's HTML body under base for links to other substack publications/authors.
    filemap: {filename: {title,date}}. Returns a list of mention records."""
    mentions = []
    for f in sorted(base.glob("*.html")):
        if f.name == "index.html":
            continue
        meta = filemap.get(f.name, {})
        try:
            s = f.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        for href, txt in _ANCHOR.findall(s):
            anchor = _clean_text(txt)
            kind = key = None
            # open.substack.com/pub/<sub> or substack.com/...//pub/<sub>
            mo = re.search(r"(?:open\.substack\.com|substack\.com)/pub/([a-z0-9-]+)", href, re.I)
            ms = re.match(r"https?://([a-z0-9-]+)\.substack\.com", href, re.I)
            mp = re.search(r"substack\.com/@([A-Za-z0-9_-]+)", href, re.I)
            if mo or ms:
                sub = (mo.group(1) if mo else ms.group(1)).lower()
                if sub == self_sub or sub in _NOISE_SUB:
                    continue
                kind, key = "pub", sub
            elif mp:
                kind, key = "profile", mp.group(1).lower()
            else:
                continue
            mentions.append({
                "kind": kind, "key": key, "anchor": anchor, "href": href,
                "file": f.name, "title": meta.get("title", f.name),
                "date": meta.get("date", ""),
            })
    return mentions


def _rec_card(r: dict, body_hits: list) -> str:
    """Render one official recommendation card; body_hits is the list of mentions where it
    was named in article bodies."""
    name = html.escape(r.get("name") or r.get("subdomain") or "")
    hero = html.escape(r.get("blurb") or r.get("hero_text") or "")
    url = html.escape(r.get("url") or "")
    logo = html.escape(r.get("logo_url") or "")
    img = f'<img loading="lazy" src="{logo}" alt="">' if logo else '<img alt="">'
    tag = '<span class="tag">Official recommendation</span>'
    if body_hits:
        tag += f' <span class="tag body">Mentioned in body ×{len(body_hits)}</span>'
    return (f'<a class="rec" href="{url}" target="_blank" rel="noopener">{img}'
            f'<span class="body"><span class="nm">{name}</span>'
            f'<span class="hero">{hero}</span><br>{tag}</span></a>')


def build_recs_panel(base: Path, filemap: dict) -> tuple:
    """Assemble the "recommendations" panel HTML. Returns (panel_html, official_rec_count)."""
    self_sub = base.name.lower()
    recf = base / "recommendations.json"
    recs = []
    if recf.exists():
        try:
            recs = json.loads(recf.read_text(encoding="utf-8")).get("recommendations", [])
        except Exception:
            recs = []
    mentions = extract_shoutouts(base, filemap, self_sub)

    # Cross-match: which body mentions hit an official recommendation
    matched = set()  # (kind,key)
    cards = []
    for r in recs:
        sub = (r.get("subdomain") or "").lower()
        handle = (r.get("handle") or "").lower()
        hits = [m for m in mentions
                if (m["kind"] == "pub" and m["key"] == sub and sub)
                or (m["kind"] == "profile" and m["key"] == handle and handle)]
        for m in hits:
            matched.add((m["kind"], m["key"]))
        cards.append(_rec_card(r, hits))

    # The remaining body shout-outs (not in the official list) -> grouped by target
    leftover = {}
    for m in mentions:
        if (m["kind"], m["key"]) in matched:
            continue
        leftover.setdefault(m["key"], []).append(m)

    parts = ['<section id="recPanel" class="hidden">']
    parts.append(f'<h2>★ Official Recommendations <span class="n">({len(recs)})</span></h2>')
    parts.append('<p class="sub">Publications the author formally cross-recommends in the homepage '
                 'sidebar (from recommendations.json). Blue tag = also named in article bodies.</p>')
    if cards:
        parts.append('<div class="recgrid">' + "".join(cards) + "</div>")
    else:
        parts.append('<p class="sub">(no recommendations.json; run '
                     '<code>pull_recommendations.py</code> first)</p>')

    if leftover:
        parts.append('<div class="recsec">')
        parts.append(f'<h2>Shout-outs in article bodies <span class="n">({len(leftover)})</span></h2>')
        parts.append('<p class="sub">Other publications/authors mentioned with a link in article bodies '
                     'but not in the official recommendation list.</p>')
        for key, ms in sorted(leftover.items(), key=lambda kv: -len(kv[1])):
            label = ("@" + key) if ms[0]["kind"] == "profile" else key
            ext = html.escape(ms[0]["href"])
            arts = " · ".join(
                f'<a href="{html.escape(m["file"])}">{html.escape((m["title"] or "")[:34])}</a>'
                for m in ms[:4])
            anchor = html.escape(next((m["anchor"] for m in ms if m["anchor"]), "")[:48])
            parts.append(
                f'<div class="shout"><span class="nm">'
                f'<a href="https://{ext_host(ms[0])}" target="_blank" rel="noopener">{html.escape(label)}</a>'
                f'</span> <span class="where">— “{anchor}” · see {arts}</span></div>')
        parts.append('</div>')
    parts.append('</section>')
    return "".join(parts), len(recs)


def ext_host(m: dict) -> str:
    """External-link host for a body shout-out target."""
    if m["kind"] == "pub":
        return f'{m["key"]}.substack.com'
    return f'substack.com/@{m["key"]}'


def build(target: str):
    base = Path(target)
    csvf = base / "index.csv"
    if not csvf.exists():
        sys.exit(f"cannot find {csvf}")
    files = {f.name for f in base.glob("*.html")}
    rows = []
    with open(csvf, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            date = (r.get("date") or "")[:10]
            slug = r.get("slug") or ""
            fn = f"{date}_{slug}.html"
            if fn not in files:
                continue
            rows.append({
                "date": date,
                "title": r.get("title") or slug,
                "aud": r.get("audience") or "",
                "chars": r.get("body_chars") or "",
                "file": fn,
            })
    rows.sort(key=lambda d: d["date"], reverse=True)
    pub = base.name
    auds = sorted({d["aud"] for d in rows if d["aud"]})
    aud_opts = '<option value="*">All audiences</option>' + "".join(
        f'<option value="{html.escape(a)}">{html.escape(a)}</option>' for a in auds)
    filemap = {d["file"]: {"title": d["title"], "date": d["date"]} for d in rows}
    recs_panel, rec_count = build_recs_panel(base, filemap)
    # Notes entry: if the author's notes have been scraped, show a button in the header to jump there
    notes_btn = ""
    if (base / "notes" / "index.html").exists():
        notes_btn = '<a class="navbtn" href="notes/index.html" title="See the author\'s Notes">📝 Notes</a>'
    page = PAGE_TMPL.format(
        pub=html.escape(pub), n=len(rows),
        aud_opts=aud_opts, rows="",
        recs_panel=recs_panel, rec_count=rec_count, notes_btn=notes_btn,
        data_json=json.dumps(rows, ensure_ascii=False),
    )
    out = base / "index.html"
    out.write_text(page, encoding="utf-8")
    print(f"generated {out}  ({len(rows)} articles)")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__); sys.exit()
    build(sys.argv[1])
