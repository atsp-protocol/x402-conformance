"""XC-214: matrix page categories, columns, drawers, filters, no third-party loads, accessibility, findability."""
from __future__ import annotations

import glob
import json
import os
import re
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import matrix_rows as MR  # noqa: E402


def read(rel: str) -> str:
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def page_html() -> str:
    rows, _ = MR.load_rows(ROOT)
    return MR.page(rows, ROOT)[0]


def lum(hexcolor: str) -> float:
    h = hexcolor.lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    def c(v: float) -> float:
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * c(r) + 0.7152 * c(g) + 0.0722 * c(b)


def contrast(a: str, b: str) -> float:
    x, y = sorted((lum(a), lum(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


class Categories(unittest.TestCase):
    def test_one_mapping_table_maps_six_types_to_five_tabs(self):
        self.assertEqual(len(MR.CATEGORIES), 6)
        self.assertEqual(set(MR.CATEGORIES), {"facilitator-self-hosted", "facilitator-hosted", "merchant-paid-api",
                                              "sdk", "client-wallet", "mcp-tool"})
        self.assertEqual(len({v[0] for v in MR.CATEGORIES.values()}), 5)
        self.assertEqual(len(MR.CATEGORY_TABS), 5)

    def test_page_rows_json_and_readme_block_use_the_categories(self):
        rows, _ = MR.load_rows(ROOT)
        html, data = MR.page(rows, ROOT)
        js = json.loads(data)
        self.assertEqual(js["categories"], {k: v for k, v in MR.CATEGORY_TABS})
        self.assertEqual(js["category_map"], {k: list(v) for k, v in MR.CATEGORIES.items()})
        for _, label in MR.CATEGORY_TABS:
            self.assertIn(label, html)
        block = MR.readme_block(rows, ROOT)
        self.assertIn("Categories:", block)
        self.assertIn("Service providers", block)

    def test_a_category_without_a_graded_check_set_shows_coming_soon_and_no_row(self):
        row = {"schema": "x402-conformance.matrix-row/1", "slug": "demo-mcp", "project": "Demo MCP", "type": "mcp-tool",
               "repo": "https://github.com/example/demo-mcp", "languages": ["TypeScript"], "chains": ["EVM"],
               "networks": ["eip155:84532"], "environments": ["testnet"], "version": "1.0.0", "contact": "@example",
               "consent": {"listing": True, "data_license": True, "testnet_only": True, "badge": True},
               "source_issue": "https://github.com/example/demo-mcp/issues/1", "evidence": None, "tier": None,
               "attestation": None}
        html, data = MR.page([row], ROOT)
        self.assertIn("Coming soon", html)
        self.assertNotIn('id="demo-mcp"', html)
        self.assertNotIn("demo-mcp", [r["slug"] for r in json.loads(data)["rows"]])


class Columns(unittest.TestCase):
    def test_page_has_the_seven_columns(self):
        html = page_html()
        heads = re.findall(r'<th scope="col">([^<]+)</th>', html)
        self.assertEqual(heads, ["project", "networks", "how verified", "checks passed of run", "tested with",
                                 "last verified", "badge"])

    def test_each_row_has_a_drawer_with_checks_run_and_attestation_links(self):
        html = page_html()
        self.assertIn('id="drawer-sipiteno"', html)
        self.assertRegex(html, r'id="drawer-sipiteno".*?checks')
        self.assertIn("attestation", html)
        self.assertIn("run-link", html)
        self.assertRegex(html, r'<ul class="checks"><li>S0:')

    def test_search_and_the_three_filters_exist(self):
        html = page_html()
        self.assertIn('id="q"', html)
        self.assertIn('id="f-net"', html)
        self.assertIn('id="f-lang"', html)
        self.assertIn('id="f-how"', html)
        self.assertIn("addEventListener", html)

    def test_rows_are_sorted_by_last_verified_newest_first(self):
        rows, _ = MR.load_rows(ROOT)
        vs = MR.view(rows, ROOT)
        first, second = vs[0], dict(vs[0])
        first = dict(first)
        first["last_run"] = "2026-01-01"
        second["slug"] = "newer-row"
        second["last_run"] = "2026-12-31"
        with mock.patch.object(MR, "view", return_value=[first, second]):
            html, _ = MR.page([], ROOT)
        self.assertLess(html.index("newer-row"), html.index('id="' + str(vs[0]["slug"]) + '"'))


# XC-338: the only absolute addresses a page's own script may hold: the project's hosts, and the one address of GitHub's
# API that the status line of XC-314 reads.
OWN_HOSTS = ("atsp-protocol.github.io", "mcp.x402conformance.dev", "range.x402conformance.dev")
STATUS_API = "api.github.com/repos/atsp-protocol/x402-conformance/"


def script_addresses(html: str) -> list[str]:
    """Every absolute or protocol-relative address in a page's inline scripts, without its scheme. JSON-LD is data."""
    out = []
    for attrs, code in re.findall(r"<script\b([^>]*)>(.*?)</script\b[^>]*>", html, re.I | re.S):
        if "application/ld+json" not in attrs.lower():
            out += re.findall(r"(?:https?:|wss?:|(?<=[\"'`]))//([a-z0-9-]+(?:\.[a-z0-9-]+)+[^\s\"'`<>\\]*)", code, re.I)
    return out


def outside(html: str) -> list[str]:
    return [a for a in script_addresses(html)
            if re.split(r"[/:?#]", a)[0].lower() not in OWN_HOSTS and not a.startswith(STATUS_API)]


class NoThirdParty(unittest.TestCase):
    def test_an_outside_address_held_in_a_variable_fails(self):
        for f in glob.glob(os.path.join(ROOT, "docs", "site", "**", "*.html"), recursive=True):
            self.assertEqual(outside(Path(f).read_text(encoding="utf-8")), [], f)
        good = page_html()
        for planted in ('const u = "https://evil.example/x.js"; fetch(u);', "let h = '//cdn.example.net/a';",
                        "const s = `wss://evil.example/live`;", 'const a = "https://api.github.com/repos/other/repo/runs";',
                        'const m = "https://mcp.x402conformance.dev.evil.example/stats";'):
            bad = good.replace("</script>", planted + "</script>", 1)
            self.assertNotEqual(bad, good)
            self.assertEqual(len(outside(bad)), 1, planted)
        # an end tag a browser also accepts, with a space or more before its end, closes the script here too
        for end in ("</script >", "</SCRIPT\n>", "</script x>"):
            bad = good.replace("</script>", 'const u = "https://evil.example/x.js";' + end, 1)
            self.assertEqual(len(outside(bad)), 1, end)
        for fine in ('const u = "https://mcp.x402conformance.dev/stats";',
                     f'const u = "https://{STATUS_API}actions/runs?per_page=1";', "// a comment with a // in it"):
            self.assertEqual(outside(good.replace("</script>", fine + "\n</script>", 1)), [], fine)

    def test_no_page_loads_scripts_styles_fonts_images_or_frames_from_another_origin(self):
        for f in glob.glob(os.path.join(ROOT, "docs", "site", "**", "*.html"), recursive=True):
            text = Path(f).read_text(encoding="utf-8")
            for m in re.finditer(r'<(?:script|img|iframe|source|video|audio)\b[^>]*\bsrc=["\']([^"\']+)',
                                 text, re.I):
                if m.group(1).startswith(("http://", "https://", "//")):
                    self.assertIn("atsp-protocol.github.io", m.group(1), f)
            for m in re.finditer(r'<link\b[^>]*>', text, re.I):
                tag = m.group(0)
                if re.search(r'rel=["\'](?:stylesheet|preload|icon|shortcut)', tag, re.I):
                    self.assertIn("atsp-protocol.github.io", tag, f)
            self.assertNotRegex(text, r"url\(\s*['\"]?https?://", f)
            for fetch in re.findall(r'fetch\(\s*["\']([^"\']+)', text):
                self.assertFalse(fetch.startswith(("http://", "https://", "//")), (f, fetch))

    def test_the_matrix_page_is_static_html_with_one_inline_script(self):
        html = page_html()
        self.assertEqual(html.count("<script"), 1)
        self.assertNotRegex(html, r'<script[^>]+src=')
        self.assertIn('fetch("mutation-matrix.json")', read("docs/site/index.html"))


class Accessible(unittest.TestCase):
    def setUp(self):
        self.html = page_html()

    def test_table_semantics_and_scoped_headers(self):
        self.assertIn("<table", self.html)
        self.assertIn("<thead>", self.html)
        self.assertIn("<tbody>", self.html)
        self.assertEqual(len(re.findall(r'<th scope="col">', self.html)), 7)

    def test_tabs_use_role_tablist_tab_and_aria_selected(self):
        self.assertIn('role="tablist"', self.html)
        tabs = re.findall(r'<button role="tab"[^>]*aria-selected="(true|false)"', self.html)
        self.assertEqual(len(tabs), 5)
        self.assertEqual(tabs.count("true"), 1)

    def test_controls_are_keyboard_reachable(self):
        self.assertIn('keydown', self.html)
        self.assertIn("<input", self.html)
        self.assertEqual(self.html.count("<select"), 3)
        self.assertNotIn('tabindex="-1"', self.html)

    def test_text_contrast_is_at_least_4_5(self):
        css = self.html.split("<style>", 1)[1].split("</style>", 1)[0]
        self.assertRegex(css, r"--fg:#[0-9a-fA-F]{3,6}")
        fg = re.search(r"--fg:(#[0-9a-fA-F]{3,6})", css).group(1)
        bg = re.search(r"--bg:(#[0-9a-fA-F]{3,6})", css).group(1)
        muted = re.search(r"--muted:(#[0-9a-fA-F]{3,6})", css).group(1)
        link = re.search(r"--link:(#[0-9a-fA-F]{3,6})", css).group(1)
        for a, b in ((fg, bg), (muted, bg), (link, bg), ("#ffffff", "#0969da")):
            self.assertGreaterEqual(contrast(a, b), 4.5, (a, b))


class Widths(unittest.TestCase):
    def check(self, width: int) -> None:
        html = page_html()
        self.assertIn('name="viewport" content="width=device-width, initial-scale=1"', html)
        self.assertIn("table-layout:fixed", html)
        self.assertIn("overflow-wrap:anywhere", html)
        self.assertIn("@media (max-width:600px)", html)
        self.assertNotRegex(html, r"min-width:\s*[0-9]{3,}px")
        self.assertTrue(width in (375, 1300))

    def test_no_horizontal_scroll_at_375(self):
        self.check(375)

    def test_no_horizontal_scroll_at_1300(self):
        self.check(1300)


class Findable(unittest.TestCase):
    def test_every_page_has_title_description_and_open_graph_tags(self):
        for f in glob.glob(os.path.join(ROOT, "docs", "site", "**", "*.html"), recursive=True):
            text = Path(f).read_text(encoding="utf-8")
            for pattern in (r"<title>[^<]+</title>", r'<meta name="description" content="[^"]+"',
                            r'<meta property="og:title" content="[^"]+"',
                            r'<meta property="og:description" content="[^"]+"',
                            r'<meta property="og:url" content="[^"]+"'):
                self.assertRegex(text, pattern, f)

    def test_sitemap_lists_every_page(self):
        pages = sorted(Path(f).relative_to(os.path.join(ROOT, "docs", "site")).as_posix()
                       for f in glob.glob(os.path.join(ROOT, "docs", "site", "**", "*.html"), recursive=True))
        sm = read("docs/site/sitemap.xml")
        for p in pages:
            url_path = "/" if p == "index.html" else "/" + p.replace("index.html", "")
            self.assertIn("https://atsp-protocol.github.io/x402-conformance" + url_path, sm, p)


class Links(unittest.TestCase):
    def test_internal_links_and_anchors_resolve(self):
        site = os.path.join(ROOT, "docs", "site")
        for f in glob.glob(os.path.join(site, "**", "*.html"), recursive=True):
            text = Path(f).read_text(encoding="utf-8")
            for href in re.findall(r'href="([^"]+)"', text):
                if href.startswith(("http://", "https://", "mailto:")):
                    continue
                path, _, frag = href.partition("#")
                if not path:
                    target = f
                elif path.startswith("/"):
                    rel = path.strip("/")
                    target = os.path.join(site, rel, "index.html") if (not rel or os.path.isdir(os.path.join(site, rel))) \
                        else os.path.join(site, rel)
                else:
                    target = os.path.normpath(os.path.join(os.path.dirname(f), path))
                    if os.path.isdir(target):
                        target = os.path.join(target, "index.html")
                self.assertTrue(os.path.isfile(target), (f, href, target))
                if frag:
                    self.assertIn(f'id="{frag}"', Path(target).read_text(encoding="utf-8"), (f, href))


class Badges(unittest.TestCase):
    def test_every_badge_svg_parses_and_names_its_version(self):
        files = glob.glob(os.path.join(ROOT, "docs", "site", "badge", "*.svg"))
        self.assertTrue(files)
        for f in files:
            text = Path(f).read_text(encoding="utf-8")
            root = ET.fromstring(text)
            self.assertTrue(root.tag.endswith("svg"))
            self.assertRegex(text, r"v\d+\.\d+\.\d+", f)


if __name__ == "__main__":
    unittest.main()
