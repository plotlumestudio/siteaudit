"""End to end tests against a local copy of a small business site.

Run with:  python -m unittest discover -s tests -v
"""

from __future__ import annotations

import functools
import http.server
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from siteaudit import parse  # noqa: E402
from siteaudit.audit import audit, normalize  # noqa: E402
from siteaudit.cli import main  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures" / "site"


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class FixtureSite:
    """Serves tests/fixtures/site on a free port for the length of a test."""

    def __enter__(self):
        handler = functools.partial(QuietHandler, directory=str(FIXTURES))
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


class ParseTests(unittest.TestCase):
    def test_title_and_links(self):
        html = (FIXTURES / "index.html").read_text()
        document = parse.parse(html)
        self.assertEqual(document.title, "Desert Peak Tree Care")
        hrefs = {link["href"] for link in document.links}
        self.assertIn("/services.html", hrefs)

    def test_nav_flag_marks_menu_links(self):
        document = parse.parse((FIXTURES / "index.html").read_text())
        about = [link for link in document.links if link["href"] == "/about.html"][0]
        self.assertTrue(about["nav"])

    def test_mailto_is_read_as_an_email(self):
        document = parse.parse((FIXTURES / "index.html").read_text())
        publishable, _ = parse.emails_in(document, (FIXTURES / "index.html").read_text())
        self.assertIn("info@desertpeak.example", [item["address"] for item in publishable])

    def test_cloudflare_address_is_decoded(self):
        html = (FIXTURES / "about.html").read_text()
        document = parse.parse(html)
        publishable, unpublishable = parse.emails_in(document, html)
        addresses = [item["address"] for item in publishable]
        self.assertIn("careers@desertpeak.example", addresses)
        self.assertIn("careers@desertpeak.example",
                      [item["address"] for item in publishable if item["source"] == "cloudflare"])
        self.assertIn("no-reply@desertpeak.example", [item["address"] for item in unpublishable])

    def test_obfuscated_address_is_understood(self):
        html = "<p>Write to sales [at] example-trees [dot] com</p>"
        publishable, _ = parse.emails_in(parse.parse(html), html)
        self.assertEqual([item["address"] for item in publishable], ["sales@example-trees.com"])

    def test_asset_and_external_links_are_skipped(self):
        document = parse.parse((FIXTURES / "index.html").read_text())
        urls = [link["url"] for link in parse.internal_links(document, "http://example.com/")]
        self.assertFalse([url for url in urls if url.endswith(".png")])
        self.assertFalse([url for url in urls if "flickr" in url])

    def test_form_detection(self):
        self.assertTrue(parse.has_form(parse.parse((FIXTURES / "quote.html").read_text())))
        self.assertFalse(parse.has_form(parse.parse((FIXTURES / "contact.html").read_text())))

    def test_soft_404_reads_from_the_title(self):
        self.assertTrue(parse.looks_missing("Page Not Found"))
        self.assertFalse(parse.looks_missing("Contact Desert Peak Tree Care"))


class AuditTests(unittest.TestCase):
    def test_full_audit(self):
        with FixtureSite() as site:
            report = audit(site.base, timeout=5, workers=4)

        self.assertEqual(report.status, 200)
        self.assertEqual(report.title, "Desert Peak Tree Care")
        self.assertFalse(report.error)

        broken = {link.url.rsplit("/", 1)[-1]: link.problem for link in report.broken}
        self.assertIn("services.html", broken)
        self.assertIn("HTTP 404", broken["services.html"])
        self.assertIn("gallery.html", broken)
        self.assertIn("soft 404", broken["gallery.html"])
        self.assertNotIn("about.html", broken)

        problems = {page.url.rsplit("/", 1)[-1]: page.problem for page in report.contacts}
        self.assertEqual(problems.get("contact.html"), "no form")
        self.assertEqual(problems.get("quote.html"), "")

        addresses = [item["address"] for item in report.emails]
        self.assertIn("info@desertpeak.example", addresses)
        self.assertIn("office@desertpeak.example", addresses)
        self.assertNotIn("no-reply@desertpeak.example", addresses)

        self.assertEqual(len(report.broken), 2)
        self.assertEqual(len(report.formless), 1)
        self.assertTrue(any(kind == "broken link" for kind, _ in report.findings))

    def test_clean_site_has_no_findings(self):
        with FixtureSite() as site:
            report = audit(f"{site.base}/quote.html", timeout=5, workers=2)
        self.assertEqual(report.broken, [])
        # The quote page carries no email and links nowhere but home, so the only
        # finding left is the missing address, which is correct for that page.
        self.assertEqual([kind for kind, _ in report.findings], ["no email"])

    def test_unreachable_site_is_reported_not_raised(self):
        report = audit("http://127.0.0.1:1", timeout=1, workers=1)
        self.assertTrue(report.error)
        self.assertEqual(report.findings[0][0], "unreachable")

    def test_normalize(self):
        self.assertEqual(normalize("example.com"), "https://example.com")
        self.assertEqual(normalize("http://example.com/"), "http://example.com/")


class CommandLineTests(unittest.TestCase):
    def test_cli_writes_json_and_csv(self):
        with FixtureSite() as site, tempfile.TemporaryDirectory() as tmp:
            json_path = Path(tmp) / "report.json"
            csv_path = Path(tmp) / "report.csv"
            code = main([
                site.base, "--json", str(json_path), "--csv", str(csv_path),
                "--timeout", "5", "--quiet",
            ])
            self.assertEqual(code, 0)
            payload = json.loads(json_path.read_text())
            self.assertEqual(payload["sites"][0]["broken_links"][0]["status"], 404)
            self.assertEqual(payload["sites"][0]["emails"][0]["address"], "info@desertpeak.example")
            rows = csv_path.read_text().strip().splitlines()
            self.assertEqual(len(rows), 2)
            self.assertTrue(rows[0].startswith("site,status,title"))
            self.assertIn("desertpeak.example", rows[1])

    def test_strict_exits_non_zero_on_findings(self):
        with FixtureSite() as site:
            code = main([site.base, "--strict", "--timeout", "5", "--quiet"])
        self.assertEqual(code, 1)

    def test_no_targets_is_a_usage_error(self):
        self.assertEqual(main(["--quiet"]), 2)


if __name__ == "__main__":
    unittest.main()
