"""Every link in the published site resolves under the site's own base.

The pages are served at https://atsp-protocol.github.io/x402-conformance/ (a project Pages site), so a root-relative
href such as /matrix/ goes to atsp-protocol.github.io/matrix/ and 404s (17 Dec 2026: the nav of /matrix/ and
/get-listed/ and the front page's two buttons did). Links inside the site are relative; each must name a page or file
that exists under docs/site. Absolute https:// links and in-page anchors are not checked here.
"""
import re
import unittest
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "docs" / "site"
HREF = re.compile(r'\bhref="([^"]*)"')


def pages():
    return sorted(SITE.rglob("*.html"))


def resolve(page, href):
    """The file a relative href on `page` names, or None when it leaves the site."""
    path = urlsplit(href).path
    target = (page.parent / path).resolve()
    try:
        target.relative_to(SITE.resolve())
    except ValueError:
        return None
    if path.endswith("/") or target.is_dir():
        target = target / "index.html"
    return target


class SiteLinks(unittest.TestCase):
    def test_there_are_pages(self):
        names = {p.relative_to(SITE).as_posix() for p in pages()}
        self.assertTrue({"index.html", "matrix/index.html", "get-listed/index.html"} <= names, names)

    def test_no_root_relative_href(self):
        bad = []
        for p in pages():
            for h in HREF.findall(p.read_text(encoding="utf-8")):
                if h.startswith("/") and not h.startswith("//"):
                    bad.append(f"{p.relative_to(SITE)}: {h}")
        self.assertEqual(bad, [], "root-relative links 404 on the project Pages site")

    def test_every_relative_href_names_a_file_in_the_site(self):
        bad = []
        for p in pages():
            for h in HREF.findall(p.read_text(encoding="utf-8")):
                if not h or h.startswith(("#", "/", "http://", "https://", "mailto:", "data:")) or "://" in h:
                    continue
                t = resolve(p, h)
                if t is None or not t.exists():
                    bad.append(f"{p.relative_to(SITE)}: {h}")
        self.assertEqual(bad, [])

    def test_matrix_and_get_listed_link_each_other_and_home(self):
        for page in ("matrix/index.html", "get-listed/index.html"):
            text = (SITE / page).read_text(encoding="utf-8")
            nav = re.search(r"<nav>(.*?)</nav>", text, re.S)
            self.assertIsNotNone(nav, page)
            targets = {resolve(SITE / page, h) for h in HREF.findall(nav.group(1))}
            want = {SITE.resolve() / "matrix" / "index.html", SITE.resolve() / "get-listed" / "index.html",
                    SITE.resolve() / "index.html"}
            self.assertEqual(targets, want, page)


    def test_every_page_carries_the_strings_the_signed_checks_read(self):
        # XC-214-AC06 and XC-215-AC05: every page under docs/site contains '/matrix/' and '/get-listed/' (a relative link
        # written './matrix/' or '../matrix/' carries it; a bare 'matrix/' does not, which #316 shipped on the front page)
        missing = [(p.relative_to(SITE).as_posix(), s) for p in pages() for s in ("/matrix/", "/get-listed/")
                   if s not in p.read_text(encoding="utf-8")]
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
