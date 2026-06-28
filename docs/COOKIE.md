# Getting your login cookie (for paywalled posts)

Free posts need no authentication. Paywalled posts return only a short preview unless
the request carries **your own** logged-in session cookie. The important key is
`substack.sid`. The most reliable way to obtain it is to copy it from your browser —
about 30 seconds.

## Copy it from DevTools

1. Log into the publication in your browser as usual.
2. Open DevTools: **F12** (or Right-click → Inspect) and switch to the **Network** tab.
3. Reload the page (**Ctrl-R** / **Cmd-R**) so requests show up.
4. Click the very first request — its type is `document` (same name as the page).
5. In the right panel find **Request Headers** → the `cookie:` line → right-click its
   value → **Copy value**. (It's a long `key=value; key=value; …` string that includes
   `substack.sid=...`.)

## Store it

```bash
# Pass the full cookie string directly (works everywhere):
python lib/set_cookie.py <publication-host> "<paste the full cookie string>"

# e.g.
python lib/set_cookie.py platformer.substack.com "ajs_anonymous_id=...; substack.sid=...; ..."
```

Or pipe it from your clipboard:

| OS | command |
|---|---|
| macOS | `pbpaste \| python lib/set_cookie.py platformer.substack.com` |
| Linux | `xclip -o \| python lib/set_cookie.py platformer.substack.com` |
| Windows (PowerShell) | `Get-Clipboard \| python lib/set_cookie.py platformer.substack.com` |

If you only have the bare session id, pass `--sid` and the tool wraps it into a cookie
header for you:

```bash
python lib/set_cookie.py platformer.substack.com --sid "<substack.sid value>"
```

The cookie is saved per host in `lib/.substack_cookies.json`, with a fallback copy in
`lib/.substack_cookie`. Both are gitignored — **never commit them.**

## Good to know

- **One cookie usually unlocks everything you subscribe to.** `substack.sid` is a
  `.substack.com`-domain cookie, so the same one generally unlocks every publication
  you're subscribed to. Try an existing cookie on a new publication's paid post before
  grabbing a fresh one.
- **Cookies expire.** When a paid post is flagged `CHECK(...)` or
  `BLOCKED(paywalled/preview-only)` in `index.csv`, copy a fresh cookie and re-pull.

## Why no automatic cookie grabbing?

Two common approaches were tried and neither is dependable, so this tool sticks with the
manual copy above:

- **Local proxy (mitmproxy etc.)** — Chrome speaks HTTP/3 (QUIC), which bypasses the
  system HTTP proxy, so the proxy only sees side requests that lack `substack.sid`.
- **Reading the browser's cookie store directly (CDP / DB)** — modern Chrome (127+)
  encrypts cookies with App-Bound Encryption and refuses remote debugging on the default
  profile, so the value can't be read out.

The 30-second DevTools copy is reliable, cross-browser, and one cookie lasts until it
expires.
