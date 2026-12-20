"""Turning reports into something a person, a script or a spreadsheet can read."""

from __future__ import annotations

import csv
import json

from . import __version__


def verdict(report):
    """One line: what is wrong, or that nothing is."""

    if report.error:
        return "unreachable"
    problems = []
    if report.broken:
        problems.append(f"{len(report.broken)} broken link" + ("s" if len(report.broken) > 1 else ""))
    if report.formless:
        problems.append(
            f"{len(report.formless)} page" + ("s" if len(report.formless) > 1 else "")
            + " promising a form with none"
        )
    if not report.emails:
        problems.append("no contact email")
    return ", ".join(problems) if problems else "no problems found"


def text(report, show_ok=False):
    lines = []
    header = f"{report.site}  {report.status or '-'}  {report.title[:60]!r}"
    lines.append(header)
    if report.error:
        lines.append(f"  error    {report.error}")
        return lines

    broken = report.broken
    lines.append(f"  links    {report.links_checked} checked, {len(broken)} broken")
    for link in broken:
        lines.append(f"    broken   {link.text[:40]!r} -> {link.url}")
        lines.append(f"             {link.problem}")
    if show_ok:
        for link in report.links:
            if not link.broken:
                lines.append(f"    ok       {link.text[:40]!r} -> {link.url}")

    if report.contacts:
        lines.append(
            f"  forms    {len(report.contacts)} contact pages checked, "
            f"{len(report.formless)} with no form"
        )
        for page in report.contacts:
            if page.problem:
                lines.append(f"    {page.problem:<8} {page.text[:40]!r} -> {page.url}")
            elif show_ok:
                lines.append(
                    f"    ok       {page.text[:40]!r} -> {page.url} "
                    f"({page.forms} forms, {page.inputs} fields, {page.iframes} embeds)"
                )

    if report.emails:
        for item in report.emails[:3]:
            lines.append(f"  email    {item['address']} ({item['source']})")
    else:
        lines.append("  email    none found")
    for item in report.unpublishable[:2]:
        lines.append(f"           not for outreach: {item['address']}")

    for note in report.notes:
        lines.append(f"  note     {note}")
    lines.append(f"  verdict  {verdict(report)}")
    return lines


def banner():
    return f"siteaudit {__version__}"


def as_dict(report):
    return {
        "site": report.site,
        "url": report.url,
        "final_url": report.final_url,
        "status": report.status,
        "title": report.title,
        "error": report.error,
        "verdict": verdict(report),
        "notes": report.notes,
        "links_checked": report.links_checked,
        "broken_links": [
            {"text": link.text, "url": link.url, "status": link.status, "problem": link.problem}
            for link in report.broken
        ],
        "contact_pages": [
            {
                "text": page.text,
                "url": page.url,
                "status": page.status,
                "forms": page.forms,
                "inputs": page.inputs,
                "iframes": page.iframes,
                "problem": page.problem,
            }
            for page in report.contacts
        ],
        "emails": report.emails,
        "unpublishable_emails": report.unpublishable,
    }


def write_json(reports, path):
    payload = {"tool": "siteaudit", "version": __version__, "sites": [as_dict(r) for r in reports]}
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2)
        handle.write("\n")


CSV_FIELDS = [
    "site", "status", "title", "verdict", "broken_links", "broken_urls",
    "contact_pages", "pages_without_form", "email", "email_source", "error",
]


def write_csv(reports, path):
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for report in reports:
            writer.writerow(
                {
                    "site": report.site,
                    "status": report.status,
                    "title": report.title,
                    "verdict": verdict(report),
                    "broken_links": len(report.broken),
                    "broken_urls": " ".join(link.url for link in report.broken),
                    "contact_pages": len(report.contacts),
                    "pages_without_form": len(report.formless),
                    "email": report.email,
                    "email_source": report.emails[0]["source"] if report.emails else "",
                    "error": report.error,
                }
            )
