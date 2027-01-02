#!/usr/bin/env python3
"""Generate Aurora Emerald GitHub Profile README SVG assets.

Uses only the Python standard library so it runs cleanly in GitHub Actions
with zero extra dependencies.

Data sources:
  - GitHub GraphQL API (primary when GITHUB_TOKEN / GH_TOKEN is set)
  - GitHub REST API (fallback when unauthenticated)
  - Optional --input-json snapshot for offline builds and testing

Authentication:
  - For reliable GitHub Actions execution (including user-level
    contributionsCollection, all-time PR/issue counts, and cross-repo stats),
    provide a classic PAT secret named PROFILE_TOKEN with scope:
      * read:user  (minimum required; add `repo` only for private metrics)
  - The user `email` field is intentionally NOT queried via GraphQL to avoid
    `Resource not accessible by integration` / `user:email` scope errors.

Reliability guarantees:
  - Full repository pagination for both GraphQL and REST APIs.
  - Deterministic SHA-256 SVG element IDs (byte-for-byte identical output
    across separate Python processes for identical inputs).
  - Never overwrites previously valid synchronized assets with partial,
    incomplete, REST-fallback, or failed-avatar placeholders.
  - Distinguishes genuine zero-contribution 365-day calendars from missing
    or incomplete calendars.
  - Emits GitHub Actions `::warning::` / `::error::` annotations and exits
    non-zero on unrecoverable synchronization failures.
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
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

# ---------------------------------------------------------------------------
# Design System — Aurora Emerald (LOCKED)
# ---------------------------------------------------------------------------

COLORS = {
    "bg_main": "#0D1117",
    "card_bg": "#082F30",
    "deep_emerald": "#063B38",
    "secondary_emerald": "#105650",
    "accent": "#2DD4BF",
    "turquoise": "#5EEAD4",
    "mint": "#CCFBF1",
    "text_primary": "#E6EDF3",
    "text_secondary": "#99F6E4",
    "text_muted": "#6BB3AA",
    "border": "#238C82",
    "divider": "#16534E",
}

FONT_SANS = "'Segoe UI', -apple-system, BlinkMacSystemFont, 'Inter', 'Helvetica Neue', Arial, sans-serif"
FONT_MONO = "'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace"

LANG_COLORS = {
    "TypeScript": "#3178C6",
    "JavaScript": "#F1E05A",
    "Python": "#3572A5",
    "Java": "#E07B39",
    "HTML": "#E34C26",
    "CSS": "#663399",
    "C": "#89A3B8",
    "C++": "#F34B7D",
    "PHP": "#777BB4",
    "Go": "#00ADD8",
    "Rust": "#DEA584",
    "Shell": "#89E051",
    "Dockerfile": "#384D54",
}

DEFAULT_BIO = "Computer Science Undergraduate | Software Developer | Open Source Contributor"

# Original About Me content restored cleanly in Aurora Emerald
ABOUT_HIGHLIGHTS = [
    "CSE Student · Code. Build. Scale.",
    "Logic × Creativity → Solutions",
    "Exploring tech, breaking limits",
    "Ordinary is boring. Extraordinary is mine.",
]

# Full preserved technical skill set (original C, C++, Python, Java, HTML, CSS, JS + verified additions)
CORE_SKILLS = [
    "C",
    "C++",
    "Python",
    "Java",
    "HTML",
    "CSS",
    "JavaScript",
    "TypeScript",
    "Vite",
    "Docker",
]

# Exact number of contiguous unique calendar days required for a 365-day contribution city
EXPECTED_CALENDAR_DAYS = 365

# Sentinel text used to detect unsynced placeholder SVGs on disk
UNSYNCED_CITY_MARKER = "Awaiting GraphQL Sync"
UNSYNCED_STATS_MARKER = "Requires GraphQL sync"

# Priority order for Landmarks (featured projects)
FEATURED_REPO_ORDER = [
    "RailGuard",
    "Weather-Sentinel",
    "MHA-DokuWiki",
    "Campus-Connect",
]

# Concise descriptions (restoring original Frontend Developer role & events detail for Campus Connect)
REPO_DESCRIPTION_OVERRIDES = {
    "RailGuard": "AI-based railway track defect and crack detection system.",
    "Weather-Sentinel": (
        "Context-aware weather risk platform for outdoor activity safety "
        "insights and optimal timing."
    ),
    "MHA-DokuWiki": "Fan-made My Hero Academia wiki clone built with HTML and CSS.",
    "Campus-Connect": (
        "Inter-college community platform for discussions, events, and "
        "collaboration. Frontend Developer (clean UI & interactions)."
    ),
}

# Verified extra tech tags inferred strictly from repository tree/config files
REPO_VERIFIED_EXTRAS = {
    "RailGuard": ["Docker"],
    "Weather-Sentinel": ["Vite"],
}

# Social profile configuration (only verified/configured links are rendered)
DEFAULT_SOCIALS = {
    "github": "https://github.com/{username}",
    "linkedin": "https://www.linkedin.com/in/sbalaji0627",
    "portfolio": "https://sbalajiportfolio.is-a.dev/",
    "email": "sbalaji272006@gmail.com",
}

# Regex to extract an embedded base64 avatar data URI from an existing hero.svg
EMBEDDED_AVATAR_RE = re.compile(r'<image\s+href="(data:image/[a-zA-Z0-9+.\-]+;base64,[A-Za-z0-9+/=]+)"')


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------


@dataclass
class ContributionDay:
    date: str  # YYYY-MM-DD
    count: int


@dataclass
class RepoInfo:
    name: str
    description: str
    url: str
    primary_language: str
    languages: list[str]
    stars: int
    forks: int
    homepage: str = ""
    is_fork: bool = False
    is_archived: bool = False
    has_language_breakdown: bool = True


@dataclass
class ProfileData:
    username: str
    name: str
    bio: str
    avatar_data_uri: str = ""
    avatar_url: str = ""
    public_repos: int = 0
    total_stars: int = 0
    followers: int = 0
    following: int = 0
    pull_requests: int | None = None
    issues: int | None = None
    total_contributions: int | None = None
    contribution_days: list[ContributionDay] = field(default_factory=list)
    contribution_start: str = ""
    contribution_end: str = ""
    top_languages: list[str] = field(default_factory=list)
    featured_repos: list[RepoInfo] = field(default_factory=list)
    social_links: dict[str, str] = field(default_factory=dict)
    calendar_synced: bool = False
    calendar_complete: bool = False
    data_source: str = "graphql"  # "graphql", "rest", or "snapshot"
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# GitHub Actions annotations & logging
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# Formatting & SVG helpers
# ---------------------------------------------------------------------------


def esc(text: str) -> str:
    return html.escape(str(text), quote=True)


def stable_id(prefix: str, value: str, length: int = 10) -> str:
    """Deterministic SHA-256 identifier (identical across Python processes)."""
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:length]
    return f"{prefix}_{digest}"


def approx_text_width(text: str, font_size: float, tracking: float = 0.0, bold: bool = False) -> float:
    """Conservative width estimate for sans-serif text in SVG."""
    width = 0.0
    for ch in text:
        if ch in "ilI.,:;|!'` ":
            width += 0.30
        elif ch in "MWmw@#%&QG":
            width += 0.88
        elif ch.isupper():
            width += 0.70
        elif ch.isdigit():
            width += 0.60
        elif ch in "-–—":
            width += 0.44
        else:
            width += 0.56
    factor = 1.12 if bold else 1.0
    return (width * font_size + max(0, len(text) - 1) * tracking * font_size) * factor


def fit_font_size(
    text: str, max_width: float, default_size: float, min_size: float, tracking: float = 0.0, bold: bool = False
) -> float:
    w = approx_text_width(text, default_size, tracking, bold=bold)
    if w <= max_width or w <= 0:
        return default_size
    return max(min_size, round(default_size * (max_width / w), 1))


def truncate_text(text: str, max_width: float, font_size: float, bold: bool = False) -> str:
    if approx_text_width(text, font_size, bold=bold) <= max_width:
        return text
    trimmed = text
    while len(trimmed) > 3 and approx_text_width(trimmed + "…", font_size, bold=bold) > max_width:
        trimmed = trimmed[:-1].rstrip()
    return trimmed + "…"


def wrap_lines(text: str, max_chars: int, max_lines: int = 2) -> list[str]:
    clean = " ".join(text.split())
    if not clean:
        return []
    lines = textwrap.wrap(clean, width=max_chars, break_long_words=False, break_on_hyphens=False)
    if len(lines) <= max_lines:
        return lines
    kept = lines[:max_lines]
    last = kept[-1].rstrip(" .,;:-")
    if len(last) > max_chars - 1:
        last = last[: max_chars - 1].rsplit(" ", 1)[0]
    kept[-1] = last + "…"
    return kept


def format_compact(value: int | None) -> str:
    if value is None:
        return "—"
    if value >= 1_000_000:
        val = value / 1_000_000
        return f"{val:.1f}M".replace(".0M", "M")
    if value >= 10_000:
        val = value / 1_000
        return f"{val:.1f}K".replace(".0K", "K")
    return f"{value:,}"


def format_date_short(iso_date: str) -> str:
    if not iso_date:
        return ""
    try:
        parsed = dt.date.fromisoformat(iso_date[:10])
        return parsed.strftime("%b %d, %Y")
    except ValueError:
        return iso_date


def format_month_year(iso_date: str) -> str:
    if not iso_date:
        return ""
    try:
        parsed = dt.date.fromisoformat(iso_date[:10])
        return parsed.strftime("%b %Y")
    except ValueError:
        return iso_date


def hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def lerp_color(c1: str, c2: str, t: float) -> str:
    t = max(0.0, min(1.0, t))
    r1, g1, b1 = hex_to_rgb(c1)
    r2, g2, b2 = hex_to_rgb(c2)
    r = round(r1 + (r2 - r1) * t)
    g = round(g1 + (g2 - g1) * t)
    b = round(b1 + (b2 - b1) * t)
    return f"#{r:02X}{g:02X}{b:02X}"


def validate_svg(svg_content: str) -> None:
    """Ensure generated SVG is well-formed XML with an svg root element."""
    root = ET.fromstring(svg_content)
    tag = root.tag.split("}")[-1] if "}" in root.tag else root.tag
    if tag != "svg":
        raise ValueError(f"Expected <svg> root element, got <{tag}>")


def atomic_write_svg(path: Path, content: str) -> bool:
    """Validate and atomically write SVG. Returns True if file changed."""
    validate_svg(content)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        existing = path.read_text(encoding="utf-8")
        if existing == content:
            return False
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False
    ) as tmp:
        tmp.write(content)
        tmp_path = Path(tmp.name)
    tmp_path.replace(path)
    return True


def _extract_existing_avatar(hero_path: Path) -> str:
    if not hero_path.exists():
        return ""
    try:
        m = EMBEDDED_AVATAR_RE.search(hero_path.read_text(encoding="utf-8"))
        return m.group(1) if m else ""
    except OSError:
        return ""


def _existing_file_is_synced(path: Path, unsynced_marker: str) -> bool:
    if not path.exists():
        return False
    try:
        txt = path.read_text(encoding="utf-8")
        validate_svg(txt)
        return unsynced_marker not in txt
    except (OSError, ET.ParseError, ValueError):
        return False


# ---------------------------------------------------------------------------
# Streaks & calendar analytics
# ---------------------------------------------------------------------------


def is_complete_calendar(days: list[ContributionDay]) -> bool:
    """Validate an exact, unique, contiguous 365-day calendar (including genuine all-zero).

    Rejects empty, partial (e.g. 300-day, 364-day), oversized (366+ day),
    duplicate-date, gapped/non-contiguous, malformed, or negative-count calendars.
    """
    if len(days) != EXPECTED_CALENDAR_DAYS:
        return False
    parsed_dates: set[dt.date] = set()
    for d in days:
        try:
            date_str = d.date[:10]
            if len(date_str) != 10:
                return False
            parsed = dt.date.fromisoformat(date_str)
            if d.count < 0:
                return False
            if parsed in parsed_dates:
                return False
            parsed_dates.add(parsed)
        except (ValueError, TypeError):
            return False
    if len(parsed_dates) != EXPECTED_CALENDAR_DAYS:
        return False
    ordered = sorted(parsed_dates)
    if (ordered[-1] - ordered[0]).days != EXPECTED_CALENDAR_DAYS - 1:
        return False
    return True


def compute_calendar_stats(days: list[ContributionDay]) -> dict[str, Any]:
    if not days:
        return {
            "total": None,
            "active_days": None,
            "busiest_day": None,
            "busiest_date": "",
            "current_streak": None,
            "current_start": "",
            "current_end": "",
            "longest_streak": None,
            "longest_start": "",
            "longest_end": "",
            "period_start": "",
            "period_end": "",
        }

    # Deduplicate by date preserving latest entry, then sort chronologically
    dedup: dict[str, int] = {}
    for d in days:
        dedup[d.date[:10]] = max(0, int(d.count))
    ordered = [ContributionDay(date=k, count=v) for k, v in sorted(dedup.items())]

    total = sum(d.count for d in ordered)
    active_days = sum(1 for d in ordered if d.count > 0)
    busiest = max(ordered, key=lambda d: d.count)

    # Longest streak within the calendar period
    longest = 0
    longest_start = ""
    longest_end = ""
    run = 0
    run_start = ""
    for d in ordered:
        if d.count > 0:
            if run == 0:
                run_start = d.date
            run += 1
            if run > longest:
                longest = run
                longest_start = run_start
                longest_end = d.date
        else:
            run = 0

    # Current streak: walk backwards from most recent day.
    # If today (last entry) has 0 contributions, allow yesterday to keep streak alive.
    idx = len(ordered) - 1
    if idx >= 0 and ordered[idx].count == 0 and idx > 0 and ordered[idx - 1].count > 0:
        idx -= 1

    current = 0
    current_end = ordered[idx].date if idx >= 0 and ordered[idx].count > 0 else ""
    current_start = ""
    while idx >= 0 and ordered[idx].count > 0:
        current += 1
        current_start = ordered[idx].date
        idx -= 1

    return {
        "total": total,
        "active_days": active_days,
        "busiest_day": busiest.count,
        "busiest_date": busiest.date,
        "current_streak": current,
        "current_start": current_start,
        "current_end": current_end,
        "longest_streak": longest,
        "longest_start": longest_start,
        "longest_end": longest_end,
        "period_start": ordered[0].date,
        "period_end": ordered[-1].date,
    }


def make_initials(name: str) -> str:
    parts = [p for p in name.strip().split() if p]
    if not parts:
        return "GH"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[-1][0]).upper()


# ---------------------------------------------------------------------------
# GitHub API fetching (GraphQL primary with pagination, REST fallback)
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
        "User-Agent": "aurora-emerald-profile-generator/1.1",
        "Accept": "application/vnd.github+json",
    }
    if headers:
        req_headers.update(headers)
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    if data is not None:
        req_headers.setdefault("Content-Type", "application/json")

    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        resp_headers = {k.lower(): v for k, v in resp.headers.items()}
        return resp.read(), getattr(resp, "status", 200), resp_headers


def fetch_avatar_data_uri(avatar_url: str, warnings: list[str] | None = None) -> str:
    if not avatar_url:
        return ""
    sep = "&" if "?" in avatar_url else "?"
    url = f"{avatar_url}{sep}s=256" if "avatars.githubusercontent.com" in avatar_url else avatar_url
    try:
        raw, _, _ = http_request(url, headers={"Accept": "image/*"}, timeout=15)
        if not raw or len(raw) > 2_000_000:
            msg = f"Avatar response invalid or too large ({len(raw)} bytes)."
            if warnings is not None:
                warnings.append(msg)
            emit_warning(msg)
            return ""
        mime = "image/png"
        if raw[:3] == b"\xff\xd8\xff":
            mime = "image/jpeg"
        elif raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
            mime = "image/webp"
        b64 = base64.b64encode(raw).decode("ascii")
        return f"data:{mime};base64,{b64}"
    except Exception as exc:
        msg = f"Could not download avatar image: {exc}"
        if warnings is not None:
            warnings.append(msg)
        emit_warning(msg)
        return ""


def build_featured_repos(raw_repos: list[dict[str, Any]], repo_languages: dict[str, dict[str, int]]) -> list[RepoInfo]:
    by_name = {r["name"]: r for r in raw_repos}
    selected: list[dict[str, Any]] = []
    seen: set[str] = set()

    for name in FEATURED_REPO_ORDER:
        if name in by_name:
            selected.append(by_name[name])
            seen.add(name)

    if len(selected) < 4:
        extras = [
            r for r in raw_repos
            if r["name"] not in seen and not r.get("fork") and not r.get("archived") and r["name"] != r.get("owner_login")
        ]
        extras.sort(key=lambda r: (r.get("stargazers_count", 0), r.get("forks_count", 0)), reverse=True)
        for r in extras:
            if len(selected) >= 4:
                break
            selected.append(r)
            seen.add(r["name"])

    result: list[RepoInfo] = []
    for r in selected[:4]:
        name = r["name"]
        langs_map = repo_languages.get(name, {})
        has_breakdown = bool(langs_map)
        if langs_map:
            sorted_langs = [k for k, _ in sorted(langs_map.items(), key=lambda kv: kv[1], reverse=True)]
        elif r.get("language"):
            sorted_langs = [r["language"]]
        else:
            sorted_langs = []

        # Append strictly verified extras (e.g., Dockerfile -> Docker, vite.config.ts -> Vite)
        tags: list[str] = []
        extras = REPO_VERIFIED_EXTRAS.get(name, [])
        for idx_l, lang in enumerate(sorted_langs):
            tag = "Docker" if lang == "Dockerfile" else lang
            if tag not in tags:
                tags.append(tag)
            if idx_l == 1:
                for extra in extras:
                    if extra not in tags:
                        tags.append(extra)
        for extra in extras:
            if extra not in tags:
                tags.append(extra)

        desc = REPO_DESCRIPTION_OVERRIDES.get(name) or (r.get("description") or "").strip()
        if not desc:
            desc = "Open-source project on GitHub."

        primary_lang = r.get("language") or (sorted_langs[0] if sorted_langs else "Code")
        result.append(
            RepoInfo(
                name=name,
                description=desc,
                url=r.get("html_url") or r.get("url") or "",
                primary_language=primary_lang,
                languages=tags[:4],
                stars=int(r.get("stargazers_count", 0)),
                forks=int(r.get("forks_count", 0)),
                homepage=(r.get("homepage") or "").strip(),
                is_fork=bool(r.get("fork", False)),
                is_archived=bool(r.get("archived", False)),
                has_language_breakdown=has_breakdown,
            )
        )
    return result


def compute_top_languages(
    raw_repos: list[dict[str, Any]],
    repo_languages: dict[str, dict[str, int]],
    username: str,
    limit: int = 4,
) -> list[str]:
    """Compute top languages excluding forks and the profile/stats forks."""
    excluded = {username.lower(), "github-readme-streak-stats"}
    byte_totals: dict[str, int] = {}
    repo_counts: dict[str, int] = {}

    for r in raw_repos:
        if r.get("fork") or r["name"].lower() in excluded:
            continue
        langs = repo_languages.get(r["name"], {})
        if langs:
            for lang, count in langs.items():
                if lang in ("Dockerfile", "Shell"):
                    continue
                byte_totals[lang] = byte_totals.get(lang, 0) + int(count)
        prim = r.get("language")
        if prim and prim not in ("Dockerfile", "Shell"):
            repo_counts[prim] = repo_counts.get(prim, 0) + 1

    if byte_totals:
        ranked = sorted(byte_totals.items(), key=lambda kv: kv[1], reverse=True)
        return [k for k, _ in ranked[:limit]]
    ranked = sorted(repo_counts.items(), key=lambda kv: kv[1], reverse=True)
    return [k for k, _ in ranked[:limit]]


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
        lang_map = {
            edge["node"]["name"]: int(edge["size"])
            for edge in edges
            if edge and edge.get("node") and edge["node"].get("name")
        }
        repo_languages[node["name"]] = lang_map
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
                "owner_login": username,
            }
        )
    return stars_sum


def fetch_via_graphql(username: str, token: str) -> ProfileData:
    # NOTE: `email` is intentionally omitted — querying User.email requires `user:email`
    # and can trigger `Resource not accessible by integration` with scoped tokens.
    initial_query = """
    query($login: String!, $after: String) {
      user(login: $login) {
        login
        name
        bio
        avatarUrl
        websiteUrl
        followers { totalCount }
        following { totalCount }
        pullRequests(states: [OPEN, MERGED, CLOSED]) { totalCount }
        issues(states: [OPEN, CLOSED]) { totalCount }
        repositories(
          first: 100
          after: $after
          privacy: PUBLIC
          ownerAffiliations: OWNER
          orderBy: {field: UPDATED_AT, direction: DESC}
        ) {
          totalCount
          pageInfo {
            hasNextPage
            endCursor
          }
          nodes {
            name
            description
            url
            homepageUrl
            stargazerCount
            forkCount
            isFork
            isArchived
            primaryLanguage { name }
            languages(first: 8, orderBy: {field: SIZE, direction: DESC}) {
              edges {
                size
                node { name }
              }
            }
          }
        }
        contributionsCollection {
          contributionCalendar {
            totalContributions
            weeks {
              contributionDays {
                date
                contributionCount
              }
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
          pageInfo {
            hasNextPage
            endCursor
          }
          nodes {
            name
            description
            url
            homepageUrl
            stargazerCount
            forkCount
            isFork
            isArchived
            primaryLanguage { name }
            languages(first: 8, orderBy: {field: SIZE, direction: DESC}) {
              edges {
                size
                node { name }
              }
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
    data = body.get("data") or {}
    user = data.get("user")
    if not user:
        raise RuntimeError(f"GitHub user '{username}' not found or inaccessible in GraphQL response")

    # Validate required sections for partial response detection
    repos_conn = user.get("repositories")
    if not repos_conn or "nodes" not in repos_conn:
        raise RuntimeError("GraphQL response missing repositories connection")

    raw_repos: list[dict[str, Any]] = []
    repo_languages: dict[str, dict[str, int]] = {}
    total_stars = _parse_graphql_repo_nodes(repos_conn.get("nodes") or [], username, raw_repos, repo_languages)

    # Paginate remaining repositories if user owns > 100 public repositories
    page_info = repos_conn.get("pageInfo") or {}
    page_guard = 0
    while page_info.get("hasNextPage") and page_info.get("endCursor") and page_guard < 20:
        page_guard += 1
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
            msg = f"GraphQL pagination stopped at page {page_guard + 1}: {p_body['errors']}"
            warnings.append(msg)
            emit_warning(msg)
            break
        p_conn = ((p_body.get("data") or {}).get("user") or {}).get("repositories") or {}
        total_stars += _parse_graphql_repo_nodes(p_conn.get("nodes") or [], username, raw_repos, repo_languages)
        page_info = p_conn.get("pageInfo") or {}

    if not raw_repos:
        raise RuntimeError("GraphQL returned zero repositories; refusing to overwrite assets")

    # Extract contribution calendar and validate completeness
    cal = ((user.get("contributionsCollection") or {}).get("contributionCalendar")) or {}
    days: list[ContributionDay] = []
    for week in cal.get("weeks") or []:
        for day in (week or {}).get("contributionDays") or []:
            if day and day.get("date") is not None and day.get("contributionCount") is not None:
                days.append(ContributionDay(date=str(day["date"]), count=int(day["contributionCount"])))
    days.sort(key=lambda d: d.date)
    if len(days) > 365:
        days = days[-365:]

    cal_complete = is_complete_calendar(days)
    if not cal_complete:
        msg = (
            f"Contribution calendar invalid or incomplete ({len(days)} days received, "
            f"exact contiguous unique {EXPECTED_CALENDAR_DAYS}-day range required). "
            "Valid existing city/stats SVGs will be preserved."
        )
        warnings.append(msg)
        emit_warning(msg)

    # Extract optional counts cleanly (None if missing in partial response)
    pr_conn = user.get("pullRequests")
    issue_conn = user.get("issues")
    prs_val = int(pr_conn["totalCount"]) if isinstance(pr_conn, dict) and "totalCount" in pr_conn else None
    issues_val = int(issue_conn["totalCount"]) if isinstance(issue_conn, dict) and "totalCount" in issue_conn else None
    if prs_val is None or issues_val is None:
        msg = "Partial GraphQL response missing pullRequests or issues totalCount."
        warnings.append(msg)
        emit_warning(msg)

    socials = {
        "github": DEFAULT_SOCIALS["github"].format(username=user["login"]),
        "linkedin": DEFAULT_SOCIALS["linkedin"],
        "portfolio": (user.get("websiteUrl") or "").strip() or DEFAULT_SOCIALS["portfolio"],
        "email": DEFAULT_SOCIALS["email"],
    }
    socials = {k: v for k, v in socials.items() if v}

    avatar_url = user.get("avatarUrl") or ""
    avatar_data_uri = fetch_avatar_data_uri(avatar_url, warnings=warnings)

    cal_stats = compute_calendar_stats(days) if cal_complete else {}

    return ProfileData(
        username=user["login"],
        name=(user.get("name") or "").strip() or user["login"],
        bio=(user.get("bio") or "").strip() or DEFAULT_BIO,
        avatar_data_uri=avatar_data_uri,
        avatar_url=avatar_url,
        public_repos=int(repos_conn.get("totalCount", len(raw_repos))),
        total_stars=total_stars,
        followers=int((user.get("followers") or {}).get("totalCount", 0)),
        following=int((user.get("following") or {}).get("totalCount", 0)),
        pull_requests=prs_val,
        issues=issues_val,
        total_contributions=cal_stats.get("total") if cal_complete else None,
        contribution_days=days if cal_complete else [],
        contribution_start=cal_stats.get("period_start", "") if cal_complete else "",
        contribution_end=cal_stats.get("period_end", "") if cal_complete else "",
        top_languages=compute_top_languages(raw_repos, repo_languages, username, limit=4),
        featured_repos=build_featured_repos(raw_repos, repo_languages),
        social_links=socials,
        calendar_synced=cal_complete,
        calendar_complete=cal_complete,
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


def fetch_via_rest(username: str) -> ProfileData:
    warnings: list[str] = []
    user_raw, _, _ = http_request(f"https://api.github.com/users/{urllib.parse.quote(username)}")
    user = json.loads(user_raw.decode("utf-8"))

    # Full pagination for public repos
    repos: list[dict[str, Any]] = []
    next_url = f"https://api.github.com/users/{urllib.parse.quote(username)}/repos?per_page=100&sort=updated"
    page_guard = 0
    while next_url and page_guard < 20:
        page_guard += 1
        repos_raw, _, resp_headers = http_request(next_url)
        page_items = json.loads(repos_raw.decode("utf-8"))
        if not isinstance(page_items, list):
            raise RuntimeError("REST repositories response was not a list")
        repos.extend(page_items)
        next_url = _next_link_url(resp_headers.get("link", ""))

    if not repos:
        raise RuntimeError("REST API returned zero repositories; refusing to overwrite assets")

    total_stars = sum(int(r.get("stargazers_count", 0)) for r in repos)
    repo_languages: dict[str, dict[str, int]] = {}
    for r in repos:
        if r["name"] in FEATURED_REPO_ORDER and r.get("languages_url"):
            try:
                lr, _, _ = http_request(r["languages_url"], timeout=12)
                repo_languages[r["name"]] = json.loads(lr.decode("utf-8"))
            except Exception as exc:
                msg = f"REST languages fetch failed for {r['name']}: {exc}"
                warnings.append(msg)
                emit_warning(msg)

    # Best-effort public search counts for all-time PRs and issues
    prs_count: int | None = None
    issues_count: int | None = None
    for q_type in ("pr", "issue"):
        try:
            sr, _, _ = http_request(
                f"https://api.github.com/search/issues?q=author:{urllib.parse.quote(username)}+type:{q_type}&per_page=1",
                timeout=12,
            )
            count = int(json.loads(sr.decode("utf-8")).get("total_count", 0))
            if q_type == "pr":
                prs_count = count
            else:
                issues_count = count
        except Exception as exc:
            msg = f"REST search count failed for {q_type}: {exc}"
            warnings.append(msg)
            emit_warning(msg)

    socials = {
        "github": DEFAULT_SOCIALS["github"].format(username=user["login"]),
        "linkedin": DEFAULT_SOCIALS["linkedin"],
        "portfolio": (user.get("blog") or "").strip() or DEFAULT_SOCIALS["portfolio"],
        "email": DEFAULT_SOCIALS["email"],
    }
    socials = {k: v for k, v in socials.items() if v}

    avatar_url = user.get("avatar_url") or ""
    avatar_data_uri = fetch_avatar_data_uri(avatar_url, warnings=warnings)

    msg = "REST API fallback cannot fetch contribution calendar; existing synced city/stats SVGs will be preserved."
    warnings.append(msg)
    emit_warning(msg)

    return ProfileData(
        username=user["login"],
        name=(user.get("name") or "").strip() or user["login"],
        bio=(user.get("bio") or "").strip() or DEFAULT_BIO,
        avatar_data_uri=avatar_data_uri,
        avatar_url=avatar_url,
        public_repos=int(user.get("public_repos", len(repos))),
        total_stars=total_stars,
        followers=int(user.get("followers", 0)),
        following=int(user.get("following", 0)),
        pull_requests=prs_count,
        issues=issues_count,
        total_contributions=None,
        contribution_days=[],
        top_languages=compute_top_languages(repos, repo_languages, username, limit=4),
        featured_repos=build_featured_repos(repos, repo_languages),
        social_links=socials,
        calendar_synced=False,
        calendar_complete=False,
        data_source="rest",
        warnings=warnings,
    )


def load_from_snapshot(path: Path) -> ProfileData:
    """Load ProfileData from a local JSON snapshot (offline builds & testing)."""
    snap = json.loads(path.read_text(encoding="utf-8"))
    user = snap["user"]
    raw_repos = snap.get("repos", [])
    repo_languages = snap.get("repo_languages", {})
    username = user["login"]

    days = [ContributionDay(date=d["date"], count=int(d["count"])) for d in snap.get("contribution_days", [])]
    days.sort(key=lambda d: d.date)
    if len(days) > 365:
        days = days[-365:]

    cal_complete = is_complete_calendar(days)

    avatar_data_uri = snap.get("avatar_data_uri", "")
    if not avatar_data_uri and snap.get("avatar_path"):
        ap = Path(snap["avatar_path"])
        if ap.exists():
            raw = ap.read_bytes()
            mime = "image/jpeg" if raw[:3] == b"\xff\xd8\xff" else "image/png"
            avatar_data_uri = f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"

    total_stars = int(snap["total_stars"]) if "total_stars" in snap else sum(
        int(r.get("stargazers_count", 0)) for r in raw_repos
    )

    socials = snap.get("social_links") or {
        "github": DEFAULT_SOCIALS["github"].format(username=username),
        "linkedin": DEFAULT_SOCIALS["linkedin"],
        "portfolio": (user.get("blog") or "").strip() or DEFAULT_SOCIALS["portfolio"],
        "email": DEFAULT_SOCIALS["email"],
    }
    socials = {k: v for k, v in socials.items() if v}

    cal_stats = compute_calendar_stats(days) if cal_complete else {}

    return ProfileData(
        username=username,
        name=(user.get("name") or "").strip() or username,
        bio=(user.get("bio") or "").strip() or DEFAULT_BIO,
        avatar_data_uri=avatar_data_uri,
        avatar_url=user.get("avatar_url") or "",
        public_repos=int(user.get("public_repos", len(raw_repos))),
        total_stars=total_stars,
        followers=int(user.get("followers", 0)),
        following=int(user.get("following", 0)),
        pull_requests=snap.get("pull_requests"),
        issues=snap.get("issues"),
        total_contributions=cal_stats.get("total") if cal_complete else None,
        contribution_days=days if cal_complete else [],
        contribution_start=cal_stats.get("period_start", "") if cal_complete else "",
        contribution_end=cal_stats.get("period_end", "") if cal_complete else "",
        top_languages=snap.get("top_languages") or compute_top_languages(raw_repos, repo_languages, username, limit=4),
        featured_repos=build_featured_repos(raw_repos, repo_languages),
        social_links=socials,
        calendar_synced=cal_complete,
        calendar_complete=cal_complete,
        data_source="snapshot",
    )


# ---------------------------------------------------------------------------
# SVG Renderers — Aurora Emerald (LOCKED aesthetic)
# ---------------------------------------------------------------------------


def render_hero_svg(profile: ProfileData) -> str:
    W, H = 1200, 330
    cx, cy, r = 132, 134, 58

    name_size = fit_font_size(profile.name, max_width=580, default_size=60, min_size=32, tracking=-0.015, bold=True)
    display_name = truncate_text(profile.name, 590, name_size, bold=True)
    username_text = f"@{profile.username}"
    user_size = fit_font_size(username_text, max_width=560, default_size=19, min_size=13, tracking=0.05, bold=True)
    bio_lines = wrap_lines(profile.bio, max_chars=78, max_lines=2)

    stars_label = format_compact(profile.total_stars)
    stars_size = fit_font_size(stars_label, max_width=210, default_size=60, min_size=38, bold=True)

    if profile.avatar_data_uri:
        avatar_inner = f"""
      <image href="{profile.avatar_data_uri}" x="{cx - r}" y="{cy - r}" width="{r * 2}" height="{r * 2}" preserveAspectRatio="xMidYMid slice"/>"""
    else:
        initials = esc(make_initials(profile.name))
        avatar_inner = f"""
      <rect x="{cx - r}" y="{cy - r}" width="{r * 2}" height="{r * 2}" fill="url(#avatarFallbackGrad)"/>
      <circle cx="{cx}" cy="{cy}" r="{r - 10}" fill="none" stroke="{COLORS['turquoise']}" stroke-opacity="0.22" stroke-width="1"/>
      <text x="{cx}" y="{cy + 14}" text-anchor="middle" font-family="{FONT_SANS}" font-size="40" font-weight="800" fill="{COLORS['mint']}" letter-spacing="0.04em">{initials}</text>"""

    pill_x = 72.0
    pill_y = 228
    pill_h = 38
    pill_gap = 16
    pills_svg = []
    for lang in profile.top_languages[:4]:
        tw = approx_text_width(lang, 15.0)
        pw = max(108.0, round(tw + 44.0, 1))
        if pill_x + pw > 860:
            break
        pills_svg.append(
            f'<g>'
            f'<rect x="{pill_x:.1f}" y="{pill_y}" width="{pw:.1f}" height="{pill_h}" rx="19" '
            f'fill="#041F22" fill-opacity="0.72" stroke="{COLORS["turquoise"]}" stroke-opacity="0.52" stroke-width="1.2"/>'
            f'<text x="{pill_x + pw / 2:.1f}" y="{pill_y + 24.5}" text-anchor="middle" '
            f'font-family="{FONT_SANS}" font-size="15" font-weight="600" fill="{COLORS["text_primary"]}">{esc(lang)}</text>'
            f'</g>'
        )
        pill_x += pw + pill_gap

    if len(bio_lines) == 1:
        bio_size = fit_font_size(bio_lines[0], max_width=620, default_size=16.5, min_size=13.5)
        bio_svg = (
            f'<text x="222" y="193" font-family="{FONT_SANS}" font-size="{bio_size}" font-weight="500" '
            f'fill="{COLORS["turquoise"]}" fill-opacity="0.95">{esc(bio_lines[0])}</text>'
        )
    else:
        parts = []
        for i, line in enumerate(bio_lines):
            bio_size = fit_font_size(line, max_width=620, default_size=15.0, min_size=13.0)
            parts.append(
                f'<text x="222" y="{184 + i * 20}" font-family="{FONT_SANS}" font-size="{bio_size}" font-weight="500" '
                f'fill="{COLORS["turquoise"]}" fill-opacity="0.95">{esc(line)}</text>'
            )
        bio_svg = "\n    ".join(parts)

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-label="{esc(profile.name)} GitHub Profile Hero Banner">
  <title>{esc(profile.name)} (@{esc(profile.username)}) — GitHub Profile</title>
  <defs>
    <linearGradient id="heroBg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#074440"/>
      <stop offset="40%" stop-color="#063130"/>
      <stop offset="76%" stop-color="#062228"/>
      <stop offset="100%" stop-color="#0B1826"/>
    </linearGradient>
    <radialGradient id="auroraGlowTL" cx="17%" cy="10%" r="44%">
      <stop offset="0%" stop-color="#2DD4BF" stop-opacity="0.46"/>
      <stop offset="45%" stop-color="#0D9488" stop-opacity="0.18"/>
      <stop offset="100%" stop-color="#063130" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="auroraGlowTR" cx="84%" cy="14%" r="36%">
      <stop offset="0%" stop-color="#14B8A6" stop-opacity="0.22"/>
      <stop offset="100%" stop-color="#062228" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="auroraGlowBR" cx="92%" cy="96%" r="38%">
      <stop offset="0%" stop-color="#1D4ED8" stop-opacity="0.20"/>
      <stop offset="100%" stop-color="#0B1826" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="starsHalo" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="#2DD4BF" stop-opacity="0.20"/>
      <stop offset="65%" stop-color="#0D9488" stop-opacity="0.06"/>
      <stop offset="100%" stop-color="#062228" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="avatarFallbackGrad" cx="35%" cy="30%" r="75%">
      <stop offset="0%" stop-color="#137068"/>
      <stop offset="65%" stop-color="#083B39"/>
      <stop offset="100%" stop-color="#041F21"/>
    </radialGradient>
    <linearGradient id="outerBorder" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#5EEAD4" stop-opacity="0.72"/>
      <stop offset="48%" stop-color="#238C82" stop-opacity="0.58"/>
      <stop offset="100%" stop-color="#1B4D5C" stop-opacity="0.55"/>
    </linearGradient>
    <linearGradient id="innerBorder" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#5EEAD4" stop-opacity="0.46"/>
      <stop offset="55%" stop-color="#2DD4BF" stop-opacity="0.24"/>
      <stop offset="100%" stop-color="#238C82" stop-opacity="0.34"/>
    </linearGradient>
    <linearGradient id="arcGrad" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="#5EEAD4" stop-opacity="0.0"/>
      <stop offset="28%" stop-color="#5EEAD4" stop-opacity="0.45"/>
      <stop offset="72%" stop-color="#99F6E4" stop-opacity="0.35"/>
      <stop offset="100%" stop-color="#5EEAD4" stop-opacity="0.0"/>
    </linearGradient>
    <filter id="avatarGlow" x="-40%" y="-40%" width="180%" height="180%">
      <feGaussianBlur stdDeviation="8" result="blur"/>
      <feMerge>
        <feMergeNode in="blur"/>
        <feMergeNode in="SourceGraphic"/>
      </feMerge>
    </filter>
    <clipPath id="outerClip">
      <rect x="2" y="2" width="{W - 4}" height="{H - 4}" rx="24"/>
    </clipPath>
    <clipPath id="avatarClip">
      <circle cx="{cx}" cy="{cy}" r="{r}"/>
    </clipPath>
  </defs>

  <g clip-path="url(#outerClip)">
    <rect x="0" y="0" width="{W}" height="{H}" fill="url(#heroBg)"/>
    <rect x="0" y="0" width="{W}" height="{H}" fill="url(#auroraGlowTL)"/>
    <rect x="0" y="0" width="{W}" height="{H}" fill="url(#auroraGlowTR)"/>
    <rect x="0" y="0" width="{W}" height="{H}" fill="url(#auroraGlowBR)"/>

    <rect x="36" y="34" width="{W - 72}" height="{H - 68}" rx="20" fill="#04191D" fill-opacity="0.40" stroke="url(#innerBorder)" stroke-width="1.2"/>

    <path d="M 220 96 Q 430 60 660 98" fill="none" stroke="url(#arcGrad)" stroke-width="1.4"/>
    <path d="M 790 296 Q 990 198 1170 232" fill="none" stroke="#5EEAD4" stroke-opacity="0.10" stroke-width="1.2"/>
    <circle cx="1018" cy="160" r="88" fill="url(#starsHalo)"/>
    <circle cx="1018" cy="160" r="76" fill="none" stroke="#5EEAD4" stroke-opacity="0.10" stroke-width="1"/>
    <circle cx="1018" cy="160" r="98" fill="none" stroke="#2DD4BF" stroke-opacity="0.06" stroke-width="1"/>

    <circle cx="{cx}" cy="{cy}" r="{r + 3}" fill="none" stroke="{COLORS['accent']}" stroke-opacity="0.38" stroke-width="6" filter="url(#avatarGlow)"/>
    <g clip-path="url(#avatarClip)">{avatar_inner}
    </g>
    <circle cx="{cx}" cy="{cy}" r="{r + 1.5}" fill="none" stroke="{COLORS['turquoise']}" stroke-width="3"/>

    <text x="222" y="96" font-family="{FONT_MONO}" font-size="{user_size}" font-weight="700" fill="{COLORS['text_secondary']}" letter-spacing="0.06em">{esc(username_text)}</text>
    <text x="222" y="156" font-family="{FONT_SANS}" font-size="{name_size}" font-weight="800" fill="{COLORS['mint']}" letter-spacing="-0.015em">{esc(display_name)}</text>
    {bio_svg}

    {''.join(pills_svg)}

    <text x="1018" y="154" text-anchor="middle" font-family="{FONT_SANS}" font-size="{stars_size}" font-weight="800" fill="{COLORS['turquoise']}" letter-spacing="-0.02em">{esc(stars_label)}</text>
    <text x="1018" y="184" text-anchor="middle" font-family="{FONT_SANS}" font-size="12.5" font-weight="700" fill="{COLORS['mint']}" fill-opacity="0.90" letter-spacing="0.24em">TOTAL STARS</text>
  </g>

  <rect x="2" y="2" width="{W - 4}" height="{H - 4}" rx="24" fill="none" stroke="url(#outerBorder)" stroke-width="1.5"/>
</svg>
"""


def render_about_svg() -> str:
    """Compact Aurora Emerald card restoring About Me and full C/C++ skill set."""
    W, H = 1200, 152

    # 2×2 About Me highlights on the left column
    left_items = [
        (36, 62, ABOUT_HIGHLIGHTS[0]),
        (36, 98, ABOUT_HIGHLIGHTS[1]),
        (312, 62, ABOUT_HIGHLIGHTS[2]),
        (312, 98, ABOUT_HIGHLIGHTS[3]),
    ]
    highlights_svg = "\n    ".join(
        f'<circle cx="{x}" cy="{y - 4.5}" r="3" fill="{COLORS["accent"]}"/>'
        f'<text x="{x + 12}" y="{y}" font-family="{FONT_SANS}" font-size="13.5" font-weight="500" fill="{COLORS["text_primary"]}">{esc(txt)}</text>'
        for x, y, txt in left_items
    )

    # Skill pills arranged cleanly on 2 balanced rows on the right column
    row1 = CORE_SKILLS[:5]
    row2 = CORE_SKILLS[5:]
    pills_svg: list[str] = []
    for row_idx, row in enumerate((row1, row2)):
        px = 646.0
        py = 46 + row_idx * 42
        for skill in row:
            tw = approx_text_width(skill, 12.5, bold=True)
            pw = max(56.0, round(tw + 28.0, 1))
            dot_c = LANG_COLORS.get(skill, COLORS["accent"])
            pills_svg.append(
                f'<rect x="{px:.1f}" y="{py}" width="{pw:.1f}" height="30" rx="15" '
                f'fill="#041F22" fill-opacity="0.78" stroke="{COLORS["border"]}" stroke-opacity="0.62" stroke-width="1"/>'
                f'<circle cx="{px + 13:.1f}" cy="{py + 15}" r="3.5" fill="{dot_c}"/>'
                f'<text x="{px + 22 + (pw - 28) / 2:.1f}" y="{py + 19.5}" text-anchor="middle" '
                f'font-family="{FONT_SANS}" font-size="12.5" font-weight="600" fill="{COLORS["text_secondary"]}">{esc(skill)}</text>'
            )
            px += pw + 10

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-label="About Balaji S and Core Technical Skills including C, C++, Python, Java, HTML, CSS, JavaScript, TypeScript, Vite, and Docker">
  <title>About Me &amp; Tech Stack — Balaji S</title>
  <defs>
    <linearGradient id="aboutBg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#07403D"/>
      <stop offset="52%" stop-color="#062B2C"/>
      <stop offset="100%" stop-color="#051B22"/>
    </linearGradient>
    <radialGradient id="aboutGlow" cx="12%" cy="0%" r="48%">
      <stop offset="0%" stop-color="#2DD4BF" stop-opacity="0.20"/>
      <stop offset="100%" stop-color="#062B2C" stop-opacity="0"/>
    </radialGradient>
    <clipPath id="aboutClip">
      <rect x="2" y="2" width="{W - 4}" height="{H - 4}" rx="20"/>
    </clipPath>
  </defs>

  <g clip-path="url(#aboutClip)">
    <rect x="0" y="0" width="{W}" height="{H}" fill="url(#aboutBg)"/>
    <rect x="0" y="0" width="{W}" height="{H}" fill="url(#aboutGlow)"/>
    <line x1="28" y1="2.8" x2="{W - 28}" y2="2.8" stroke="{COLORS['turquoise']}" stroke-opacity="0.22" stroke-width="1"/>

    <text x="36" y="34" font-family="{FONT_SANS}" font-size="11.5" font-weight="700" fill="{COLORS['turquoise']}" letter-spacing="0.20em">ABOUT</text>
    {highlights_svg}

    <line x1="612" y1="26" x2="612" y2="{H - 26}" stroke="{COLORS['divider']}" stroke-opacity="0.85" stroke-width="1"/>

    <text x="646" y="34" font-family="{FONT_SANS}" font-size="11.5" font-weight="700" fill="{COLORS['turquoise']}" letter-spacing="0.20em">TECH STACK</text>
    {''.join(pills_svg)}
  </g>

  <rect x="2" y="2" width="{W - 4}" height="{H - 4}" rx="20" fill="none" stroke="{COLORS['border']}" stroke-opacity="0.58" stroke-width="1.4"/>
</svg>
"""


def _building_palette(norm: float) -> tuple[str, str, str, str]:
    """Return (top, left, right, edge_stroke) colors for a normalized height [0..1]."""
    if norm <= 0:
        return "#0D4441", "#09312F", "#062120", "#17605A"
    top = lerp_color("#2DD4BF", "#CCFBF1", min(1.0, norm ** 0.85))
    left = lerp_color("#178D82", "#5EEAD4", min(1.0, norm * 0.82))
    right = lerp_color("#083B37", "#198077", min(1.0, norm * 0.78))
    edge = lerp_color("#1F7A72", "#CCFBF1", min(1.0, 0.25 + norm * 0.65))
    return top, left, right, edge


def _build_city_grid(days: list[ContributionDay]) -> tuple[list[list[int]], list[list[str]], int, int]:
    """Arrange chronological days into a 53-week x 7-day Sunday-first grid."""
    if not days:
        return [[0] * 7 for _ in range(53)], [[""] * 7 for _ in range(53)], 53, 0

    dedup: dict[str, int] = {}
    for d in days:
        dedup[d.date[:10]] = max(0, int(d.count))
    ordered = [ContributionDay(date=k, count=v) for k, v in sorted(dedup.items())]

    start = dt.date.fromisoformat(ordered[0].date)
    offset = (start.weekday() + 1) % 7
    count_map = {d.date: d.count for d in ordered}
    end = dt.date.fromisoformat(ordered[-1].date)
    total_span = (end - start).days + 1
    num_weeks = max(52, min(54, math.ceil((offset + total_span) / 7)))

    grid: list[list[int]] = [[0] * 7 for _ in range(num_weeks)]
    dates: list[list[str]] = [[""] * 7 for _ in range(num_weeks)]
    max_count = 0

    for i in range(total_span):
        cur = start + dt.timedelta(days=i)
        pos = offset + i
        w = pos // 7
        d = pos % 7
        if w < num_weeks:
            iso = cur.isoformat()
            c = count_map.get(iso, 0)
            grid[w][d] = c
            dates[w][d] = iso
            if c > max_count:
                max_count = c

    return grid, dates, num_weeks, max_count


def _iso_poly(points: list[tuple[float, float]]) -> str:
    return " ".join(f"{x:.1f},{y:.1f}" for x, y in points)


def render_contribution_city_svg(profile: ProfileData) -> str:
    W, H = 1200, 540
    is_synced = profile.calendar_synced and profile.calendar_complete
    days_to_render = profile.contribution_days if is_synced else []
    stats = compute_calendar_stats(days_to_render)
    grid, _, num_weeks, max_count = _build_city_grid(days_to_render)

    angle_rad = math.radians(30.0)
    cos_a = math.cos(angle_rad)
    sin_a = math.sin(angle_rad)

    cell_step = 13.8
    fill_ratio = 0.84
    hw = (cell_step * fill_ratio) * 0.5

    def project(u: float, v: float, z: float = 0.0) -> tuple[float, float]:
        x = (u - v) * cos_a
        y = (u + v) * sin_a - z
        return x, y

    def calc_height(count: int) -> tuple[float, float]:
        if count <= 0 or max_count <= 0:
            return 3.0, 0.0
        norm = math.sqrt(count) / math.sqrt(max_count)
        max_h_cap = 14.0 + 92.0 * min(1.0, math.sqrt(max_count) / math.sqrt(20.0))
        height = 8.0 + norm * max_h_cap
        return height, norm

    min_x, max_x = float("inf"), float("-inf")
    min_y, max_y = float("inf"), float("-inf")
    for w in range(num_weeks):
        for d in range(7):
            u = w * cell_step
            v = d * cell_step
            h, _ = calc_height(grid[w][d])
            for du in (-hw, hw):
                for dv in (-hw, hw):
                    px, py = project(u + du, v + dv, -10.0)
                    tx, ty = project(u + du, v + dv, h)
                    min_x = min(min_x, px, tx)
                    max_x = max(max_x, px, tx)
                    min_y = min(min_y, py, ty)
                    max_y = max(max_y, py, ty)

    zone_left, zone_right = 310.0, 1164.0
    zone_top, zone_bottom = 26.0, 464.0
    raw_w = max(1.0, max_x - min_x)
    raw_h = max(1.0, max_y - min_y)
    scale = min((zone_right - zone_left) / raw_w, (zone_bottom - zone_top) / raw_h, 1.18)

    offset_x = (zone_left + zone_right) * 0.5 - ((min_x + max_x) * 0.5) * scale
    offset_y = (zone_top + zone_bottom) * 0.5 - ((min_y + max_y) * 0.5) * scale

    def p(u: float, v: float, z: float = 0.0) -> tuple[float, float]:
        x, y = project(u, v, z)
        return offset_x + x * scale, offset_y + y * scale

    pad = cell_step * 0.65
    plat_corners = [
        p(-pad, -pad, 0.0),
        p((num_weeks - 1) * cell_step + pad, -pad, 0.0),
        p((num_weeks - 1) * cell_step + pad, 6 * cell_step + pad, 0.0),
        p(-pad, 6 * cell_step + pad, 0.0),
    ]
    plat_depth = 8.0
    plat_left = [
        p(-pad, 6 * cell_step + pad, 0.0),
        p((num_weeks - 1) * cell_step + pad, 6 * cell_step + pad, 0.0),
        p((num_weeks - 1) * cell_step + pad, 6 * cell_step + pad, -plat_depth),
        p(-pad, 6 * cell_step + pad, -plat_depth),
    ]
    plat_right = [
        p((num_weeks - 1) * cell_step + pad, -pad, 0.0),
        p((num_weeks - 1) * cell_step + pad, 6 * cell_step + pad, 0.0),
        p((num_weeks - 1) * cell_step + pad, 6 * cell_step + pad, -plat_depth),
        p((num_weeks - 1) * cell_step + pad, -pad, -plat_depth),
    ]

    city_elements: list[str] = [
        f'<polygon points="{_iso_poly(plat_corners)}" fill="#041E1E" fill-opacity="0.72" stroke="#165752" stroke-opacity="0.45" stroke-width="0.9"/>',
        f'<polygon points="{_iso_poly(plat_left)}" fill="#042423" fill-opacity="0.9"/>',
        f'<polygon points="{_iso_poly(plat_right)}" fill="#021717" fill-opacity="0.95"/>',
    ]

    order = sorted(
        ((w, d) for w in range(num_weeks) for d in range(7)),
        key=lambda wd: (wd[0] + wd[1], wd[0], wd[1]),
    )

    for w, d in order:
        count = grid[w][d]
        h, norm = calc_height(count)
        u = w * cell_step
        v = d * cell_step

        b_right = p(u + hw, v - hw, 0.0)
        b_front = p(u + hw, v + hw, 0.0)
        b_left = p(u - hw, v + hw, 0.0)

        t_back = p(u - hw, v - hw, h)
        t_right = p(u + hw, v - hw, h)
        t_front = p(u + hw, v + hw, h)
        t_left = p(u - hw, v + hw, h)

        top_c, left_c, right_c, edge_c = _building_palette(norm)

        if count > 0:
            sh = min(cell_step * 0.48, h * 0.14)
            s1 = p(u + hw, v - hw, 0.0)
            s2 = p(u + hw + sh, v - hw + sh * 0.25, 0.0)
            s3 = p(u + hw + sh, v + hw + sh * 0.25, 0.0)
            s4 = p(u + hw, v + hw, 0.0)
            city_elements.append(
                f'<polygon points="{_iso_poly([s1, s2, s3, s4])}" fill="#010E0F" fill-opacity="0.34"/>'
            )

        city_elements.append(f'<polygon points="{_iso_poly([b_left, b_front, t_front, t_left])}" fill="{left_c}"/>')
        city_elements.append(f'<polygon points="{_iso_poly([b_front, b_right, t_right, t_front])}" fill="{right_c}"/>')
        stroke_op = "0.28" if count > 0 else "0.20"
        city_elements.append(
            f'<polygon points="{_iso_poly([t_back, t_right, t_front, t_left])}" fill="{top_c}" '
            f'stroke="{edge_c}" stroke-opacity="{stroke_op}" stroke-width="0.45" stroke-linejoin="round"/>'
        )

    total_str = format_compact(stats["total"])
    total_size = fit_font_size(total_str, max_width=240, default_size=62, min_size=38, bold=True)

    if is_synced:
        active_line = f'{stats["active_days"]:,} active days'
        busiest_line = f'Busiest day: {stats["busiest_day"]:,}'
        period_line = f'{format_month_year(stats["period_start"])} – {format_month_year(stats["period_end"])}'
    else:
        active_line = "— active days"
        busiest_line = "Busiest day: —"
        period_line = "Syncs live via GitHub Actions"

    caption_text = "Every building represents a day. The taller the building, the more I contributed."
    status_badge = ""
    if not is_synced:
        status_badge = f"""
    <g transform="translate(52, 336)">
      <rect x="0" y="0" width="214" height="28" rx="14" fill="#041F22" fill-opacity="0.78" stroke="{COLORS['border']}" stroke-opacity="0.75" stroke-width="1"/>
      <circle cx="15" cy="14" r="3.5" fill="{COLORS['accent']}"/>
      <text x="27" y="18.2" font-family="{FONT_SANS}" font-size="11.5" font-weight="600" fill="{COLORS['text_secondary']}" letter-spacing="0.04em">{UNSYNCED_CITY_MARKER}</text>
    </g>"""

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-label="Contribution City — 3D isometric visualization of the last 365 days of GitHub contributions">
  <title>The City I Built This Year — {esc(profile.username)}</title>
  <defs>
    <linearGradient id="cityBg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#084440"/>
      <stop offset="45%" stop-color="#062E2E"/>
      <stop offset="100%" stop-color="#041B1E"/>
    </linearGradient>
    <radialGradient id="cityGlowTL" cx="18%" cy="16%" r="52%">
      <stop offset="0%" stop-color="#2DD4BF" stop-opacity="0.24"/>
      <stop offset="55%" stop-color="#0D9488" stop-opacity="0.08"/>
      <stop offset="100%" stop-color="#062E2E" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="cityGlowCenter" cx="68%" cy="54%" r="42%">
      <stop offset="0%" stop-color="#2DD4BF" stop-opacity="0.14"/>
      <stop offset="100%" stop-color="#041B1E" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="cityBorder" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#5EEAD4" stop-opacity="0.62"/>
      <stop offset="50%" stop-color="#238C82" stop-opacity="0.50"/>
      <stop offset="100%" stop-color="#14524C" stop-opacity="0.48"/>
    </linearGradient>
    <clipPath id="cityClip">
      <rect x="2" y="2" width="{W - 4}" height="{H - 4}" rx="22"/>
    </clipPath>
    <clipPath id="skylineClip">
      <rect x="292" y="14" width="{W - 304}" height="{H - 66}" rx="14"/>
    </clipPath>
  </defs>

  <g clip-path="url(#cityClip)">
    <rect x="0" y="0" width="{W}" height="{H}" fill="url(#cityBg)"/>
    <rect x="0" y="0" width="{W}" height="{H}" fill="url(#cityGlowTL)"/>
    <rect x="0" y="0" width="{W}" height="{H}" fill="url(#cityGlowCenter)"/>

    <path d="M -20 450 Q 170 365 360 470" fill="none" stroke="#5EEAD4" stroke-opacity="0.08" stroke-width="1.2"/>
    <path d="M 320 20 Q 720 110 1220 35" fill="none" stroke="#5EEAD4" stroke-opacity="0.06" stroke-width="1"/>

    <text x="52" y="96" font-family="{FONT_SANS}" font-size="13" font-weight="700" fill="{COLORS['turquoise']}" letter-spacing="0.22em">CONTRIBUTION CITY</text>
    <text x="52" y="162" font-family="{FONT_SANS}" font-size="{total_size}" font-weight="800" fill="{COLORS['mint']}" letter-spacing="-0.02em">{esc(total_str)}</text>
    <text x="52" y="196" font-family="{FONT_SANS}" font-size="17" font-weight="600" fill="{COLORS['turquoise']}">contributions in the last year</text>
    <rect x="52" y="218" width="52" height="2" rx="1" fill="{COLORS['accent']}" fill-opacity="0.50"/>
    <text x="52" y="256" font-family="{FONT_SANS}" font-size="16" font-weight="500" fill="{COLORS['text_secondary']}">{esc(active_line)}</text>
    <text x="52" y="286" font-family="{FONT_SANS}" font-size="16" font-weight="500" fill="{COLORS['text_secondary']}">{esc(busiest_line)}</text>
    <text x="52" y="318" font-family="{FONT_SANS}" font-size="12.5" font-weight="500" fill="{COLORS['text_muted']}">{esc(period_line)}</text>{status_badge}

    <g transform="translate(52, 424)">
      <text x="0" y="0" font-family="{FONT_SANS}" font-size="10.5" font-weight="700" fill="{COLORS['text_muted']}" letter-spacing="0.14em">ACTIVITY</text>
      <text x="0" y="23" font-family="{FONT_SANS}" font-size="10.5" fill="{COLORS['text_muted']}">Less</text>
      <rect x="30" y="14" width="12" height="10" rx="2.5" fill="#0D4441" stroke="#17605A" stroke-width="0.6"/>
      <rect x="46" y="14" width="12" height="10" rx="2.5" fill="#2DD4BF"/>
      <rect x="62" y="14" width="12" height="10" rx="2.5" fill="#5EEAD4"/>
      <rect x="78" y="14" width="12" height="10" rx="2.5" fill="#99F6E4"/>
      <rect x="94" y="14" width="12" height="10" rx="2.5" fill="#CCFBF1"/>
      <text x="112" y="23" font-family="{FONT_SANS}" font-size="10.5" fill="{COLORS['text_muted']}">More</text>
    </g>

    <g clip-path="url(#skylineClip)">
      {''.join(city_elements)}
    </g>

    <line x1="52" y1="484" x2="{W - 52}" y2="484" stroke="{COLORS['divider']}" stroke-opacity="0.7" stroke-width="1"/>
    <text x="{W // 2}" y="512" text-anchor="middle" font-family="{FONT_SANS}" font-size="13.5" font-weight="500" fill="{COLORS['text_secondary']}" fill-opacity="0.82" letter-spacing="0.01em">{esc(caption_text)}</text>
  </g>

  <rect x="2" y="2" width="{W - 4}" height="{H - 4}" rx="22" fill="none" stroke="url(#cityBorder)" stroke-width="1.5"/>
</svg>
"""


def _stat_icon(kind: str) -> str:
    c = COLORS["turquoise"]
    icons = {
        "commits": f'<circle cx="10" cy="10" r="3.5" fill="none" stroke="{c}" stroke-width="1.8"/><line x1="2" y1="10" x2="6.5" y2="10" stroke="{c}" stroke-width="1.8" stroke-linecap="round"/><line x1="13.5" y1="10" x2="18" y2="10" stroke="{c}" stroke-width="1.8" stroke-linecap="round"/>',
        "repos": f'<path d="M4 3.5h9a2 2 0 0 1 2 2v11H5.5A1.5 1.5 0 0 1 4 15V3.5z" fill="none" stroke="{c}" stroke-width="1.7" stroke-linejoin="round"/><path d="M4 13.5h11" stroke="{c}" stroke-width="1.5"/><line x1="7.5" y1="7" x2="11.5" y2="7" stroke="{c}" stroke-width="1.5" stroke-linecap="round"/>',
        "stars": f'<polygon points="10,2.5 12.2,7.2 17.4,7.8 13.6,11.3 14.6,16.5 10,13.9 5.4,16.5 6.4,11.3 2.6,7.8 7.8,7.2" fill="none" stroke="{c}" stroke-width="1.7" stroke-linejoin="round"/>',
        "followers": f'<circle cx="8" cy="7" r="2.8" fill="none" stroke="{c}" stroke-width="1.7"/><path d="M3 16c0-2.6 2.2-4.2 5-4.2s5 1.6 5 4.2" fill="none" stroke="{c}" stroke-width="1.7" stroke-linecap="round"/><circle cx="14.2" cy="7.8" r="2" fill="none" stroke="{c}" stroke-width="1.4" stroke-opacity="0.8"/><path d="M14.2 12c1.8.3 3.1 1.5 3.1 3.5" fill="none" stroke="{c}" stroke-width="1.4" stroke-linecap="round" stroke-opacity="0.8"/>',
        "prs": f'<circle cx="5.5" cy="4.5" r="2" fill="none" stroke="{c}" stroke-width="1.7"/><circle cx="5.5" cy="15.5" r="2" fill="none" stroke="{c}" stroke-width="1.7"/><circle cx="14.5" cy="15.5" r="2" fill="none" stroke="{c}" stroke-width="1.7"/><line x1="5.5" y1="6.5" x2="5.5" y2="13.5" stroke="{c}" stroke-width="1.7"/><path d="M11 4.5h1.5a2 2 0 0 1 2 2v7" fill="none" stroke="{c}" stroke-width="1.7" stroke-linecap="round"/><polyline points="12.5,3 10.7,4.5 12.5,6" fill="none" stroke="{c}" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>',
        "issues": f'<circle cx="10" cy="10" r="7" fill="none" stroke="{c}" stroke-width="1.7"/><circle cx="10" cy="10" r="1.6" fill="{c}"/>',
        "streak": f'<path d="M11.2 2.5L4.8 11h4.6l-.8 6.5 6.6-8.5h-4.8z" fill="none" stroke="{c}" stroke-width="1.7" stroke-linejoin="round"/>',
        "trophy": f'<path d="M6 3.5h8v4.5a4 4 0 0 1-8 0V3.5z" fill="none" stroke="{c}" stroke-width="1.7" stroke-linejoin="round"/><path d="M6 5.5H3.8a1.8 1.8 0 0 0 0 3.6H6M14 5.5h2.2a1.8 1.8 0 0 1 0 3.6H14" fill="none" stroke="{c}" stroke-width="1.5" stroke-linecap="round"/><line x1="10" y1="12" x2="10" y2="15.5" stroke="{c}" stroke-width="1.7"/><line x1="6.8" y1="16" x2="13.2" y2="16" stroke="{c}" stroke-width="1.7" stroke-linecap="round"/>',
    }
    return icons.get(kind, "")


def render_stats_svg(profile: ProfileData) -> str:
    W, H = 1200, 316
    is_synced = profile.calendar_synced and profile.calendar_complete
    cal = compute_calendar_stats(profile.contribution_days if is_synced else [])

    # Clearly distinguish 365-day contribution metrics from all-time PR/Issue counts
    period_sub = (
        f"365d · {format_month_year(cal['period_start'])} – {format_month_year(cal['period_end'])}"
        if is_synced
        else UNSYNCED_STATS_MARKER
    )
    curr_sub = (
        f"{format_date_short(cal['current_start'])} – {format_date_short(cal['current_end'])}"
        if is_synced and cal["current_streak"] and cal["current_start"]
        else ("365d window (no active streak)" if is_synced else UNSYNCED_STATS_MARKER)
    )
    long_sub = (
        f"{format_date_short(cal['longest_start'])} – {format_date_short(cal['longest_end'])}"
        if is_synced and cal["longest_streak"] and cal["longest_start"]
        else ("365d window" if is_synced else UNSYNCED_STATS_MARKER)
    )
    pr_sub = "All-time authored PRs" if profile.pull_requests is not None else UNSYNCED_STATS_MARKER
    issue_sub = "All-time authored issues" if profile.issues is not None else UNSYNCED_STATS_MARKER

    metrics = [
        ("commits", "TOTAL CONTRIBUTIONS", format_compact(cal["total"]), period_sub),
        ("repos", "PUBLIC REPOSITORIES", format_compact(profile.public_repos), "Verified on GitHub"),
        ("stars", "TOTAL STARS EARNED", format_compact(profile.total_stars), "Across public repos"),
        ("followers", "FOLLOWERS", format_compact(profile.followers), f"{profile.following:,} following"),
        ("prs", "PULL REQUESTS", format_compact(profile.pull_requests), pr_sub),
        ("issues", "ISSUES OPENED", format_compact(profile.issues), issue_sub),
        (
            "streak",
            "CURRENT STREAK",
            f"{format_compact(cal['current_streak'])}d" if cal["current_streak"] is not None else "—",
            curr_sub,
        ),
        (
            "trophy",
            "LONGEST STREAK",
            f"{format_compact(cal['longest_streak'])}d" if cal["longest_streak"] is not None else "—",
            long_sub,
        ),
    ]

    pad_x, pad_y = 28, 26
    gap_x, gap_y = 18, 18
    cols, rows = 4, 2
    tile_w = (W - pad_x * 2 - gap_x * (cols - 1)) / cols
    tile_h = (H - pad_y * 2 - gap_y * (rows - 1)) / rows

    tiles_svg: list[str] = []
    for idx, (icon_kind, label, value, sub) in enumerate(metrics):
        col = idx % cols
        row = idx // cols
        x = pad_x + col * (tile_w + gap_x)
        y = pad_y + row * (tile_h + gap_y)
        val_size = fit_font_size(value, max_width=tile_w - 40, default_size=34, min_size=22, bold=True)
        sub_text = truncate_text(sub, tile_w - 36, 11.5)

        tiles_svg.append(
            f"""
    <g transform="translate({x:.1f}, {y:.1f})">
      <rect x="0" y="0" width="{tile_w:.1f}" height="{tile_h:.1f}" rx="15" fill="#041F22" fill-opacity="0.62" stroke="{COLORS['border']}" stroke-opacity="0.46" stroke-width="1"/>
      <line x1="16" y1="0.8" x2="{tile_w - 16:.1f}" y2="0.8" stroke="{COLORS['turquoise']}" stroke-opacity="0.22" stroke-width="1"/>
      <rect x="18" y="16" width="32" height="32" rx="9" fill="#0B3E3B" stroke="{COLORS['accent']}" stroke-opacity="0.30" stroke-width="1"/>
      <g transform="translate(24, 22)">{_stat_icon(icon_kind)}</g>
      <text x="62" y="36" font-family="{FONT_SANS}" font-size="10.5" font-weight="700" fill="{COLORS['text_secondary']}" letter-spacing="0.12em">{esc(label)}</text>
      <text x="18" y="88" font-family="{FONT_SANS}" font-size="{val_size}" font-weight="800" fill="{COLORS['mint']}" letter-spacing="-0.02em">{esc(value)}</text>
      <text x="18" y="109" font-family="{FONT_SANS}" font-size="11.5" font-weight="500" fill="{COLORS['text_muted']}">{esc(sub_text)}</text>
    </g>"""
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-label="GitHub Statistics Dashboard for {esc(profile.username)}">
  <title>Population — GitHub Statistics for {esc(profile.username)}</title>
  <defs>
    <linearGradient id="statsBg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#07403D"/>
      <stop offset="50%" stop-color="#062B2C"/>
      <stop offset="100%" stop-color="#051B22"/>
    </linearGradient>
    <radialGradient id="statsGlow" cx="10%" cy="0%" r="48%">
      <stop offset="0%" stop-color="#2DD4BF" stop-opacity="0.22"/>
      <stop offset="100%" stop-color="#062B2C" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="statsBorder" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#5EEAD4" stop-opacity="0.56"/>
      <stop offset="55%" stop-color="#238C82" stop-opacity="0.48"/>
      <stop offset="100%" stop-color="#175254" stop-opacity="0.46"/>
    </linearGradient>
    <clipPath id="statsClip">
      <rect x="2" y="2" width="{W - 4}" height="{H - 4}" rx="22"/>
    </clipPath>
  </defs>

  <g clip-path="url(#statsClip)">
    <rect x="0" y="0" width="{W}" height="{H}" fill="url(#statsBg)"/>
    <rect x="0" y="0" width="{W}" height="{H}" fill="url(#statsGlow)"/>
    {''.join(tiles_svg)}
  </g>

  <rect x="2" y="2" width="{W - 4}" height="{H - 4}" rx="22" fill="none" stroke="url(#statsBorder)" stroke-width="1.5"/>
</svg>
"""


def render_project_card_svg(repo: RepoInfo) -> str:
    W, H = 588, 240
    title_text = truncate_text(repo.name, 370, 22, bold=True)
    title_size = fit_font_size(title_text, max_width=370, default_size=22, min_size=17, bold=True)
    desc_lines = wrap_lines(repo.description, max_chars=66, max_lines=2)

    pill_x = 28.0
    pill_y = 142
    pills_svg: list[str] = []
    for tag in repo.languages[:4]:
        tw = approx_text_width(tag, 11.5)
        pw = max(56.0, round(tw + 24.0, 1))
        if pill_x + pw > W - 28:
            break
        pills_svg.append(
            f'<rect x="{pill_x:.1f}" y="{pill_y}" width="{pw:.1f}" height="24" rx="12" '
            f'fill="#041E21" fill-opacity="0.80" stroke="{COLORS["border"]}" stroke-opacity="0.62" stroke-width="1"/>'
            f'<text x="{pill_x + pw / 2:.1f}" y="{pill_y + 15.8}" text-anchor="middle" '
            f'font-family="{FONT_SANS}" font-size="11.5" font-weight="600" fill="{COLORS["text_secondary"]}">{esc(tag)}</text>'
        )
        pill_x += pw + 8

    live_badge = ""
    if repo.homepage:
        live_badge = f"""
    <g transform="translate({W - 96}, 28)">
      <rect x="0" y="0" width="68" height="24" rx="12" fill="#0B4A45" fill-opacity="0.82" stroke="{COLORS['turquoise']}" stroke-opacity="0.60" stroke-width="1"/>
      <circle cx="13" cy="12" r="3" fill="{COLORS['turquoise']}"/>
      <text x="23" y="15.8" font-family="{FONT_SANS}" font-size="10.5" font-weight="700" fill="{COLORS['mint']}" letter-spacing="0.08em">LIVE</text>
    </g>"""

    lang_color = LANG_COLORS.get(repo.primary_language, COLORS["accent"])
    desc_svg = "\n    ".join(
        f'<text x="28" y="{94 + i * 22}" font-family="{FONT_SANS}" font-size="14" font-weight="400" '
        f'fill="#CBE8E4" fill-opacity="0.92">{esc(line)}</text>'
        for i, line in enumerate(desc_lines)
    )

    grad_id = stable_id("projBg", repo.name)
    glow_id = stable_id("projGlow", repo.name)
    clip_id = stable_id("projClip", repo.name)

    lang_w = approx_text_width(repo.primary_language, 13, bold=True)
    stars_x = 56 + lang_w + 18
    stars_txt = format_compact(repo.stars)
    forks_x = stars_x + 20 + approx_text_width(stars_txt, 13, bold=True) + 16
    forks_txt = format_compact(repo.forks)

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-label="{esc(repo.name)} — {esc(repo.description)}">
  <title>{esc(repo.name)} — Featured Repository</title>
  <defs>
    <linearGradient id="{grad_id}" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#07403D"/>
      <stop offset="52%" stop-color="#062B2C"/>
      <stop offset="100%" stop-color="#051D22"/>
    </linearGradient>
    <radialGradient id="{glow_id}" cx="8%" cy="8%" r="55%">
      <stop offset="0%" stop-color="#2DD4BF" stop-opacity="0.22"/>
      <stop offset="100%" stop-color="#062B2C" stop-opacity="0"/>
    </radialGradient>
    <clipPath id="{clip_id}">
      <rect x="2" y="2" width="{W - 4}" height="{H - 4}" rx="20"/>
    </clipPath>
  </defs>

  <g clip-path="url(#{clip_id})">
    <rect x="0" y="0" width="{W}" height="{H}" fill="url(#{grad_id})"/>
    <rect x="0" y="0" width="{W}" height="{H}" fill="url(#{glow_id})"/>
    <line x1="28" y1="2.8" x2="{W - 28}" y2="2.8" stroke="{COLORS['turquoise']}" stroke-opacity="0.24" stroke-width="1"/>

    <rect x="28" y="26" width="36" height="36" rx="10" fill="#0A3E3B" stroke="{COLORS['accent']}" stroke-opacity="0.34" stroke-width="1"/>
    <g transform="translate(36, 34)">
      <path d="M3 2.5h11a2 2 0 0 1 2 2v12H4.5A1.5 1.5 0 0 1 3 15V2.5z" fill="none" stroke="{COLORS['turquoise']}" stroke-width="1.6" stroke-linejoin="round"/>
      <line x1="3" y1="13" x2="16" y2="13" stroke="{COLORS['turquoise']}" stroke-width="1.3"/>
      <line x1="6.5" y1="6.5" x2="12" y2="6.5" stroke="{COLORS['turquoise']}" stroke-width="1.4" stroke-linecap="round"/>
    </g>
    <text x="76" y="51" font-family="{FONT_SANS}" font-size="{title_size}" font-weight="800" fill="{COLORS['mint']}" letter-spacing="-0.01em">{esc(title_text)}</text>{live_badge}

    {desc_svg}

    {''.join(pills_svg)}

    <line x1="28" y1="184" x2="{W - 28}" y2="184" stroke="{COLORS['divider']}" stroke-opacity="0.8" stroke-width="1"/>

    <circle cx="34" cy="209" r="5" fill="{lang_color}"/>
    <text x="46" y="213.5" font-family="{FONT_SANS}" font-size="13" font-weight="600" fill="{COLORS['text_primary']}">{esc(repo.primary_language)}</text>

    <g transform="translate({stars_x:.1f}, 201)">
      <polygon points="7.5,1 9.4,5 13.8,5.5 10.6,8.4 11.4,12.8 7.5,10.6 3.6,12.8 4.4,8.4 1.2,5.5 5.6,5" fill="none" stroke="{COLORS['turquoise']}" stroke-width="1.3" stroke-linejoin="round"/>
    </g>
    <text x="{stars_x + 20:.1f}" y="213.5" font-family="{FONT_SANS}" font-size="13" font-weight="600" fill="{COLORS['text_secondary']}">{esc(stars_txt)}</text>

    <g transform="translate({forks_x:.1f}, 201)">
      <circle cx="4" cy="3" r="1.8" fill="none" stroke="{COLORS['turquoise']}" stroke-width="1.3"/>
      <circle cx="11" cy="3" r="1.8" fill="none" stroke="{COLORS['turquoise']}" stroke-width="1.3"/>
      <circle cx="7.5" cy="11.5" r="1.8" fill="none" stroke="{COLORS['turquoise']}" stroke-width="1.3"/>
      <path d="M4 4.8v2a2 2 0 0 0 2 2h3a2 2 0 0 0 2-2v-2M7.5 8.8v1" fill="none" stroke="{COLORS['turquoise']}" stroke-width="1.3"/>
    </g>
    <text x="{forks_x + 19:.1f}" y="213.5" font-family="{FONT_SANS}" font-size="13" font-weight="600" fill="{COLORS['text_secondary']}">{esc(forks_txt)}</text>

    <text x="{W - 28}" y="213.5" text-anchor="end" font-family="{FONT_SANS}" font-size="12.5" font-weight="700" fill="{COLORS['turquoise']}" letter-spacing="0.03em">View Repository →</text>
  </g>

  <rect x="2" y="2" width="{W - 4}" height="{H - 4}" rx="20" fill="none" stroke="{COLORS['border']}" stroke-opacity="0.65" stroke-width="1.4"/>
</svg>
"""


def _social_icon(kind: str) -> str:
    c = COLORS["turquoise"]
    icons = {
        "github": f'<path d="M10 2a8 8 0 0 0-2.53 15.59c.4.07.55-.17.55-.38v-1.35c-2.23.48-2.7-1.07-2.7-1.07-.36-.92-.89-1.17-.89-1.17-.73-.5.06-.49.06-.49.8.06 1.23.83 1.23.83.71 1.22 1.87.87 2.33.66.07-.52.28-.87.5-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82a7.6 7.6 0 0 1 4 0c1.53-1.03 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.28.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48v2.2c0 .21.15.46.55.38A8 8 0 0 0 10 2z" fill="{c}"/>',
        "linkedin": f'<rect x="2.5" y="2.5" width="15" height="15" rx="3" fill="none" stroke="{c}" stroke-width="1.6"/><circle cx="6.7" cy="6.8" r="1.1" fill="{c}"/><line x1="6.7" y1="9.2" x2="6.7" y2="14" stroke="{c}" stroke-width="1.7" stroke-linecap="round"/><path d="M10.2 14v-2.7a2 2 0 0 1 4 0V14M10.2 9.2v4.8" fill="none" stroke="{c}" stroke-width="1.7" stroke-linecap="round"/>',
        "portfolio": f'<circle cx="10" cy="10" r="7.2" fill="none" stroke="{c}" stroke-width="1.6"/><ellipse cx="10" cy="10" rx="3.2" ry="7.2" fill="none" stroke="{c}" stroke-width="1.4"/><line x1="3" y1="10" x2="17" y2="10" stroke="{c}" stroke-width="1.4"/>',
        "email": f'<rect x="2.5" y="4.5" width="15" height="11" rx="2" fill="none" stroke="{c}" stroke-width="1.6"/><polyline points="3,5.5 10,11 17,5.5" fill="none" stroke="{c}" stroke-width="1.6" stroke-linejoin="round"/>',
    }
    return icons.get(kind, "")


def render_social_button_svg(kind: str, label: str, sublabel: str) -> str:
    W, H = 264, 64
    sub_txt = truncate_text(sublabel, 186, 12.0)
    grad_id = stable_id("soc", kind)
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-label="{esc(label)} — {esc(sublabel)}">
  <title>{esc(label)}: {esc(sublabel)}</title>
  <defs>
    <linearGradient id="{grad_id}" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#073D3A"/>
      <stop offset="100%" stop-color="#052226"/>
    </linearGradient>
  </defs>
  <rect x="1.5" y="1.5" width="{W - 3}" height="{H - 3}" rx="15" fill="url(#{grad_id})" stroke="{COLORS['border']}" stroke-opacity="0.72" stroke-width="1.3"/>
  <rect x="14" y="14" width="36" height="36" rx="10" fill="#0A3D3A" stroke="{COLORS['accent']}" stroke-opacity="0.34" stroke-width="1"/>
  <g transform="translate(22, 22)">{_social_icon(kind)}</g>
  <text x="62" y="29" font-family="{FONT_SANS}" font-size="15.5" font-weight="700" fill="{COLORS['mint']}">{esc(label)}</text>
  <text x="62" y="47" font-family="{FONT_SANS}" font-size="12" font-weight="500" fill="{COLORS['text_secondary']}" fill-opacity="0.82">{esc(sub_txt)}</text>
</svg>
"""


def repo_filename(name: str) -> str:
    return name.lower().replace("_", "-") + ".svg"


def generate_all(profile: ProfileData, out_dir: Path, *, allow_overwrite_unsynced: bool = False) -> tuple[list[Path], list[Path]]:
    """Generate all SVG assets while protecting previously valid synchronized files.

    Returns (written_paths, preserved_paths).
    """
    written: list[Path] = []
    preserved: list[Path] = []

    # 1. Hero card — preserve existing embedded base64 avatar if download failed
    hero_path = out_dir / "hero.svg"
    hero_profile = profile
    if not profile.avatar_data_uri:
        existing_avatar = _extract_existing_avatar(hero_path)
        if existing_avatar:
            emit_warning("Preserving existing embedded avatar in hero.svg because avatar download failed.")
            hero_profile = ProfileData(**{**profile.__dict__, "avatar_data_uri": existing_avatar})
    atomic_write_svg(hero_path, render_hero_svg(hero_profile))
    written.append(hero_path)

    # 2. About Me & Tech Stack card (restores C, C++, and original About Me)
    about_path = out_dir / "about.svg"
    atomic_write_svg(about_path, render_about_svg())
    written.append(about_path)

    # 3. Contribution City — never overwrite a valid synced city with incomplete/unsynced data
    city_path = out_dir / "contribution-city.svg"
    city_has_valid = _existing_file_is_synced(city_path, UNSYNCED_CITY_MARKER)
    new_city_valid = profile.calendar_synced and profile.calendar_complete
    if city_has_valid and not new_city_valid and not allow_overwrite_unsynced:
        emit_warning("Preserving previously valid contribution-city.svg (new calendar data missing or incomplete).")
        preserved.append(city_path)
    else:
        atomic_write_svg(city_path, render_contribution_city_svg(profile))
        written.append(city_path)

    # 4. Stats dashboard — never overwrite valid synced stats with partial/missing metrics
    stats_path = out_dir / "stats.svg"
    stats_has_valid = _existing_file_is_synced(stats_path, UNSYNCED_STATS_MARKER)
    new_stats_complete = new_city_valid and profile.pull_requests is not None and profile.issues is not None
    if stats_has_valid and not new_stats_complete and not allow_overwrite_unsynced:
        emit_warning("Preserving previously valid stats.svg (new stats response is partial or incomplete).")
        preserved.append(stats_path)
    else:
        atomic_write_svg(stats_path, render_stats_svg(profile))
        written.append(stats_path)

    # 5. Featured project cards — preserve existing card if language breakdown failed on REST fallback
    for repo in profile.featured_repos:
        p = out_dir / repo_filename(repo.name)
        if not repo.has_language_breakdown and p.exists() and profile.data_source == "rest":
            emit_warning(f"Preserving existing {p.name} (REST language breakdown unavailable).")
            preserved.append(p)
            continue
        atomic_write_svg(p, render_project_card_svg(repo))
        written.append(p)

    # 6. Social buttons
    social_meta = [
        ("github", "GitHub", f"@{profile.username}"),
        ("linkedin", "LinkedIn", "in/sbalaji0627"),
        ("portfolio", "Portfolio", profile.social_links.get("portfolio", "").replace("https://", "").rstrip("/")),
        ("email", "Email", profile.social_links.get("email", "")),
    ]
    for kind, label, sub in social_meta:
        if kind in profile.social_links and profile.social_links[kind]:
            p = out_dir / f"social-{kind}.svg"
            atomic_write_svg(p, render_social_button_svg(kind, label, sub))
            written.append(p)

    return written, preserved


def detect_username(cli_username: str | None) -> str:
    if cli_username:
        return cli_username
    repo_owner = os.environ.get("GITHUB_REPOSITORY_OWNER")
    if repo_owner:
        return repo_owner
    repo_full = os.environ.get("GITHUB_REPOSITORY", "")
    if "/" in repo_full:
        return repo_full.split("/", 1)[0]
    return "Balaji-Coder06"


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate Aurora Emerald GitHub Profile SVGs.")
    parser.add_argument("--username", help="GitHub username (defaults to GITHUB_REPOSITORY_OWNER).")
    parser.add_argument("--output-dir", default="assets", help="Output directory for generated SVGs.")
    parser.add_argument("--input-json", help="Optional local JSON snapshot for offline generation/testing.")
    args = parser.parse_args()

    out_dir = Path(args.output_dir)
    username = detect_username(args.username)

    try:
        if args.input_json:
            profile = load_from_snapshot(Path(args.input_json))
        else:
            token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
            if token:
                print(f"[info] Fetching GitHub GraphQL data for @{username}...")
                profile = fetch_via_graphql(username, token)
            else:
                emit_warning(f"No GITHUB_TOKEN/PROFILE_TOKEN set; using REST API fallback for @{username}.")
                profile = fetch_via_rest(username)
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="ignore")[:240]
        except Exception:
            pass
        if exc.code == 401:
            emit_error("GitHub API HTTP 401 Unauthorized. Check PROFILE_TOKEN / GITHUB_TOKEN. Existing SVGs preserved.")
        elif exc.code == 403 and "rate limit" in detail.lower():
            emit_error("GitHub API HTTP 403 Rate limit exceeded. Existing SVGs preserved.")
        elif exc.code == 429:
            emit_error("GitHub API HTTP 429 Too Many Requests. Existing SVGs preserved.")
        else:
            emit_error(f"GitHub API HTTP {exc.code}: {exc.reason}. Existing SVGs preserved.")
        return 1
    except urllib.error.URLError as exc:
        emit_error(f"Network/timeout error reaching GitHub API: {exc.reason}. Existing SVGs preserved.")
        return 1
    except Exception as exc:
        emit_error(f"Synchronization failed: {exc}. Existing SVGs preserved.")
        return 1

    written, preserved = generate_all(profile, out_dir)
    print(f"[ok] Generated/checked {len(written)} SVG asset(s) in {out_dir}")
    for p in written:
        print(f"  - {p.as_posix()} ({p.stat().st_size:,} bytes)")
    if preserved:
        print(f"[info] Preserved {len(preserved)} previously valid asset(s):")
        for p in preserved:
            print(f"  - {p.as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
