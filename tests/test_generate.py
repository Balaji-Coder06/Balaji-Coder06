"""Regression test suite for Aurora Nexus GitHub Profile README generator.

Pure Python stdlib unittest suite — creates zero persistent fixtures or
generated artifacts inside the repository.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import generate as g  # noqa: E402

TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
    b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)


def make_days(count_fn, num_days: int = 365, start: dt.date = dt.date(2026, 1, 3)) -> list[dict]:
    return [
        {"date": (start + dt.timedelta(days=i)).isoformat(), "contributionCount": count_fn(i)}
        for i in range(num_days)
    ]


def gql_repo(name: str, stars: int = 0, lang: str = "JavaScript", topics: list[str] | None = None, fork: bool = False, archived: bool = False) -> dict:
    return {
        "name": name,
        "description": f"Description for {name}",
        "url": f"https://github.com/Balaji-Coder06/{name}",
        "homepageUrl": "https://weathersentinel.netlify.app/" if name == "Weather-Sentinel" else "",
        "stargazerCount": stars,
        "forkCount": 0,
        "isFork": fork,
        "isArchived": archived,
        "pushedAt": "2026-10-18T12:00:00Z",
        "updatedAt": "2026-10-23T12:00:00Z",
        "primaryLanguage": {"name": lang},
        "repositoryTopics": {"nodes": [{"topic": {"name": t}} for t in (topics or [])]},
        "languages": {"edges": [{"size": 1000, "node": {"name": lang}}]},
    }


def make_gql_body(days: list[dict], *, prs: int | None = 13, issues: int | None = 0, repos: list[dict] | None = None, has_next: bool = False, end_cursor: str | None = None, recent_prs: list[dict] | None = None) -> bytes:
    weeks = [{"contributionDays": days[i : i + 7]} for i in range(0, len(days), 7)]
    user: dict = {
        "login": "Balaji-Coder06",
        "name": "Balaji S",
        "bio": "",
        "location": "Chennai",
        "avatarUrl": "https://avatars.githubusercontent.com/u/181743701?v=4",
        "websiteUrl": "https://sbalajiportfolio.is-a.dev/",
        "socialAccounts": {"nodes": [{"provider": "LINKEDIN", "url": "https://www.linkedin.com/in/sbalaji0627"}]},
        "followers": {"totalCount": 22},
        "following": {"totalCount": 20},
        "repositories": {
            "totalCount": len(repos or []) + (2 if has_next else 0),
            "pageInfo": {"hasNextPage": has_next, "endCursor": end_cursor},
            "nodes": repos
            if repos is not None
            else [
                gql_repo("RailGuard", 0, "JavaScript"),
                gql_repo("Weather-Sentinel", 0, "TypeScript"),
                gql_repo("MHA-DokuWiki", 44, "HTML"),
                gql_repo("Campus-Connect", 1, "HTML"),
            ],
        },
        "contributionsCollection": {
            "contributionCalendar": {"totalContributions": sum(d["contributionCount"] for d in days), "weeks": weeks}
        },
    }
    if prs is not None:
        user["pullRequests"] = {"totalCount": prs}
    if issues is not None:
        user["issues"] = {"totalCount": issues}
    if recent_prs is not None:
        user["recentPRs"] = {"nodes": recent_prs}
    return json.dumps({"data": {"user": user}}).encode("utf-8")


def _inline_snap() -> dict:
    return {
        "user": {"login": "Balaji-Coder06", "name": "Balaji S", "bio": "", "location": "Chennai", "blog": "https://sbalajiportfolio.is-a.dev/", "public_repos": 21, "followers": 22, "following": 20},
        "repos": [
            {"name": "RailGuard", "description": "AI crack detection", "html_url": "https://github.com/Balaji-Coder06/RailGuard", "homepage": "", "stargazers_count": 0, "forks_count": 0, "fork": False, "archived": False, "language": "JavaScript", "pushed_at": "2026-10-18T00:00:00Z"},
            {"name": "Weather-Sentinel", "description": "Weather risk platform", "html_url": "https://github.com/Balaji-Coder06/Weather-Sentinel", "homepage": "https://weathersentinel.netlify.app/", "stargazers_count": 0, "forks_count": 0, "fork": False, "archived": False, "language": "TypeScript", "pushed_at": "2026-08-14T00:00:00Z"},
            {"name": "MHA-DokuWiki", "description": "Wiki clone", "html_url": "https://github.com/Balaji-Coder06/MHA-DokuWiki", "homepage": "https://balaji-coder06.github.io/MHA-DokuWiki/", "stargazers_count": 44, "forks_count": 0, "fork": False, "archived": False, "language": "HTML", "pushed_at": "2026-01-24T00:00:00Z"},
            {"name": "Campus-Connect", "description": "Discussion site", "html_url": "https://github.com/Balaji-Coder06/Campus-Connect", "homepage": "https://balaji-coder06.github.io/Campus-Connect/", "stargazers_count": 1, "forks_count": 0, "fork": False, "archived": False, "language": "HTML", "pushed_at": "2025-09-14T00:00:00Z"},
        ],
        "repo_languages": {
            "RailGuard": {"JavaScript": 1000, "Python": 500, "Dockerfile": 50},
            "Weather-Sentinel": {"TypeScript": 1000, "CSS": 200},
            "MHA-DokuWiki": {"HTML": 1000, "CSS": 300},
            "Campus-Connect": {"HTML": 1000, "CSS": 300, "JavaScript": 100},
        },
        "contribution_days": [{"date": (dt.date(2026, 1, 3) + dt.timedelta(days=i)).isoformat(), "count": i % 5} for i in range(365)],
        "pull_requests": 13,
        "issues": 0,
        "recent_prs": [
            {"number": 10829, "title": "Fix declaring types", "repo_full_name": "openrewrite/rewrite", "owner": "openrewrite", "url": "https://github.com/openrewrite/rewrite/pull/10829", "status": "OPEN", "created_at": "2026-12-31"},
        ],
    }


class TestCalendarValidation(unittest.TestCase):
    def _days(self, n: int, count: int = 1) -> list[g.ContributionDay]:
        return [g.ContributionDay((dt.date(2026, 1, 3) + dt.timedelta(days=i)).isoformat(), count) for i in range(n)]

    def test_exact_365_validation(self):
        self.assertFalse(g.is_complete_calendar([]))
        self.assertFalse(g.is_complete_calendar(self._days(300)))
        self.assertFalse(g.is_complete_calendar(self._days(364)))
        self.assertTrue(g.is_complete_calendar(self._days(365)))
        self.assertTrue(g.is_complete_calendar(self._days(365, count=0)))
        self.assertFalse(g.is_complete_calendar(self._days(366)))
        dupes = self._days(365)
        dupes[-1] = g.ContributionDay(dupes[-2].date, 1)
        self.assertFalse(g.is_complete_calendar(dupes))
        gapped = self._days(366)
        del gapped[100]
        self.assertFalse(g.is_complete_calendar(gapped))
        neg = self._days(365)
        neg[0] = g.ContributionDay(neg[0].date, -1)
        self.assertFalse(g.is_complete_calendar(neg))


class TestNexusFeatures(unittest.TestCase):
    def test_dynamic_project_discovery_and_exclusions(self):
        cfg = g.load_config()
        repos = [
            {"name": "Alpha", "stargazers_count": 5, "forks_count": 0, "fork": False, "archived": False, "topics": ["featured"], "language": "Rust", "html_url": "u", "pushed_at": "2026-12-01"},
            {"name": "Forked", "stargazers_count": 999, "forks_count": 0, "fork": True, "archived": False, "topics": ["featured"], "language": "Go", "html_url": "u"},
            {"name": "Archived", "stargazers_count": 999, "forks_count": 0, "fork": False, "archived": True, "topics": ["featured"], "language": "Go", "html_url": "u"},
            {"name": "RailGuard", "stargazers_count": 0, "forks_count": 0, "fork": False, "archived": False, "topics": [], "language": "JavaScript", "html_url": "u"},
            {"name": "Weather-Sentinel", "stargazers_count": 0, "forks_count": 0, "fork": False, "archived": False, "topics": [], "language": "TypeScript", "html_url": "u"},
        ]
        sel = g.select_featured_repos(repos, {}, "Balaji-Coder06", cfg, limit=4)
        names = [r.name for r in sel]
        self.assertEqual(names[0], "Alpha")
        self.assertNotIn("Forked", names)
        self.assertNotIn("Archived", names)
        self.assertIn("RailGuard", names)

    def test_language_bytes_exclude_forks_profile_and_configs(self):
        cfg = g.load_config()
        repos = [
            {"name": "A", "fork": False, "archived": False},
            {"name": "B_fork", "fork": True, "archived": False},
            {"name": "Balaji-Coder06", "fork": False, "archived": False},
        ]
        langs = {
            "A": {"Python": 1000, "Dockerfile": 500, "Shell": 200},
            "B_fork": {"Go": 99999},
            "Balaji-Coder06": {"Python": 50000},
        }
        totals, count, unavail = g.aggregate_language_bytes(repos, langs, "Balaji-Coder06", cfg)
        self.assertEqual(totals, {"Python": 1000})
        self.assertEqual(count, 1)
        self.assertEqual(unavail, 0)

    def test_language_unavailable_repos_tracked(self):
        cfg = g.load_config()
        repos = [{"name": "A", "fork": False, "archived": False}, {"name": "Missing", "fork": False, "archived": False}]
        totals, count, unavail = g.aggregate_language_bytes(repos, {"A": {"Python": 500}}, "Balaji-Coder06", cfg)
        self.assertEqual(totals, {"Python": 500})
        self.assertEqual(count, 1)
        self.assertEqual(unavail, 1)

    def test_readme_marker_sync_and_partial_preservation(self):
        with tempfile.TemporaryDirectory() as td:
            rm = pathlib.Path(td) / "README.md"
            rm.write_text(
                "<!-- AUTO:MISSIONS:START -->\nOLD_PR\n<!-- AUTO:MISSIONS:END -->\n"
                "<!-- AUTO:PROJECTS:START -->\nOLD_PROJ\n<!-- AUTO:PROJECTS:END -->\n"
                "<!-- AUTO:SOCIALS:START -->\nOLD_SOC\n<!-- AUTO:SOCIALS:END -->\n",
                encoding="utf-8",
            )
            # Partial profile (prs_synced=False, empty featured_repos, empty socials) must preserve old blocks
            empty_p = g.ProfileData(username="u", name="U", bio="", prs_synced=False, recent_prs=[], featured_repos=[], social_links={})
            self.assertFalse(g.update_readme_sections(rm, empty_p))
            self.assertIn("OLD_PR", rm.read_text(encoding="utf-8"))
            self.assertIn("OLD_PROJ", rm.read_text(encoding="utf-8"))
            self.assertIn("OLD_SOC", rm.read_text(encoding="utf-8"))

            # Full synced profile updates all 3 blocks cleanly
            full_p = g.load_from_snapshot(
                pathlib.Path(td) / "s.json" if False else self._write_temp_snap(pathlib.Path(td)),
                g.load_config(),
            )
            self.assertTrue(g.update_readme_sections(rm, full_p))
            txt = rm.read_text(encoding="utf-8")
            self.assertIn("openrewrite/rewrite#10829", txt)
            self.assertIn("project-railguard.svg", txt)
            self.assertIn("social-github.svg", txt)
            self.assertNotIn("OLD_PR", txt)

    def _write_temp_snap(self, td: pathlib.Path) -> pathlib.Path:
        sp = td / "s.json"
        sp.write_text(json.dumps(_inline_snap()), encoding="utf-8")
        return sp

    def test_pr_status_classification_and_private_exclusion(self):
        self.assertEqual(g.classify_pr_status("OPEN", merged=False, is_draft=False), "OPEN")
        self.assertEqual(g.classify_pr_status("CLOSED", merged=True, is_draft=False), "MERGED")
        self.assertEqual(g.classify_pr_status("CLOSED", merged=False, is_draft=False), "CLOSED")
        self.assertEqual(g.classify_pr_status("OPEN", merged=False, is_draft=True), "DRAFT")

        cfg = g.load_config()
        body = make_gql_body(
            make_days(lambda i: 1),
            recent_prs=[
                {"number": 1, "title": "Secret", "url": "u", "state": "OPEN", "isDraft": False, "createdAt": "2026-12-30", "updatedAt": "2026-12-30", "merged": False, "repository": {"nameWithOwner": "org/priv", "isPrivate": True, "owner": {"login": "org"}}},
                {"number": 2, "title": "Public", "url": "u", "state": "CLOSED", "isDraft": False, "createdAt": "2026-12-31", "updatedAt": "2026-12-31", "merged": True, "repository": {"nameWithOwner": "org/pub", "isPrivate": False, "owner": {"login": "org"}}},
            ],
        )
        with mock.patch.object(g, "http_request", side_effect=lambda u, **k: (body if "graphql" in u else TINY_PNG, 200, {})):
            p = g.fetch_via_graphql("Balaji-Coder06", "tok", cfg)
        self.assertEqual([x.repo_full_name for x in p.recent_prs], ["org/pub"])
        self.assertEqual(p.recent_prs[0].status, "MERGED")

    def test_milestones_strictly_earned_only(self):
        sparse = g.ProfileData(username="u", name="U", bio="", public_repos=2, total_stars=0, calendar_synced=True, calendar_complete=True, contribution_days=[g.ContributionDay((dt.date(2026, 1, 3) + dt.timedelta(days=i)).isoformat(), 0) for i in range(365)])
        self.assertEqual(g.compute_milestones(sparse), [])

    def test_streak_calculation_accuracy(self):
        days = [
            g.ContributionDay("2026-12-28", 1),
            g.ContributionDay("2026-12-29", 3),
            g.ContributionDay("2026-12-30", 0),
            g.ContributionDay("2026-12-31", 2),
            g.ContributionDay("2027-01-01", 4),
            g.ContributionDay("2027-01-02", 0),
        ]
        st = g.compute_calendar_stats(days)
        self.assertEqual(st["total"], 10)
        self.assertEqual(st["current_streak"], 2)
        self.assertEqual(st["longest_streak"], 2)


class TestReliabilityAndDeterminism(unittest.TestCase):
    def test_deterministic_dual_theme_output_across_hash_seeds(self):
        with tempfile.TemporaryDirectory() as td:
            snap = pathlib.Path(td) / "snap.json"
            snap.write_text(json.dumps(_inline_snap()), encoding="utf-8")
            d1, d2 = pathlib.Path(td) / "o1", pathlib.Path(td) / "o2"
            for seed, out in (("1", d1), ("99999", d2)):
                res = subprocess.run(
                    [sys.executable, str(REPO_ROOT / "scripts" / "generate.py"), "--input-json", str(snap), "--output-dir", str(out)],
                    env=dict(os.environ, PYTHONHASHSEED=seed),
                    capture_output=True, text=True, check=True,
                )
                self.assertEqual(res.returncode, 0)
            f1 = sorted(d1.rglob("*.svg"))
            f2 = sorted(d2.rglob("*.svg"))
            self.assertEqual(len(f1), 32)
            for a, b in zip(f1, f2):
                self.assertEqual(hashlib.sha256(a.read_bytes()).hexdigest(), hashlib.sha256(b.read_bytes()).hexdigest(), a.name)

    def test_auth_error_rate_limit_and_timeout_exit_nonzero(self):
        cfg_p = str(REPO_ROOT / "profile-config.json")
        cases = [
            urllib.error.HTTPError("https://api.github.com/graphql", 401, "Unauthorized", {}, io.BytesIO(b"Bad credentials")),
            urllib.error.HTTPError("https://api.github.com/graphql", 403, "Forbidden", {}, io.BytesIO(b"rate limit exceeded")),
            urllib.error.HTTPError("https://api.github.com/graphql", 429, "Too Many Requests", {}, io.BytesIO(b"")),
            urllib.error.URLError("timed out"),
        ]
        with tempfile.TemporaryDirectory() as td:
            out = pathlib.Path(td)
            for exc in cases:
                stderr = io.StringIO()
                with (
                    mock.patch.dict(os.environ, {"GITHUB_TOKEN": "tok", "GITHUB_ACTIONS": "true"}, clear=False),
                    mock.patch.object(g, "http_request", side_effect=exc),
                    mock.patch.object(sys, "argv", ["generate.py", "--username", "Balaji-Coder06", "--output-dir", str(out), "--config", cfg_p]),
                    mock.patch.object(sys, "stderr", stderr),
                ):
                    rc = g.main()
                self.assertEqual(rc, 1)
                self.assertIn("::error::", stderr.getvalue())

    def test_overwrite_protection_and_avatar_preservation(self):
        cfg = g.load_config()
        with tempfile.TemporaryDirectory() as td:
            out = pathlib.Path(td)
            full = make_gql_body(make_days(lambda i: 2), recent_prs=[])
            with mock.patch.object(g, "http_request", side_effect=lambda u, **k: (full if "graphql" in u else TINY_PNG, 200, {})):
                g.generate_all(g.fetch_via_graphql("Balaji-Coder06", "tok", cfg), out, cfg)
            city_ok = (out / "dark" / "city.svg").read_text(encoding="utf-8")
            hero_ok = (out / "dark" / "hero.svg").read_text(encoding="utf-8")
            self.assertIn("data:image/png;base64,", hero_ok)

            # Incomplete calendar + failed avatar download
            bad = make_gql_body(make_days(lambda i: 1, num_days=364), prs=None, issues=None)
            def fail_av(url, **kw):
                if "graphql" in url:
                    return bad, 200, {}
                raise urllib.error.URLError("timeout")
            with mock.patch.object(g, "http_request", side_effect=fail_av):
                bp = g.fetch_via_graphql("Balaji-Coder06", "tok", cfg)
                _, preserved = g.generate_all(bp, out, cfg)
            self.assertIn(out / "dark" / "city.svg", preserved)
            self.assertIn(out / "dark" / "stats.svg", preserved)
            self.assertEqual((out / "dark" / "city.svg").read_text(encoding="utf-8"), city_ok)
            self.assertIn("data:image/png;base64,", (out / "dark" / "hero.svg").read_text(encoding="utf-8"))

    def test_graphql_pagination_and_no_email_or_random_hash(self):
        src = (REPO_ROOT / "scripts" / "generate.py").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"\bhash\s*\(", src))
        for q in re.findall(r'query\(\$login: String!.*?\n    """', src, flags=re.DOTALL):
            self.assertNotIn("email", q)
        cfg = g.load_config()
        p1 = make_gql_body(make_days(lambda i: 1), repos=[gql_repo(f"r{i}", 1) for i in range(100)], has_next=True, end_cursor="C1")
        p2 = json.dumps({"data": {"user": {"repositories": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": [gql_repo(f"r{i}", 2) for i in range(100, 103)]}}}}).encode()
        n = {"c": 0}
        def fg(u, **k):
            if "graphql" in u:
                n["c"] += 1
                return (p1 if n["c"] == 1 else p2), 200, {}
            return TINY_PNG, 200, {}
        with mock.patch.object(g, "http_request", side_effect=fg):
            gp = g.fetch_via_graphql("Balaji-Coder06", "tok", cfg)
        self.assertEqual(n["c"], 2)
        self.assertEqual(gp.total_stars, 106)


class TestRepoAssetsAndWorkflow(unittest.TestCase):
    def test_all_dark_and_light_svgs_valid_xml(self):
        for mode in ("dark", "light"):
            svgs = list((REPO_ROOT / "assets" / mode).glob("*.svg"))
            self.assertEqual(len(svgs), 16, f"Expected 16 {mode} SVGs")
            for p in svgs:
                g.validate_svg(p.read_text(encoding="utf-8"))

    def test_readme_picture_links_and_no_pacman_or_live_label(self):
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("## Living Contribution City", readme)
        self.assertNotIn("The city I built this year", readme)
        self.assertNotIn("pacman-contribution-graph", readme)
        self.assertNotIn("readme-typing-svg", readme)
        self.assertNotIn("komarev.com", readme)
        self.assertIn("prefers-color-scheme: dark", readme)
        self.assertIn("prefers-color-scheme: light", readme)
        self.assertFalse((REPO_ROOT / ".github" / "workflows" / "pacman.yml").exists())
        # Ensure zero trailing/leading whitespace inside <a> tags around images
        self.assertIsNone(re.search(r'<a\s+[^>]+>\s+<picture>', readme))
        self.assertIsNone(re.search(r'</picture>\s+</a>', readme))

        wf = (REPO_ROOT / ".github" / "workflows" / "update-profile.yml").read_text(encoding="utf-8")
        self.assertIn("token: ${{ github.token }}", wf)
        self.assertEqual(wf.count("secrets.PROFILE_TOKEN"), 1)
        self.assertIn("--readme README.md", wf)
        self.assertIn("git add assets/ README.md", wf)
        self.assertIn("contents: write", wf)
        self.assertIn("[skip ci]", wf)
        for marker in ("MISSIONS", "PROJECTS", "SOCIALS"):
            self.assertIn(f"<!-- AUTO:{marker}:START -->", readme)
            self.assertIn(f"<!-- AUTO:{marker}:END -->", readme)
        # Zero hardcoded PR identifiers in production generator/config
        for fname in ("scripts/generate.py", "profile-config.json"):
            content = (REPO_ROOT / fname).read_text(encoding="utf-8")
            for pr_id in ("10829", "2066", "2065"):
                self.assertNotIn(pr_id, content, f"Hardcoded PR id {pr_id} found in {fname}")
        # All animations CSS-controlled so prefers-reduced-motion halts 100% of them
        for svg_p in (REPO_ROOT / "assets").rglob("*.svg"):
            self.assertNotIn("<animate", svg_p.read_text(encoding="utf-8"), svg_p.name)


if __name__ == "__main__":
    unittest.main(verbosity=2)
