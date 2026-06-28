# -*- coding: utf-8 -*-
r"""
Generate the master index data/index.html -- the homepage of every scraped publication
plus a global cross-publication search.

By default it shows publication cards (article count / date range); type in the search box
to filter articles by title across all publications and click straight into a single post.
Scans every subdirectory of data/ that contains both index.csv and index.html.

== Command line ==
  python lib/build_master_index.py            # defaults to ./data
  python lib/build_master_index.py /path/to/data
"""
import sys, csv, html, json
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent

PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Substack archive — {npub} publications / {ntotal} articles</title>
<style>
:root {{ --fg:#242424; --muted:#7a7a7a; --rule:#ececec; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,"PingFang SC","Microsoft YaHei",sans-serif; color:var(--fg); background:#fafafa; }}
header {{ position:sticky; top:0; z-index:5; background:rgba(255,255,255,.93); backdrop-filter:saturate(150%) blur(6px); border-bottom:1px solid var(--rule); }}
.bar {{ max-width:1080px; margin:0 auto; padding:10px 24px; display:flex; align-items:center; gap:10px; }}
h1 {{ font-size:1.05rem; margin:0; white-space:nowrap; flex:none; }}
.sub {{ color:var(--muted); font-size:.8rem; white-space:nowrap; flex:none; }}
#q {{ flex:1; min-width:0; padding:7px 12px; font-size:.95rem; border:1px solid #dcdcdc; border-radius:8px; outline:none; }}
#q:focus {{ border-color:#b9b9b9; }}
main {{ max-width:1080px; margin:0 auto; padding:18px 24px 60px; }}
#cards {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(300px,1fr)); gap:14px; }}
a.card {{ text-decoration:none; color:inherit; background:#fff; border:1px solid var(--rule); border-radius:12px; padding:16px 18px; transition:box-shadow .15s,transform .05s; }}
a.card:hover {{ box-shadow:0 4px 18px rgba(0,0,0,.08); transform:translateY(-1px); }}
.name {{ font-weight:700; font-size:1.05rem; margin-bottom:6px; word-break:break-word; }}
.host {{ color:var(--muted); font-size:.78rem; font-weight:400; }}
.stat {{ color:var(--muted); font-size:.85rem; margin-top:8px; }}
.count {{ font-size:1.6rem; font-weight:700; }}
.pill {{ display:inline-block; font-size:.72rem; padding:1px 8px; border-radius:10px; margin-right:6px; }}
.p-free {{ background:#e7f3e7; color:#2e7d32; }}
.p-paid {{ background:#fbe9e6; color:#c8553d; }}
#results {{ display:none; }}
a.row {{ display:flex; gap:12px; align-items:baseline; text-decoration:none; color:inherit; padding:9px 6px; border-bottom:1px solid var(--rule); }}
a.row:hover {{ background:#fff; }}
.date {{ color:var(--muted); font-variant-numeric:tabular-nums; font-size:.8rem; width:84px; flex:none; white-space:nowrap; }}
.pub {{ color:#c8553d; font-size:.78rem; width:130px; flex:none; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
.title {{ flex:1; line-height:1.35; }}
.rinfo {{ color:var(--muted); font-size:.82rem; padding:6px; }}
</style>
</head>
<body>
<header><div class="bar">
  <h1>Substack archive</h1>
  <input id="q" type="search" placeholder="Search article titles across all publications…" autocomplete="off">
  <span class="sub">{npub} publications · {ntotal} articles</span>
</div></header>
<main>
<div id="cards">
{cards}
</div>
<div id="results"></div>
</main>
<script>
const articles = {articles_json};
const q = document.getElementById('q');
const cards = document.getElementById('cards');
const results = document.getElementById('results');
function render() {{
  const term = q.value.trim().toLowerCase();
  if (!term) {{ cards.style.display='grid'; results.style.display='none'; results.innerHTML=''; return; }}
  cards.style.display='none'; results.style.display='block';
  const hit = articles.filter(a => a.t.toLowerCase().includes(term));
  hit.sort((x,y)=> x.d<y.d?1:-1);
  results.innerHTML = `<div class="rinfo">${{hit.length}} matches</div>` + hit.map(a =>
    `<a class="row" href="${{encodeURI(a.f)}}">`+
    `<span class="date">${{a.d}}</span>`+
    `<span class="pub">${{a.p}}</span>`+
    `<span class="title">${{a.t.replace(/</g,'&lt;')}}</span></a>`).join('');
}}
q.addEventListener('input', render);
</script>
</body>
</html>
"""

CARD = """<a class="card" href="{href}">
  <div class="name">{name} <span class="host">{host}</span></div>
  <div><span class="count">{n}</span> articles</div>
  <div class="stat">{pills}{first} ~ {last}</div>
</a>"""


def scan_pub(d: Path):
    csvf = d / "index.csv"
    if not csvf.exists() or not (d / "index.html").exists():
        return None
    rows = list(csv.DictReader(open(csvf, encoding="utf-8-sig")))
    if not rows:
        return None
    files = {f.name for f in d.glob("*.html")}
    arts = []
    for r in rows:
        date = (r.get("date") or "")[:10]
        slug = r.get("slug") or ""
        fn = f"{date}_{slug}.html"
        if fn in files:
            arts.append({"d": date, "t": r.get("title") or slug,
                         "p": d.name, "f": f"{d.name}/{fn}"})
    dates = sorted(a["d"] for a in arts if a["d"])
    free = sum(1 for r in rows if (r.get("audience") or "") == "free")
    return {"dir": d.name, "n": len(rows), "free": free, "paid": len(rows) - free,
            "first": dates[0] if dates else "", "last": dates[-1] if dates else "",
            "articles": arts}


def build(data_dir: Path):
    data_dir = Path(data_dir)
    pubs = [info for d in sorted(data_dir.iterdir()) if d.is_dir()
            for info in [scan_pub(d)] if info]
    if not pubs:
        sys.exit(f"no scraped publications found under {data_dir} (need index.csv + index.html)")
    pubs.sort(key=lambda p: p["n"], reverse=True)
    cards, articles = [], []
    for p in pubs:
        pills = ""
        if p["paid"]:
            pills += f'<span class="pill p-paid">Paid {p["paid"]}</span>'
        if p["free"]:
            pills += f'<span class="pill p-free">Free {p["free"]}</span>'
        cards.append(CARD.format(
            href=f'{p["dir"]}/index.html', name=html.escape(p["dir"]),
            host=html.escape(f'{p["dir"]}.substack.com'),
            n=p["n"], pills=pills, first=p["first"], last=p["last"]))
        articles.extend(p["articles"])
    page = PAGE.format(npub=len(pubs), ntotal=sum(p["n"] for p in pubs),
                       cards="\n".join(cards),
                       articles_json=json.dumps(articles, ensure_ascii=False))
    out = data_dir / "index.html"
    out.write_text(page, encoding="utf-8")
    print(f"generated master index {out}  ({len(pubs)} publications, {len(articles)} searchable articles)")


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else (ROOT / "data")
    build(target)
