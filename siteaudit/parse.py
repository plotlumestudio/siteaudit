"""Reading a page: links, titles, forms, and the contact addresses on it."""

from __future__ import annotations

import re
import urllib.parse
from html.parser import HTMLParser

ASSET_SUFFIXES = (
    ".jpg", ".jpeg", ".png", ".webp", ".svg", ".gif", ".ico", ".css", ".js",
    ".pdf", ".zip", ".mp4", ".mp3", ".woff", ".woff2", ".ttf", ".xml", ".rss",
)

NAV_TAGS = ("nav", "header")
NAV_CLASS_WORDS = ("nav", "menu", "navbar", "navigation", "main-menu", "site-menu")

SOFT_404 = re.compile(
    r"(\b404\b|not\s+found|page\s+(?:cannot|could\s+not|can't)\s+be\s+found"
    r"|nothing\s+(?:was\s+)?found|page\s+(?:does\s+not|doesn't)\s+exist)",
    re.I,
)

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+")
CF_HEX_RE = re.compile(r"(?:email-protection#|data-cfemail=[\"'])([0-9a-fA-F]{10,})")
OBFUSCATED_RE = re.compile(
    r"([A-Za-z0-9._%+\-]+)\s*(?:\[at\]|\(at\))\s*"
    r"([A-Za-z0-9\-]+(?:\s*(?:\[dot\]|\(dot\))\s*[A-Za-z0-9\-]+)+)",
    re.I,
)

# Addresses that belong to the tooling that built the page, not to the business.
EMAIL_NOISE = (
    "sentry", "wixpress", "example.com", "example.org", "domain.com",
    "yourdomain", "email.com", "your@email", "name@", "user@", "someone@",
    "@2x", "@3x", "sentry.io", "w3.org", "schema.org",
)

NOREPLY = re.compile(r"(no-?reply|do-?not-?reply|donotreply|bounce|notifications?)", re.I)


class Document(HTMLParser):
    """One page, reduced to the handful of things an audit looks at."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.links = []
        self.forms = 0
        self.inputs = 0
        self.iframes = []
        self.mailtos = []
        self.text = ""
        self._in_title = False
        self._anchor = None
        self._nav_depth = 0
        self._text_parts = []
        self._title_parts = []

    # -- HTMLParser hooks ---------------------------------------------------
    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        attrs = {k.lower(): (v or "") for k, v in attrs}
        if tag == "title":
            self._in_title = True
        elif tag in NAV_TAGS or (tag in ("div", "ul") and self._looks_like_nav(attrs)):
            self._nav_depth += 1
        elif tag == "a":
            href = attrs.get("href", "")
            self._anchor = {"href": href, "text": "", "nav": self._nav_depth > 0}
            if href.lower().startswith("mailto:"):
                self.mailtos.append(urllib.parse.unquote(href[7:].split("?", 1)[0]))
        elif tag == "form":
            self.forms += 1
        elif tag in ("input", "textarea", "select"):
            self.inputs += 1
        elif tag == "iframe" and attrs.get("src"):
            self.iframes.append(attrs["src"])

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == "title":
            self._in_title = False
        elif tag in NAV_TAGS or tag in ("div", "ul"):
            if self._nav_depth:
                self._nav_depth -= 1
        elif tag == "a" and self._anchor is not None:
            self._anchor["text"] = _clean(self._anchor["text"])
            if self._anchor["href"]:
                self.links.append(self._anchor)
            self._anchor = None

    def handle_data(self, data):
        if self._in_title:
            self._title_parts.append(data)
        if self._anchor is not None:
            self._anchor["text"] += data
        self._text_parts.append(data)

    # -- helpers ------------------------------------------------------------
    @staticmethod
    def _looks_like_nav(attrs):
        haystack = " ".join(
            [attrs.get("class", ""), attrs.get("id", ""), attrs.get("role", "")]
        ).lower()
        return any(word in haystack for word in NAV_CLASS_WORDS)

    def close(self):
        super().close()
        self.title = _clean(" ".join(self._title_parts))
        self.text = _clean(" ".join(self._text_parts))
        return self


def _clean(text):
    return re.sub(r"\s+", " ", text or "").strip()


def parse(html):
    """Parse HTML into a Document. Malformed markup does not raise."""

    document = Document()
    try:
        document.feed(html or "")
        document.close()
    except Exception:  # noqa: BLE001 - a broken page still gets audited
        pass
    return document


def same_site(url, host):
    """True when url is on host, ignoring www. and case."""

    netloc = urllib.parse.urlparse(url).netloc.lower()
    host = (host or "").lower()
    return netloc.replace("www.", "", 1) == host.replace("www.", "", 1)


def internal_links(document, page_url, limit=200):
    """Links on the page that lead somewhere on the same site."""

    host = urllib.parse.urlparse(page_url).netloc
    seen = set()
    found = []
    for link in document.links:
        href = link["href"].strip()
        if not href or href.startswith("#"):
            continue
        if href.lower().startswith(("mailto:", "tel:", "javascript:", "data:")):
            continue
        url = urllib.parse.urljoin(page_url, href)
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in ("http", "https"):
            continue
        if not same_site(url, host):
            continue
        if parsed.path.lower().endswith(ASSET_SUFFIXES):
            continue
        key = parsed.path.rstrip("/") or "/"
        if key in seen:
            continue
        seen.add(key)
        found.append(
            {
                "text": link["text"] or parsed.path,
                "url": urllib.parse.urlunparse(parsed._replace(fragment="")),
                "path": key,
                "nav": bool(link.get("nav")),
            }
        )
        if len(found) >= limit:
            break
    return found


def decode_cloudflare(hex_blob):
    """Cloudflare's email-protection: the first byte is the XOR key."""

    try:
        raw = bytes.fromhex(hex_blob)
    except ValueError:
        return ""
    if not raw:
        return ""
    key = raw[0]
    decoded = "".join(chr(byte ^ key) for byte in raw[1:])
    return decoded if "@" in decoded else ""


def emails_in(document, html=""):
    """Every address the page exposes, split into publishable and not."""

    found = {}
    for address in list(document.mailtos) + EMAIL_RE.findall(html or ""):
        found.setdefault(address.lower(), "plain")
    for blob in CF_HEX_RE.findall(html or ""):
        decoded = decode_cloudflare(blob)
        if decoded:
            found.setdefault(decoded.lower(), "cloudflare")
    for local, domain in OBFUSCATED_RE.findall(document.text):
        domain = re.sub(r"\s*(?:\[dot\]|\(dot\))\s*", ".", domain, flags=re.I)
        found.setdefault(f"{local}@{domain}".lower(), "obfuscated")

    publishable, unpublishable = [], []
    for address, how in found.items():
        if any(noise in address for noise in EMAIL_NOISE):
            continue
        if not re.fullmatch(EMAIL_RE, address):
            continue
        if NOREPLY.search(address.split("@", 1)[0]):
            unpublishable.append({"address": address, "source": how})
        else:
            publishable.append({"address": address, "source": how})
    publishable.sort(key=lambda item: (item["source"] != "plain", item["address"]))
    unpublishable.sort(key=lambda item: item["address"])
    return publishable, unpublishable


def has_form(document):
    """A page collects input if it has a form, fields, or an embedded widget."""

    return bool(document.forms or document.inputs or document.iframes)


def looks_missing(title, body_text=""):
    """A page that answers 200 but reads like a not-found page."""

    return bool(SOFT_404.search(title or "") or SOFT_404.search((body_text or "")[:400]))
