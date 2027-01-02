#!/usr/bin/env python3
"""Aurora Nexus (Hybrid) — Public-first GitHub Profile README generator.

Generates:
  - Dual-theme crisp 896px SVGs (skills.svg, stats-languages.svg)
  - Public-only contribution data & media payload JSON for scripts/render_media.mjs
    (which renders dual-theme animated hero.gif, city.gif, and static PNG fallbacks)
  - Synchronized native GitHub Markdown sections in README.md:
      PROJECTS (spotlight + 3-card row with authentic screenshots)
      MISSIONS (directly clickable PR table + expandable archive)
      SOCIALS  (clean inline native Markdown links)

Data integrity:
  - Contribution calendar & counts are ALWAYS fetched from GitHub's PUBLIC
    contributions endpoint (https://github.com/users/{login}/contributions).
    Private contributions are NEVER queried, merged, or displayed.
  - Square personal portrait at assets/portrait.jpg is preserved independently
    of GitHub's avatar API.
  - Milestones generation has been removed.
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import html
import json
import math
import os
import re
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from icons import TECH_COLORS, tech_icon  # noqa: E402

# ---------------------------------------------------------------------------
# Constants & Configuration
# ---------------------------------------------------------------------------

REPO_ROOT = SCRIPT_DIR.parent
DEFAULT_CONFIG_PATH = REPO_ROOT / "profile-config.json"
DEFAULT_PORTRAIT_PATH = REPO_ROOT / "assets" / "portrait.jpg"
DEFAULT_PROJECTS_IMG_DIR = REPO_ROOT / "assets" / "projects"

FONT_SANS = "'Segoe UI', -apple-system, BlinkMacSystemFont, 'Inter', 'Helvetica Neue', Arial, sans-serif"
FONT_MONO = "'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace"

EXPECTED_CALENDAR_DAYS = 365

NON_LANGUAGE_CONFIGS = {
    "dockerfile",
    "shell",
    "makefile",
    "cmake",
    "batchfile",
    "powershell",
    "nix",
    "yaml",
    "json",
    "toml",
    "markdown",
}

# WCAG AA+ verified colors per theme for SVG text & bars (4.5:1+ in light mode!)
THEMES: dict[str, dict[str, Any]] = {
    "dark": {
        "name": "dark",
        "bg": "#0D1117",
        "surface": "#0F1623",
        "border": "#212B3E",
        "divider": "#212B3E",
        "text": "#F1F5F9",
        "text_sec": "#CBD5E1",
        "text_muted": "#94A3B8",
        "emerald": "#2DD4BF",
        "cyan": "#38BDF8",
        "amber": "#F59E0B",
        "violet": "#A78BFA",
        "coral": "#FB7185",
        "bar_bg": "#1E293B",
    },
    "light": {
        "name": "light",
        "bg": "#FFFFFF",
        "surface": "#FAF9F6",
        "border": "#CBD5E1",
        "divider": "#E2E8F0",
        "text": "#0F172A",
        "text_sec": "#334155",
        "text_muted": "#475569",
        "emerald": "#0F766E",
        "cyan": "#0369A1",
        "amber": "#B45309",
        "violet": "#6D28D9",
        "coral": "#BE123C",
        "bar_bg": "#E2E8F0",
    },
}

# High-contrast language text/bar colors for dark vs light mode (fixes JS 1.29:1 & CSS 2.05:1!)
LIGHT_LANG_COLORS: dict[str, str] = {
    "JavaScript": "#854D0E",
    "TypeScript": "#1E40AF",
    "Python": "#1D4ED8",
    "HTML": "#B91C1C",
    "CSS": "#0369A1",
    "Java": "#92400E",
    "C": "#1E3A8A",
    "C++": "#004482",
    "PHP": "#4C1D95",
    "Go": "#0E7490",
    "Rust": "#9A3412",
    "Shell": "#166534",
    "Other": "#475569",
}

DEFAULT_ACCENT_CYCLE = ["emerald", "cyan", "amber", "violet", "coral"]


# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------


@dataclass
class ContributionDay:
    date: str  # YYYY-MM-DD
    count: int


@dataclass
class PullRequestItem:
    number: int
    title: str
    repo_full_name: str
    owner: str
    url: str
    status: str  # "OPEN", "MERGED", "CLOSED", "DRAFT"
    created_at: str  # YYYY-MM-DD
    updated_at: str = ""
    is_external: bool = True


@dataclass
class RepoInfo:
    name: str
    display_name: str
    description: str
    url: str
    primary_language: str
    languages: list[str]
    stars: int
    forks: int
    homepage: str = ""
    topics: list[str] = field(default_factory=list)
    updated_at: str = ""
    accent_key: str = "cyan"
    icon_kind: str = "repo"
    is_fork: bool = False
    is_archived: bool = False
    has_language_breakdown: bool = True


@dataclass
class ProfileData:
    username: str
    name: str
    bio: str
    location: str = ""
    portrait_data_uri: str = ""
    avatar_url: str = ""
    public_repos: int = 0
    total_stars: int = 0
    followers: int = 0
    following: int = 0
    pull_requests: int | None = None
    issues: int | None = None
    contribution_days: list[ContributionDay] = field(default_factory=list)
    language_bytes: dict[str, int] = field(default_factory=dict)
    language_repo_count: int = 0
    language_unavailable_count: int = 0
    top_languages: list[str] = field(default_factory=list)
    featured_repos: list[RepoInfo] = field(default_factory=list)
    recent_prs: list[PullRequestItem] = field(default_factory=list)
    prs_synced: bool = False
    social_links: dict[str, str] = field(default_factory=dict)
    calendar_synced: bool = False
    calendar_complete: bool = False
    calendar_source: str = "public"
    data_source: str = "graphql"
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def load_config(path: Path = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    if not path.exists():
        return {
            "default_bio": "Software Developer | Open Source Contributor",
            "about_summary": "",
            "declared_skills": [],
            "featured_repos_fallback": [],
            "language_exclude_repos": [],
            "repo_metadata_overrides": {},
            "contact_fallback": {},
        }
    return json.loads(path.read_text(encoding="utf-8"))


def _escape_annotation(msg: str) -> str:
    return msg.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def emit_warning(msg: str) -> None:
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::warning::{_escape_annotation(msg)}", file=sys.stderr)
    else:
        print(f"[warn] {msg}", file=sys.stderr)


def emit_error(msg: str) -> None:
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::error::{_escape_annotation(msg)}", file=sys.stderr)
    else:
        print(f"[error] {msg}", file=sys.stderr)


def esc(text: str) -> str:
    return html.escape(str(text), quote=True)


def slug_stem(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def format_compact(value: int | None) -> str:
    if value is None:
        return "—"
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}M".replace(".0M", "M")
    if value >= 10_000:
        return f"{value / 1_000:.1f}K".replace(".0K", "K")
    return f"{value:,}"


def format_bytes(num_bytes: int) -> str:
    if num_bytes >= 1_000_000:
        return f"{num_bytes / 1_000_000:.2f} MB"
    if num_bytes >= 1_000:
        return f"{num_bytes / 1_000:.1f} KB"
    return f"{num_bytes} B"


def format_date_short(iso_date: str) -> str:
    if not iso_date:
        return ""
    try:
        return dt.date.fromisoformat(iso_date[:10]).strftime("%b %d, %Y")
    except ValueError:
        return iso_date[:10]


def format_month_year(iso_date: str) -> str:
    if not iso_date:
        return ""
    try:
        return dt.date.fromisoformat(iso_date[:10]).strftime("%b %Y")
    except ValueError:
        return iso_date[:10]


def lang_color(lang: str, theme_name: str) -> str:
    if theme_name == "light":
        return LIGHT_LANG_COLORS.get(lang, "#475569")
    return TECH_COLORS.get(lang, "#94A3B8")


def validate_svg(svg_content: str) -> None:
    root = ET.fromstring(svg_content)
    tag = root.tag.split("}")[-1] if "}" in root.tag else root.tag
    if tag != "svg":
        raise ValueError(f"Expected <svg> root element, got <{tag}>")


def atomic_write_text(path: Path, content: str) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_text(encoding="utf-8") == content:
        return False
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False) as tmp:
        tmp.write(content)
        tmp_path = Path(tmp.name)
    tmp_path.replace(path)
    return True


def atomic_write_svg(path: Path, content: str) -> bool:
    validate_svg(content)
    return atomic_write_text(path, content)


def load_local_portrait_data_uri(portrait_path: Path = DEFAULT_PORTRAIT_PATH) -> str:
    """Load the independent square personal photograph as a data URI."""
    if not portrait_path.exists():
        return ""
    raw = portrait_path.read_bytes()
    if not raw:
        return ""
    mime = "image/jpeg"
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        mime = "image/png"
    elif raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        mime = "image/webp"
    return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"


# ---------------------------------------------------------------------------
# Public Contribution Calendar Validation & Analytics
# ---------------------------------------------------------------------------


def parse_public_contributions_html(contrib_html: str) -> list[ContributionDay]:
    """Parse GitHub's anonymous public contributions fragment HTML.

    Guaranteed to contain ONLY public contributions visible on github.com/{user}.
    """
    cells: dict[str, str] = {}
    for tag in re.findall(r"<td[^>]*data-date=\"[^\"]+\"[^>]*>", contrib_html):
        id_m = re.search(r'id="([^"]+)"', tag)
        date_m = re.search(r'data-date="([^"]+)"', tag)
        if id_m and date_m:
            cells[id_m.group(1)] = date_m.group(1)[:10]

    by_date: dict[str, int] = {}
    for for_id, body in re.findall(r'<tool-tip[^>]*for="([^"]+)"[^>]*>(.*?)</tool-tip>', contrib_html, re.DOTALL):
        d_str = cells.get(for_id)
        if not d_str:
            continue
        clean = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", body))).strip()
        if "no contribution" in clean.lower():
            by_date[d_str] = 0
        else:
            cnt_m = re.search(r"(\d[\d,]*)\s+contribution", clean, re.IGNORECASE)
            if cnt_m:
                by_date[d_str] = int(cnt_m.group(1).replace(",", ""))
            else:
                by_date[d_str] = 0

    ordered = [ContributionDay(date=k, count=v) for k, v in sorted(by_date.items())]
    return ordered


def is_complete_calendar(days: list[ContributionDay]) -> bool:
    """Validate an exact, unique, contiguous 365-day calendar (all-zero allowed)."""
    if len(days) != EXPECTED_CALENDAR_DAYS:
        return False
    parsed_dates: set[dt.date] = set()
    for d in days:
        try:
            ds = d.date[:10]
            if len(ds) != 10:
                return False
            parsed = dt.date.fromisoformat(ds)
            if d.count < 0 or parsed in parsed_dates:
                return False
            parsed_dates.add(parsed)
        except (ValueError, TypeError):
            return False
    if len(parsed_dates) != EXPECTED_CALENDAR_DAYS:
        return False
    ordered = sorted(parsed_dates)
    return (ordered[-1] - ordered[0]).days == EXPECTED_CALENDAR_DAYS - 1


def compute_calendar_stats(days: list[ContributionDay]) -> dict[str, Any]:
    if not days:
        return {
            "total": 0,
            "active_days": 0,
            "busiest_day": 0,
            "busiest_date": "",
            "period_start": "",
            "period_end": "",
        }
    dedup = {d.date[:10]: max(0, int(d.count)) for d in days}
    ordered = [ContributionDay(date=k, count=v) for k, v in sorted(dedup.items())]
    total = sum(d.count for d in ordered)
    active_days = sum(1 for d in ordered if d.count > 0)
    busiest = max(ordered, key=lambda d: d.count)
    return {
        "total": total,
        "active_days": active_days,
        "busiest_day": busiest.count,
        "busiest_date": busiest.date,
        "period_start": ordered[0].date,
        "period_end": ordered[-1].date,
    }


# ---------------------------------------------------------------------------
# Project Discovery & Language Distribution
# ---------------------------------------------------------------------------


def aggregate_language_bytes(
    raw_repos: list[dict[str, Any]],
    repo_languages: dict[str, dict[str, int]],
    username: str,
    config: dict[str, Any],
) -> tuple[dict[str, int], int, int]:
    excluded = {username.lower()} | {n.lower() for n in config.get("language_exclude_repos", [])}
    totals: dict[str, int] = {}
    counted_repos = 0
    unavailable_repos = 0
    for r in raw_repos:
        if r.get("fork") or r.get("archived") or r["name"].lower() in excluded:
            continue
        lm = repo_languages.get(r["name"])
        if lm is None:
            unavailable_repos += 1
            continue
        if not lm:
            continue
        has_lang = False
        for lang, sz in lm.items():
            if lang.lower() in NON_LANGUAGE_CONFIGS or int(sz) <= 0:
                continue
            totals[lang] = totals.get(lang, 0) + int(sz)
            has_lang = True
        if has_lang:
            counted_repos += 1
    return dict(sorted(totals.items(), key=lambda kv: kv[1], reverse=True)), counted_repos, unavailable_repos


def select_featured_repos(
    raw_repos: list[dict[str, Any]],
    repo_languages: dict[str, dict[str, int]],
    username: str,
    config: dict[str, Any],
    limit: int = 4,
) -> list[RepoInfo]:
    overrides = config.get("repo_metadata_overrides", {})
    fallback_order = config.get("featured_repos_fallback", [])
    excluded_names = {username.lower()} | {n.lower() for n in config.get("language_exclude_repos", [])}

    eligible = [
        r for r in raw_repos
        if not r.get("fork") and not r.get("archived") and r["name"].lower() not in excluded_names
    ]
    by_name = {r["name"]: r for r in eligible}

    selected: list[dict[str, Any]] = []
    seen: set[str] = set()

    # 1. Explicit `featured` topic
    featured_tagged = [r for r in eligible if "featured" in {t.lower() for t in (r.get("topics") or [])}]
    featured_tagged.sort(key=lambda r: (r.get("stargazers_count", 0), r.get("forks_count", 0), r.get("pushed_at", "")), reverse=True)
    for r in featured_tagged:
        if len(selected) >= limit:
            break
        selected.append(r)
        seen.add(r["name"])

    # 2. Preserved fallback list
    for name in fallback_order:
        if len(selected) >= limit:
            break
        if name in by_name and name not in seen:
            selected.append(by_name[name])
            seen.add(name)

    # 3. Deterministic ranking
    rest = [r for r in eligible if r["name"] not in seen]
    rest.sort(key=lambda r: (r.get("stargazers_count", 0), r.get("forks_count", 0), r.get("pushed_at", "")), reverse=True)
    for r in rest:
        if len(selected) >= limit:
            break
        selected.append(r)
        seen.add(r["name"])

    cards: list[RepoInfo] = []
    for idx, r in enumerate(selected[:limit]):
        name = r["name"]
        meta = overrides.get(name, {})
        lm = repo_languages.get(name, {})
        has_breakdown = bool(lm)
        sorted_langs = [k for k, _ in sorted(lm.items(), key=lambda kv: kv[1], reverse=True)] if lm else (
            [r["language"]] if r.get("language") else []
        )
        tags: list[str] = []
        extras = meta.get("verified_extras", [])
        for lang in sorted_langs:
            tag = "Docker" if lang == "Dockerfile" else lang
            if tag not in tags:
                tags.append(tag)
        for ex in extras:
            if ex not in tags:
                tags.append(ex)

        cards.append(
            RepoInfo(
                name=name,
                display_name=meta.get("display_name") or name,
                description=(meta.get("description") or r.get("description") or "Open-source project on GitHub.").strip(),
                url=r.get("html_url") or r.get("url") or "",
                primary_language=r.get("language") or (sorted_langs[0] if sorted_langs else "Code"),
                languages=tags[:4],
                stars=int(r.get("stargazers_count", 0)),
                forks=int(r.get("forks_count", 0)),
                homepage=(r.get("homepage") or "").strip(),
                topics=list(r.get("topics") or []),
                updated_at=(r.get("pushed_at") or r.get("updated_at") or "")[:10],
                accent_key=meta.get("accent_key") or DEFAULT_ACCENT_CYCLE[idx % len(DEFAULT_ACCENT_CYCLE)],
                icon_kind=meta.get("icon") or "repo",
                is_fork=bool(r.get("fork", False)),
                is_archived=bool(r.get("archived", False)),
                has_language_breakdown=has_breakdown,
            )
        )
    return cards


def classify_pr_status(state: str, *, merged: bool = False, is_draft: bool = False) -> str:
    if is_draft and state.upper() != "MERGED":
        return "DRAFT"
    if merged or state.upper() == "MERGED":
        return "MERGED"
    if state.upper() == "OPEN":
        return "OPEN"
    return "CLOSED"


# ---------------------------------------------------------------------------
# HTTP & GitHub API Clients
# ---------------------------------------------------------------------------


def http_request(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    payload: dict[str, Any] | None = None,
    timeout: int = 20,
) -> tuple[bytes, int, dict[str, str]]:
    req_headers = {
        "User-Agent": "aurora-nexus-profile-generator/3.0",
        "Accept": "application/vnd.github+json",
    }
    if headers:
        req_headers.update(headers)
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    if data is not None:
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(), getattr(resp, "status", 200), {k.lower(): v for k, v in resp.headers.items()}


def fetch_public_contribution_calendar(username: str, warnings: list[str] | None = None) -> tuple[list[ContributionDay], bool]:
    """Fetch ONLY the anonymous public GitHub contribution calendar."""
    url = f"https://github.com/users/{urllib.parse.quote(username)}/contributions"
    try:
        raw, _, _ = http_request(url, headers={"Accept": "text/html"}, timeout=20)
        parsed = parse_public_contributions_html(raw.decode("utf-8", errors="replace"))
        if len(parsed) > EXPECTED_CALENDAR_DAYS:
            parsed = parsed[-EXPECTED_CALENDAR_DAYS:]
        if is_complete_calendar(parsed):
            return parsed, True
        msg = f"Public contribution calendar incomplete ({len(parsed)} valid days; expected {EXPECTED_CALENDAR_DAYS})."
        if warnings is not None:
            warnings.append(msg)
        emit_warning(msg)
        return [], False
    except Exception as exc:
        msg = f"Could not fetch public contribution calendar: {exc}"
        if warnings is not None:
            warnings.append(msg)
        emit_warning(msg)
        return [], False


def fetch_avatar_fallback_data_uri(avatar_url: str, warnings: list[str] | None = None) -> str:
    if not avatar_url:
        return ""
    sep = "&" if "?" in avatar_url else "?"
    url = f"{avatar_url}{sep}s=420" if "avatars.githubusercontent.com" in avatar_url else avatar_url
    try:
        raw, _, _ = http_request(url, headers={"Accept": "image/*"}, timeout=15)
        if not raw or len(raw) > 2_000_000:
            return ""
        mime = "image/jpeg" if raw[:3] == b"\xff\xd8\xff" else ("image/webp" if raw[:4] == b"RIFF" else "image/png")
        return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"
    except Exception as exc:
        if warnings is not None:
            warnings.append(f"Avatar fallback download failed: {exc}")
        return ""


def _parse_graphql_repo_nodes(
    nodes: list[dict[str, Any]],
    username: str,
    raw_repos: list[dict[str, Any]],
    repo_languages: dict[str, dict[str, int]],
) -> int:
    stars_sum = 0
    for node in nodes:
        if not node:
            continue
        stars = int(node.get("stargazerCount", 0))
        stars_sum += stars
        edges = ((node.get("languages") or {}).get("edges")) or []
        repo_languages[node["name"]] = {
            edge["node"]["name"]: int(edge["size"])
            for edge in edges
            if edge and edge.get("node") and edge["node"].get("name")
        }
        topics = [
            tn["topic"]["name"]
            for tn in ((node.get("repositoryTopics") or {}).get("nodes") or [])
            if tn and (tn.get("topic") or {}).get("name")
        ]
        raw_repos.append(
            {
                "name": node["name"],
                "description": node.get("description") or "",
                "html_url": node.get("url") or "",
                "homepage": node.get("homepageUrl") or "",
                "stargazers_count": stars,
                "forks_count": int(node.get("forkCount", 0)),
                "fork": bool(node.get("isFork", False)),
                "archived": bool(node.get("isArchived", False)),
                "language": (node.get("primaryLanguage") or {}).get("name"),
                "topics": topics,
                "pushed_at": node.get("pushedAt") or node.get("updatedAt") or "",
                "owner_login": username,
            }
        )
    return stars_sum


def _merge_socials(username: str, website_url: str, social_accounts: dict[str, str], config: dict[str, Any]) -> dict[str, str]:
    fallback = config.get("contact_fallback", {})
    socials: dict[str, str] = {"github": f"https://github.com/{username}"}
    linkedin = social_accounts.get("linkedin") or fallback.get("linkedin") or ""
    if linkedin:
        socials["linkedin"] = linkedin
    portfolio = website_url or social_accounts.get("portfolio") or fallback.get("portfolio") or ""
    if portfolio:
        socials["portfolio"] = portfolio
    email = fallback.get("email") or ""
    if email:
        socials["email"] = email
    return socials


def fetch_via_graphql(username: str, token: str, config: dict[str, Any], portrait_path: Path = DEFAULT_PORTRAIT_PATH) -> ProfileData:
    # Intentionally omit `email` and `contributionsCollection` — contributions are
    # fetched anonymously from GitHub's PUBLIC endpoint so private counts NEVER leak.
    initial_query = """
    query($login: String!, $after: String) {
      user(login: $login) {
        login
        name
        bio
        location
        avatarUrl
        websiteUrl
        socialAccounts(first: 10) {
          nodes { provider url }
        }
        followers { totalCount }
        following { totalCount }
        pullRequests(states: [OPEN, MERGED, CLOSED]) { totalCount }
        issues(states: [OPEN, CLOSED]) { totalCount }
        recentPRs: pullRequests(first: 25, orderBy: {field: UPDATED_AT, direction: DESC}) {
          nodes {
            number
            title
            url
            state
            isDraft
            createdAt
            updatedAt
            merged
            repository {
              nameWithOwner
              isPrivate
              owner { login }
            }
          }
        }
        repositories(
          first: 100
          after: $after
          privacy: PUBLIC
          ownerAffiliations: OWNER
          orderBy: {field: UPDATED_AT, direction: DESC}
        ) {
          totalCount
          pageInfo { hasNextPage endCursor }
          nodes {
            name
            description
            url
            homepageUrl
            stargazerCount
            forkCount
            isFork
            isArchived
            pushedAt
            updatedAt
            primaryLanguage { name }
            repositoryTopics(first: 10) {
              nodes { topic { name } }
            }
            languages(first: 8, orderBy: {field: SIZE, direction: DESC}) {
              edges { size node { name } }
            }
          }
        }
      }
    }
    """

    repos_page_query = """
    query($login: String!, $after: String!) {
      user(login: $login) {
        repositories(
          first: 100
          after: $after
          privacy: PUBLIC
          ownerAffiliations: OWNER
          orderBy: {field: UPDATED_AT, direction: DESC}
        ) {
          pageInfo { hasNextPage endCursor }
          nodes {
            name
            description
            url
            homepageUrl
            stargazerCount
            forkCount
            isFork
            isArchived
            pushedAt
            updatedAt
            primaryLanguage { name }
            repositoryTopics(first: 10) {
              nodes { topic { name } }
            }
            languages(first: 8, orderBy: {field: SIZE, direction: DESC}) {
              edges { size node { name } }
            }
          }
        }
      }
    }
    """

    warnings: list[str] = []
    raw, _, _ = http_request(
        "https://api.github.com/graphql",
        method="POST",
        headers={"Authorization": f"Bearer {token}"},
        payload={"query": initial_query, "variables": {"login": username, "after": None}},
    )
    body = json.loads(raw.decode("utf-8"))
    if body.get("errors"):
        raise RuntimeError(f"GraphQL errors: {body['errors']}")
    user = (body.get("data") or {}).get("user")
    if not user:
        raise RuntimeError(f"GitHub user '{username}' not found in GraphQL response")

    repos_conn = user.get("repositories")
    if not repos_conn or "nodes" not in repos_conn:
        raise RuntimeError("GraphQL response missing repositories connection")

    raw_repos: list[dict[str, Any]] = []
    repo_languages: dict[str, dict[str, int]] = {}
    total_stars = _parse_graphql_repo_nodes(repos_conn.get("nodes") or [], username, raw_repos, repo_languages)

    page_info = repos_conn.get("pageInfo") or {}
    guard = 0
    while page_info.get("hasNextPage") and page_info.get("endCursor") and guard < 20:
        guard += 1
        p_raw, _, _ = http_request(
            "https://api.github.com/graphql",
            method="POST",
            headers={"Authorization": f"Bearer {token}"},
            payload={"query": repos_page_query, "variables": {"login": username, "after": page_info["endCursor"]}},
        )
        p_body = json.loads(p_raw.decode("utf-8"))
        if p_body.get("errors"):
            warnings.append(f"GraphQL pagination stopped at page {guard + 1}: {p_body['errors']}")
            emit_warning(warnings[-1])
            break
        p_conn = ((p_body.get("data") or {}).get("user") or {}).get("repositories") or {}
        total_stars += _parse_graphql_repo_nodes(p_conn.get("nodes") or [], username, raw_repos, repo_languages)
        page_info = p_conn.get("pageInfo") or {}

    if not raw_repos:
        raise RuntimeError("GraphQL returned zero repositories; refusing to overwrite assets")

    # PUBLIC contribution calendar ONLY (never private counts!)
    public_days, cal_ok = fetch_public_contribution_calendar(username, warnings=warnings)

    # All-time PR & issue counts
    pr_conn = user.get("pullRequests")
    issue_conn = user.get("issues")
    prs_val = int(pr_conn["totalCount"]) if isinstance(pr_conn, dict) and "totalCount" in pr_conn else None
    issues_val = int(issue_conn["totalCount"]) if isinstance(issue_conn, dict) and "totalCount" in issue_conn else None

    # Recent PUBLIC pull requests (strictly exclude private repositories!)
    recent_prs: list[PullRequestItem] = []
    recent_pr_conn = user.get("recentPRs")
    prs_synced = isinstance(recent_pr_conn, dict) and "nodes" in recent_pr_conn
    if prs_synced:
        for node in recent_pr_conn.get("nodes") or []:
            if not node:
                continue
            repo_obj = node.get("repository") or {}
            if repo_obj.get("isPrivate"):
                continue
            owner_login = ((repo_obj.get("owner") or {}).get("login")) or ""
            full_name = repo_obj.get("nameWithOwner") or ""
            if not full_name:
                continue
            recent_prs.append(
                PullRequestItem(
                    number=int(node.get("number", 0)),
                    title=(node.get("title") or "").strip(),
                    repo_full_name=full_name,
                    owner=owner_login,
                    url=node.get("url") or "",
                    status=classify_pr_status(
                        str(node.get("state", "OPEN")),
                        merged=bool(node.get("merged", False)),
                        is_draft=bool(node.get("isDraft", False)),
                    ),
                    created_at=str(node.get("createdAt") or "")[:10],
                    updated_at=str(node.get("updatedAt") or "")[:10],
                    is_external=owner_login.lower() != username.lower(),
                )
            )
        ext_first = sorted([p for p in recent_prs if p.is_external], key=lambda p: p.updated_at or p.created_at, reverse=True)
        own_rest = sorted([p for p in recent_prs if not p.is_external], key=lambda p: p.updated_at or p.created_at, reverse=True)
        recent_prs = ext_first + own_rest

    social_accounts: dict[str, str] = {}
    for acc in ((user.get("socialAccounts") or {}).get("nodes")) or []:
        if not acc:
            continue
        prov = str(acc.get("provider") or "").lower()
        url = str(acc.get("url") or "").strip()
        if prov == "linkedin" and url:
            social_accounts["linkedin"] = url
        elif prov in ("generic", "website") and url and "portfolio" not in social_accounts:
            social_accounts["portfolio"] = url

    lang_bytes, lang_repo_count, lang_unavail = aggregate_language_bytes(raw_repos, repo_languages, username, config)
    avatar_url = user.get("avatarUrl") or ""
    portrait_uri = load_local_portrait_data_uri(portrait_path) or fetch_avatar_fallback_data_uri(avatar_url, warnings)

    return ProfileData(
        username=user["login"],
        name=(user.get("name") or "").strip() or user["login"],
        bio=(user.get("bio") or "").strip() or config.get("default_bio", ""),
        location=(user.get("location") or "").strip(),
        portrait_data_uri=portrait_uri,
        avatar_url=avatar_url,
        public_repos=int(repos_conn.get("totalCount", len(raw_repos))),
        total_stars=total_stars,
        followers=int((user.get("followers") or {}).get("totalCount", 0)),
        following=int((user.get("following") or {}).get("totalCount", 0)),
        pull_requests=prs_val,
        issues=issues_val,
        contribution_days=public_days if cal_ok else [],
        language_bytes=lang_bytes,
        language_repo_count=lang_repo_count,
        language_unavailable_count=lang_unavail,
        top_languages=list(lang_bytes.keys())[:4],
        featured_repos=select_featured_repos(raw_repos, repo_languages, username, config, limit=4),
        recent_prs=recent_prs,
        prs_synced=prs_synced,
        social_links=_merge_socials(user["login"], (user.get("websiteUrl") or "").strip(), social_accounts, config),
        calendar_synced=cal_ok,
        calendar_complete=cal_ok,
        calendar_source="public",
        data_source="graphql",
        warnings=warnings,
    )


def _next_link_url(link_header: str) -> str:
    if not link_header:
        return ""
    for part in link_header.split(","):
        if 'rel="next"' in part:
            m = re.search(r"<([^>]+)>", part)
            if m:
                return m.group(1)
    return ""


def fetch_via_rest(username: str, config: dict[str, Any], portrait_path: Path = DEFAULT_PORTRAIT_PATH) -> ProfileData:
    warnings: list[str] = []
    user_raw, _, _ = http_request(f"https://api.github.com/users/{urllib.parse.quote(username)}")
    user = json.loads(user_raw.decode("utf-8"))

    repos: list[dict[str, Any]] = []
    next_url = f"https://api.github.com/users/{urllib.parse.quote(username)}/repos?per_page=100&sort=updated"
    guard = 0
    while next_url and guard < 20:
        guard += 1
        repos_raw, _, resp_headers = http_request(next_url)
        page_items = json.loads(repos_raw.decode("utf-8"))
        if not isinstance(page_items, list):
            raise RuntimeError("REST repositories response was not a list")
        repos.extend(page_items)
        next_url = _next_link_url(resp_headers.get("link", ""))

    if not repos:
        raise RuntimeError("REST API returned zero repositories; refusing to overwrite assets")

    total_stars = sum(int(r.get("stargazers_count", 0)) for r in repos)
    excluded = {username.lower()} | {n.lower() for n in config.get("language_exclude_repos", [])}
    repo_languages: dict[str, dict[str, int]] = {}
    for r in repos:
        if r.get("fork") or r.get("archived") or r["name"].lower() in excluded:
            continue
        if r.get("languages_url"):
            try:
                lr, _, _ = http_request(r["languages_url"], timeout=12)
                repo_languages[r["name"]] = json.loads(lr.decode("utf-8"))
            except Exception as exc:
                warnings.append(f"REST languages fetch failed for {r['name']}: {exc}")

    prs_count = issues_count = None
    for q_type in ("pr", "issue"):
        try:
            sr, _, _ = http_request(
                f"https://api.github.com/search/issues?q=author:{urllib.parse.quote(username)}+type:{q_type}&per_page=1",
                timeout=12,
            )
            cnt = int(json.loads(sr.decode("utf-8")).get("total_count", 0))
            if q_type == "pr":
                prs_count = cnt
            else:
                issues_count = cnt
        except Exception as exc:
            warnings.append(f"REST search count failed for {q_type}: {exc}")

    # Public contribution calendar works even without a token!
    public_days, cal_ok = fetch_public_contribution_calendar(username, warnings=warnings)
    lang_bytes, lang_repo_count, lang_unavail = aggregate_language_bytes(repos, repo_languages, username, config)
    avatar_url = user.get("avatar_url") or ""
    portrait_uri = load_local_portrait_data_uri(portrait_path) or fetch_avatar_fallback_data_uri(avatar_url, warnings)

    return ProfileData(
        username=user["login"],
        name=(user.get("name") or "").strip() or user["login"],
        bio=(user.get("bio") or "").strip() or config.get("default_bio", ""),
        location=(user.get("location") or "").strip(),
        portrait_data_uri=portrait_uri,
        avatar_url=avatar_url,
        public_repos=int(user.get("public_repos", len(repos))),
        total_stars=total_stars,
        followers=int(user.get("followers", 0)),
        following=int(user.get("following", 0)),
        pull_requests=prs_count,
        issues=issues_count,
        contribution_days=public_days if cal_ok else [],
        language_bytes=lang_bytes,
        language_repo_count=lang_repo_count,
        language_unavailable_count=lang_unavail,
        top_languages=list(lang_bytes.keys())[:4],
        featured_repos=select_featured_repos(repos, repo_languages, username, config, limit=4),
        recent_prs=[],
        prs_synced=False,
        social_links=_merge_socials(user["login"], (user.get("blog") or "").strip(), {}, config),
        calendar_synced=cal_ok,
        calendar_complete=cal_ok,
        calendar_source="public",
        data_source="rest",
        warnings=warnings,
    )


def load_from_snapshot(path: Path, config: dict[str, Any], portrait_path: Path = DEFAULT_PORTRAIT_PATH) -> ProfileData:
    snap = json.loads(path.read_text(encoding="utf-8"))
    user = snap["user"]
    raw_repos = snap.get("repos", [])
    repo_languages = snap.get("repo_languages", {})
    username = user["login"]

    days = [ContributionDay(date=d["date"], count=int(d["count"])) for d in snap.get("contribution_days", [])]
    days.sort(key=lambda d: d.date)
    if len(days) > EXPECTED_CALENDAR_DAYS:
        days = days[-EXPECTED_CALENDAR_DAYS:]
    cal_complete = is_complete_calendar(days)

    portrait_uri = load_local_portrait_data_uri(portrait_path) or snap.get("portrait_data_uri", "") or snap.get("avatar_data_uri", "")
    total_stars = int(snap["total_stars"]) if "total_stars" in snap else sum(
        int(r.get("stargazers_count", 0)) for r in raw_repos
    )
    lang_bytes, lang_repo_count, lang_unavail = aggregate_language_bytes(raw_repos, repo_languages, username, config)
    recent_prs = [
        PullRequestItem(
            number=int(p["number"]),
            title=p["title"],
            repo_full_name=p["repo_full_name"],
            owner=p["owner"],
            url=p["url"],
            status=classify_pr_status(p["status"], merged=bool(p.get("merged")), is_draft=bool(p.get("is_draft"))),
            created_at=p["created_at"][:10],
            updated_at=p.get("updated_at", p["created_at"])[:10],
            is_external=bool(p.get("is_external", p["owner"].lower() != username.lower())),
        )
        for p in snap.get("recent_prs", [])
    ]

    return ProfileData(
        username=username,
        name=(user.get("name") or "").strip() or username,
        bio=(user.get("bio") or "").strip() or config.get("default_bio", ""),
        location=(user.get("location") or "").strip(),
        portrait_data_uri=portrait_uri,
        avatar_url=user.get("avatar_url") or "",
        public_repos=int(user.get("public_repos", len(raw_repos))),
        total_stars=total_stars,
        followers=int(user.get("followers", 0)),
        following=int(user.get("following", 0)),
        pull_requests=snap.get("pull_requests"),
        issues=snap.get("issues"),
        contribution_days=days if cal_complete else [],
        language_bytes=lang_bytes,
        language_repo_count=lang_repo_count,
        language_unavailable_count=lang_unavail,
        top_languages=list(lang_bytes.keys())[:4],
        featured_repos=select_featured_repos(raw_repos, repo_languages, username, config, limit=4),
        recent_prs=recent_prs,
        prs_synced="recent_prs" in snap,
        social_links=snap.get("social_links") or _merge_socials(username, (user.get("blog") or "").strip(), {}, config),
        calendar_synced=cal_complete,
        calendar_complete=cal_complete,
        calendar_source="public",
        data_source="snapshot",
    )


# ---------------------------------------------------------------------------
# Crisp 896px Dual-Theme Static SVGs (Zero Box-Soup, WCAG AA+ Light Contrast)
# ---------------------------------------------------------------------------


def render_skills_svg(config: dict[str, Any], t: dict[str, Any]) -> str:
    """Frameless, generously spaced 5x2 grid of large 44px recognizable tech icons."""
    skills: list[str] = list(config.get("declared_skills", []))
    if not skills:
        skills = ["C", "C++", "Python", "Java", "HTML", "CSS", "JavaScript", "TypeScript", "Vite", "Docker"]

    W = 896
    cols = 5 if len(skills) >= 6 else max(1, len(skills))
    rows = math.ceil(len(skills) / cols)
    row_h = 98
    pad_y = 20
    H = pad_y * 2 + rows * row_h

    col_w = W / cols
    icon_sz = 46
    cells: list[str] = []
    for idx, sk in enumerate(skills):
        col = idx % cols
        row = idx // cols
        cx = col * col_w + col_w * 0.5
        iy = pad_y + row * row_h + 10
        cells.append(
            f'<g>'
            f'<g transform="translate({cx - icon_sz / 2:.1f}, {iy:.1f})">{tech_icon(sk, icon_sz)}</g>'
            f'<text x="{cx:.1f}" y="{iy + icon_sz + 24:.1f}" text-anchor="middle" '
            f'font-family="{FONT_SANS}" font-size="16" font-weight="600" fill="{t["text"]}">{esc(sk)}</text>'
            f'</g>'
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-label="Technical skills: {esc(', '.join(skills))}">
  <title>Core Technologies — {esc(', '.join(skills))}</title>
  <rect x="0" y="0" width="{W}" height="{H}" rx="12" fill="{t['bg']}"/>
  {''.join(cells)}
</svg>
"""


def render_stats_languages_svg(profile: ProfileData, t: dict[str, Any]) -> str:
    """Compact Editorial 4-metric strip + proportional language bar with AA+ contrast."""
    W, H = 896, 178
    stats = [
        ("Public repos", format_compact(profile.public_repos), t["text"]),
        ("Stars earned", format_compact(profile.total_stars), t["amber"]),
        ("Followers", format_compact(profile.followers), t["cyan"]),
        ("PRs all-time", format_compact(profile.pull_requests), t["emerald"]),
    ]

    col_w = (W - 40) / 4
    stat_els: list[str] = []
    for i, (lbl, val, col) in enumerate(stats):
        sx = 20 + i * col_w
        stat_els.append(
            f'<text x="{sx:.1f}" y="42" font-family="{FONT_SANS}" font-size="36" font-weight="800" fill="{col}" letter-spacing="-0.025em">{esc(val)}</text>'
            f'<text x="{sx:.1f}" y="66" font-family="{FONT_SANS}" font-size="14" font-weight="500" fill="{t["text_muted"]}">{esc(lbl)}</text>'
        )

    total_bytes = sum(profile.language_bytes.values())
    ranked = sorted(profile.language_bytes.items(), key=lambda kv: kv[1], reverse=True)
    shown = ranked[:6] if len(ranked) <= 6 else ranked[:5] + [("Other", sum(v for _, v in ranked[5:]))]

    bar_x, bar_y, bar_w, bar_h = 20.0, 92.0, W - 40.0, 12.0
    clip_id = f"lbar_{t['name']}"
    bar_segs: list[str] = []
    legend_els: list[str] = []

    if total_bytes > 0:
        cur_x = bar_x
        for i, (lang, b_cnt) in enumerate(shown):
            frac = b_cnt / total_bytes
            seg_w = max(4.0, frac * bar_w - (2.0 if i < len(shown) - 1 else 0.0))
            lc = lang_color(lang, t["name"])
            bar_segs.append(f'<rect x="{cur_x:.1f}" y="{bar_y:.1f}" width="{seg_w:.1f}" height="{bar_h:.1f}" fill="{lc}"/>')
            cur_x += frac * bar_w

        # Clean evenly spaced legend row below bar (uppercase-aware width estimate)
        def _lbl_w(s: str, fs: float) -> float:
            return sum(fs * (0.76 if c.isupper() else (0.38 if c in "iIl." else 0.58)) for c in s)

        lx = bar_x
        ly = 132.0
        for lang, b_cnt in shown:
            pct = (b_cnt / total_bytes) * 100.0
            pct_str = f"{pct:.1f}%" if pct >= 0.1 else "<0.1%"
            lc = lang_color(lang, t["name"])
            lw = _lbl_w(lang, 14.0)
            pw = len(pct_str) * 8.4
            legend_els.append(
                f'<circle cx="{lx + 5:.1f}" cy="{ly - 4.5:.1f}" r="5" fill="{lc}"/>'
                f'<text x="{lx + 15:.1f}" y="{ly:.1f}" font-family="{FONT_SANS}" font-size="14" font-weight="700" fill="{t["text"]}">{esc(lang)}</text>'
                f'<text x="{lx + 15 + lw + 8:.1f}" y="{ly:.1f}" font-family="{FONT_MONO}" font-size="13.5" font-weight="600" fill="{t["text_muted"]}">{esc(pct_str)}</text>'
            )
            lx += 15 + lw + 8 + pw + 24
    else:
        bar_segs.append(f'<rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" fill="{t["bar_bg"]}"/>')

    unavail_note = f" ({profile.language_unavailable_count} unavailable)" if profile.language_unavailable_count > 0 else ""
    foot = (
        f"Code share by bytes across {profile.language_repo_count} owned non-fork repos "
        f"({format_bytes(total_bytes)}){unavail_note}. Excludes forks, profile repo & config files."
    )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-label="GitHub snapshot and language distribution">
  <title>Snapshot &amp; Languages — {esc(profile.username)}</title>
  <defs>
    <clipPath id="{clip_id}"><rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" rx="6"/></clipPath>
  </defs>
  <rect x="0" y="0" width="{W}" height="{H}" rx="12" fill="{t['bg']}"/>
  {''.join(stat_els)}
  <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" rx="6" fill="{t['bar_bg']}"/>
  <g clip-path="url(#{clip_id})">{''.join(bar_segs)}</g>
  {''.join(legend_els)}
  <text x="{bar_x}" y="162" font-family="{FONT_SANS}" font-size="12.5" font-weight="500" fill="{t['text_muted']}">{esc(foot)}</text>
</svg>
"""


# ---------------------------------------------------------------------------
# Media Data Payload Export (consumed by scripts/render_media.mjs)
# ---------------------------------------------------------------------------


def build_media_payload(profile: ProfileData, config: dict[str, Any]) -> dict[str, Any]:
    cal_stats = compute_calendar_stats(profile.contribution_days if profile.calendar_complete else [])
    return {
        "username": profile.username,
        "name": profile.name,
        "location": profile.location,
        "bio": profile.bio,
        "roles": config.get("hero_roles") or [
            "Software Developer",
            "Open Source Contributor",
            "CS Undergraduate",
        ],
        "portrait_data_uri": profile.portrait_data_uri,
        "calendar_days": [{"date": d.date, "count": d.count} for d in profile.contribution_days],
        "calendar_stats": cal_stats,
        "calendar_synced": profile.calendar_synced and profile.calendar_complete,
    }


# ---------------------------------------------------------------------------
# README Native Markdown Sync Builders
# ---------------------------------------------------------------------------


def _replace_marker_block(text: str, marker: str, new_body: str) -> str:
    start_tag = f"<!-- AUTO:{marker}:START -->"
    end_tag = f"<!-- AUTO:{marker}:END -->"
    pattern = re.compile(rf"{re.escape(start_tag)}.*?{re.escape(end_tag)}", re.DOTALL)
    replacement = f"{start_tag}\n{new_body}\n{end_tag}"
    if not pattern.search(text):
        return text
    return pattern.sub(lambda _: replacement, text, count=1)


def build_projects_markdown(
    profile: ProfileData,
    asset_prefix: str = "./assets",
    projects_img_dir: Path = DEFAULT_PROJECTS_IMG_DIR,
) -> str:
    """Nocturne spotlight card for #1 project + clean 3-column table for #2-#4."""
    repos = profile.featured_repos[:4]
    if not repos:
        return ""

    def find_img(repo: RepoInfo) -> str:
        slug = slug_stem(repo.name)
        for ext in ("jpg", "jpeg", "png", "webp"):
            if (projects_img_dir / f"{slug}.{ext}").exists():
                return f"{asset_prefix}/projects/{slug}.{ext}"
        return ""

    def links_line(repo: RepoInfo) -> str:
        parts = [f'<a href="{esc(repo.url)}"><strong>Source ↗</strong></a>']
        if repo.homepage:
            parts.append(f'<a href="{esc(repo.homepage)}"><strong>Live Demo ↗</strong></a>')
        return " &nbsp;·&nbsp; ".join(parts)

    lead = repos[0]
    lead_img = find_img(lead)
    lead_stack = " · ".join(lead.languages[:4]) if lead.languages else lead.primary_language
    lead_img_cell = (
        f'<a href="{esc(lead.url)}"><img src="{lead_img}" alt="{esc(lead.display_name)} screenshot" width="100%" /></a>'
        if lead_img
        else ""
    )
    lead_meta = f'<sub><code>{esc(lead_stack)}</code>' + (f" &nbsp;·&nbsp; ★ {lead.stars}" if lead.stars > 0 else "") + "</sub>"

    blocks: list[str] = [
        "<table>",
        "  <tr>",
        f'    <td width="54%" valign="middle">{lead_img_cell}</td>',
        '    <td width="46%" valign="middle">',
        f'      <sub><strong>SPOTLIGHT</strong></sub><br />',
        f'      <h3><a href="{esc(lead.url)}">{esc(lead.display_name)}</a></h3>',
        f'      <p>{esc(lead.description)}</p>',
        f'      <p>{lead_meta}</p>',
        f'      <p>{links_line(lead)}</p>',
        "    </td>",
        "  </tr>",
        "</table>",
    ]

    rest = repos[1:4]
    if rest:
        # Clean horizontal media rows — crisp on BOTH 896px desktop AND 360px mobile!
        blocks.extend(["", "<table>"])
        for r in rest:
            r_img = find_img(r)
            img_cell = (
                f'<a href="{esc(r.url)}"><img src="{r_img}" alt="{esc(r.display_name)} screenshot" width="100%" /></a>'
                if r_img
                else ""
            )
            star_txt = f" &nbsp;·&nbsp; ★ {r.stars}" if r.stars > 0 else ""
            r_stack = " · ".join(r.languages[:3]) if r.languages else r.primary_language
            blocks.extend([
                "  <tr>",
                f'    <td width="34%" valign="middle">{img_cell}</td>',
                '    <td width="66%" valign="middle">',
                f'      <strong><a href="{esc(r.url)}">{esc(r.display_name)}</a></strong>{star_txt}<br />',
                f"      <sub>{esc(r.description)}</sub><br />",
                f'      <sub><code>{esc(r_stack)}</code> &nbsp;·&nbsp; {links_line(r)}</sub>',
                "    </td>",
                "  </tr>",
            ])
        blocks.append("</table>")

    return "\n".join(blocks)


def build_missions_markdown(profile: ProfileData) -> str:
    """Directly clickable top 5 external PRs (mobile-friendly list) + expandable archive."""
    ext_prs = [p for p in profile.recent_prs if p.is_external]
    shown = ext_prs if ext_prs else profile.recent_prs
    if not shown:
        return "_No recent public external pull requests found in the latest GitHub API window._"

    top = shown[:5]
    rest = shown[5:12]
    open_cnt = sum(1 for p in ext_prs if p.status == "OPEN")
    merged_cnt = sum(1 for p in ext_prs if p.status == "MERGED")

    def item_md(pr: PullRequestItem) -> str:
        title = pr.title.replace("[", "\\[").replace("]", "\\]")
        d_txt = format_date_short(pr.created_at)
        return f"- `{pr.status}` &nbsp; **[{pr.repo_full_name}#{pr.number}]({pr.url})** — {title} *({d_txt})*"

    lines = [
        f"<sub>Recent public pull requests across external repositories · **{open_cnt} open**, **{merged_cnt} merged** in latest API window.</sub>",
        "",
    ]
    lines.extend(item_md(p) for p in top)

    if rest:
        lines.extend([
            "",
            "<details>",
            f"<summary>View {len(rest)} more pull requests</summary>",
            "",
        ])
        lines.extend(item_md(p) for p in rest)
        lines.extend(["", "</details>"])

    return "\n".join(lines)


def build_socials_markdown(profile: ProfileData) -> str:
    items = [
        ("GitHub", f"@{profile.username}", profile.social_links.get("github", "")),
        ("LinkedIn", "sbalaji0627", profile.social_links.get("linkedin", "")),
        ("Portfolio", profile.social_links.get("portfolio", "").replace("https://", "").replace("http://", "").rstrip("/"), profile.social_links.get("portfolio", "")),
        ("Email", profile.social_links.get("email", ""), f"mailto:{profile.social_links.get('email', '')}" if profile.social_links.get("email") else ""),
    ]
    links = [f"**[{lbl}]({href})** `{sub}`" for lbl, sub, href in items if href and lbl.lower() in profile.social_links]
    return " &nbsp;·&nbsp; ".join(links)


def update_readme_sections(
    readme_path: Path,
    profile: ProfileData,
    projects_img_dir: Path = DEFAULT_PROJECTS_IMG_DIR,
) -> bool:
    if not readme_path.exists():
        return False
    original = readme_path.read_text(encoding="utf-8")
    updated = original

    if profile.featured_repos:
        updated = _replace_marker_block(updated, "PROJECTS", build_projects_markdown(profile, projects_img_dir=projects_img_dir))
    if profile.prs_synced:
        updated = _replace_marker_block(updated, "MISSIONS", build_missions_markdown(profile))
    if profile.social_links:
        updated = _replace_marker_block(updated, "SOCIALS", build_socials_markdown(profile))

    if updated == original:
        return False
    atomic_write_text(readme_path, updated)
    return True


def generate_svgs(profile: ProfileData, out_dir: Path, config: dict[str, Any]) -> list[Path]:
    written: list[Path] = []
    for mode, t in THEMES.items():
        mdir = out_dir / mode
        mdir.mkdir(parents=True, exist_ok=True)

        sk_p = mdir / "skills.svg"
        atomic_write_svg(sk_p, render_skills_svg(config, t))
        written.append(sk_p)

        sl_p = mdir / "stats-languages.svg"
        if not profile.language_bytes and sl_p.exists():
            emit_warning(f"Preserving existing {mode}/stats-languages.svg (empty language breakdown).")
        else:
            atomic_write_svg(sl_p, render_stats_languages_svg(profile, t))
            written.append(sl_p)
    return written


def detect_username(cli_username: str | None) -> str:
    if cli_username:
        return cli_username
    owner = os.environ.get("GITHUB_REPOSITORY_OWNER")
    if owner:
        return owner
    full = os.environ.get("GITHUB_REPOSITORY", "")
    if "/" in full:
        return full.split("/", 1)[0]
    return "Balaji-Coder06"


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate Aurora Nexus Hybrid profile assets & data.")
    parser.add_argument("--username", help="GitHub username (defaults to GITHUB_REPOSITORY_OWNER).")
    parser.add_argument("--output-dir", default="assets", help="Output directory (creates dark/ and light/ subdirs).")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="Path to profile-config.json.")
    parser.add_argument("--portrait", default=str(DEFAULT_PORTRAIT_PATH), help="Path to independent square portrait image.")
    parser.add_argument("--readme", help="Optional README.md path to update AUTO marker sections.")
    parser.add_argument("--input-json", help="Optional local JSON snapshot for offline generation/testing.")
    parser.add_argument("--media-data-out", help="Write JSON payload consumed by scripts/render_media.mjs.")
    args = parser.parse_args()

    out_dir = Path(args.output_dir)
    portrait_path = Path(args.portrait)
    config = load_config(Path(args.config))
    username = detect_username(args.username)

    try:
        if args.input_json:
            profile = load_from_snapshot(Path(args.input_json), config, portrait_path)
        else:
            token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
            if token:
                print(f"[info] Fetching GitHub metadata (GraphQL) + PUBLIC contributions for @{username}...")
                profile = fetch_via_graphql(username, token, config, portrait_path)
            else:
                emit_warning(f"No token set; using REST API + PUBLIC contributions for @{username}.")
                profile = fetch_via_rest(username, config, portrait_path)
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            emit_error("GitHub API HTTP 401 Unauthorized. Check PROFILE_TOKEN. Existing assets preserved.")
        elif exc.code == 403:
            emit_error("GitHub API HTTP 403 Forbidden / rate limit. Existing assets preserved.")
        elif exc.code == 429:
            emit_error("GitHub API HTTP 429 Too Many Requests. Existing assets preserved.")
        else:
            emit_error(f"GitHub API HTTP {exc.code}: {exc.reason}. Existing assets preserved.")
        return 1
    except urllib.error.URLError as exc:
        emit_error(f"Network/timeout error reaching GitHub API: {exc.reason}. Existing assets preserved.")
        return 1
    except Exception as exc:
        emit_error(f"Synchronization failed: {exc}. Existing assets preserved.")
        return 1

    written = generate_svgs(profile, out_dir, config)
    if args.media_data_out:
        mp = Path(args.media_data_out)
        mp.parent.mkdir(parents=True, exist_ok=True)
        mp.write_text(json.dumps(build_media_payload(profile, config)), encoding="utf-8")
        print(f"[ok] Wrote media payload -> {mp} (public calendar synced: {profile.calendar_complete})")
    if args.readme:
        changed = update_readme_sections(Path(args.readme), profile)
        if changed:
            print(f"[ok] Synchronized dynamic sections in {args.readme}")
    print(f"[ok] Generated {len(written)} SVG asset(s) in {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
