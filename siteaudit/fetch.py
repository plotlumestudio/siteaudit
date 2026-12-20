"""HTTP fetching, with the small amount of care a one-off audit needs."""

from __future__ import annotations

import gzip
import ssl
import time
import urllib.error
import urllib.request
import zlib
from dataclasses import dataclass

USER_AGENT = "siteaudit/0.1 (+https://github.com/plotlumestudio/siteaudit)"
MAX_BYTES = 1_500_000


@dataclass
class Page:
    """One fetched page. Every field is filled even when the fetch failed."""

    url: str
    final_url: str = ""
    status: int = 0
    html: str = ""
    error: str = ""
    content_type: str = ""
    elapsed: float = 0.0

    @property
    def ok(self) -> bool:
        return not self.error and 200 <= self.status < 400


def _describe(exc: Exception) -> str:
    if isinstance(exc, urllib.error.URLError) and getattr(exc, "reason", None):
        return str(exc.reason)
    return str(exc) or exc.__class__.__name__


def _decode(raw: bytes, content_type: str) -> str:
    charset = "utf-8"
    if "charset=" in content_type.lower():
        charset = content_type.lower().split("charset=", 1)[1].split(";")[0].strip() or "utf-8"
    try:
        return raw.decode(charset, "replace")
    except LookupError:
        return raw.decode("utf-8", "replace")


def _decompress(raw: bytes, encoding: str) -> bytes:
    encoding = (encoding or "").lower()
    try:
        if "gzip" in encoding:
            return gzip.decompress(raw)
        if "deflate" in encoding:
            return zlib.decompress(raw)
    except (OSError, zlib.error):
        pass
    return raw


def fetch(url, timeout=15.0, insecure=False, max_bytes=MAX_BYTES):
    """Fetch one URL. Never raises: a failure comes back as Page.error."""

    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5",
            "Accept-Encoding": "gzip, deflate",
            "Accept-Language": "en",
        },
    )
    context = ssl.create_default_context()
    if insecure:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE

    started = time.time()
    page = Page(url=url)
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=context) as response:
            page.status = response.status
            page.final_url = response.geturl()
            page.content_type = response.headers.get("Content-Type", "")
            raw = response.read(max_bytes)
            raw = _decompress(raw, response.headers.get("Content-Encoding", ""))
    except urllib.error.HTTPError as exc:
        page.status = exc.code
        page.final_url = exc.geturl() or url
        headers = exc.headers or {}
        page.content_type = headers.get("Content-Type", "") if hasattr(headers, "get") else ""
        try:
            raw = _decompress(exc.read(max_bytes), headers.get("Content-Encoding", ""))
        except Exception:  # noqa: BLE001 - a body we cannot read is not a crash
            raw = b""
    except Exception as exc:  # noqa: BLE001 - DNS, TLS, timeouts, resets
        page.error = _describe(exc)
        page.elapsed = time.time() - started
        return page

    page.elapsed = time.time() - started
    page.html = _decode(raw, page.content_type)
    return page
