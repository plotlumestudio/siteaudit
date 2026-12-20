"""One site in, one report out."""

from __future__ import annotations

import re
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from . import parse
from .fetch import fetch

CONTACT_WORDS = re.compile(
    r"(contact|quote|estimate|enquir|inquir|book|schedul|appointment|reservation"
    r"|get\s+in\s+touch|talk\s+to\s+us)",
    re.I,
)

MAX_CONTACT_PAGES = 3


@dataclass
class LinkResult:
    text: str
    url: str
    status: int = 0
    error: str = ""
    final_url: str = ""
    title: str = ""
    problem: str = ""

    @property
    def broken(self):
        return bool(self.problem)


@dataclass
class ContactResult:
    text: str
    url: str
    status: int = 0
    error: str = ""
    forms: int = 0
    inputs: int = 0
    iframes: int = 0
    emails: list = field(default_factory=list)
    problem: str = ""


@dataclass
class Report:
    site: str
    url: str = ""
    final_url: str = ""
    status: int = 0
    title: str = ""
    error: str = ""
    links_checked: int = 0
    links: list = field(default_factory=list)
    contacts: list = field(default_factory=list)
    emails: list = field(default_factory=list)
    unpublishable: list = field(default_factory=list)
    notes: list = field(default_factory=list)

    @property
    def broken(self):
        return [link for link in self.links if link.broken]

    @property
    def formless(self):
        return [page for page in self.contacts if page.problem == "no form"]

    @property
    def email(self):
        return self.emails[0]["address"] if self.emails else ""

    @property
    def findings(self):
        """Every problem, as one short line each, worst first."""

        out = []
        if self.error:
            out.append(("unreachable", f"could not load {self.url or self.site}: {self.error}"))
            return out
        for link in self.broken:
            out.append(("broken link", f"{link.text[:40]!r} -> {link.url} ({link.problem})"))
        for page in self.contacts:
            if page.problem:
                out.append(
                    ("missing form", f"{page.text[:40]!r} -> {page.url} ({page.problem})")
                )
        if not self.emails:
            out.append(("no email", "no contact address found on the pages checked"))
        return out


def normalize(target):
    """Accept 'example.com', 'http://example.com' or a full URL."""

    target = (target or "").strip()
    if not target:
        raise ValueError("empty address")
    if not re.match(r"^https?://", target, re.I):
        target = "https://" + target
    return target


def _fetch_site(url, timeout, insecure):
    page = fetch(url, timeout=timeout, insecure=insecure)
    if page.error and url.startswith("https://"):
        # Plenty of small business sites still have no working HTTPS at all.
        fallback = fetch("http://" + url[len("https://"):], timeout=timeout, insecure=insecure)
        if not fallback.error:
            fallback.final_url = fallback.final_url or fallback.url
            return fallback, "no HTTPS"
    return page, ""


def _check_link(link, timeout, insecure):
    page = fetch(link["url"], timeout=timeout, insecure=insecure)
    result = LinkResult(
        text=link["text"], url=link["url"], status=page.status, error=page.error,
        final_url=page.final_url or link["url"],
    )
    if page.error:
        result.problem = f"unreachable: {page.error}"
        return result
    if page.status >= 400:
        result.problem = f"HTTP {page.status}"
        return result
    document = parse.parse(page.html)
    result.title = document.title
    if not document.title and parse.looks_missing("", document.text[:400]):
        result.problem = "soft 404 (page says it was not found)"
    elif parse.looks_missing(document.title):
        result.problem = f"soft 404 (title: {document.title[:40]!r})"
    return result


def _check_contact(link, timeout, insecure):
    page = fetch(link["url"], timeout=timeout, insecure=insecure)
    result = ContactResult(text=link["text"], url=link["url"], status=page.status, error=page.error)
    if page.error:
        result.problem = f"unreachable: {page.error}"
        return result
    if page.status >= 400:
        result.problem = f"HTTP {page.status}"
        return result
    document = parse.parse(page.html)
    result.forms = document.forms
    result.inputs = document.inputs
    result.iframes = len(document.iframes)
    publishable, _ = parse.emails_in(document, page.html)
    result.emails = publishable
    if not parse.has_form(document):
        result.problem = "no form"
    return result


def audit(target, max_links=25, timeout=15.0, insecure=False, workers=6, on_note=None):
    """Audit one site. Never raises for a network problem; the report says what happened."""

    note = on_note or (lambda _message: None)
    url = normalize(target)
    report = Report(site=target.strip(), url=url)

    home, warning = _fetch_site(url, timeout, insecure)
    if warning:
        report.notes.append(warning)
    report.final_url = home.final_url or url
    report.status = home.status
    if home.error:
        report.error = home.error
        return report

    document = parse.parse(home.html)
    report.title = document.title
    publishable, unpublishable = parse.emails_in(document, home.html)
    report.emails = list(publishable)
    report.unpublishable = list(unpublishable)

    links = parse.internal_links(document, report.final_url, limit=max_links)
    report.links_checked = len(links)
    note(f"checking {len(links)} internal links")

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        report.links = list(pool.map(lambda link: _check_link(link, timeout, insecure), links))

    contact_links = [
        link for link in links
        if CONTACT_WORDS.search(link["text"]) or CONTACT_WORDS.search(link["path"])
    ]
    contact_links.sort(key=lambda link: not link["nav"])
    contact_links = contact_links[:MAX_CONTACT_PAGES]
    if contact_links:
        note(f"checking {len(contact_links)} contact pages")
        with ThreadPoolExecutor(max_workers=max(1, min(workers, len(contact_links)))) as pool:
            report.contacts = list(
                pool.map(lambda link: _check_contact(link, timeout, insecure), contact_links)
            )

    known = {item["address"] for item in report.emails}
    for page in report.contacts:
        for item in page.emails:
            if item["address"] not in known:
                known.add(item["address"])
                report.emails.append(item)

    return report
