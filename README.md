# siteaudit

You have a list of business websites to look at. Before you write to any of
them you want three facts about each: does the site work, does it actually let
people get in touch, and is there an email address you can write to. Checking
that by hand is five minutes a site, and nobody keeps doing it.

`siteaudit` checks those three things for one site or for a list of sites, and
prints one short block per site.

```
$ siteaudit http://127.0.0.1:35771
siteaudit 0.1.0
http://127.0.0.1:35771  200  'Desert Peak Tree Care'
  links    5 checked, 2 broken
    broken   'Services' -> http://127.0.0.1:35771/services.html
             HTTP 404
    broken   'Gallery' -> http://127.0.0.1:35771/gallery.html
             soft 404 (title: 'Page Not Found')
  forms    2 contact pages checked, 1 with no form
    no form  'Contact Us' -> http://127.0.0.1:35771/contact.html
  email    info@desertpeak.example (plain)
  email    office@desertpeak.example (cloudflare)
  verdict  2 broken links, 1 page promising a form with none
```

That is a real run, not a mock-up: it is the example site bundled in
`tests/fixtures`, served on localhost by the test suite's own web server. The
same report comes out for a live site, over HTTP or HTTPS. The text is
saved as `examples/example-report.txt`.

## Install

Needs Python 3.8 or newer. Standard library only, nothing to compile.

```bash
git clone https://github.com/plotlumestudio/siteaudit.git
cd siteaudit
pip install .
```

Or run it without installing:

```bash
python3 -m siteaudit example.com
```

## What it checks

**Links that do not work.** Every link on the homepage that points back at the
same site is requested once. A 4xx, a 5xx, a host that does not resolve and a
page that loads fine but says "Page Not Found" in the title are all reported.
The last one matters: plenty of sites answer `200 OK` for a page that no longer
exists, and a plain link checker calls that healthy.

**Pages that promise a form and have none.** Any link whose text or address
looks like contact, quote, estimate, booking, appointment or reservation is
opened. If the page has no form, no input field and no embedded widget, it is
reported. A page that loads a booking widget in an iframe counts as having a
way to get in touch, not as broken.

**The address you can actually write to.** Addresses are collected from plain
text, `mailto:` links, and Cloudflare's email obfuscation (the
`data-cfemail` / `email-protection#` hex, decoded). Addresses that belong to
the site builder rather than the business are dropped, and `no-reply` style
addresses are listed separately as not for outreach.

## Use it on a list

```bash
siteaudit --from domains.txt --csv prospects.csv --json prospects.json
```

`domains.txt` is one domain per line; blank lines and `#` comments are fine.
The CSV has one row per site, so it opens in any spreadsheet:

| site | status | broken_links | pages_without_form | email |
| --- | --- | --- | --- | --- |
| desertpeak.example | 200 | 2 | 1 | info@desertpeak.example |
| quietgarden.example | 200 | 0 | 0 | hello@quietgarden.example |

## Options

| Option | What it does |
| --- | --- |
| `--from FILE` | read domains from a file, one per line |
| `--json FILE` | write the full report as JSON |
| `--csv FILE` | write one row per site as CSV |
| `--max-links N` | check at most N links from the homepage (default 25) |
| `--timeout SECONDS` | per-request timeout (default 15) |
| `--workers N` | parallel requests (default 6) |
| `--show-ok` | list the links and pages that passed as well |
| `--insecure` | do not verify TLS certificates; expired certificates are common on small business sites |
| `--strict` | exit 1 if anything was found, for cron and CI |
| `--quiet` | no progress lines on stderr |

It uses `https://` first and falls back to `http://` if the site has no working
HTTPS, noting that in the report.

## What it will not claim

- **It reads the HTML, it does not run JavaScript.** A form that is drawn by
  JavaScript looks like a missing form to this tool. If you need that settled,
  a browser-based checker is the right tool; the same account has one called
  [linkrot](https://github.com/plotlumestudio/linkrot) for a deeper single-site
  report.
- **It checks the homepage and the contact pages it finds there.** Links that
  only exist on inner pages are not crawled. `--max-links` caps the work.
- **It does not judge design, speed or SEO.** It reports broken things, not
  opinions.
- **It does not send anything.** No forms are submitted, no emails are sent.
  It is a read-only pass: one homepage, up to 25 links, up to 3 contact pages.

Please leave `--workers` at a sensible number and run it against sites you have
a reason to look at. It identifies itself in the User-Agent.

## Tests

```bash
python -m unittest discover -s tests -v
```

15 tests. They start a local web server serving the example site in
`tests/fixtures` and assert on what the audit finds there: a link that returns
404, a link that returns 200 with a "Page Not Found" title, a contact page with
no form, a quote page with one, a plain `mailto:` address, a Cloudflare-encoded
address, an obfuscated address, and a `no-reply` address that must not be
treated as a contact. Nothing in the tests touches the internet.

## Licence

MIT.
