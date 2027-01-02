"""Regression test suite for Aurora Nexus profile generator.

Pure Python stdlib unittest suite — creates zero persistent fixtures or
generated artifacts inside the repository.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import os
import pathlib
import re
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import generate as g  # noqa: E402
from version_assets import version_assets


def make_days(count_fn, num_days: int = 365, start: dt.date = dt.date(2026, 1, 3)) -> list[dict]:
    return [
        {"date": (start + dt.timedelta(days=i)).isoformat(), "count": count_fn(i)} for i in range(num_days)
    ]


def make_public_contrib_html(days: list[dict]) -> str:
    rows = []
    for i, d in enumerate(days):
        tid = f"contribution-day-component-{i}"
        rows.append(f'<td id="{tid}" data-date="{d["date"]}" data-level="1"></td>')
        lbl = (
            "No contributions"
            if d["count"] == 0
            else f'{d["count"]} contribution{"s" if d["count"] != 1 else ""}'
        )
        rows.append(f'<tool-tip for="{tid}">{lbl} on {d["date"]}.</tool-tip>')
    return "\n".join(rows)


def _inline_snap() -> dict:
    return {
        "user": {
            "login": "Balaji-Coder06",
            "name": "Balaji S",
            "bio": "",
            "location": "Chennai",
            "blog": "https://sbalajiportfolio.is-a.dev/",
            "public_repos": 19,
            "followers": 22,
            "following": 20,
        },
        "repos": [
            {
                "name": "RailGuard",
                "description": "AI crack detection",
                "html_url": "https://github.com/Balaji-Coder06/RailGuard",
                "homepage": "",
                "stargazers_count": 0,
                "forks_count": 0,
                "fork": False,
                "archived": False,
                "language": "JavaScript",
                "pushed_at": "2026-10-18T00:00:00Z",
            },
            {
                "name": "Weather-Sentinel",
                "description": "Weather risk platform",
                "html_url": "https://github.com/Balaji-Coder06/Weather-Sentinel",
                "homepage": "https://weathersentinel.netlify.app/",
                "stargazers_count": 0,
                "forks_count": 0,
                "fork": False,
                "archived": False,
                "language": "TypeScript",
                "pushed_at": "2026-08-14T00:00:00Z",
            },
            {
                "name": "MHA-DokuWiki",
                "description": "Wiki clone",
                "html_url": "https://github.com/Balaji-Coder06/MHA-DokuWiki",
                "homepage": "https://balaji-coder06.github.io/MHA-DokuWiki/",
                "stargazers_count": 44,
                "forks_count": 0,
                "fork": False,
                "archived": False,
                "language": "HTML",
                "pushed_at": "2026-01-24T00:00:00Z",
            },
            {
                "name": "Campus-Connect",
                "description": "Discussion site",
                "html_url": "https://github.com/Balaji-Coder06/Campus-Connect",
                "homepage": "https://balaji-coder06.github.io/Campus-Connect/",
                "stargazers_count": 1,
                "forks_count": 0,
                "fork": False,
                "archived": False,
                "language": "HTML",
                "pushed_at": "2025-09-14T00:00:00Z",
            },
        ],
        "repo_languages": {
            "RailGuard": {"JavaScript": 1000, "Python": 500, "Dockerfile": 50},
            "Weather-Sentinel": {"TypeScript": 1000, "CSS": 200},
            "MHA-DokuWiki": {"HTML": 1000, "CSS": 300},
            "Campus-Connect": {"HTML": 1000, "CSS": 300, "JavaScript": 100},
        },
        "contribution_days": make_days(lambda i: i % 5),
        "pull_requests": 13,
        "issues": 0,
        "recent_prs": [
            {
                "number": 10829,
                "title": "Fix declaring types",
                "repo_full_name": "openrewrite/rewrite",
                "owner": "openrewrite",
                "url": "https://github.com/openrewrite/rewrite/pull/10829",
                "status": "OPEN",
                "created_at": "2026-12-31",
            },
            {
                "number": 71185,
                "title": "Focus border fix",
                "repo_full_name": "freeCodeCamp/freeCodeCamp",
                "owner": "freeCodeCamp",
                "url": "https://github.com/freeCodeCamp/freeCodeCamp/pull/71185",
                "status": "MERGED",
                "created_at": "2026-10-20",
            },
        ],
    }


class TestPublicContributionsAndIntegrity(unittest.TestCase):
    def test_parse_public_contributions_html_and_rolling_365(self):
        days = make_days(lambda i: 0 if i < 6 else (i % 4), num_days=371, start=dt.date(2025, 12, 28))
        html_src = make_public_contrib_html(days)
        parsed = g.parse_public_contributions_html(html_src)
        self.assertEqual(len(parsed), 371)
        tail = parsed[-365:]
        self.assertTrue(g.is_complete_calendar(tail))
        self.assertEqual(sum(d.count for d in tail), sum(d["count"] for d in days[-365:]))

    def test_exact_365_validation(self):
        def mk(n: int, c: int = 1):
            return [
                g.ContributionDay((dt.date(2026, 1, 3) + dt.timedelta(days=i)).isoformat(), c)
                for i in range(n)
            ]

        self.assertFalse(g.is_complete_calendar([]))
        self.assertFalse(g.is_complete_calendar(mk(364)))
        self.assertTrue(g.is_complete_calendar(mk(365)))
        self.assertTrue(g.is_complete_calendar(mk(365, c=0)))
        self.assertFalse(g.is_complete_calendar(mk(366)))

    def test_graphql_omits_private_contributions_and_email(self):
        src = (REPO_ROOT / "scripts" / "generate.py").read_text(encoding="utf-8")
        queries = re.findall(r'query\(\$login: String!.*?\n    """', src, flags=re.DOTALL)
        self.assertTrue(queries)
        for q in queries:
            self.assertNotIn("email", q)
            self.assertNotIn("contributionsCollection", q)

    def test_independent_portrait_preserved(self):
        portrait = REPO_ROOT / "assets" / "portrait.jpg"
        self.assertTrue(portrait.exists(), "Independent portrait assets/portrait.jpg must exist")
        uri = g.load_local_portrait_data_uri(portrait)
        self.assertTrue(uri.startswith("data:image/jpeg;base64,"))

    def test_fetch_graphql_uses_public_calendar_and_excludes_private_prs(self):
        cfg = g.load_config()
        gql_body = json.dumps(
            {
                "data": {
                    "user": {
                        "login": "Balaji-Coder06",
                        "name": "Balaji S",
                        "bio": "",
                        "location": "Chennai",
                        "avatarUrl": "https://avatars.githubusercontent.com/u/1?v=4",
                        "websiteUrl": "https://sbalajiportfolio.is-a.dev/",
                        "socialAccounts": {"nodes": []},
                        "followers": {"totalCount": 22},
                        "following": {"totalCount": 20},
                        "pullRequests": {"totalCount": 13},
                        "issues": {"totalCount": 0},
                        "recentPRs": {
                            "nodes": [
                                {
                                    "number": 1,
                                    "title": "Private",
                                    "url": "u",
                                    "state": "OPEN",
                                    "isDraft": False,
                                    "createdAt": "2026-12-30",
                                    "updatedAt": "2026-12-30",
                                    "merged": False,
                                    "repository": {
                                        "nameWithOwner": "org/priv",
                                        "isPrivate": True,
                                        "owner": {"login": "org"},
                                    },
                                },
                                {
                                    "number": 2,
                                    "title": "Public",
                                    "url": "u",
                                    "state": "CLOSED",
                                    "isDraft": False,
                                    "createdAt": "2026-12-31",
                                    "updatedAt": "2026-12-31",
                                    "merged": True,
                                    "repository": {
                                        "nameWithOwner": "org/pub",
                                        "isPrivate": False,
                                        "owner": {"login": "org"},
                                    },
                                },
                            ]
                        },
                        "repositories": {
                            "totalCount": 1,
                            "pageInfo": {"hasNextPage": False, "endCursor": None},
                            "nodes": [
                                {
                                    "name": "RailGuard",
                                    "description": "d",
                                    "url": "u",
                                    "homepageUrl": "",
                                    "stargazerCount": 0,
                                    "forkCount": 0,
                                    "isFork": False,
                                    "isArchived": False,
                                    "pushedAt": "2026-10-18T00:00:00Z",
                                    "updatedAt": "2026-10-18T00:00:00Z",
                                    "primaryLanguage": {"name": "JavaScript"},
                                    "repositoryTopics": {"nodes": []},
                                    "languages": {"edges": [{"size": 500, "node": {"name": "JavaScript"}}]},
                                }
                            ],
                        },
                    }
                }
            }
        ).encode("utf-8")
        pub_html = make_public_contrib_html(make_days(lambda i: 1 if i < 10 else 0)).encode("utf-8")

        def fake_http(url, **kw):
            if "graphql" in url:
                return gql_body, 200, {}
            if "/contributions" in url:
                return pub_html, 200, {}
            raise AssertionError(f"Unexpected URL {url}")

        with mock.patch.object(g, "http_request", side_effect=fake_http):
            p = g.fetch_via_graphql("Balaji-Coder06", "tok", cfg)

        self.assertEqual(p.calendar_source, "public")
        self.assertTrue(p.calendar_complete)
        self.assertEqual(sum(d.count for d in p.contribution_days), 10)
        self.assertEqual([pr.repo_full_name for pr in p.recent_prs], ["org/pub"])


class TestHybridAssetsAndReadme(unittest.TestCase):
    def test_milestones_completely_removed(self):
        self.assertFalse((REPO_ROOT / "assets" / "dark" / "milestones.svg").exists())
        self.assertFalse((REPO_ROOT / "assets" / "light" / "milestones.svg").exists())
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("Milestones", readme)
        self.assertNotIn("milestones.svg", readme)
        src = (REPO_ROOT / "scripts" / "generate.py").read_text(encoding="utf-8")
        self.assertNotIn("compute_milestones", src)
        self.assertNotIn("render_milestones_svg", src)

    def test_all_hybrid_assets_and_screenshots_present_and_sized(self):
        for mode in ("dark", "light"):
            d = REPO_ROOT / "assets" / mode
            for svg_name in ("skills.svg", "languages.svg"):
                p = d / svg_name
                self.assertTrue(p.exists(), f"Missing {p}")
                g.validate_svg(p.read_text(encoding="utf-8"))
            for gif_name in ("hero.gif", "city.gif"):
                p = d / gif_name
                self.assertTrue(p.exists(), f"Missing {p}")
                # Ensure camo-friendly size (< 2.5 MB each)
                self.assertLess(p.stat().st_size, 2_500_000, f"{p} too large")
            for png_name in ("hero-static.png", "city-static.png"):
                self.assertTrue((d / png_name).exists(), f"Missing {d / png_name}")

        for shot in ("railguard.jpg", "weather-sentinel.jpg", "mha-dokuwiki.jpg", "campus-connect.jpg"):
            self.assertTrue((REPO_ROOT / "assets" / "projects" / shot).exists(), f"Missing screenshot {shot}")

    def test_readme_structure_navigation_and_markers(self):
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        for heading in (
            "## About",
            "## Living Contribution City",
            "## Featured Projects",
            "## Open Source",
            "## Languages",
            "## Connect",
        ):
            self.assertIn(heading, readme)
        # Ensure Featured Projects appears before Open Source and Stats
        self.assertLess(readme.index("## Featured Projects"), readme.index("## Open Source"))
        self.assertLess(readme.index("## Open Source"), readme.index("## Languages"))
        # Ensure NO private counts or section numbering clutter
        self.assertNotIn("219 public contributions over", readme)
        self.assertNotIn("01 /", readme)
        # Static assets remain available outside the README.
        self.assertNotIn("hero-static.png", readme)
        self.assertNotIn("city-static.png", readme)
        # Ensure markers & direct PR links
        for m in ("PROJECTS", "MISSIONS", "SOCIALS"):
            self.assertIn(f"<!-- AUTO:{m}:START -->", readme)
            self.assertIn(f"<!-- AUTO:{m}:END -->", readme)
        if "external pull requests in the latest fetch" in readme:
            self.assertRegex(readme, r"https://github.com/[^/]+/[^/]+/pull/\d+")

    def test_light_mode_language_contrast_fixed(self):
        def lum(hex_c: str) -> float:
            h = hex_c.lstrip("#")
            rgb = [int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
            rgb = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
            return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]

        def cr(c1: str, c2: str) -> float:
            l1, l2 = lum(c1), lum(c2)
            return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)

        for lang, col in g.LIGHT_LANG_COLORS.items():
            self.assertGreaterEqual(cr(col, "#FFFFFF"), 4.5, f"Light color for {lang} ({col}) fails WCAG AA")
        for key in ("emerald", "cyan", "amber", "violet", "coral", "text_muted"):
            self.assertGreaterEqual(
                cr(g.THEMES["light"][key], "#FFFFFF"), 4.5, f"Light theme {key} fails WCAG AA"
            )

    def test_auth_error_exits_nonzero_without_overwriting(self):
        with tempfile.TemporaryDirectory() as td:
            exc = urllib.error.HTTPError(
                "https://api.github.com/graphql", 401, "Unauthorized", {}, io.BytesIO(b"Bad")
            )
            with (
                mock.patch.dict(os.environ, {"GITHUB_TOKEN": "tok", "GITHUB_ACTIONS": "true"}, clear=False),
                mock.patch.object(g, "http_request", side_effect=exc),
                mock.patch.object(
                    sys, "argv", ["generate.py", "--username", "Balaji-Coder06", "--output-dir", td]
                ),
                mock.patch.object(sys, "stderr", io.StringIO()),
            ):
                self.assertEqual(g.main(), 1)

    def test_workflow_integrity(self):
        wf = (REPO_ROOT / ".github" / "workflows" / "update-profile.yml").read_text(encoding="utf-8")
        self.assertIn("scripts/generate.py", wf)
        self.assertIn("scripts/render_media.mjs", wf)
        self.assertIn("assets/portrait.jpg", wf)
        self.assertIn("git add assets/", wf)
        self.assertIn("git add README.md", wf)
        self.assertLess(wf.index("git commit"), wf.index("python scripts/version_assets.py"))
        self.assertIn('cron: "*/5 * * * *"', wf)
        self.assertIn("python scripts/version_assets.py", wf)
        self.assertIn("[skip ci]", wf)

    def test_snapshot_generation_and_readme_update(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = pathlib.Path(td)
            snap_p = td_p / "snap.json"
            snap_p.write_text(json.dumps(_inline_snap()), encoding="utf-8")
            p = g.load_from_snapshot(snap_p, g.load_config())
            written = g.generate_svgs(p, td_p / "assets", g.load_config())
            self.assertEqual(len(written), 76)
            self.assertEqual(set(written), set((td_p / "assets").rglob("*.svg")))
            rm = td_p / "README.md"
            rm.write_text(
                "<!-- AUTO:PROJECTS:START -->\nOLD\n<!-- AUTO:PROJECTS:END -->\n"
                "<!-- AUTO:MISSIONS:START -->\nOLD\n<!-- AUTO:MISSIONS:END -->\n"
                "<!-- AUTO:SOCIALS:START -->\nOLD\n<!-- AUTO:SOCIALS:END -->\n",
                encoding="utf-8",
            )
            self.assertTrue(g.update_readme_sections(rm, p))
            txt = rm.read_text(encoding="utf-8")
            self.assertIn("RailGuard", txt)
            self.assertIn("openrewrite/rewrite#10829", txt)
            self.assertNotIn("OLD", txt)


class TestAuroraNexus(unittest.TestCase):
    def test_streaks_cross_year_and_allow_today(self):
        days = [
            g.ContributionDay(str(dt.date(2026, 12, 26) + dt.timedelta(days=i)), n)
            for i, n in enumerate([1, 2, 0, 0, 1, 2, 3, 4, 0])
        ]
        current, longest = g.streaks(days)
        self.assertEqual(current, days[4:8])
        self.assertEqual(longest, current)
        self.assertEqual(g.streaks(days[:4]), ([], days[:2]))
        self.assertEqual(g.streaks(days[2:4]), ([], []))

    def test_project_actions_and_fallback(self):
        cfg = g.load_config()
        raw = _inline_snap()["repos"][:1]
        for override in ("", "https://example.org/app"):
            cfg["repo_metadata_overrides"]["RailGuard"]["live_url"] = override
            repo = g.select_featured_repos(raw, {}, "user", cfg)[0]
            body = g.build_projects_markdown(g.ProfileData("user", "Test", "", featured_repos=[repo]))
            self.assertEqual(re.findall(r'href="([^"]+)"', body), [repo.url, override or repo.url, repo.url])
            self.assertNotIn("source</a>", body)
            self.assertIn("railguard-live.svg", body)
            self.assertIn("railguard-code.svg", body)

    def test_card_motion_and_removed_sections(self):
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf8")
        for text in (
            "Static images and calendar details",
            "Stats & Languages",
            "Language shares use",
            'href="#about',
        ):
            self.assertNotIn(text, readme)
        for file in (
            "skills",
            "languages",
            "project-railguard",
            "project-weather-sentinel",
            "project-mha-dokuwiki",
            "project-campus-connect",
        ):
            svg = (REPO_ROOT / "assets" / "dark" / (file + ".svg")).read_text(encoding="utf8")
            self.assertIn("animateTransform", svg)
            if file == "languages":
                self.assertIn('attributeName="stroke-dasharray"', svg)
                self.assertNotIn('width="14" height="14"', svg)
                self.assertNotIn("Code repos", svg)

    def test_snapshot_pins_all_sources_and_moves_only_on_new_revision(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            asset = root / "assets" / "hero.gif"
            asset.parent.mkdir()
            asset.write_bytes(b"first")
            readme = root / "README.md"
            readme.write_text('<source srcset="./assets/hero.gif"/><img src="./assets/hero.gif"/>')
            version_assets(readme, "owner/profile", "a" * 40)
            first = readme.read_text()
            self.assertEqual(first.count("https://raw.githubusercontent.com/owner/profile/" + "a" * 40), 2)
            version_assets(readme, "owner/profile", "a" * 40)
            self.assertEqual(first, readme.read_text())
            version_assets(readme, "owner/profile", "b" * 40)
            self.assertEqual(readme.read_text().count("b" * 40), 2)
            with self.assertRaises(ValueError):
                version_assets(readme, "owner/profile", "main")

    def test_theme_media_and_static_fallbacks(self):
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf8")
        self.assertNotIn("prefers-reduced-motion: reduce", readme)
        for name in ("hero", "city"):
            animated = g.picture(f"{name}.gif", name)
            self.assertEqual(animated.count(".gif"), 5)
            self.assertNotIn(".png", animated)
            self.assertNotIn(f"{name}-static.png", readme)
        self.assertNotIn("<table", readme)
        sources = re.findall(r'(?:src|srcset)="[^"]*?/(assets/[^"]+)"', readme)
        self.assertTrue(sources)
        for src in sources:
            self.assertTrue((REPO_ROOT / src.split("?")[0]).is_file(), src)
        for theme in ("dark", "light"):
            for path in ("", "mobile"):
                for name in ("hero", "city"):
                    root = REPO_ROOT / "assets" / theme / path
                    gif = (root / f"{name}.gif").read_bytes()
                    png = (root / f"{name}-static.png").read_bytes()
                    self.assertIn(b"NETSCAPE2.0\x03\x01\x00\x00", gif)
                    self.assertGreater(gif.count(b"\x21\xf9\x04"), 24)
                    self.assertLess(len(gif), 2_500_000)
                    for i in range(2):
                        self.assertEqual(
                            int.from_bytes(gif[6 + i * 2 : 8 + i * 2], "little"),
                            int.from_bytes(png[16 + i * 4 : 20 + i * 4], "big"),
                        )

    def test_sync_and_partial_response(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            snap = root / "snapshot.json"
            snap.write_text(json.dumps(_inline_snap()), encoding="utf8")
            cfg = g.load_config()
            profile = g.load_from_snapshot(snap, cfg)
            readme = root / "README.md"
            readme.write_bytes((REPO_ROOT / "README.md").read_bytes())
            g.update_readme_sections(readme, profile, cfg)
            self.assertFalse(g.update_readme_sections(readme, profile, cfg))
            old = readme.read_bytes()
            profile.prs_synced = False
            profile.recent_prs = []
            profile.calendar_complete = False
            profile.contribution_days = []
            profile.language_unavailable_count = 1
            profile.language_bytes = {"Java": 1}
            self.assertFalse(g.build_media_payload(profile, cfg)["calendar_synced"])
            self.assertFalse(g.update_readme_sections(readme, profile, cfg))
            self.assertEqual(old, readme.read_bytes())
            cfg["about_summary"] = "Test <script>"
            self.assertTrue(g.update_readme_sections(readme, profile, cfg))
            self.assertIn("Test &lt;script&gt;", readme.read_text(encoding="utf8"))

    def test_reactor_uses_code_bytes(self):
        p = g.ProfileData("user", "Test", "", language_bytes={"Java": 3, "CSS": 1})
        for mobile in (False, True):
            svg = g.render_languages_svg(p, g.THEMES["light"], mobile)
            self.assertIn('stroke-dasharray="75.0 25.0"', svg)
            self.assertIn("25.0%", svg)

    def test_external_log_only_and_link_safety(self):
        prs = [
            g.PullRequestItem(
                i,
                "<test>",
                "org/repo",
                "org",
                f"https://github.com/org/repo/pull/{i}",
                "MERGED",
                "2026-01-01",
                is_external=i != 0,
            )
            for i in range(7)
        ]
        p = g.ProfileData("user", "Test", "", recent_prs=prs)
        log = g.build_missions_markdown(p)
        self.assertIn("5 of 6", log)
        self.assertIn("6 merged", log)
        self.assertIn("<details>", log)
        self.assertNotIn("repo#0", log)
        self.assertNotIn("<test>", log)
        self.assertEqual(g.link("javascript:alert(1)", "safe"), "safe")

    def test_unknown_calendar_text_rejected(self):
        with self.assertRaises(ValueError):
            g.parse_public_contributions_html(
                make_public_contrib_html(make_days(lambda _: 1, 1)).replace("1 contribution", "Unknown")
            )

    def test_featured_discovery(self):
        snap = _inline_snap()
        snap["repos"].append({"name": "NewProject", "topics": ["featured"]})
        cards = g.select_featured_repos(snap["repos"], snap["repo_languages"], "user", g.load_config())
        self.assertEqual(cards[0].name, "NewProject")
        self.assertEqual(len(cards), 4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
