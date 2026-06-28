# -*- coding: utf-8 -*-
"""
Manually save a login cookie to the per-host store (.substack_cookies.json) plus the
fallback .substack_cookie file.

Copy the cookie from your browser's developer tools (F12 -> Network -> the "document"
request -> Request Headers -> cookie) and save it with this tool.

Usage (portable, pass the full cookie string as an argument):
    python lib/set_cookie.py platformer.substack.com "ab_experiment_sampled=...; substack.sid=...; ..."

Or pipe the cookie in from the clipboard (the tool reads stdin):
    macOS:                pbpaste | python lib/set_cookie.py platformer.substack.com
    Linux:                xclip -o | python lib/set_cookie.py platformer.substack.com
    Windows (PowerShell): Get-Clipboard | python lib/set_cookie.py platformer.substack.com

A bare substack.sid value is also accepted (it gets wrapped into a cookie header):
    pbpaste | python lib/set_cookie.py platformer.substack.com --sid
"""
import sys, json
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

LIB = Path(__file__).resolve().parent
COOKIE_JSON = LIB / ".substack_cookies.json"
COOKIE_FILE = LIB / ".substack_cookie"


def main():
    args = sys.argv[1:]
    if not args:
        sys.exit("Usage: python set_cookie.py <host> [cookie-string|--sid]   (cookie may come via stdin/clipboard)")
    host = args[0].strip()
    sid_only = "--sid" in args
    rest = [a for a in args[1:] if a != "--sid"]
    if rest:
        cookie = " ".join(rest).strip()
    else:
        cookie = sys.stdin.read().strip()
    if not cookie:
        sys.exit("No cookie content read (is the clipboard empty?)")
    cookie = cookie.replace("\r", " ").replace("\n", " ").strip()
    # Strip a possibly accidentally copied "cookie:" prefix
    if cookie.lower().startswith("cookie:"):
        cookie = cookie.split(":", 1)[1].strip()
    if sid_only:
        v = cookie.split("=", 1)[1] if "=" in cookie else cookie
        cookie = f"substack.sid={v}"

    has_sid = any(p.strip().startswith("substack.sid=") for p in cookie.split(";"))
    if not has_sid:
        print("Warning: no substack.sid= key in the cookie; paid article bodies may not load. Saving anyway.")

    store = {}
    if COOKIE_JSON.exists():
        try:
            store = json.loads(COOKIE_JSON.read_text(encoding="utf-8"))
        except Exception:
            store = {}
    store[host] = cookie
    COOKIE_JSON.write_text(json.dumps(store, ensure_ascii=False), encoding="utf-8")
    COOKIE_FILE.write_text(cookie, encoding="utf-8")
    keys = [p.strip().split("=")[0] for p in cookie.split(";") if "=" in p]
    print(f"Saved [{host}]  substack.sid={'yes' if has_sid else 'no'}  {len(keys)} keys: {keys}")


if __name__ == "__main__":
    main()
