# -*- coding: utf-8 -*-
"""
Localize already-scraped Substack HTML and restore its layout:
  1) Download the images in the article body into <publication>/images/ (uses the
     full-resolution S3 original from data-attrs, uncropped and sharpest), and
     rewrite each <img>'s src to a local relative path; strip srcset/<source>
     (both point at the CDN).
  2) Remove non-content UI controls (view-image/restack buttons, image-link-expand,
     paywall-jump, etc.), which render as empty boxes / broken icons without CSS.
  3) Inject <link rel=stylesheet href="substack.css"> (one shared copy per
     publication directory) and copy lib/substack.css into the publication
     directory, so the local files render close to the web version.

Idempotent: images are named by a hash of the original URL and skipped if they
already exist; re-running is safe.

== Command line ==
  python lib/localize_assets.py data/paulomacro          # process a whole publication directory
  python lib/localize_assets.py data/paulomacro/xxx.html # process a single file
"""
import sys, json, html, hashlib, time, random
from pathlib import Path
import http.client
from urllib.parse import urlparse, unquote
from bs4 import BeautifulSoup

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
CSS_SRC = ROOT / "lib" / "substack.css"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")

# Non-content UI elements to delete (removed if they match any of these classes)
JUNK_CLASSES = ("image-link-expand", "view-image", "restack-image",
                "paywall-jump", "pc-display-flex")
IMG_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg")


def _orig_url(img) -> str:
    """Prefer data-attrs.src (the S3 original), fall back to img.src."""
    da = img.get("data-attrs")
    if da:
        try:
            u = json.loads(html.unescape(da)).get("src")
            if u:
                return u
        except Exception:
            pass
    return img.get("src") or ""


def _ext_of(url: str) -> str:
    path = urlparse(url).path
    # CDN links look like /image/fetch/.../https%3A%2F%2F...png -> decode the last segment
    tail = unquote(path).rsplit("/", 1)[-1].lower()
    for e in IMG_EXTS:
        if tail.endswith(e):
            return e
    return ".png"


def _download(url: str, imgdir: Path, cache: dict) -> str | None:
    """Download an image into imgdir, returning the local filename (named by a
    hash of the original URL). Returns None on failure."""
    if not url:
        return None
    if url in cache:
        return cache[url]
    name = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16] + _ext_of(url)
    dest = imgdir / name
    if dest.exists() and dest.stat().st_size > 0:
        cache[url] = name
        return name
    u = url if url.startswith("http") else ("https:" + url if url.startswith("//") else url)
    pr = urlparse(u)
    try:
        conn = http.client.HTTPSConnection(pr.netloc, 443, timeout=40)
        path = pr.path + ("?" + pr.query if pr.query else "")
        conn.putrequest("GET", path, skip_host=True, skip_accept_encoding=True)
        conn.putheader("Host", pr.netloc)
        conn.putheader("User-Agent", UA)
        conn.putheader("Accept", "image/avif,image/webp,image/*,*/*")
        conn.endheaders()
        resp = conn.getresponse()
        data = resp.read()
        status = resp.status
        conn.close()
    except Exception as e:
        print(f"    image download error {u[:80]}: {e}")
        return None
    if status != 200 or not data:
        print(f"    image HTTP {status} {u[:80]}")
        return None
    imgdir.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    cache[url] = name
    return name


def localize_html(text: str, imgdir: Path, cache: dict,
                  img_rel: str = "images", css_href: str = "substack.css"):
    """Process one HTML document, returning (new text, number of images downloaded)."""
    soup = BeautifulSoup(text, "html.parser")

    # 1) Remove non-content UI controls (collect first, then delete: deleting a
    #    parent node turns its children's attrs into None)
    junk = [el for el in soup.find_all(class_=True)
            if any(j in (el.get("class") or []) for j in JUNK_CLASSES)]
    for el in junk:
        try:
            el.decompose()
        except Exception:
            pass

    n = 0
    for img in soup.find_all("img"):
        if (img.get("src") or "").startswith(img_rel + "/"):
            continue   # already localized, skip (re-runs are idempotent and fast)
        url = _orig_url(img)
        local = _download(url, imgdir, cache)
        if not local:
            # Fallback: if the original direct link fails (e.g. an old bucketeer bucket 403s),
            # use the img's CDN link instead, which the CDN can proxy and fetch
            cdn = img.get("src") or ""
            if cdn and cdn != url:
                local = _download(cdn, imgdir, cache)
        if not local:
            continue
        n += 1
        img["src"] = f"{img_rel}/{local}"
        # Drop the CDN-pointing multi-resolution / bulky redundant attributes
        for attr in ("srcset", "data-attrs", "data-component-name", "sizes", "loading"):
            if img.has_attr(attr):
                del img[attr]
        # <picture><source> also points at the CDN; remove it and keep only <img>
        pic = img.find_parent("picture")
        if pic:
            for src in pic.find_all("source"):
                src.decompose()
        # An enclosing <a> linking to the full CDN image -> point it at the local image
        a = img.find_parent("a")
        if a and a.has_attr("href"):
            a["href"] = f"{img_rel}/{local}"

    body_html = str(soup)

    # 2) Inject the CSS link (add a head if there isn't one)
    if "<head" in body_html and "stylesheet" not in body_html:
        body_html = body_html.replace(
            "</head>", f'<link rel="stylesheet" href="{css_href}">\n</head>', 1)
    return body_html, n


def process_dir(target: Path):
    target = Path(target)
    files = [target] if target.is_file() else sorted(target.glob("*.html"))
    if not files:
        sys.exit(f"No HTML found: {target}")
    base = files[0].parent
    imgdir = base / "images"
    # Copy the shared CSS into the publication directory
    if CSS_SRC.exists():
        (base / "substack.css").write_text(CSS_SRC.read_text(encoding="utf-8"),
                                           encoding="utf-8")
    cache: dict = {}
    total_imgs = 0
    for i, f in enumerate(files, 1):
        txt = f.read_text(encoding="utf-8")
        new, n = localize_html(txt, imgdir, cache)
        f.write_text(new, encoding="utf-8")
        total_imgs += n
        print(f"[{i}/{len(files)}] {f.name}  images {n}")
    print(f"=== Done: {len(files)} articles, {total_imgs} image references, "
          f"{len(set(cache.values()))} files after dedup -> {imgdir} ===")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__); sys.exit()
    process_dir(sys.argv[1])
