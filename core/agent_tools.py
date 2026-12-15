"""
The tools Mira's agents are allowed to use.

Agents sometimes run unattended (scheduled, or watching something), so everything here is
READ-ONLY and cautious:

  search()  web results WITH their URLs, so a report can cite its sources
  news()    recent headlines for a topic
  fetch()   the text of a public web page. It refuses anything that is not a public internet
            address (localhost, your home network, cloud metadata addresses) so that a page or a
            prompt can never make an agent poke around your own machine or network.
  read_file / project tests are in agents.py and stay inside one project folder.

Nothing here writes, deletes, installs or runs a command on its own.
"""
from __future__ import annotations

import ipaddress
import re
import socket
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

MAX_BYTES = 1_500_000
FETCH_TIMEOUT = 10


# ── web search and news ──────────────────────────────────────────────────────
def search(query: str, n: int = 6) -> list[dict]:
    """[{title, url, snippet}]. DuckDuckGo gives real URLs; if it returns nothing, a Gemini grounded
    answer is used as a single source without a URL."""
    from actions import web_search as ws
    try:
        out = [r for r in ws._ddg_search(query, max_results=n) if r.get("url") or r.get("snippet")]
    except Exception:
        out = []
    if out:
        return out[:n]
    try:
        text = ws._gemini_search(query)
        return [{"title": "Web search summary", "url": "", "snippet": text[:1500]}]
    except Exception:
        return []


def news(query: str, n: int = 6) -> list[dict]:
    from actions import web_search as ws
    try:
        return [r for r in ws._ddg_news(query, max_results=n) if r.get("title")][:n]
    except Exception:
        return []


# ── a safe page fetch ────────────────────────────────────────────────────────
def is_public_url(url: str) -> tuple[bool, str]:
    """(allowed, why not). http(s) only, and the host must resolve ONLY to public addresses."""
    try:
        u = urlparse(url)
    except Exception:
        return False, "not a valid address"
    if u.scheme not in ("http", "https") or not u.hostname:
        return False, "only http and https addresses are allowed"
    host = u.hostname
    try:
        infos = socket.getaddrinfo(host, u.port or (443 if u.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except Exception:
        return False, "the address could not be resolved"
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast
                or ip.is_reserved or ip.is_unspecified):
            return False, "that is not a public internet address"
    return True, ""


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title = ""
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "svg", "head"):
            self._skip += 1 if tag != "head" else 0
        if tag == "title":
            self._in_title = True
        if tag in ("p", "br", "div", "li", "h1", "h2", "h3", "tr"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg") and self._skip:
            self._skip -= 1
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._skip and data.strip():
            self.parts.append(data.strip() + " ")


def html_to_text(html: str) -> tuple[str, str]:
    """(title, readable text) from raw HTML."""
    p = _Text()
    try:
        p.feed(html)
    except Exception:
        pass
    text = re.sub(r"[ \t]+", " ", "".join(p.parts))
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    return p.title.strip(), text


def fetch(url: str, max_chars: int = 6000) -> dict:
    """{ok, url, title, text, error}. Follows up to 3 redirects, re-checking every hop."""
    import requests
    current = url
    for _ in range(4):
        ok, why = is_public_url(current)
        if not ok:
            return {"ok": False, "url": current, "title": "", "text": "", "error": why}
        try:
            r = requests.get(current, timeout=FETCH_TIMEOUT, stream=True, allow_redirects=False,
                             headers={"User-Agent": "Mozilla/5.0 (Mira assistant)"})
        except Exception as e:
            return {"ok": False, "url": current, "title": "", "text": "", "error": f"{type(e).__name__}"}
        if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
            current = urljoin(current, r.headers["location"])
            r.close()
            continue
        if r.status_code >= 400:
            r.close()
            return {"ok": False, "url": current, "title": "", "text": "", "error": f"HTTP {r.status_code}"}
        raw = b""
        for chunk in r.iter_content(65536):
            raw += chunk
            if len(raw) > MAX_BYTES:
                break
        r.close()
        enc = r.encoding or "utf-8"
        body = raw.decode(enc, errors="replace")
        ctype = r.headers.get("content-type", "")
        if "html" in ctype or body.lstrip().lower().startswith(("<!doctype", "<html")):
            title, text = html_to_text(body)
        else:
            title, text = "", body
        return {"ok": True, "url": current, "title": title, "text": text[:max_chars], "error": ""}
    return {"ok": False, "url": current, "title": "", "text": "", "error": "too many redirects"}


class Tools:
    """The default toolbox. Tests (and anyone else) can swap in a different one with the same methods."""
    search = staticmethod(search)
    news = staticmethod(news)
    fetch = staticmethod(fetch)

    @staticmethod
    def ask(prompt: str, system: str = "", timeout_ms: int = 90_000) -> str:
        from core import gemini
        cfg = {"system_instruction": system} if system else None
        return gemini.text(prompt, tier=gemini.SMART, config=cfg, timeout_ms=timeout_ms)
