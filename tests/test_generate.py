"""Regression tests for Aurora Emerald GitHub Profile README generator.

Self-contained stdlib unittest suite — creates no persistent fixtures or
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


def graphql_repo_node(name: str, stars: int = 0, lang: str = "JavaScript") -> dict:
    return {
        "name": name,
        "description": f"Description for {name}",
        "url": f"https://github.com/Balaji-Coder06/{name}",
        "homepageUrl": "https://weathersentinel.netlify.app/" if name == "Weather-Sentinel" else "",
        "stargazerCount": stars,
        "forkCount": 0,
        "isFork": False,
        "isArchived": False,
        "primaryLanguage": {"name": lang},
        "languages": {"edges": [{"size": 1000, "node": {"name": lang}}]},
    }


def make_graphql_body(
    days: list[dict],
    *,
    prs: int | None = 12,
    issues: int | None = 5,
    repos: list[dict] | None = None,
    has_next: bool = False,
    end_cursor: str | None = None,
) -> bytes:
    weeks = [{"contributionDays": days[i : i + 7]} for i in range(0, len(days), 7)]
    user: dict = {
        "login": "Balaji-Coder06",
        "name": "Balaji S",
        "bio": "",
        "avatarUrl": "https://avatars.githubusercontent.com/u/181743701?v=4",
        "websiteUrl": "https://sbalajiportfolio.is-a.dev/",
        "followers": {"totalCount": 22},
        "following": {"totalCount": 20},
        "repositories": {
            "totalCount": len(repos or []) + (2 if has_next else 0),
            "pageInfo": {"hasNextPage": has_next, "endCursor": end_cursor},
            "nodes": repos
            if repos is not None
            else [
                graphql_repo_node("RailGuard", 0, "JavaScript"),
                graphql_repo_node("Weather-Sentinel", 0, "TypeScript"),
                graphql_repo_node("MHA-DokuWiki", 44, "HTML"),
                graphql_repo_node("Campus-Connect", 1, "HTML"),
            ],
        },
        "contributionsCollection": {
            "contributionCalendar": {
                "totalContributions": sum(d["contributionCount"] for d in days),
                "weeks": weeks,
            }
        },
    }
    if prs is not None:
        user["pullRequests"] = {"totalCount": prs}
    if issues is not None:
        user["issues"] = {"totalCount": issues}
    return json.dumps({"data": {"user": user}}).encode("utf-8")


def _inline_snapshot() -> dict:
    return {
        "user": {
            "login": "Balaji-Coder06",
            "name": "Balaji S",
            "bio": "",
            "blog": "https://sbalajiportfolio.is-a.dev/",
            "public_repos": 21,
            "followers": 22,
            "following": 20,
            "avatar_url": "",
        },
        "repos": [
            {
                "name": "RailGuard",
                "description": "AI BASED RAILWAY TRACK DEFECT(CRACK) DETECTION",
                "html_url": "https://github.com/Balaji-Coder06/RailGuard",
                "homepage": "",
                "stargazers_count": 0,
                "forks_count": 0,
                "fork": False,
                "archived": False,
                "language": "JavaScript",
            },
            {
                "name": "Weather-Sentinel",
                "description": "Weather Sentinel platform",
                "html_url": "https://github.com/Balaji-Coder06/Weather-Sentinel",
                "homepage": "https://weathersentinel.netlify.app/",
                "stargazers_count": 0,
                "forks_count": 0,
                "fork": False,
                "archived": False,
                "language": "TypeScript",
            },
            {
                "name": "MHA-DokuWiki",
                "description": "Fan wiki clone",
                "html_url": "https://github.com/Balaji-Coder06/MHA-DokuWiki",
                "homepage": "https://balaji-coder06.github.io/MHA-DokuWiki/",
                "stargazers_count": 44,
                "forks_count": 0,
                "fork": False,
                "archived": False,
                "language": "HTML",
            },
            {
                "name": "Campus-Connect",
                "description": "An inter-college discussion website",
                "html_url": "https://github.com/Balaji-Coder06/Campus-Connect",
                "homepage": "https://balaji-coder06.github.io/Campus-Connect/",
                "stargazers_count": 1,
                "forks_count": 0,
                "fork": False,
                "archived": False,
                "language": "HTML",
            },
        ],
        "repo_languages": {
            "RailGuard": {"JavaScript": 1000, "Python": 500, "CSS": 100, "Dockerfile": 50},
            "Weather-Sentinel": {"TypeScript": 1000, "CSS": 200},
            "MHA-DokuWiki": {"HTML": 1000, "CSS": 400},
            "Campus-Connect": {"HTML": 1000, "CSS": 400, "JavaScript": 100},
        },
        "top_languages": ["TypeScript", "JavaScript", "Python", "Java"],
        "contribution_days": [
            {"date": (dt.date(2026, 1, 3) + dt.timedelta(days=i)).isoformat(), "count": i % 4}
            for i in range(365)
        ],
        "pull_requests": 10,
        "issues": 5,
    }


class TestCalendarValidation(unittest.TestCase):
    def _cont_days(self, n: int, start: dt.date = dt.date(2026, 1, 3), count: int = 1) -> list[g.ContributionDay]:
        return [
            g.ContributionDay(date=(start + dt.timedelta(days=i)).isoformat(), count=count)
            for i in range(n)
        ]

    def test_empty_calendar_rejected(self):
        self.assertFalse(g.is_complete_calendar([]))

    def test_300_day_calendar_rejected(self):
        self.assertFalse(g.is_complete_calendar(self._cont_days(300)))

    def test_364_day_calendar_rejected(self):
        self.assertFalse(g.is_complete_calendar(self._cont_days(364)))

    def test_365_day_calendar_accepted(self):
        self.assertTrue(g.is_complete_calendar(self._cont_days(365)))

    def test_365_day_all_zero_calendar_accepted(self):
        self.assertTrue(g.is_complete_calendar(self._cont_days(365, count=0)))

    def test_366_day_calendar_rejected(self):
        self.assertFalse(g.is_complete_calendar(self._cont_days(366)))

    def test_duplicate_date_calendar_rejected(self):
        days = self._cont_days(365)
        days[-1] = g.ContributionDay(date=days[-2].date, count=2)
        self.assertEqual(len(days), 365)
        self.assertFalse(g.is_complete_calendar(days))

    def test_missing_date_gap_calendar_rejected(self):
        # 365 unique entries spanning 366 calendar days (1 missing date in the middle)
        days = self._cont_days(366)
        del days[180]
        self.assertEqual(len(days), 365)
        self.assertFalse(g.is_complete_calendar(days))

    def test_negative_count_rejected(self):
        days = self._cont_days(365)
        days[10] = g.ContributionDay(date=days[10].date, count=-1)
        self.assertFalse(g.is_complete_calendar(days))

    def test_incomplete_calendars_cannot_overwrite_valid_assets(self):
        incomplete_cases = [
            ("300_days", self._cont_days(300)),
            ("364_days", self._cont_days(364)),
            ("duplicate_date", self._cont_days(364) + [g.ContributionDay(date="2026-01-03", count=1)]),
            ("missing_date", [d for i, d in enumerate(self._cont_days(366)) if i != 100]),
        ]
        with tempfile.TemporaryDirectory() as td:
            out = pathlib.Path(td)
            full_body = make_graphql_body(make_days(lambda i: 3), prs=20, issues=9)
            with mock.patch.object(g, "http_request", side_effect=lambda u, **k: (full_body if "graphql" in u else TINY_PNG, 200, {})):
                valid_p = g.fetch_via_graphql("Balaji-Coder06", "tok")
                g.generate_all(valid_p, out)
            city_before = (out / "contribution-city.svg").read_text(encoding="utf-8")
            stats_before = (out / "stats.svg").read_text(encoding="utf-8")

            for label, bad_days in incomplete_cases:
                with self.subTest(case=label):
                    raw_days = [{"date": d.date, "contributionCount": d.count} for d in bad_days]
                    bad_body = make_graphql_body(raw_days, prs=20, issues=9)
                    with mock.patch.object(g, "http_request", side_effect=lambda u, **k: (bad_body if "graphql" in u else TINY_PNG, 200, {})):
                        bad_p = g.fetch_via_graphql("Balaji-Coder06", "tok")
                        self.assertFalse(bad_p.calendar_complete)
                        _, preserved = g.generate_all(bad_p, out)
                    self.assertIn(out / "contribution-city.svg", preserved)
                    self.assertIn(out / "stats.svg", preserved)
                    self.assertEqual((out / "contribution-city.svg").read_text(encoding="utf-8"), city_before)
                    self.assertEqual((out / "stats.svg").read_text(encoding="utf-8"), stats_before)


class TestGeneratorReliability(unittest.TestCase):
    def test_graphql_query_omits_email_and_no_random_hash(self):
        src = (REPO_ROOT / "scripts" / "generate.py").read_text(encoding="utf-8")
        queries = re.findall(r'query\(\$login: String!.*?\n    """', src, flags=re.DOTALL)
        self.assertGreaterEqual(len(queries), 2)
        for q in queries:
            self.assertNotIn("email", q, "GraphQL query must not request User.email")
        self.assertIsNone(re.search(r"\bhash\s*\(", src), "Found randomized hash() call")

    def test_complete_graphql_response_and_avatar_embedding(self):
        days = make_days(lambda i: 2 if i % 2 == 0 else 0)
        body = make_graphql_body(days, prs=15, issues=7)
        with mock.patch.object(g, "http_request", side_effect=lambda u, **k: (body if "graphql" in u else TINY_PNG, 200, {})):
            p = g.fetch_via_graphql("Balaji-Coder06", "fake-token")
            self.assertTrue(p.calendar_synced)
            self.assertTrue(p.calendar_complete)
            self.assertEqual(p.pull_requests, 15)
            self.assertEqual(p.issues, 7)
            self.assertEqual(p.social_links["email"], "sbalaji272006@gmail.com")
            self.assertTrue(p.avatar_data_uri.startswith("data:image/png;base64,"))
            with tempfile.TemporaryDirectory() as td:
                out = pathlib.Path(td)
                written, preserved = g.generate_all(p, out)
                self.assertEqual(len(preserved), 0)
                self.assertEqual(len(written), 12)
                self.assertIn("All-time authored PRs", (out / "stats.svg").read_text(encoding="utf-8"))
                self.assertIn("365d ·", (out / "stats.svg").read_text(encoding="utf-8"))
                self.assertNotIn(g.UNSYNCED_CITY_MARKER, (out / "contribution-city.svg").read_text(encoding="utf-8"))

    def test_partial_graphql_response_preserves_valid_assets(self):
        with tempfile.TemporaryDirectory() as td:
            out = pathlib.Path(td)
            full_body = make_graphql_body(make_days(lambda i: 3), prs=20, issues=9)
            with mock.patch.object(g, "http_request", side_effect=lambda u, **k: (full_body if "graphql" in u else TINY_PNG, 200, {})):
                g.generate_all(g.fetch_via_graphql("Balaji-Coder06", "tok"), out)
            city_before = (out / "contribution-city.svg").read_text(encoding="utf-8")
            stats_before = (out / "stats.svg").read_text(encoding="utf-8")

            part_body = make_graphql_body(make_days(lambda i: 1, num_days=365), prs=None, issues=None)
            with mock.patch.object(g, "http_request", side_effect=lambda u, **k: (part_body if "graphql" in u else TINY_PNG, 200, {})):
                part_p = g.fetch_via_graphql("Balaji-Coder06", "tok")
                _, preserved = g.generate_all(part_p, out)
            self.assertIn(out / "stats.svg", preserved)
            self.assertEqual((out / "stats.svg").read_text(encoding="utf-8"), stats_before)
            self.assertNotEqual(city_before, "")

    def test_auth_failure_rate_limit_and_timeout_exit_nonzero(self):
        cases = [
            ("401", urllib.error.HTTPError("https://api.github.com/graphql", 401, "Unauthorized", {}, io.BytesIO(b"Bad credentials"))),
            ("403_rl", urllib.error.HTTPError("https://api.github.com/graphql", 403, "Forbidden", {}, io.BytesIO(b"API rate limit exceeded"))),
            ("429", urllib.error.HTTPError("https://api.github.com/graphql", 429, "Too Many Requests", {}, io.BytesIO(b""))),
            ("timeout", urllib.error.URLError("timed out")),
        ]
        with tempfile.TemporaryDirectory() as td:
            out = pathlib.Path(td)
            sentinel = "<svg xmlns='http://www.w3.org/2000/svg'><text>VALID</text></svg>"
            (out / "hero.svg").write_text(sentinel, encoding="utf-8")
            for label, exc in cases:
                with self.subTest(case=label):
                    stderr = io.StringIO()
                    with (
                        mock.patch.dict(os.environ, {"GITHUB_TOKEN": "tok", "GITHUB_ACTIONS": "true"}, clear=False),
                        mock.patch.object(g, "http_request", side_effect=exc),
                        mock.patch.object(sys, "argv", ["generate.py", "--username", "Balaji-Coder06", "--output-dir", str(out)]),
                        mock.patch.object(sys, "stderr", stderr),
                    ):
                        rc = g.main()
                    self.assertEqual(rc, 1, f"{label} must fail non-zero")
                    self.assertIn("::error::", stderr.getvalue())
                    self.assertEqual((out / "hero.svg").read_text(encoding="utf-8"), sentinel)

    def test_failed_avatar_download_preserves_embedded_avatar(self):
        with tempfile.TemporaryDirectory() as td:
            out = pathlib.Path(td)
            full_body = make_graphql_body(make_days(lambda i: 1))
            with mock.patch.object(g, "http_request", side_effect=lambda u, **k: (full_body if "graphql" in u else TINY_PNG, 200, {})):
                g.generate_all(g.fetch_via_graphql("Balaji-Coder06", "tok"), out)
            self.assertIn("data:image/png;base64,", (out / "hero.svg").read_text(encoding="utf-8"))

            def fail_avatar(url, **kw):
                if "graphql" in url:
                    return full_body, 200, {}
                raise urllib.error.URLError("avatar timeout")

            stderr = io.StringIO()
            with (
                mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}, clear=False),
                mock.patch.object(g, "http_request", side_effect=fail_avatar),
                mock.patch.object(sys, "stderr", stderr),
            ):
                p2 = g.fetch_via_graphql("Balaji-Coder06", "tok")
                self.assertEqual(p2.avatar_data_uri, "")
                g.generate_all(p2, out)
            self.assertIn("::warning::", stderr.getvalue())
            self.assertIn("data:image/png;base64,", (out / "hero.svg").read_text(encoding="utf-8"))

    def test_rest_fallback_preserves_valid_assets(self):
        with tempfile.TemporaryDirectory() as td:
            out = pathlib.Path(td)
            full_body = make_graphql_body(make_days(lambda i: 2), prs=10, issues=4)
            with mock.patch.object(g, "http_request", side_effect=lambda u, **k: (full_body if "graphql" in u else TINY_PNG, 200, {})):
                g.generate_all(g.fetch_via_graphql("Balaji-Coder06", "tok"), out)
            city_before = (out / "contribution-city.svg").read_text(encoding="utf-8")
            stats_before = (out / "stats.svg").read_text(encoding="utf-8")
            rg_before = (out / "railguard.svg").read_text(encoding="utf-8")

            def fake_rest(url, **kw):
                if "/repos?" in url:
                    return json.dumps([
                        {"name": "RailGuard", "description": "d", "html_url": "https://github.com/Balaji-Coder06/RailGuard", "homepage": "", "stargazers_count": 0, "forks_count": 0, "fork": False, "archived": False, "language": "JavaScript", "languages_url": "https://api.github.com/repos/u/RailGuard/languages"}
                    ]).encode(), 200, {}
                if "/languages" in url or "/search/issues" in url:
                    raise urllib.error.URLError("temp fail")
                if "/users/" in url:
                    return json.dumps({"login": "Balaji-Coder06", "name": "Balaji S", "bio": "", "public_repos": 21, "followers": 22, "following": 20, "blog": "", "avatar_url": ""}).encode(), 200, {}
                return b"", 404, {}

            with mock.patch.object(g, "http_request", side_effect=fake_rest):
                _, preserved = g.generate_all(g.fetch_via_rest("Balaji-Coder06"), out)
            self.assertIn(out / "contribution-city.svg", preserved)
            self.assertIn(out / "stats.svg", preserved)
            self.assertIn(out / "railguard.svg", preserved)
            self.assertEqual((out / "contribution-city.svg").read_text(encoding="utf-8"), city_before)
            self.assertEqual((out / "stats.svg").read_text(encoding="utf-8"), stats_before)
            self.assertEqual((out / "railguard.svg").read_text(encoding="utf-8"), rg_before)

    def test_genuine_zero_contribution_calendar_renders_zeros(self):
        body = make_graphql_body(make_days(lambda i: 0, num_days=365), prs=0, issues=0)
        with mock.patch.object(g, "http_request", side_effect=lambda u, **k: (body if "graphql" in u else TINY_PNG, 200, {})):
            p = g.fetch_via_graphql("Balaji-Coder06", "tok")
        self.assertTrue(p.calendar_synced)
        city_svg = g.render_contribution_city_svg(p)
        stats_svg = g.render_stats_svg(p)
        self.assertNotIn(g.UNSYNCED_CITY_MARKER, city_svg)
        self.assertNotIn(g.UNSYNCED_STATS_MARKER, stats_svg)
        self.assertIn("0 active days", city_svg)
        self.assertIn("Busiest day: 0", city_svg)
        self.assertIn("0d", stats_svg)

    def test_deterministic_svg_output_across_hash_seeds(self):
        with tempfile.TemporaryDirectory() as td:
            snap = pathlib.Path(td) / "snap.json"
            snap.write_text(json.dumps(_inline_snapshot()), encoding="utf-8")
            d1 = pathlib.Path(td) / "out1"
            d2 = pathlib.Path(td) / "out2"
            for seed, out_dir in (("1", d1), ("99999", d2)):
                env = dict(os.environ, PYTHONHASHSEED=seed)
                res = subprocess.run(
                    [sys.executable, str(REPO_ROOT / "scripts" / "generate.py"), "--input-json", str(snap), "--output-dir", str(out_dir)],
                    env=env,
                    capture_output=True,
                    text=True,
                    check=True,
                )
                self.assertEqual(res.returncode, 0)
            p1s = sorted(d1.glob("*.svg"))
            p2s = sorted(d2.glob("*.svg"))
            self.assertEqual([p.name for p in p1s], [p.name for p in p2s])
            for a, b in zip(p1s, p2s):
                self.assertEqual(
                    hashlib.sha256(a.read_bytes()).hexdigest(),
                    hashlib.sha256(b.read_bytes()).hexdigest(),
                    f"Non-deterministic SVG output for {a.name}",
                )

    def test_streak_calculation_accuracy(self):
        days = [
            g.ContributionDay("2026-12-27", 0),
            g.ContributionDay("2026-12-28", 1),
            g.ContributionDay("2026-12-29", 4),
            g.ContributionDay("2026-12-29", 6),
            g.ContributionDay("2026-12-30", 0),
            g.ContributionDay("2026-12-31", 2),
            g.ContributionDay("2027-01-01", 3),
            g.ContributionDay("2027-01-02", 0),
        ]
        st = g.compute_calendar_stats(days)
        self.assertEqual(st["total"], 12)
        self.assertEqual(st["active_days"], 4)
        self.assertEqual(st["busiest_day"], 6)
        self.assertEqual(st["longest_streak"], 2)
        self.assertEqual(st["current_streak"], 2)
        self.assertEqual((st["current_start"], st["current_end"]), ("2026-12-31", "2027-01-01"))

    def test_graphql_and_rest_repository_pagination(self):
        p1_nodes = [graphql_repo_node(f"repo-{i}", stars=1) for i in range(100)]
        p2_nodes = [graphql_repo_node(f"repo-{i}", stars=2) for i in range(100, 105)]
        p1_body = make_graphql_body(make_days(lambda i: 1), repos=p1_nodes, has_next=True, end_cursor="CUR1")
        p2_body = json.dumps({
            "data": {"user": {"repositories": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": p2_nodes}}}
        }).encode("utf-8")
        calls = {"n": 0}

        def fake_gql(url, **kw):
            if "graphql" in url:
                calls["n"] += 1
                return (p1_body if calls["n"] == 1 else p2_body), 200, {}
            return TINY_PNG, 200, {}

        with mock.patch.object(g, "http_request", side_effect=fake_gql):
            gp = g.fetch_via_graphql("Balaji-Coder06", "tok")
        self.assertEqual(calls["n"], 2)
        self.assertEqual(gp.total_stars, 110)

        def fake_rest_pag(url, **kw):
            if "page=2" in url:
                return json.dumps([{"name": "r2", "stargazers_count": 3, "fork": False, "language": "Python", "html_url": "https://x/r2"}]).encode(), 200, {}
            if "/repos?" in url:
                return json.dumps([{"name": "r1", "stargazers_count": 2, "fork": False, "language": "Python", "html_url": "https://x/r1"}]).encode(), 200, {"link": '<https://api.github.com/users/u/repos?page=2>; rel="next"'}
            if "/users/" in url:
                return json.dumps({"login": "u", "name": "U", "public_repos": 2, "followers": 1, "following": 0}).encode(), 200, {}
            raise urllib.error.URLError("skip")

        with mock.patch.object(g, "http_request", side_effect=fake_rest_pag):
            rp = g.fetch_via_rest("u")
        self.assertEqual(rp.total_stars, 5)


class TestRepoAndWorkflowIntegrity(unittest.TestCase):
    def test_repo_svgs_xml_and_content(self):
        for svg in (REPO_ROOT / "assets").glob("*.svg"):
            g.validate_svg(svg.read_text(encoding="utf-8"))
        about_txt = (REPO_ROOT / "assets" / "about.svg").read_text(encoding="utf-8")
        for skill in ("C", "C++", "Python", "Java", "HTML", "CSS", "JavaScript", "TypeScript", "Vite", "Docker"):
            self.assertIn(f">{skill}<", about_txt)
        campus_txt = (REPO_ROOT / "assets" / "campus-connect.svg").read_text(encoding="utf-8")
        self.assertIn("Frontend Developer", campus_txt)
        self.assertIn("events", campus_txt)

        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        for removed in ("readme-typing-svg", "komarev.com", "pacman-contribution-graph", "Keep it Silent", "hack the cosmos"):
            self.assertNotIn(removed, readme)

    def test_workflow_token_separation_and_pacman_removed(self):
        self.assertFalse((REPO_ROOT / ".github" / "workflows" / "pacman.yml").exists())
        wf = (REPO_ROOT / ".github" / "workflows" / "update-profile.yml").read_text(encoding="utf-8")
        self.assertIn("token: ${{ github.token }}", wf)
        self.assertIn("GITHUB_TOKEN: ${{ secrets.PROFILE_TOKEN || github.token }}", wf)
        self.assertIn("permissions:\n  contents: write", wf)
        # Ensure PROFILE_TOKEN is referenced ONLY once (in the API fetch step, never in checkout or push)
        self.assertEqual(wf.count("secrets.PROFILE_TOKEN"), 1)
        self.assertIn('cron: "0 0 * * *"', wf)
        self.assertIn("workflow_dispatch:", wf)
        self.assertIn("[skip ci]", wf)


if __name__ == "__main__":
    unittest.main(verbosity=2)
