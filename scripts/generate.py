#!/usr/bin/env python3
"""Aurora Nexus public GitHub data, themed SVG cards and README synchronization."""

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
import textwrap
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

from icons import TECH_COLORS, tech_icon, ui_icon  # noqa: E402

# ---------------------------------------------------------------------------
# Constants & Configuration
# ---------------------------------------------------------------------------

REPO_ROOT = SCRIPT_DIR.parent
DEFAULT_CONFIG_PATH = REPO_ROOT / "profile-config.json"
DEFAULT_PORTRAIT_PATH = REPO_ROOT / "assets" / "portrait.jpg"
DEFAULT_PROJECTS_IMG_DIR = REPO_ROOT / "assets" / "projects"

FONT_SANS = "'Segoe UI', -apple-system, BlinkMacSystemFont, 'Inter', 'Helvetica Neue', Arial, sans-serif"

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
    contribution_days: list[ContributionDay] = field(default_factory=list)
    language_bytes: dict[str, int] = field(default_factory=dict)
    language_repo_count: int = 0
    language_unavailable_count: int = 0
    featured_repos: list[RepoInfo] = field(default_factory=list)
    recent_prs: list[PullRequestItem] = field(default_factory=list)
    prs_synced: bool = False
    social_links: dict[str, str] = field(default_factory=dict)
    calendar_synced: bool = False
    calendar_complete: bool = False
    history: list[ContributionDay] = field(default_factory=list)
    calendar_source: str = "public"
    data_source: str = "graphql"
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def load_config(path: Path = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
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
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False
    ) as tmp:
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
    for for_id, body in re.findall(
        r'<tool-tip[^>]*for="([^"]+)"[^>]*>(.*?)</tool-tip>', contrib_html, re.DOTALL
    ):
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
                raise ValueError("Unrecognized GitHub contribution tooltip")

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
        r
        for r in raw_repos
        if not r.get("fork") and not r.get("archived") and r["name"].lower() not in excluded_names
    ]
    by_name = {r["name"]: r for r in eligible}

    selected: list[dict[str, Any]] = []
    seen: set[str] = set()

    # 1. Explicit `featured` topic
    featured_tagged = [r for r in eligible if "featured" in {t.lower() for t in (r.get("topics") or [])}]
    featured_tagged.sort(
        key=lambda r: (r.get("stargazers_count", 0), r.get("forks_count", 0), r.get("pushed_at", "")),
        reverse=True,
    )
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
    rest.sort(
        key=lambda r: (r.get("stargazers_count", 0), r.get("forks_count", 0), r.get("pushed_at", "")),
        reverse=True,
    )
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
        sorted_langs = (
            [k for k, _ in sorted(lm.items(), key=lambda kv: kv[1], reverse=True)]
            if lm
            else ([r["language"]] if r.get("language") else [])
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
                description=(
                    meta.get("description") or r.get("description") or "Open-source project on GitHub."
                ).strip(),
                url=r.get("html_url") or r.get("url") or "",
                primary_language=r.get("language") or (sorted_langs[0] if sorted_langs else "Code"),
                languages=tags[:4],
                stars=int(r.get("stargazers_count", 0)),
                forks=int(r.get("forks_count", 0)),
                homepage=(meta.get("live_url") or r.get("homepage") or "").strip(),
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
    if (is_draft or state.upper() == "DRAFT") and not merged and state.upper() in ("OPEN", "DRAFT"):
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


def fetch_public_contribution_calendar(
    username: str, warnings: list[str] | None = None
) -> tuple[list[ContributionDay], bool]:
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
        mime = (
            "image/jpeg"
            if raw[:3] == b"\xff\xd8\xff"
            else ("image/webp" if raw[:4] == b"RIFF" else "image/png")
        )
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
        languages = node.get("languages") or {}
        if (languages.get("pageInfo") or {}).get("hasNextPage"):
            raise RuntimeError("Incomplete language breakdown")
        edges = languages.get("edges") or []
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


def _merge_socials(
    username: str, website_url: str, social_accounts: dict[str, str], config: dict[str, Any]
) -> dict[str, str]:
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


def fetch_via_graphql(
    username: str, token: str, config: dict[str, Any], portrait_path: Path = DEFAULT_PORTRAIT_PATH
) -> ProfileData:
    # Intentionally omit `email` and `contributionsCollection` — contributions are
    # fetched anonymously from GitHub's PUBLIC endpoint so private counts NEVER leak.
    initial_query = """
    query($login: String!, $after: String) {
      user(login: $login) {
        createdAt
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
            languages(first: 100, orderBy: {field: SIZE, direction: DESC}) {
              pageInfo { hasNextPage }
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
            languages(first: 100, orderBy: {field: SIZE, direction: DESC}) {
              pageInfo { hasNextPage }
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
    total_stars = _parse_graphql_repo_nodes(
        repos_conn.get("nodes") or [], username, raw_repos, repo_languages
    )

    page_info = repos_conn.get("pageInfo") or {}
    guard = 0
    while page_info.get("hasNextPage") and page_info.get("endCursor") and guard < 20:
        guard += 1
        p_raw, _, _ = http_request(
            "https://api.github.com/graphql",
            method="POST",
            headers={"Authorization": f"Bearer {token}"},
            payload={
                "query": repos_page_query,
                "variables": {"login": username, "after": page_info["endCursor"]},
            },
        )
        p_body = json.loads(p_raw.decode("utf-8"))
        if p_body.get("errors"):
            raise RuntimeError("Incomplete GitHub repository pagination")
        p_conn = ((p_body.get("data") or {}).get("user") or {}).get("repositories") or {}
        total_stars += _parse_graphql_repo_nodes(
            p_conn.get("nodes") or [], username, raw_repos, repo_languages
        )
        page_info = p_conn.get("pageInfo") or {}

    if page_info.get("hasNextPage"):
        raise RuntimeError("Incomplete repository list")
    if not raw_repos:
        raise RuntimeError("GraphQL returned zero repositories; refusing to overwrite assets")

    # PUBLIC contribution calendar ONLY (never private counts!)
    public_days, cal_ok = fetch_public_contribution_calendar(username, warnings=warnings)

    # Recent PUBLIC pull requests (strictly exclude private repositories!)
    recent_prs: list[PullRequestItem] = []
    recent_pr_conn = user.get("recentPRs")
    prs_synced = isinstance(recent_pr_conn, dict) and "nodes" in recent_pr_conn
    if prs_synced:
        for node in recent_pr_conn.get("nodes") or []:
            if not node:
                continue
            repo_obj = node.get("repository") or {}
            if repo_obj.get("isPrivate") is not False:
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
        ext_first = sorted(
            [p for p in recent_prs if p.is_external], key=lambda p: p.updated_at or p.created_at, reverse=True
        )
        own_rest = sorted(
            [p for p in recent_prs if not p.is_external],
            key=lambda p: p.updated_at or p.created_at,
            reverse=True,
        )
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

    lang_bytes, lang_repo_count, lang_unavail = aggregate_language_bytes(
        raw_repos, repo_languages, username, config
    )
    avatar_url = user.get("avatarUrl") or ""
    portrait_uri = load_local_portrait_data_uri(portrait_path) or fetch_avatar_fallback_data_uri(
        avatar_url, warnings
    )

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
        contribution_days=public_days if cal_ok else [],
        language_bytes=lang_bytes,
        language_repo_count=lang_repo_count,
        language_unavailable_count=lang_unavail,
        featured_repos=select_featured_repos(raw_repos, repo_languages, username, config, limit=4),
        recent_prs=recent_prs,
        prs_synced=prs_synced,
        social_links=_merge_socials(
            user["login"], (user.get("websiteUrl") or "").strip(), social_accounts, config
        ),
        calendar_synced=cal_ok,
        calendar_complete=cal_ok,
        history=public_history(username, user.get("createdAt") or user.get("created_at"), public_days),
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


def fetch_via_rest(
    username: str, config: dict[str, Any], portrait_path: Path = DEFAULT_PORTRAIT_PATH
) -> ProfileData:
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

    if next_url:
        raise RuntimeError("Incomplete REST repository list")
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

    recent_prs = []
    prs_synced = False
    try:
        query = urllib.parse.urlencode(
            {"q": f"author:{username} type:pr is:public", "sort": "updated", "per_page": 25}
        )
        raw, _, _ = http_request(f"https://api.github.com/search/issues?{query}", timeout=12)
        result = json.loads(raw)
        if result.get("incomplete_results"):
            raise RuntimeError("Incomplete PR search")
        for row in result["items"]:
            repo = row["repository_url"].split("/repos/")[1]
            owner = repo.split("/")[0]
            recent_prs.append(
                PullRequestItem(
                    number=row["number"],
                    title=row["title"],
                    repo_full_name=repo,
                    owner=owner,
                    url=row["html_url"],
                    created_at=row["created_at"][:10],
                    updated_at=row["updated_at"][:10],
                    is_external=owner.lower() != username.lower(),
                    status=classify_pr_status(
                        row["state"],
                        merged=bool(row["pull_request"].get("merged_at")),
                        is_draft=row.get("draft", False),
                    ),
                )
            )
        prs_synced = True
    except Exception as exc:
        warnings.append(f"Public PR search failed, preserving mission log: {exc}")
        emit_warning(warnings[-1])

    # Public contribution calendar works even without a token!
    public_days, cal_ok = fetch_public_contribution_calendar(username, warnings=warnings)
    lang_bytes, lang_repo_count, lang_unavail = aggregate_language_bytes(
        repos, repo_languages, username, config
    )
    avatar_url = user.get("avatar_url") or ""
    portrait_uri = load_local_portrait_data_uri(portrait_path) or fetch_avatar_fallback_data_uri(
        avatar_url, warnings
    )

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
        contribution_days=public_days if cal_ok else [],
        language_bytes=lang_bytes,
        language_repo_count=lang_repo_count,
        language_unavailable_count=lang_unavail,
        featured_repos=select_featured_repos(repos, repo_languages, username, config, limit=4),
        recent_prs=recent_prs,
        prs_synced=prs_synced,
        social_links=_merge_socials(user["login"], (user.get("blog") or "").strip(), {}, config),
        calendar_synced=cal_ok,
        calendar_complete=cal_ok,
        history=public_history(username, user.get("createdAt") or user.get("created_at"), public_days),
        calendar_source="public",
        data_source="rest",
        warnings=warnings,
    )


def load_from_snapshot(
    path: Path, config: dict[str, Any], portrait_path: Path = DEFAULT_PORTRAIT_PATH
) -> ProfileData:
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

    portrait_uri = (
        load_local_portrait_data_uri(portrait_path)
        or snap.get("portrait_data_uri", "")
        or snap.get("avatar_data_uri", "")
    )
    total_stars = (
        int(snap["total_stars"])
        if "total_stars" in snap
        else sum(int(r.get("stargazers_count", 0)) for r in raw_repos)
    )
    lang_bytes, lang_repo_count, lang_unavail = aggregate_language_bytes(
        raw_repos, repo_languages, username, config
    )
    recent_prs = [
        PullRequestItem(
            number=int(p["number"]),
            title=p["title"],
            repo_full_name=p["repo_full_name"],
            owner=p["owner"],
            url=p["url"],
            status=classify_pr_status(
                p["status"], merged=bool(p.get("merged")), is_draft=bool(p.get("is_draft"))
            ),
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
        contribution_days=days if cal_complete else [],
        language_bytes=lang_bytes,
        language_repo_count=lang_repo_count,
        language_unavailable_count=lang_unavail,
        featured_repos=select_featured_repos(raw_repos, repo_languages, username, config, limit=4),
        recent_prs=recent_prs,
        prs_synced="recent_prs" in snap,
        social_links=snap.get("social_links")
        or _merge_socials(username, (user.get("blog") or "").strip(), {}, config),
        calendar_synced=cal_complete,
        calendar_complete=cal_complete,
        calendar_source="public",
        data_source="snapshot",
    )


def public_history(username, joined, recent):
    """Fill the part before the rolling calendar using anonymous yearly graphs."""
    if not joined or not is_complete_calendar(recent):
        return []
    first = dt.date.fromisoformat(joined[:10])
    boundary = dt.date.fromisoformat(recent[0].date)
    days = {d.date: d for d in recent}
    try:
        for year in range(first.year, boundary.year + 1):
            if dt.date(year, 1, 1) >= boundary:
                break
            url = (
                f"https://github.com/users/{urllib.parse.quote(username)}/contributions"
                f"?from={year}-01-01&to={year}-12-31"
            )
            raw, _, _ = http_request(url, headers={"Accept": "text/html"}, timeout=20)
            for day in parse_public_contributions_html(raw.decode("utf8")):
                days.setdefault(day.date, day)
        length = (dt.date.fromisoformat(recent[-1].date) - first).days + 1
        return [days[(first + dt.timedelta(days=i)).isoformat()] for i in range(length)]
    except (KeyError, ValueError, OSError, RuntimeError) as exc:
        emit_warning(f"Public history unavailable, using the rolling calendar for streaks: {exc}")
        return []


def streaks(days):
    """Allow today to remain open until the end of the public calendar day."""
    longest, run, current = [], [], []
    for i, day in enumerate(days):
        if day.count:
            run.append(day)
            if len(run) > len(longest):
                longest = run
        else:
            if i == len(days) - 1:
                current = run
            run = []
    return run or current, longest


def render_streak(days, t, mobile=False):
    current, longest = streaks(days)

    def span(run):
        if not run:
            return "No active days"
        start, end = run[0].date, run[-1].date
        if start == end:
            return format_date_short(start)
        left = format_date_short(start)
        if start[:4] == end[:4]:
            left = left.split(",")[0]
        return f"{left} – {format_date_short(end)}"

    w, h = (360, 286) if mobile else (846, 194)
    columns = [
        (sum(d.count for d in days), "Total contributions", format_date_short(days[0].date) + " – Present"),
        (len(current), "Current streak", span(current)),
        (len(longest), "Longest streak", span(longest)),
    ]
    body = ""
    for i, (n, title, period) in enumerate(columns):
        x = [91, 180, 269][i] if mobile else (i + 0.5) * w / 3
        y = 206 if mobile and i != 1 else 72 if mobile else 82
        if i == 1:
            body += f'<circle cx="{x}" cy="{y-12}" r="38" fill="none" stroke="url(#rim)" stroke-width="5" stroke-dasharray="216 24" transform="rotate(-72 {x} {y-12})"/>'
            body += place(
                x - 14,
                y - 66,
                f'<path fill="{t["emerald"]}" d="M15 0C20 11 6 10 10 20Q4 18 5 12C-4 30 22 34 24 19Q25 9 15 0Z"/>',
            )
        body += label(x, y, n, 32 if mobile else 38, 800, anchor="middle")
        body += label(
            x,
            y + 46 if i == 1 else y + 38,
            title,
            16 if mobile else 21,
            700,
            t["emerald"] if i == 1 else t["text"],
            "middle",
            limit=167 if mobile else 255,
        )
        body += label(
            x,
            y + 69 if i == 1 else y + 63,
            period,
            14 if mobile else 16,
            550,
            t["text_sec"],
            "middle",
            limit=162 if mobile and i != 1 else 244,
        )
    return panel(t, w, h, "Public contribution streaks", body)


def waves(w, h, a, b):
    return f"""<defs>
    <clipPath id="bounds"><rect width="{w}" height="{h}" rx="17"/></clipPath>
    </defs>
    <g clip-path="url(#bounds)" fill="none">
      <g transform="translate(0 {h-14}) scale({w/600} 1)">
        <path d="M0 0q150 -55 300 0t300 0t300 0t300 0" stroke="{b}" opacity=".13" stroke-width="34"><animateTransform attributeName="transform" type="translate" from="-600 0" to="0 0" dur="8s" repeatCount="indefinite"/></path>
        <path d="M0 0q150 -34 300 0t300 0t300 0t300 0" stroke="{a}" opacity=".24" stroke-width="12"><animateTransform attributeName="transform" type="translate" from="0 0" to="-600 0" dur="5s" repeatCount="indefinite"/></path>
        <path d="M0 0q150 -34 300 0t300 0t300 0t300 0" stroke="url(#rim)" opacity=".9" stroke-width="2"><animateTransform attributeName="transform" type="translate" from="0 0" to="-600 0" dur="5s" repeatCount="indefinite"/></path>
      </g>
    </g>"""


# The shell uses Aurora Nexus's diagonal accent lighting and rounded silhouette.
def panel(t, w, h, title, body, accent="emerald", end="violet", motion=False):
    a, b = t[accent], t[end]
    base = "#0e182d" if t["name"] == "dark" else "#f8fbff"
    opacity = ".20" if t["name"] == "dark" else ".10"
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">
<title>{esc(title)}</title>
<defs>
<linearGradient id="aurora" x2="1" y2="1">
<stop stop-color="{a}" stop-opacity="{opacity}"/><stop offset=".52" stop-color="{base}" stop-opacity="0"/>
<stop offset="1" stop-color="{b}" stop-opacity="{opacity}"/></linearGradient>
<linearGradient id="rim" x2="1" y2="1"><stop stop-color="{a}"/><stop offset="1" stop-color="{b}"/></linearGradient>
</defs>
<rect x="1" y="1" width="{w-2}" height="{h-2}" rx="17" fill="{base}"/>
<rect x="1" y="1" width="{w-2}" height="{h-2}" rx="17" fill="url(#aurora)" stroke="url(#rim)" stroke-opacity=".55"/>
{waves(w,h,a,b) if motion else ""}<g font-family="{FONT_SANS}" fill="{t['text']}">{body}</g></svg>"""


def label(x, y, s, size, weight=600, color="inherit", anchor="start", limit=None):
    # Bound long API strings, including unbroken repository names.
    estimate = (
        sum(0.32 if c in " .ilI,:!" else 0.95 if c in "MW@" or ord(c) > 255 else 0.56 for c in str(s)) * size
    )
    fit = f' textLength="{limit}" lengthAdjust="spacingAndGlyphs"' if limit and estimate > limit else ""
    return (
        f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" '
        f'fill="{color}" text-anchor="{anchor}"{fit}>{esc(s)}</text>'
    )


def place(x, y, content):
    return f'<g transform="translate({x} {y})">{content}</g>'


def render_skills_svg(config, t, mobile=False):
    skills = config["declared_skills"]
    w, cols = (360, 3) if mobile else (846, 5)
    body = label(24, 36, "Tech Stack", 23, 800, t["cyan"])
    rows = math.ceil(len(skills) / cols)
    balance = mobile and rows > 1 and len(skills) % cols == 1
    for i, skill in enumerate(skills):
        row, col = divmod(i, cols)
        n = min(cols, len(skills) - row * cols)
        if balance and i >= (rows - 2) * cols:
            row, col = divmod(i - (rows - 2) * cols, 2)
            row += rows - 2
            n = 2
        x = w / 2 + (col - (n - 1) / 2) * (w - 24) / cols
        y = 48 + row * 98
        body += place(x - 30, y - 2, tech_icon(skill, 60))
        body += label(
            x, y + 77, skill, 18 if mobile else 20, 650, anchor="middle", limit=(w - 24) // cols - 5
        )
    return panel(t, w, 66 + 98 * rows, "Tech Stack", body, motion=True)


def render_project(repo, t, mobile=False):
    w, h = (400, 382) if mobile else (846, 258)
    a = t[repo.accent_key]
    x = 18 if mobile else 416
    body = place(x, 18 if mobile else 27, ui_icon(repo.icon_kind, a, 34))
    body += label(
        x + 42, 44 if mobile else 54, repo.display_name, 26 if mobile else 29, 800, limit=w - x - 60
    )
    shot = DEFAULT_PROJECTS_IMG_DIR / (slug_stem(repo.name) + ".jpg")
    y = 62 if mobile else 22
    height = 156 if mobile else 198
    if shot.is_file():
        image = base64.b64encode(shot.read_bytes()).decode()
        body += (
            f'<clipPath id="screen"><rect x="18" y="{y}" width="364" height="{height}" rx="10"/></clipPath>'
            f'<image x="18" y="{y}" width="364" height="{height}" clip-path="url(#screen)" '
            f'preserveAspectRatio="xMidYMin slice" href="data:image/jpeg;base64,{image}"/>'
        )
    else:
        body += place(132, y + 12, ui_icon(repo.icon_kind, a, 132))
    lines = textwrap.wrap(repo.description, 39 if mobile else 43, max_lines=3, placeholder="…")
    for i, line in enumerate(lines):
        body += label(x, (245 if mobile else 92) + i * 24, line, 18, 550, t["text_sec"], limit=w - x - 20)
    for i, lang in enumerate(repo.languages):
        body += place(x + i * 53, 305 if mobile else 166, tech_icon(lang, 40))
    return panel(
        t,
        w,
        h,
        repo.display_name,
        body,
        repo.accent_key,
        {"violet": "cyan", "amber": "coral", "emerald": "cyan"}.get(repo.accent_key, "violet"),
        motion=True,
    )


def project_action(repo, t, live, mobile=False):
    color = t[repo.accent_key]
    title = "Live" if live else "Code"
    w = 204 if mobile else 406
    x = w // 2
    body = place(x - 79, 14, ui_icon("portfolio" if live else "github", color, 36))
    body += label(x - 30, 42, title, 26, 750)
    body += label(x + 60, 41, "↗", 24, 700, color)
    return panel(t, w, 64, title, body, repo.accent_key, repo.accent_key)


def render_mission(pr, t, mobile=False):
    w = 360 if mobile else 846
    accent = {"OPEN": "emerald", "MERGED": "violet", "DRAFT": "cyan", "CLOSED": "coral"}[pr.status]
    a = t[accent]
    body = place(15, 12, ui_icon("pr", a, 24))
    body += label(46, 31, pr.status.title(), 18, 750, a)
    body += label(w - 18, 31, format_date_short(pr.created_at), 16, 550, t["text_sec"], "end")
    repo = f"{pr.repo_full_name}#{pr.number}"
    body += label(
        18 if mobile else 132, 58 if mobile else 31, repo, 17, 650, a, limit=w - (36 if mobile else 302)
    )
    lines = textwrap.wrap(pr.title, 35 if mobile else 84)
    y = 85 if mobile else 62
    for i, line in enumerate(lines):
        body += label(18, y + i * 23, line, 17 if mobile else 18, limit=w - 36)
    return panel(t, w, y + 19 + 23 * (len(lines) - 1), repo, body, accent, accent)


def render_languages_svg(profile, t, mobile=False):
    w = 360 if mobile else 846
    items = list(profile.language_bytes.items())
    total = sum(profile.language_bytes.values())
    cx, cy = (180, 140) if mobile else (150, 159)
    body = label(cx, cy + 5, len(items), 46, 800, anchor="middle")
    body += label(cx, cy + 34, "languages", 18, 600, t["text_sec"], "middle")
    body += f'<circle cx="{cx}" cy="{cy}" r="76" stroke="{t["cyan"]}" stroke-opacity=".55" stroke-dasharray="3 6" fill="none"/>'
    y = 295 if mobile else 43
    offset = 0
    for lang, count in items:
        pct = count * 100 / total
        color = {"JavaScript": "#f2c226", "Python": "#18b8aa", "TypeScript": "#4778ee", "C": "#9373ff"}.get(
            lang, lang_color(lang, t["name"])
        )
        body += (
            f'<circle cx="{cx}" cy="{cy}" r="98" fill="none" stroke="{color}" stroke-width="31" '
            f'pathLength="100" stroke-dasharray="{pct} {100-pct}" stroke-dashoffset="{-offset}" transform="rotate(-90 {cx} {cy})">'
            f'<animate attributeName="stroke-dasharray" values="0 100;{pct} {100-pct};{pct} {100-pct}" keyTimes="0;.22;1" begin=".35s" dur="8s" repeatCount="indefinite"/></circle>'
        )
        offset += pct
        x = 18 if mobile else 310
        body += place(x, y - 23, tech_icon(lang, 30))
        body += label(x + 39, y, lang, 17, limit=115 if mobile else 135)
        right = w - 18 if mobile else w - 165
        width = 80 if mobile else 123
        start = right - width - 80
        body += f'<rect x="{start}" y="{y-12}" width="{width}" height="9" rx="4" fill="{t["bar_bg"]}"/>'
        body += f'<rect x="{start}" y="{y-12}" width="{width*pct/100}" height="9" rx="4" fill="{color}"><animate attributeName="width" values="0;{width*pct/100};{width*pct/100}" keyTimes="0;.22;1" begin=".35s" dur="8s" repeatCount="indefinite"/></rect>'
        # Only the last number shows in viewers without SVG animation support.
        steps = min(22, max(1, round(pct * 10)))
        for i in range(steps + 1):
            visible = int(i == steps)
            value = "<0.1%" if visible and pct < 0.05 else f"{pct*i/steps:.1f}%"
            body += f'<g opacity="{visible}">' + label(right, y, value, 17, 700, anchor="end")
            body += f'<animate attributeName="opacity" calcMode="discrete" values="0;1;0" keyTimes="0;{max(.00001,.22*i/steps)};{.22*(i+1)/steps if not visible else 1}" begin=".35s" dur="8s" repeatCount="indefinite"/></g>'
        if not mobile:
            body += label(w - 26, y, format_bytes(count), 17, 500, t["text_sec"], "end")
        y += 40
    return panel(t, w, max(326, y + 12), "Languages", body, "cyan", motion=True)


SOCIALS = {
    "github": ("GitHub", "violet"),
    "linkedin": ("LinkedIn", "cyan"),
    "portfolio": ("Portfolio", "emerald"),
    "email": ("Email", "coral"),
}


def render_button(kind, t):
    name, key = SOCIALS[kind]
    body = place(11, 13, ui_icon(kind, t[key], 40)) + label(57, 41, name, 22, 750)
    return panel(t, 172, 66, name, body, key, key)


def build_media_payload(profile: ProfileData, config: dict[str, Any]) -> dict[str, Any]:
    cal_stats = compute_calendar_stats(profile.contribution_days if profile.calendar_complete else [])
    return {
        "username": profile.username,
        "name": profile.name,
        "location": profile.location,
        "bio": profile.bio,
        "roles": config["hero_roles"],
        "portrait_data_uri": profile.portrait_data_uri,
        "quick": [
            ["Public repos", profile.public_repos],
            ["Stars earned", profile.total_stars],
            ["Followers", profile.followers],
        ],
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


def picture(file, alt, width="100%", responsive=True):
    sources = []
    for folder, screen in ([("mobile/", "(max-width: 767px) and "), ("", "")] if responsive else [("", "")]):
        for theme in ("dark", "light"):
            path = f"./assets/{theme}/{folder}{file}"
            media = screen + f"(prefers-color-scheme: {theme})"
            sources.append(f'<source media="{media}" srcset="{path}" />')
    return (
        "<picture>"
        + "".join(sources)
        + f'<img src="./assets/dark/{file}" alt="{esc(alt)}" width="{width}" /></picture>'
    )


def link(url, content):
    if not re.match(r"^(https?://|mailto:)", url, re.I):
        return content
    return f'<a href="{esc(url)}">{content}</a>'


def centered(content):
    return f'<p align="center">{content}</p>'


def build_projects_markdown(profile):
    sections = []
    for repo in profile.featured_repos:
        slug = slug_stem(repo.name)
        alt = f"{repo.display_name} — {repo.description} Built with {', '.join(repo.languages)}."
        art = picture(f"project-{slug}.svg", alt)
        live = repo.homepage if re.match(r"^https?://[^/]+", repo.homepage, re.I) else repo.url
        buttons = [
            link(url, picture(f"project-{slug}-{action}.svg", f"{repo.display_name} {action.title()}", "49%"))
            for action, url in [("live", live), ("code", repo.url)]
        ]
        sections.append(centered(link(repo.url, art) + "<br />" + " ".join(buttons)))
    return "\n\n".join(sections)


def external_prs(profile):
    return [pr for pr in profile.recent_prs if pr.is_external]


def build_missions_markdown(profile):
    prs = external_prs(profile)
    if not prs:
        return "No external pull requests in the latest public activity."
    top = prs[:5]
    counts = [
        f"{n} {status.lower()}"
        for status in ("OPEN", "MERGED", "CLOSED", "DRAFT")
        if (n := sum(pr.status == status for pr in prs))
    ]
    lines = [
        f"Showing **{len(top)} of {len(prs)}** external pull requests in the latest fetch · "
        + " · ".join(counts)
    ]
    rows = []
    for i, pr in enumerate(prs):
        repo = f"{pr.repo_full_name}#{pr.number}"
        desc = f"{pr.status} · {repo} — {pr.title} · {format_date_short(pr.created_at)}"
        if i < len(top):
            rows.append(link(pr.url, picture(f"mission-{i}.svg", desc)))
        else:
            rows.append("<p>" + link(pr.url, esc(desc)) + "</p>")
    lines.append("<p>" + "<br />\n".join(rows[:5]) + "</p>")
    if len(rows) > 5:
        lines.extend(
            [
                "<details>\n<summary>View " + str(len(rows) - 5) + " more pull requests</summary>",
                *rows[5:],
                "</details>",
            ]
        )
    return "\n\n".join(lines)


def build_socials_markdown(profile):
    buttons = []
    for kind, (name, _) in SOCIALS.items():
        url = profile.social_links.get(kind)
        if url:
            dest = "mailto:" + url if kind == "email" else url
            buttons.append(link(dest, picture(f"social-{kind}.svg", name + " · " + url, "136", False)))
    return centered(" ".join(buttons))


def update_readme_sections(readme_path: Path, profile: ProfileData, config=None) -> bool:
    if not readme_path.exists():
        return False
    config = config or load_config()
    original = readme_path.read_text(encoding="utf-8")
    blocks = {
        "ABOUT": esc(config["about_summary"])
        + "\n\n"
        + centered(picture("skills.svg", ", ".join(config["declared_skills"]))),
        "HERO": centered(
            link(
                profile.social_links.get("github", ""),
                picture("hero.gif", profile.name + " · " + " · ".join(config["hero_roles"])),
            )
        ),
    }
    if profile.calendar_complete:
        stats = compute_calendar_stats(profile.contribution_days)
        desc = f"{stats['total']} public contributions over {stats['active_days']} active days from {stats['period_start']} to {stats['period_end']}."
        days = profile.history or profile.contribution_days
        current, longest = streaks(days)
        streak_alt = (
            f"{sum(d.count for d in days)} contributions since {days[0].date}. "
            f"Current streak {len(current)} days. Longest streak {len(longest)} days."
        )
        blocks["CITY"] = (
            centered(picture("city.gif", desc)) + "\n\n" + centered(picture("streak.svg", streak_alt))
        )
    if profile.language_bytes and not profile.language_unavailable_count:
        total = sum(profile.language_bytes.values())
        alt = ", ".join(f"{k} {v/total:.1%}" for k, v in profile.language_bytes.items())
        blocks["STATS"] = centered(picture("languages.svg", "Language Reactor · " + alt))
    if profile.featured_repos:
        blocks["PROJECTS"] = build_projects_markdown(profile)
    if profile.prs_synced:
        blocks["MISSIONS"] = build_missions_markdown(profile)
    if profile.social_links:
        blocks["SOCIALS"] = build_socials_markdown(profile)
    updated = original
    for marker, body in blocks.items():
        updated = _replace_marker_block(updated, marker, body)
    return atomic_write_text(readme_path, updated) if updated != original else False


def generate_svgs(profile: ProfileData, out_dir: Path, config: dict[str, Any]) -> list[Path]:
    written = []
    for mode, theme in THEMES.items():
        root = out_dir / mode
        cards = {}
        for kind in SOCIALS:
            if profile.social_links.get(kind):
                cards[root / f"social-{kind}.svg"] = render_button(kind, theme)
        for mobile in (False, True):
            folder = root / "mobile" if mobile else root
            for repo in profile.featured_repos:
                slug = slug_stem(repo.name)
                cards[folder / f"project-{slug}.svg"] = render_project(repo, theme, mobile)
                for action in ("live", "code"):
                    cards[folder / f"project-{slug}-{action}.svg"] = project_action(
                        repo, theme, action == "live", mobile
                    )
            if profile.calendar_complete:
                cards[folder / "streak.svg"] = render_streak(
                    profile.history or profile.contribution_days, theme, mobile
                )
            cards[folder / "skills.svg"] = render_skills_svg(config, theme, mobile)
            if profile.language_bytes and not profile.language_unavailable_count:
                cards[folder / "languages.svg"] = render_languages_svg(profile, theme, mobile)
            if profile.prs_synced:
                for i, pr in enumerate(external_prs(profile)[:5]):
                    cards[folder / f"mission-{i}.svg"] = render_mission(pr, theme, mobile)
        for path, body in cards.items():
            atomic_write_svg(path, body)
            written.append(path)
    return written


def detect_username(cli_username: str | None, config) -> str:
    if cli_username:
        return cli_username
    owner = os.environ.get("GITHUB_REPOSITORY_OWNER")
    if owner:
        return owner
    full = os.environ.get("GITHUB_REPOSITORY", "")
    if "/" in full:
        return full.split("/", 1)[0]
    return config["username"]


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate Aurora Nexus profile assets & data.")
    parser.add_argument("--username", help="GitHub username (defaults to GITHUB_REPOSITORY_OWNER).")
    parser.add_argument(
        "--output-dir", default="assets", help="Output directory (creates dark/ and light/ subdirs)."
    )
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="Path to profile-config.json.")
    parser.add_argument(
        "--portrait", default=str(DEFAULT_PORTRAIT_PATH), help="Path to independent square portrait image."
    )
    parser.add_argument("--readme", help="Optional README.md path to update AUTO marker sections.")
    parser.add_argument("--input-json", help="Optional local JSON snapshot for offline generation/testing.")
    parser.add_argument("--media-data-out", help="Write JSON payload consumed by scripts/render_media.mjs.")
    args = parser.parse_args()

    out_dir = Path(args.output_dir)
    portrait_path = Path(args.portrait)
    try:
        config = load_config(Path(args.config))
        username = detect_username(args.username, config)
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
        changed = update_readme_sections(Path(args.readme), profile, config)
        if changed:
            print(f"[ok] Synchronized dynamic sections in {args.readme}")
    print(f"[ok] Generated {len(written)} SVG asset(s) in {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
