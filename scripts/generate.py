#!/usr/bin/env python3
"""Aurora Nexus — Living Developer City SVG profile generator.

Generates coordinated dark-mode and light-mode self-contained SVG assets
for a GitHub Profile README using only the Python standard library.

Data sources:
  - GitHub GraphQL API (primary when GITHUB_TOKEN / PROFILE_TOKEN is set)
  - GitHub REST API (fallback when unauthenticated)
  - Optional --input-json snapshot for offline builds and regression tests

Authentication:
  - For full GitHub Actions execution (user-level contributionsCollection,
    all-time PR/issue counts, recent PR Mission Log, cross-repo stats),
    provide a classic PAT secret named PROFILE_TOKEN scoped to `read:user`
    (add `repo` only if private metrics are desired).
  - User `email` is intentionally NOT queried via GraphQL.
  - Built-in GITHUB_TOKEN is used strictly for git checkout/push operations.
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

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from icons import TECH_COLORS, tech_icon, ui_icon  # noqa: E402

# ---------------------------------------------------------------------------
# Constants & Configuration
# ---------------------------------------------------------------------------

REPO_ROOT = SCRIPT_DIR.parent
DEFAULT_CONFIG_PATH = REPO_ROOT / "profile-config.json"

FONT_SANS = "'Segoe UI', -apple-system, BlinkMacSystemFont, 'Inter', 'Helvetica Neue', Arial, sans-serif"
FONT_MONO = "'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace"

EXPECTED_CALENDAR_DAYS = 365
UNSYNCED_CITY_MARKER = "Awaiting GraphQL Sync"
UNSYNCED_STATS_MARKER = "Requires GraphQL sync"
UNSYNCED_MISSION_MARKER = "Awaiting Open Source Sync"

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

EMBEDDED_AVATAR_RE = re.compile(r'<image\s+href="(data:image/[a-zA-Z0-9+.\-]+;base64,[A-Za-z0-9+/=]+)"')

# ---------------------------------------------------------------------------
# Aurora Nexus Dual Theme System (Dark + Light)
# ---------------------------------------------------------------------------

THEMES: dict[str, dict[str, Any]] = {
    "dark": {
        "name": "dark",
        "bg": "#090E1A",
        "surface": "#0F172A",
        "surface_alt": "#111C30",
        "tile": "#0C1526",
        "tile_hi": "#16243F",
        "border": "#263654",
        "border_soft": "#1C2942",
        "divider": "#22324F",
        "text": "#F1F5F9",
        "text_sec": "#CBD5E1",
        "text_muted": "#94A3B8",
        "emerald": "#34D399",
        "cyan": "#22D3EE",
        "indigo": "#818CF8",
        "violet": "#C084FC",
        "amber": "#FBBF24",
        "coral": "#FB7185",
        "slate": "#94A3B8",
        "glow_opacity": "0.26",
        "hero_bg1": "#0D1E2E",
        "hero_bg2": "#0F172A",
        "hero_bg3": "#1A1432",
        "city_zero_top": "#1A2942",
        "city_zero_left": "#131F34",
        "city_zero_right": "#0D1626",
        "city_zero_edge": "#273A5C",
        "city_plat_top": "#0A1322",
        "city_plat_left": "#0C182C",
        "city_plat_right": "#060C16",
        "city_shadow": "#020612",
        "avenue": "#22D3EE",
    },
    "light": {
        "name": "light",
        "bg": "#F8FAFC",
        "surface": "#FFFFFF",
        "surface_alt": "#F1F5F9",
        "tile": "#F8FAFC",
        "tile_hi": "#EEF2FF",
        "border": "#CBD5E1",
        "border_soft": "#E2E8F0",
        "divider": "#CBD5E1",
        "text": "#0F172A",
        "text_sec": "#334155",
        "text_muted": "#64748B",
        "emerald": "#059669",
        "cyan": "#0891B2",
        "indigo": "#4F46E5",
        "violet": "#7C3AED",
        "amber": "#D97706",
        "coral": "#E11D48",
        "slate": "#64748B",
        "glow_opacity": "0.14",
        "hero_bg1": "#ECFDF5",
        "hero_bg2": "#F8FAFC",
        "hero_bg3": "#F3E8FF",
        "city_zero_top": "#DCE5F2",
        "city_zero_left": "#C5D2E4",
        "city_zero_right": "#AEBED6",
        "city_zero_edge": "#B8C7DC",
        "city_plat_top": "#E8EEF7",
        "city_plat_left": "#CBD5E1",
        "city_plat_right": "#B3C2D6",
        "city_shadow": "#94A3B8",
        "avenue": "#0891B2",
    },
}

DEFAULT_ACCENT_CYCLE = ["coral", "cyan", "amber", "violet", "emerald", "indigo"]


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
    avatar_data_uri: str = ""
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
    data_source: str = "graphql"
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Config Loading (single source of truth for non-API metadata)
# ---------------------------------------------------------------------------


def load_config(path: Path = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    if not path.exists():
        return {
            "default_bio": "Software Developer | Open Source Contributor",
            "about_highlights": [],
            "declared_skills": [],
            "featured_repos_fallback": [],
            "language_exclude_repos": [],
            "repo_metadata_overrides": {},
            "contact_fallback": {},
        }
    return json.loads(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Annotations & Utilities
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


def esc(text: str) -> str:
    return html.escape(str(text), quote=True)


def stable_id(prefix: str, value: str, length: int = 10) -> str:
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:length]
    return f"{prefix}_{digest}"


def approx_text_width(text: str, font_size: float, tracking: float = 0.0, bold: bool = False) -> float:
    w = 0.0
    for ch in text:
        if ch in "ilI.,:;|!'` ":
            w += 0.30
        elif ch in "MWmw@#%&QG":
            w += 0.88
        elif ch.isupper():
            w += 0.70
        elif ch.isdigit():
            w += 0.60
        elif ch in "-–—·":
            w += 0.44
        else:
            w += 0.56
    return (w * font_size + max(0, len(text) - 1) * tracking * font_size) * (1.12 if bold else 1.0)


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


def hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def lerp_color(c1: str, c2: str, t: float) -> str:
    t = max(0.0, min(1.0, t))
    r1, g1, b1 = hex_to_rgb(c1)
    r2, g2, b2 = hex_to_rgb(c2)
    return f"#{round(r1 + (r2 - r1) * t):02X}{round(g1 + (g2 - g1) * t):02X}{round(b1 + (b2 - b1) * t):02X}"


def make_initials(name: str) -> str:
    parts = [p for p in name.strip().split() if p]
    if not parts:
        return "GH"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[-1][0]).upper()


def validate_svg(svg_content: str) -> None:
    root = ET.fromstring(svg_content)
    tag = root.tag.split("}")[-1] if "}" in root.tag else root.tag
    if tag != "svg":
        raise ValueError(f"Expected <svg> root element, got <{tag}>")


def atomic_write_svg(path: Path, content: str) -> bool:
    validate_svg(content)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_text(encoding="utf-8") == content:
        return False
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False) as tmp:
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


def slug_filename(name: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return f"project-{cleaned}.svg"


# ---------------------------------------------------------------------------
# Strict 365-Day Calendar Validation & Analytics
# ---------------------------------------------------------------------------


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
            "total": None,
            "active_days": None,
            "activity_rate": None,
            "avg_per_active": None,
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
            "last_12_weeks": [],
            "top_weekday": "",
            "top_weekday_total": 0,
            "peak_week_total": 0,
            "peak_week_label": "",
            "recent_4w": 0,
            "prior_4w": 0,
            "recent_30d": 0,
        }

    dedup: dict[str, int] = {}
    for d in days:
        dedup[d.date[:10]] = max(0, int(d.count))
    ordered = [ContributionDay(date=k, count=v) for k, v in sorted(dedup.items())]

    total = sum(d.count for d in ordered)
    active_days = sum(1 for d in ordered if d.count > 0)
    busiest = max(ordered, key=lambda d: d.count)
    activity_rate = (active_days / len(ordered)) * 100.0 if ordered else 0.0
    avg_per_active = (total / active_days) if active_days > 0 else 0.0

    # Longest streak
    longest = run = 0
    longest_start = longest_end = run_start = ""
    for d in ordered:
        if d.count > 0:
            if run == 0:
                run_start = d.date
            run += 1
            if run > longest:
                longest, longest_start, longest_end = run, run_start, d.date
        else:
            run = 0

    # Current streak (keep alive if today is 0 and yesterday > 0)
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

    # Weekday totals
    weekday_names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    weekday_totals = [0] * 7
    for d in ordered:
        wd = dt.date.fromisoformat(d.date).weekday()
        weekday_totals[wd] += d.count
    top_wd_idx = max(range(7), key=lambda i: weekday_totals[i])
    top_weekday = weekday_names[top_wd_idx] if total > 0 else "—"

    # Rolling 7-day buckets ending at last calendar date (last 12 weeks)
    last_12_weeks: list[tuple[str, int]] = []
    n_days = len(ordered)
    for w_back in range(11, -1, -1):
        end_i = n_days - w_back * 7
        start_i = max(0, end_i - 7)
        if end_i <= 0:
            continue
        chunk = ordered[start_i:end_i]
        lbl = dt.date.fromisoformat(chunk[0].date).strftime("%b %d")
        last_12_weeks.append((lbl, sum(c.count for c in chunk)))

    peak_week_label, peak_week_total = ("—", 0)
    if last_12_weeks:
        peak_week_label, peak_week_total = max(last_12_weeks, key=lambda x: x[1])

    recent_4w = sum(c for _, c in last_12_weeks[-4:]) if len(last_12_weeks) >= 4 else sum(c for _, c in last_12_weeks)
    prior_4w = sum(c for _, c in last_12_weeks[-8:-4]) if len(last_12_weeks) >= 8 else 0
    recent_30d = sum(d.count for d in ordered[-30:])

    return {
        "total": total,
        "active_days": active_days,
        "activity_rate": activity_rate,
        "avg_per_active": avg_per_active,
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
        "last_12_weeks": last_12_weeks,
        "top_weekday": top_weekday,
        "top_weekday_total": weekday_totals[top_wd_idx],
        "peak_week_total": peak_week_total,
        "peak_week_label": peak_week_label,
        "recent_4w": recent_4w,
        "prior_4w": prior_4w,
        "recent_30d": recent_30d,
    }


# ---------------------------------------------------------------------------
# Project Discovery, Language Distribution & Milestones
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
    ranked = dict(sorted(totals.items(), key=lambda kv: kv[1], reverse=True))
    return ranked, counted_repos, unavailable_repos


def select_featured_repos(
    raw_repos: list[dict[str, Any]],
    repo_languages: dict[str, dict[str, int]],
    username: str,
    config: dict[str, Any],
    limit: int = 4,
) -> list[RepoInfo]:
    """Dynamic selection: topic `featured` -> configured fallback -> deterministic rank."""
    overrides = config.get("repo_metadata_overrides", {})
    fallback_order = config.get("featured_repos_fallback", [])
    excluded_names = {username.lower()} | {n.lower() for n in config.get("language_exclude_repos", [])}

    eligible = [
        r for r in raw_repos
        if not r.get("fork")
        and not r.get("archived")
        and r["name"].lower() not in excluded_names
    ]
    by_name = {r["name"]: r for r in eligible}

    selected: list[dict[str, Any]] = []
    seen: set[str] = set()

    # 1. Repos explicitly tagged with topic "featured"
    featured_tagged = [
        r for r in eligible
        if "featured" in {t.lower() for t in (r.get("topics") or [])}
    ]
    featured_tagged.sort(key=lambda r: (r.get("stargazers_count", 0), r.get("forks_count", 0), r.get("pushed_at", "")), reverse=True)
    for r in featured_tagged:
        if len(selected) >= limit:
            break
        selected.append(r)
        seen.add(r["name"])

    # 2. Preserved fallback migration list
    for name in fallback_order:
        if len(selected) >= limit:
            break
        if name in by_name and name not in seen:
            selected.append(by_name[name])
            seen.add(name)

    # 3. Deterministic ranking by stars, forks, pushed_at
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
        for idx_l, lang in enumerate(sorted_langs):
            tag = "Docker" if lang == "Dockerfile" else lang
            if tag not in tags:
                tags.append(tag)
            if idx_l == 1:
                for ex in extras:
                    if ex not in tags:
                        tags.append(ex)
        for ex in extras:
            if ex not in tags:
                tags.append(ex)

        desc = (meta.get("description") or r.get("description") or "Open-source project on GitHub.").strip()
        display_name = meta.get("display_name") or name
        primary_lang = r.get("language") or (sorted_langs[0] if sorted_langs else "Code")
        accent_key = meta.get("accent_key") or DEFAULT_ACCENT_CYCLE[idx % len(DEFAULT_ACCENT_CYCLE)]
        icon_kind = meta.get("icon") or "repo"

        cards.append(
            RepoInfo(
                name=name,
                display_name=display_name,
                description=desc,
                url=r.get("html_url") or r.get("url") or "",
                primary_language=primary_lang,
                languages=tags[:4],
                stars=int(r.get("stargazers_count", 0)),
                forks=int(r.get("forks_count", 0)),
                homepage=(r.get("homepage") or "").strip(),
                topics=list(r.get("topics") or []),
                updated_at=(r.get("pushed_at") or r.get("updated_at") or "")[:10],
                accent_key=accent_key,
                icon_kind=icon_kind,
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


def compute_milestones(profile: ProfileData) -> list[dict[str, str]]:
    """Return strictly reached profile milestones derived from verified GitHub data."""
    cal = compute_calendar_stats(profile.contribution_days if profile.calendar_complete else [])
    ext_prs = [pr for pr in profile.recent_prs if pr.is_external]
    ext_repos = {pr.repo_full_name for pr in ext_prs}
    merged_ext = [pr for pr in ext_prs if pr.status == "MERGED"]

    earned: list[dict[str, str]] = []

    if cal["total"] is not None:
        for thresh, label in [(1000, "1K+ Contributions"), (500, "500+ Contributions"), (200, "200+ Contributions"), (50, "50+ Contributions")]:
            if cal["total"] >= thresh:
                earned.append({"icon": "commit", "title": label, "detail": f"{cal['total']:,} in 365d", "accent": "emerald"})
                break

    for thresh, label in [(500, "500+ Stars"), (100, "100+ Stars"), (50, "50+ Stars Earned"), (10, "10+ Stars")]:
        if profile.total_stars >= thresh:
            earned.append({"icon": "star", "title": label, "detail": f"{profile.total_stars:,} total stars", "accent": "amber"})
            break

    for thresh, label in [(50, "50+ Repositories"), (20, "20+ Repositories"), (10, "10+ Repositories")]:
        if profile.public_repos >= thresh:
            earned.append({"icon": "repo", "title": label, "detail": f"{profile.public_repos:,} public repos", "accent": "cyan"})
            break

    if cal["longest_streak"] is not None:
        for thresh, label in [(30, "30-Day Streak"), (14, "14-Day Streak"), (7, "7-Day Streak")]:
            if cal["longest_streak"] >= thresh:
                earned.append({"icon": "streak", "title": label, "detail": f"{cal['longest_streak']}d longest", "accent": "indigo"})
                break

    if merged_ext:
        earned.append({"icon": "trophy", "title": "Merged OSS PR", "detail": f"{len(merged_ext)} merged external", "accent": "violet"})
    elif ext_prs:
        earned.append({"icon": "pr", "title": "OSS Contributor", "detail": f"{len(ext_prs)} PRs · {len(ext_repos)} repos", "accent": "violet"})

    if len(ext_repos) >= 2:
        earned.append({"icon": "users", "title": "Multi-Repo OSS", "detail": f"{len(ext_repos)} external repos", "accent": "coral"})

    return earned[:6]


# ---------------------------------------------------------------------------
# GitHub API Clients (GraphQL primary + pagination, REST fallback)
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
        "User-Agent": "aurora-nexus-profile-generator/2.0",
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
    url = f"{avatar_url}{sep}s=420" if "avatars.githubusercontent.com" in avatar_url else avatar_url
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
        return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"
    except Exception as exc:
        msg = f"Could not download avatar image: {exc}"
        if warnings is not None:
            warnings.append(msg)
        emit_warning(msg)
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


def fetch_via_graphql(username: str, token: str, config: dict[str, Any]) -> ProfileData:
    # `email` is intentionally omitted to avoid `user:email` scope errors.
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
        contributionsCollection {
          contributionCalendar {
            totalContributions
            weeks {
              contributionDays { date contributionCount }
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
        raise RuntimeError(f"GitHub user '{username}' not found or inaccessible in GraphQL response")

    repos_conn = user.get("repositories")
    if not repos_conn or "nodes" not in repos_conn:
        raise RuntimeError("GraphQL response missing repositories connection")

    raw_repos: list[dict[str, Any]] = []
    repo_languages: dict[str, dict[str, int]] = {}
    total_stars = _parse_graphql_repo_nodes(repos_conn.get("nodes") or [], username, raw_repos, repo_languages)

    page_info = repos_conn.get("pageInfo") or {}
    page_guard = 0
    while page_info.get("hasNextPage") and page_info.get("endCursor") and page_guard < 20:
        page_guard += 1
        p_raw, _, _ = http_request(
            "https://api.github.com/graphql",
            method="POST",
            headers={"Authorization": f"Bearer {token}"},
            payload={"query": repos_page_query, "variables": {"login": username, "after": page_info["endCursor"]}},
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

    # Contribution calendar
    cal = ((user.get("contributionsCollection") or {}).get("contributionCalendar")) or {}
    days: list[ContributionDay] = []
    for week in cal.get("weeks") or []:
        for day in (week or {}).get("contributionDays") or []:
            if day and day.get("date") is not None and day.get("contributionCount") is not None:
                days.append(ContributionDay(date=str(day["date"]), count=int(day["contributionCount"])))
    days.sort(key=lambda d: d.date)
    if len(days) > EXPECTED_CALENDAR_DAYS:
        days = days[-EXPECTED_CALENDAR_DAYS:]

    cal_complete = is_complete_calendar(days)
    if not cal_complete:
        msg = (
            f"Contribution calendar invalid or incomplete ({len(days)} days received, "
            f"exact contiguous unique {EXPECTED_CALENDAR_DAYS}-day range required). "
            "Valid existing city/pulse/stats SVGs will be preserved."
        )
        warnings.append(msg)
        emit_warning(msg)

    # All-time PR & issue counts
    pr_conn = user.get("pullRequests")
    issue_conn = user.get("issues")
    prs_val = int(pr_conn["totalCount"]) if isinstance(pr_conn, dict) and "totalCount" in pr_conn else None
    issues_val = int(issue_conn["totalCount"]) if isinstance(issue_conn, dict) and "totalCount" in issue_conn else None
    if prs_val is None or issues_val is None:
        msg = "Partial GraphQL response missing pullRequests or issues totalCount."
        warnings.append(msg)
        emit_warning(msg)

    # Recent public Pull Requests (strictly exclude private repositories!)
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
            is_ext = owner_login.lower() != username.lower()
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
                    is_external=is_ext,
                )
            )
        # Prioritize external open-source PRs first, then recency
        recent_prs.sort(key=lambda pr: (0 if pr.is_external else 1, pr.updated_at or pr.created_at), reverse=False)
        ext_first = sorted([p for p in recent_prs if p.is_external], key=lambda p: p.updated_at or p.created_at, reverse=True)
        own_rest = sorted([p for p in recent_prs if not p.is_external], key=lambda p: p.updated_at or p.created_at, reverse=True)
        recent_prs = ext_first + own_rest

    # Public social accounts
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
    avatar_data_uri = fetch_avatar_data_uri(avatar_url, warnings=warnings)

    return ProfileData(
        username=user["login"],
        name=(user.get("name") or "").strip() or user["login"],
        bio=(user.get("bio") or "").strip() or config.get("default_bio", ""),
        location=(user.get("location") or "").strip(),
        avatar_data_uri=avatar_data_uri,
        avatar_url=avatar_url,
        public_repos=int(repos_conn.get("totalCount", len(raw_repos))),
        total_stars=total_stars,
        followers=int((user.get("followers") or {}).get("totalCount", 0)),
        following=int((user.get("following") or {}).get("totalCount", 0)),
        pull_requests=prs_val,
        issues=issues_val,
        contribution_days=days if cal_complete else [],
        language_bytes=lang_bytes,
        language_repo_count=lang_repo_count,
        language_unavailable_count=lang_unavail,
        top_languages=list(lang_bytes.keys())[:4],
        featured_repos=select_featured_repos(raw_repos, repo_languages, username, config, limit=4),
        recent_prs=recent_prs,
        prs_synced=prs_synced,
        social_links=_merge_socials(user["login"], (user.get("websiteUrl") or "").strip(), social_accounts, config),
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


def fetch_via_rest(username: str, config: dict[str, Any]) -> ProfileData:
    warnings: list[str] = []
    user_raw, _, _ = http_request(f"https://api.github.com/users/{urllib.parse.quote(username)}")
    user = json.loads(user_raw.decode("utf-8"))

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
                msg = f"REST languages fetch failed for {r['name']}: {exc}"
                warnings.append(msg)
                emit_warning(msg)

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
            msg = f"REST search count failed for {q_type}: {exc}"
            warnings.append(msg)
            emit_warning(msg)

    lang_bytes, lang_repo_count, lang_unavail = aggregate_language_bytes(repos, repo_languages, username, config)
    avatar_data_uri = fetch_avatar_data_uri(user.get("avatar_url") or "", warnings=warnings)
    msg = "REST API fallback cannot fetch contribution calendar; existing synced city/pulse/stats SVGs will be preserved."
    warnings.append(msg)
    emit_warning(msg)

    return ProfileData(
        username=user["login"],
        name=(user.get("name") or "").strip() or user["login"],
        bio=(user.get("bio") or "").strip() or config.get("default_bio", ""),
        location=(user.get("location") or "").strip(),
        avatar_data_uri=avatar_data_uri,
        avatar_url=user.get("avatar_url") or "",
        public_repos=int(user.get("public_repos", len(repos))),
        total_stars=total_stars,
        followers=int(user.get("followers", 0)),
        following=int(user.get("following", 0)),
        pull_requests=prs_count,
        issues=issues_count,
        contribution_days=[],
        language_bytes=lang_bytes,
        language_repo_count=lang_repo_count,
        language_unavailable_count=lang_unavail,
        top_languages=list(lang_bytes.keys())[:4],
        featured_repos=select_featured_repos(repos, repo_languages, username, config, limit=4),
        recent_prs=[],
        prs_synced=False,
        social_links=_merge_socials(user["login"], (user.get("blog") or "").strip(), {}, config),
        calendar_synced=False,
        calendar_complete=False,
        data_source="rest",
        warnings=warnings,
    )


def load_from_snapshot(path: Path, config: dict[str, Any]) -> ProfileData:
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

    socials = snap.get("social_links") or _merge_socials(username, (user.get("blog") or "").strip(), {}, config)

    return ProfileData(
        username=username,
        name=(user.get("name") or "").strip() or username,
        bio=(user.get("bio") or "").strip() or config.get("default_bio", ""),
        location=(user.get("location") or "").strip(),
        avatar_data_uri=avatar_data_uri,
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
        social_links=socials,
        calendar_synced=cal_complete,
        calendar_complete=cal_complete,
        data_source="snapshot",
    )


# ---------------------------------------------------------------------------
# Shared SVG Chrome & Motion Helpers
# ---------------------------------------------------------------------------


def _svg_motion_style() -> str:
    """CSS-driven motion so `@media (prefers-reduced-motion: reduce)` halts 100% of animations."""
    return (
        "<style>"
        "@keyframes auroraShift{0%,100%{transform:translateX(0px);}50%{transform:translateX(16px);}}"
        "@keyframes softPulse{0%,100%{opacity:0.42;}50%{opacity:1;}}"
        "@keyframes beaconRing{0%,100%{opacity:0.88;transform:scale(0.82);}50%{opacity:0.18;transform:scale(1.65);}}"
        "@keyframes shimmerBorder{0%{stroke-dashoffset:0;}100%{stroke-dashoffset:-260;}}"
        "@keyframes cityRise{0%{opacity:0.25;transform:translateY(20px);}100%{opacity:1;transform:translateY(0px);}}"
        "@keyframes barFade{0%{opacity:0.28;transform:translateY(10px);}100%{opacity:1;transform:translateY(0px);}}"
        "@keyframes subtleGlow{0%,100%{opacity:0.78;}50%{opacity:1;}}"
        ".a-pulse{animation:softPulse 2.8s ease-in-out infinite;}"
        ".a-drift{animation:auroraShift 9s ease-in-out infinite;}"
        ".a-border{stroke-dasharray:130 130;animation:shimmerBorder 8s linear infinite;}"
        ".a-beacon{transform-box:fill-box;transform-origin:center;animation:beaconRing 2.6s ease-in-out infinite;}"
        ".a-glow{animation:subtleGlow 4.2s ease-in-out infinite;}"
        ".cw0{animation:cityRise 0.85s ease-out 0.00s both;}"
        ".cw1{animation:cityRise 0.85s ease-out 0.14s both;}"
        ".cw2{animation:cityRise 0.85s ease-out 0.28s both;}"
        ".cw3{animation:cityRise 0.85s ease-out 0.42s both;}"
        ".cw4{animation:cityRise 0.85s ease-out 0.56s both;}"
        ".cw5{animation:cityRise 0.85s ease-out 0.70s both;}"
        ".bw{animation:barFade 0.65s ease-out both;}"
        "@media (prefers-reduced-motion: reduce){"
        "*{animation:none!important;transition:none!important;}"
        ".cw0,.cw1,.cw2,.cw3,.cw4,.cw5,.bw,.a-glow,.a-pulse{opacity:1!important;transform:none!important;}"
        "}"
        "</style>"
    )


def _card_shell(
    t: dict[str, Any],
    w: int,
    h: int,
    key: str,
    accent_a: str,
    accent_b: str,
    *,
    rx: int = 24,
    aria: str = "",
    title: str = "",
) -> tuple[str, str]:
    """Return (header_defs_and_bg, closing_frame) for a cohesive Aurora Nexus card."""
    bg_id = stable_id(f"bg_{t['name']}", key)
    g1_id = stable_id(f"g1_{t['name']}", key)
    g2_id = stable_id(f"g2_{t['name']}", key)
    bd_id = stable_id(f"bd_{t['name']}", key)
    cl_id = stable_id(f"cl_{t['name']}", key)
    op = t["glow_opacity"]

    header = f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="{esc(aria)}">
  <title>{esc(title)}</title>
  {_svg_motion_style()}
  <defs>
    <linearGradient id="{bg_id}" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="{t['surface']}"/>
      <stop offset="55%" stop-color="{t['surface_alt']}"/>
      <stop offset="100%" stop-color="{t['bg']}"/>
    </linearGradient>
    <radialGradient id="{g1_id}" cx="12%" cy="8%" r="55%">
      <stop offset="0%" stop-color="{accent_a}" stop-opacity="{op}"/>
      <stop offset="100%" stop-color="{accent_a}" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="{g2_id}" cx="92%" cy="94%" r="48%">
      <stop offset="0%" stop-color="{accent_b}" stop-opacity="{op}"/>
      <stop offset="100%" stop-color="{accent_b}" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="{bd_id}" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="{accent_a}" stop-opacity="0.72"/>
      <stop offset="50%" stop-color="{t['border']}" stop-opacity="0.65"/>
      <stop offset="100%" stop-color="{accent_b}" stop-opacity="0.68"/>
    </linearGradient>
    <clipPath id="{cl_id}">
      <rect x="1.5" y="1.5" width="{w - 3}" height="{h - 3}" rx="{rx}"/>
    </clipPath>
  </defs>
  <g clip-path="url(#{cl_id})">
    <rect x="0" y="0" width="{w}" height="{h}" fill="url(#{bg_id})"/>
    <rect class="a-drift" x="-16" y="0" width="{w + 32}" height="{h}" fill="url(#{g1_id})"/>
    <rect x="0" y="0" width="{w}" height="{h}" fill="url(#{g2_id})"/>
    <line x1="28" y1="2.2" x2="{w - 28}" y2="2.2" stroke="{accent_a}" stroke-opacity="0.45" stroke-width="1.5"/>"""

    footer = f"""  </g>
  <rect x="1.5" y="1.5" width="{w - 3}" height="{h - 3}" rx="{rx}" fill="none" stroke="url(#{bd_id})" stroke-width="1.6"/>
</svg>
"""
    return header, footer


# ---------------------------------------------------------------------------
# 1. Hero Card (Large Square Avatar + Bold Type + 3 Quick Metrics)
# ---------------------------------------------------------------------------


def render_hero_svg(profile: ProfileData, t: dict[str, Any]) -> str:
    W, H = 1200, 316
    av_x, av_y, av_s, av_rx = 20, 20, 276, 18
    cal = compute_calendar_stats(profile.contribution_days if profile.calendar_complete else [])

    name_size = fit_font_size(profile.name, max_width=520, default_size=72, min_size=40, tracking=-0.02, bold=True)
    display_name = truncate_text(profile.name, 535, name_size, bold=True)
    handle = f"@{profile.username}"
    bio_lines = wrap_lines(profile.bio, max_chars=44, max_lines=2)

    av_clip_id = stable_id("avClip", f"{t['name']}_{profile.username}")
    ring_id = stable_id("avRing", f"{t['name']}_{profile.username}")
    bg_id = stable_id("heroBg", t["name"])
    g1 = stable_id("hg1", t["name"])
    g2 = stable_id("hg2", t["name"])
    g3 = stable_id("hg3", t["name"])
    cl_id = stable_id("heroCl", t["name"])
    nt_id = stable_id("nameTxt", t["name"])

    if profile.avatar_data_uri:
        avatar_svg = f'<image href="{profile.avatar_data_uri}" x="{av_x}" y="{av_y}" width="{av_s}" height="{av_s}" preserveAspectRatio="xMidYMid slice"/>'
    else:
        initials = esc(make_initials(profile.name))
        avatar_svg = (
            f'<rect x="{av_x}" y="{av_y}" width="{av_s}" height="{av_s}" fill="{t["surface_alt"]}"/>'
            f'<text x="{av_x + av_s / 2}" y="{av_y + av_s / 2 + 28}" text-anchor="middle" '
            f'font-family="{FONT_SANS}" font-size="92" font-weight="900" fill="{t["cyan"]}">{initials}</text>'
        )

    loc_chip = ""
    if profile.location:
        lw = max(108.0, approx_text_width(profile.location, 16, bold=True) + 46)
        loc_chip = (
            f'<g transform="translate(328, 250)">'
            f'<rect x="0" y="0" width="{lw:.1f}" height="38" rx="19" fill="{t["tile"]}" fill-opacity="0.88" stroke="{t["border"]}" stroke-width="1.3"/>'
            f'<g transform="translate(12, 9)">{ui_icon("pin", t["emerald"], 20)}</g>'
            f'<text x="38" y="25" font-family="{FONT_SANS}" font-size="16" font-weight="600" fill="{t["text_sec"]}">{esc(profile.location)}</text>'
            f'</g>'
        )

    # Bio lines — large 22px readable type
    bio_svg = "\n    ".join(
        f'<text x="328" y="{198 + i * 28}" font-family="{FONT_SANS}" font-size="21.5" font-weight="500" fill="{t["text_sec"]}">{esc(line)}</text>'
        for i, line in enumerate(bio_lines)
    )

    # Right 3-metric compact command strip
    metrics = [
        ("star", "STARS", format_compact(profile.total_stars), t["amber"], "Public repos"),
        ("repo", "REPOS", format_compact(profile.public_repos), t["cyan"], "Owned public"),
        ("commit", "365D", format_compact(cal["total"]), t["emerald"], "Contributions"),
    ]
    metric_blocks: list[str] = []
    for i, (icon_k, lbl, val, color, sub) in enumerate(metrics):
        my = 20 + i * 96
        metric_blocks.append(
            f'<g transform="translate(902, {my})">'
            f'<rect x="0" y="0" width="276" height="84" rx="16" fill="{t["tile"]}" fill-opacity="0.84" stroke="{t["border"]}" stroke-width="1.2"/>'
            f'<rect x="0" y="16" width="4" height="52" rx="2" fill="{color}"/>'
            f'<g transform="translate(18, 26)">{ui_icon(icon_k, color, 30)}</g>'
            f'<text x="62" y="42" font-family="{FONT_SANS}" font-size="38" font-weight="800" fill="{t["text"]}" letter-spacing="-0.02em">{esc(val)}</text>'
            f'<text x="62" y="65" font-family="{FONT_SANS}" font-size="14" font-weight="700" fill="{color}" letter-spacing="0.10em">{esc(lbl)}</text>'
            f'<text x="260" y="65" text-anchor="end" font-family="{FONT_SANS}" font-size="13.5" font-weight="500" fill="{t["text_muted"]}">{esc(sub)}</text>'
            f'</g>'
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-label="{esc(profile.name)} (@{esc(profile.username)}) — Aurora Nexus Developer Profile">
  <title>{esc(profile.name)} (@{esc(profile.username)})</title>
  {_svg_motion_style()}
  <defs>
    <linearGradient id="{bg_id}" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="{t['hero_bg1']}"/>
      <stop offset="50%" stop-color="{t['hero_bg2']}"/>
      <stop offset="100%" stop-color="{t['hero_bg3']}"/>
    </linearGradient>
    <radialGradient id="{g1}" cx="24%" cy="18%" r="52%">
      <stop offset="0%" stop-color="{t['emerald']}" stop-opacity="{t['glow_opacity']}"/>
      <stop offset="100%" stop-color="{t['emerald']}" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="{g2}" cx="58%" cy="12%" r="45%">
      <stop offset="0%" stop-color="{t['cyan']}" stop-opacity="{t['glow_opacity']}"/>
      <stop offset="100%" stop-color="{t['cyan']}" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="{g3}" cx="88%" cy="88%" r="48%">
      <stop offset="0%" stop-color="{t['violet']}" stop-opacity="{t['glow_opacity']}"/>
      <stop offset="100%" stop-color="{t['violet']}" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="{ring_id}" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="{t['emerald']}"/>
      <stop offset="50%" stop-color="{t['cyan']}"/>
      <stop offset="100%" stop-color="{t['violet']}"/>
    </linearGradient>
    <linearGradient id="{nt_id}" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="{t['text']}"/>
      <stop offset="100%" stop-color="{t['cyan']}"/>
    </linearGradient>
    <clipPath id="{cl_id}"><rect x="1.5" y="1.5" width="{W - 3}" height="{H - 3}" rx="24"/></clipPath>
    <clipPath id="{av_clip_id}"><rect x="{av_x}" y="{av_y}" width="{av_s}" height="{av_s}" rx="{av_rx}"/></clipPath>
  </defs>

  <g clip-path="url(#{cl_id})">
    <rect x="0" y="0" width="{W}" height="{H}" fill="url(#{bg_id})"/>
    <rect class="a-drift" x="-16" y="0" width="{W + 32}" height="{H}" fill="url(#{g1})"/>
    <rect x="0" y="0" width="{W}" height="{H}" fill="url(#{g2})"/>
    <rect x="0" y="0" width="{W}" height="{H}" fill="url(#{g3})"/>

    <!-- Subtle geometric orbital linework -->
    <path d="M 320 56 Q 600 18 880 74" fill="none" stroke="{t['cyan']}" stroke-opacity="0.18" stroke-width="1.5"/>

    <!-- Large Square Avatar (minimal rounding, edge-aligned margin) -->
    <g clip-path="url(#{av_clip_id})">{avatar_svg}</g>
    <rect x="{av_x - 2}" y="{av_y - 2}" width="{av_s + 4}" height="{av_s + 4}" rx="{av_rx + 2}" fill="none" stroke="url(#{ring_id})" stroke-width="3.6"/>
    <rect class="a-border" x="{av_x - 2}" y="{av_y - 2}" width="{av_s + 4}" height="{av_s + 4}" rx="{av_rx + 2}" fill="none" stroke="{t['text']}" stroke-opacity="0.28" stroke-width="1.6"/>

    <!-- Identity (no unverified online indicator) -->
    <text x="328" y="71" font-family="{FONT_MONO}" font-size="21" font-weight="700" fill="{t['cyan']}" letter-spacing="0.04em">{esc(handle)}</text>
    <text x="328" y="152" font-family="{FONT_SANS}" font-size="{name_size}" font-weight="900" fill="url(#{nt_id})" letter-spacing="-0.025em">{esc(display_name)}</text>
    {bio_svg}
    {loc_chip}

    <!-- Quick metrics command strip -->
    {''.join(metric_blocks)}
  </g>
  <rect x="1.5" y="1.5" width="{W - 3}" height="{H - 3}" rx="24" fill="none" stroke="url(#{ring_id})" stroke-width="1.8" stroke-opacity="0.72"/>
</svg>
"""


# ---------------------------------------------------------------------------
# 2. About Me & Tech Arsenal (Expressive Icons + Brand Logos)
# ---------------------------------------------------------------------------


def render_about_svg(config: dict[str, Any], t: dict[str, Any]) -> str:
    W, H = 1200, 294
    highlights = config.get("about_highlights", [])
    skills = config.get("declared_skills", [])

    header, footer = _card_shell(
        t, W, H, "about", t["emerald"], t["indigo"], rx=22,
        aria=f"About Me and declared Tech Arsenal: {', '.join(skills)}",
        title="About Me & Tech Arsenal",
    )

    # Left: About Me (2x2? No — 4 crisp full-line rows with 28px expressive icons!)
    left_colors = [t["emerald"], t["cyan"], t["indigo"], t["violet"]]
    about_rows: list[str] = []
    for i, item in enumerate(highlights[:4]):
        ry = 76 + i * 51
        c = left_colors[i % len(left_colors)]
        icon_k = item.get("icon", "spark")
        txt = item.get("text", "")
        about_rows.append(
            f'<g transform="translate(32, {ry})">'
            f'<rect x="0" y="0" width="40" height="40" rx="12" fill="{c}" fill-opacity="0.14" stroke="{c}" stroke-opacity="0.38" stroke-width="1.2"/>'
            f'<g transform="translate(8, 8)">{ui_icon(icon_k, c, 24)}</g>'
            f'<text x="54" y="27" font-family="{FONT_SANS}" font-size="20" font-weight="600" fill="{t["text"]}">{esc(txt)}</text>'
            f'</g>'
        )

    # Right: Tech Arsenal — adaptive grid of authentic brand logos
    cols = 5 if len(skills) >= 8 else max(1, min(4, len(skills)))
    rows_n = math.ceil(len(skills) / cols) if skills else 1
    grid_x, grid_y = 532, 76
    grid_w, grid_h = 636, 192
    gap = 12
    tw = (grid_w - gap * (cols - 1)) / cols
    th = (grid_h - gap * (rows_n - 1)) / rows_n

    skill_tiles: list[str] = []
    for idx, sk in enumerate(skills):
        col = idx % cols
        row = idx // cols
        sx = grid_x + col * (tw + gap)
        sy = grid_y + row * (th + gap)
        c = TECH_COLORS.get(sk, t["cyan"])
        icon_sz = 38 if th >= 82 else 30
        label_sz = fit_font_size(sk, tw - 14, 17.5, 13.5, bold=True)
        skill_tiles.append(
            f'<g transform="translate({sx:.1f}, {sy:.1f})">'
            f'<rect x="0" y="0" width="{tw:.1f}" height="{th:.1f}" rx="15" fill="{t["tile"]}" fill-opacity="0.90" stroke="{c}" stroke-opacity="0.34" stroke-width="1.2"/>'
            f'<g class="a-glow" style="animation-delay:{(idx % 5) * 0.45:.2f}s" transform="translate({(tw - icon_sz) / 2:.1f}, {12 if th >= 82 else 8})">{tech_icon(sk, icon_sz)}</g>'
            f'<text x="{tw / 2:.1f}" y="{th - 15:.1f}" text-anchor="middle" font-family="{FONT_SANS}" font-size="{label_sz}" font-weight="700" fill="{t["text"]}">{esc(sk)}</text>'
            f'</g>'
        )

    body = f"""
    <text x="32" y="48" font-family="{FONT_SANS}" font-size="22" font-weight="800" fill="{t['emerald']}" letter-spacing="0.08em">ABOUT ME</text>
    {''.join(about_rows)}
    <line x1="498" y1="30" x2="498" y2="{H - 30}" stroke="{t['divider']}" stroke-width="1.4"/>
    <text x="532" y="48" font-family="{FONT_SANS}" font-size="22" font-weight="800" fill="{t['cyan']}" letter-spacing="0.08em">TECH ARSENAL</text>
    <text x="1168" y="47" text-anchor="end" font-family="{FONT_SANS}" font-size="15.5" font-weight="600" fill="{t['text_muted']}">User-declared stack</text>
    {''.join(skill_tiles)}"""
    return f"{header}{body}\n{footer}"


# ---------------------------------------------------------------------------
# 3. Living Contribution City (Twin-Boulevard Architectural 365d Skyline)
# ---------------------------------------------------------------------------


def _nexus_building_colors(norm: float, t: dict[str, Any]) -> tuple[str, str, str, str]:
    """Emerald -> Electric Cyan -> Indigo -> Violet directional height palette."""
    if norm <= 0:
        return t["city_zero_top"], t["city_zero_left"], t["city_zero_right"], t["city_zero_edge"]

    if norm < 0.35:
        k = norm / 0.35
        top = lerp_color(t["emerald"], t["cyan"], k)
    elif norm < 0.72:
        k = (norm - 0.35) / 0.37
        top = lerp_color(t["cyan"], t["indigo"], k)
    else:
        k = (norm - 0.72) / 0.28
        top = lerp_color(t["indigo"], t["violet"], k)

    left_shade = "#0F172A" if t["name"] == "dark" else "#1E293B"
    right_shade = "#020617" if t["name"] == "dark" else "#0F172A"
    left = lerp_color(top, left_shade, 0.28 if t["name"] == "dark" else 0.16)
    right = lerp_color(top, right_shade, 0.56 if t["name"] == "dark" else 0.34)
    edge = lerp_color(top, "#FFFFFF", 0.32)
    return top, left, right, edge


def _iso_poly(pts: list[tuple[float, float]]) -> str:
    return " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)


def render_city_svg(profile: ProfileData, t: dict[str, Any]) -> str:
    W, H = 1200, 620
    is_synced = profile.calendar_synced and profile.calendar_complete
    days = sorted(profile.contribution_days, key=lambda d: d.date) if is_synced else []
    stats = compute_calendar_stats(days)

    header, footer = _card_shell(
        t, W, H, "city", t["emerald"], t["violet"], rx=24,
        aria="Living Contribution City — 3D twin-boulevard skyline of rolling 365-day GitHub contributions",
        title=f"Living Contribution City — {profile.username}",
    )

    # Arrange exact chronological days into a 2-district Twin Boulevard (H1 back, H2 front)
    # 27 columns × 14 day-rows (+ glowing avenue gap = lush square architectural footprint!)
    cols_per_district = 27
    ave_gap = 2.15  # avenue width in cell units

    if not days:
        total_days_seq: list[ContributionDay] = [ContributionDay("", 0) for _ in range(365)]
    else:
        total_days_seq = days

    start_date = dt.date.fromisoformat(days[0].date) if days else dt.date(2026, 1, 1)
    max_count = max((d.count for d in total_days_seq), default=0)

    # Map each day into (u, v, count, date, is_recent, is_peak)
    # H1 = first 27 weeks (days 0..188); H2 = remaining weeks (days 189..364)
    entries: list[tuple[float, float, int, str, bool, bool]] = []
    split_week = 27
    for idx, d_obj in enumerate(total_days_seq):
        w = idx // 7
        dow = idx % 7
        if w < split_week:
            u = float(w)
            v = float(dow)
        else:
            u = float(w - split_week)
            v = float(dow + 7 + ave_gap)
        is_recent = bool(days and idx >= len(days) - 7 and d_obj.count > 0)
        is_peak = bool(days and max_count > 0 and d_obj.count >= max(3, int(max_count * 0.72)))
        entries.append((u, v, d_obj.count, d_obj.date, is_recent, is_peak))

    # True balanced isometric camera angle (28 deg)
    ang = math.radians(28.0)
    cos_a, sin_a = math.cos(ang), math.sin(ang)
    step = 20.0
    hw = step * 0.42

    def proj(u: float, v: float, z: float = 0.0) -> tuple[float, float]:
        return (u - v) * cos_a, (u + v) * sin_a - z

    def calc_h(cnt: int) -> tuple[float, float]:
        if cnt <= 0 or max_count <= 0:
            return 4.0, 0.0
        norm = math.sqrt(cnt) / math.sqrt(max_count)
        cap = 26.0 + 118.0 * min(1.0, math.sqrt(max_count) / math.sqrt(18.0))
        return 12.0 + norm * cap, norm

    # Auto-fit bounding box cleanly into right ~70% stage
    min_x = min_y = float("inf")
    max_x = max_y = float("-inf")
    for u, v, cnt, _, _, _ in entries:
        h, _ = calc_h(cnt)
        su, sv = u * step, v * step
        for du in (-hw, hw):
            for dv in (-hw, hw):
                bx, by = proj(su + du, sv + dv, -10.0)
                tx, ty = proj(su + du, sv + dv, h + 10.0)
                min_x, max_x = min(min_x, bx, tx), max(max_x, bx, tx)
                min_y, max_y = min(min_y, by, ty), max(max_y, by, ty)

    zx1, zx2 = 344.0, 1176.0
    zy1, zy2 = 34.0, 562.0
    scale = min((zx2 - zx1) / max(1.0, max_x - min_x), (zy2 - zy1) / max(1.0, max_y - min_y))
    ox = (zx1 + zx2) * 0.5 - (min_x + max_x) * 0.5 * scale
    oy = (zy1 + zy2) * 0.5 - (min_y + max_y) * 0.5 * scale

    def p(u: float, v: float, z: float = 0.0) -> tuple[float, float]:
        x, y = proj(u, v, z)
        return ox + x * scale, oy + y * scale

    city_els: list[str] = []

    # Base districts platform (H1 back, H2 front) + glowing central avenue
    pad = step * 0.60
    max_v = (13.0 + ave_gap) * step
    max_u = (cols_per_district - 1) * step
    plat_top = [p(-pad, -pad, 0), p(max_u + pad, -pad, 0), p(max_u + pad, max_v + pad, 0), p(-pad, max_v + pad, 0)]
    plat_left = [p(-pad, max_v + pad, 0), p(max_u + pad, max_v + pad, 0), p(max_u + pad, max_v + pad, -11), p(-pad, max_v + pad, -11)]
    plat_right = [p(max_u + pad, -pad, 0), p(max_u + pad, max_v + pad, 0), p(max_u + pad, max_v + pad, -11), p(max_u + pad, -pad, -11)]
    city_els.append(f'<polygon points="{_iso_poly(plat_top)}" fill="{t["city_plat_top"]}" stroke="{t["border"]}" stroke-opacity="0.55" stroke-width="1"/>')
    city_els.append(f'<polygon points="{_iso_poly(plat_left)}" fill="{t["city_plat_left"]}"/>')
    city_els.append(f'<polygon points="{_iso_poly(plat_right)}" fill="{t["city_plat_right"]}"/>')

    # Glowing avenue divider between H1 and H2
    av_v1 = (6.0 + 0.56) * step
    av_v2 = (7.0 + ave_gap - 0.56) * step
    ave_mid = (av_v1 + av_v2) * 0.5
    ave_strip = [p(-pad * 0.7, av_v1, 0.5), p(max_u + pad * 0.7, av_v1, 0.5), p(max_u + pad * 0.7, av_v2, 0.5), p(-pad * 0.7, av_v2, 0.5)]
    city_els.append(f'<polygon points="{_iso_poly(ave_strip)}" fill="{t["avenue"]}" fill-opacity="0.10"/>')
    lp1, lp2 = p(-pad * 0.65, ave_mid, 0.7), p(max_u + pad * 0.65, ave_mid, 0.7)
    city_els.append(
        f'<line class="a-pulse" x1="{lp1[0]:.1f}" y1="{lp1[1]:.1f}" x2="{lp2[0]:.1f}" y2="{lp2[1]:.1f}" '
        f'stroke="{t["avenue"]}" stroke-width="1.6" stroke-dasharray="10 10" stroke-opacity="0.65"/>'
    )

    # Painter's algorithm depth sort: back-to-front by (u + v)
    entries.sort(key=lambda e: (e[0] + e[1], e[0], e[1]))
    beacon_els: list[str] = []
    # Split rendered building elements into 6 staggered chronological construction waves (CSS-driven)
    wave_els: list[list[str]] = [[] for _ in range(6)]
    max_uv = max((u + v for u, v, *_ in entries), default=1.0) or 1.0

    for idx, (u, v, cnt, d_str, is_recent, is_peak) in enumerate(entries):
        h, norm = calc_h(cnt)
        su, sv = u * step, v * step
        b_r = p(su + hw, sv - hw, 0)
        b_f = p(su + hw, sv + hw, 0)
        b_l = p(su - hw, sv + hw, 0)
        t_b = p(su - hw, sv - hw, h)
        t_r = p(su + hw, sv - hw, h)
        t_f = p(su + hw, sv + hw, h)
        t_l = p(su - hw, sv + hw, h)
        top_c, left_c, right_c, edge_c = _nexus_building_colors(norm, t)

        b_parts: list[str] = []
        if cnt > 0:
            sh = min(step * 0.42, h * 0.14)
            s_poly = [p(su + hw, sv - hw, 0), p(su + hw + sh, sv - hw + sh * 0.25, 0), p(su + hw + sh, sv + hw + sh * 0.25, 0), p(su + hw, sv + hw, 0)]
            b_parts.append(f'<polygon points="{_iso_poly(s_poly)}" fill="{t["city_shadow"]}" fill-opacity="0.34"/>')

        b_parts.append(f'<polygon points="{_iso_poly([b_l, b_f, t_f, t_l])}" fill="{left_c}"/>')
        b_parts.append(f'<polygon points="{_iso_poly([b_f, b_r, t_r, t_f])}" fill="{right_c}"/>')
        b_parts.append(
            f'<polygon points="{_iso_poly([t_b, t_r, t_f, t_l])}" fill="{top_c}" '
            f'stroke="{edge_c}" stroke-opacity="{"0.42" if cnt > 0 else "0.24"}" stroke-width="0.55" stroke-linejoin="round"/>'
        )
        wave_idx = min(5, int(((u + v) / max_uv) * 5.99)) if cnt > 0 else 0
        wave_els[wave_idx].extend(b_parts)

        # Restrained CSS beacon pulse on peak & most-recent active towers (halts under reduced motion)
        if is_synced and (is_peak or is_recent) and len(beacon_els) < 14:
            cx_t, cy_t = p(su, sv, h)
            bc = t["cyan"] if is_recent else t["violet"]
            delay = (len(beacon_els) % 5) * 0.42
            beacon_els.append(
                f'<circle class="a-beacon" style="animation-delay:{delay:.2f}s" cx="{cx_t:.1f}" cy="{cy_t:.1f}" r="4.2" fill="{bc}" fill-opacity="0.85"/>'
            )

    wave_groups = "".join(
        f'<g class="cw{wi}">{"".join(parts)}</g>' if wi > 0 else f'<g>{"".join(parts)}</g>'
        for wi, parts in enumerate(wave_els)
        if parts
    )

    # Left insights column — BIG bold typography
    total_txt = format_compact(stats["total"])
    if is_synced:
        period_lbl = f"{format_month_year(stats['period_start'])} – {format_month_year(stats['period_end'])}"
        active_val = f"{stats['active_days']:,}"
        rate_val = f"{stats['activity_rate']:.1f}% of days"
        avg_val = f"{stats['avg_per_active']:.1f}"
        busy_val = f"{stats['busiest_day']:,}"
        busy_sub = format_date_short(stats["busiest_date"])
        r30_val = f"{stats['recent_30d']:,}"
        r30_sub = "Last 30 days"
        status_pill = ""
    else:
        period_lbl = "Rolling 365-day window"
        active_val = avg_val = busy_val = r30_val = "—"
        rate_val = busy_sub = r30_sub = "Awaiting sync"
        status_pill = (
            f'<g transform="translate(32, 476)">'
            f'<rect x="0" y="0" width="246" height="34" rx="17" fill="{t["tile"]}" stroke="{t["amber"]}" stroke-width="1.2"/>'
            f'<text x="123" y="22.5" text-anchor="middle" font-family="{FONT_SANS}" font-size="14" font-weight="700" fill="{t["amber"]}">{UNSYNCED_CITY_MARKER}</text>'
            f'</g>'
        )

    insight_cards = [
        (32, 224, "ACTIVE DAYS", active_val, rate_val, t["emerald"]),
        (182, 224, "AVG / ACTIVE", avg_val, "per active day", t["cyan"]),
        (32, 332, "BUSIEST DAY", busy_val, busy_sub, t["violet"]),
        (182, 332, "RECENT 30D", r30_val, r30_sub, t["indigo"]),
    ]
    ins_svg = "".join(
        f'<g transform="translate({ix}, {iy})">'
        f'<rect x="0" y="0" width="138" height="94" rx="16" fill="{t["tile"]}" fill-opacity="0.88" stroke="{t["border"]}" stroke-width="1.2"/>'
        f'<text x="14" y="26" font-family="{FONT_SANS}" font-size="12.5" font-weight="700" fill="{col}" letter-spacing="0.08em">{lbl}</text>'
        f'<text x="14" y="62" font-family="{FONT_SANS}" font-size="34" font-weight="800" fill="{t["text"]}">{esc(val)}</text>'
        f'<text x="14" y="82" font-family="{FONT_SANS}" font-size="12.5" font-weight="500" fill="{t["text_muted"]}">{esc(sub)}</text>'
        f'</g>'
        for ix, iy, lbl, val, sub, col in insight_cards
    )

    body = f"""
    <text x="32" y="50" font-family="{FONT_SANS}" font-size="16" font-weight="800" fill="{t['cyan']}" letter-spacing="0.16em">365-DAY SKYLINE</text>
    <text x="32" y="128" font-family="{FONT_SANS}" font-size="70" font-weight="900" fill="{t['text']}" letter-spacing="-0.03em">{esc(total_txt)}</text>
    <text x="32" y="164" font-family="{FONT_SANS}" font-size="21" font-weight="600" fill="{t['emerald']}">total contributions</text>
    <text x="32" y="194" font-family="{FONT_SANS}" font-size="16" font-weight="500" fill="{t['text_muted']}">{esc(period_lbl)}</text>
    {ins_svg}
    {status_pill}

    <!-- Large compact legend -->
    <g transform="translate(32, 466)">
      <text x="0" y="0" font-family="{FONT_SANS}" font-size="13.5" font-weight="700" fill="{t['text_muted']}" letter-spacing="0.10em">ACTIVITY INTENSITY</text>
      <text x="0" y="31" font-family="{FONT_SANS}" font-size="15.5" font-weight="600" fill="{t['text_sec']}">Less</text>
      <rect x="44" y="14" width="24" height="22" rx="6" fill="{t['city_zero_top']}" stroke="{t['border']}" stroke-width="0.8"/>
      <rect x="74" y="14" width="24" height="22" rx="6" fill="{t['emerald']}"/>
      <rect x="104" y="14" width="24" height="22" rx="6" fill="{t['cyan']}"/>
      <rect x="134" y="14" width="24" height="22" rx="6" fill="{t['indigo']}"/>
      <rect x="164" y="14" width="24" height="22" rx="6" fill="{t['violet']}"/>
      <text x="196" y="31" font-family="{FONT_SANS}" font-size="15.5" font-weight="600" fill="{t['text_sec']}">More</text>
    </g>

    <text x="32" y="548" font-family="{FONT_SANS}" font-size="14" font-weight="500" fill="{t['text_muted']}">H1 back district · H2 front district</text>
    <text x="32" y="570" font-family="{FONT_SANS}" font-size="14" font-weight="500" fill="{t['text_muted']}">Every tower is a real contribution day.</text>

    <!-- Twin-Boulevard 3D Isometric City -->
    <g>
      {''.join(city_els)}
      {wave_groups}
      {''.join(beacon_els)}
    </g>

    <line x1="344" y1="582" x2="1168" y2="582" stroke="{t['divider']}" stroke-width="1"/>
    <text x="756" y="604" text-anchor="middle" font-family="{FONT_SANS}" font-size="14.5" font-weight="500" fill="{t['text_muted']}">Every building represents a day. Higher activity rises taller from emerald through cyan to violet.</text>"""
    return f"{header}{body}\n{footer}"


# ---------------------------------------------------------------------------
# 4. Population — Advanced Statistics (3×3 Grid, Big Numbers & Clear Windows)
# ---------------------------------------------------------------------------


def render_stats_svg(profile: ProfileData, t: dict[str, Any]) -> str:
    W, H = 1200, 388
    is_synced = profile.calendar_synced and profile.calendar_complete
    cal = compute_calendar_stats(profile.contribution_days if is_synced else [])

    header, footer = _card_shell(
        t, W, H, "stats", t["cyan"], t["amber"], rx=24,
        aria=f"GitHub statistics dashboard for {profile.username}",
        title=f"Population — {profile.username}",
    )

    p_sub = f"{format_month_year(cal['period_start'])} – {format_month_year(cal['period_end'])}" if is_synced else UNSYNCED_STATS_MARKER
    c_sub = f"{format_date_short(cal['current_start'])[:6]} – {format_date_short(cal['current_end'])[:6]}" if (is_synced and cal["current_streak"]) else ("No active streak" if is_synced else UNSYNCED_STATS_MARKER)
    l_sub = f"{format_date_short(cal['longest_start'])[:6]} – {format_date_short(cal['longest_end'])[:6]}" if (is_synced and cal["longest_streak"]) else ("365d window" if is_synced else UNSYNCED_STATS_MARKER)

    items = [
        ("commit", "CONTRIBUTIONS", format_compact(cal["total"]), "365D", p_sub, t["emerald"]),
        ("repo", "PUBLIC REPOS", format_compact(profile.public_repos), "PUBLIC", "Owned repositories", t["cyan"]),
        ("star", "STARS EARNED", format_compact(profile.total_stars), "PUBLIC", "Across public repos", t["amber"]),
        ("followers", "FOLLOWERS", format_compact(profile.followers), "CURRENT", "GitHub community", t["indigo"]),
        ("following", "FOLLOWING", format_compact(profile.following), "CURRENT", "Developers followed", t["violet"]),
        ("pr", "PULL REQUESTS", format_compact(profile.pull_requests), "ALL-TIME", "Authored PRs" if profile.pull_requests is not None else UNSYNCED_STATS_MARKER, t["emerald"]),
        ("issue", "ISSUES OPENED", format_compact(profile.issues), "ALL-TIME", "Authored issues" if profile.issues is not None else UNSYNCED_STATS_MARKER, t["coral"]),
        ("streak", "CURRENT STREAK", f"{cal['current_streak']}d" if cal["current_streak"] is not None else "—", "365D", c_sub, t["cyan"]),
        ("trophy", "LONGEST STREAK", f"{cal['longest_streak']}d" if cal["longest_streak"] is not None else "—", "365D", l_sub, t["amber"]),
    ]

    pad_x, pad_y, gap_x, gap_y = 26, 26, 16, 16
    cols, rows = 3, 3
    tw = (W - pad_x * 2 - gap_x * (cols - 1)) / cols
    th = (H - pad_y * 2 - gap_y * (rows - 1)) / rows

    tiles: list[str] = []
    for i, (ik, lbl, val, badge, sub, col) in enumerate(items):
        cx = pad_x + (i % cols) * (tw + gap_x)
        cy = pad_y + (i // cols) * (th + gap_y)
        bw = max(62.0, approx_text_width(badge, 12, bold=True) + 20)
        vs = fit_font_size(val, tw - 110, 44, 28, bold=True)
        tiles.append(
            f'<g transform="translate({cx:.1f}, {cy:.1f})">'
            f'<rect x="0" y="0" width="{tw:.1f}" height="{th:.1f}" rx="18" fill="{t["tile"]}" fill-opacity="0.90" stroke="{t["border"]}" stroke-width="1.2"/>'
            f'<rect x="0" y="18" width="4.5" height="{th - 36:.1f}" rx="2.2" fill="{col}"/>'
            f'<rect x="18" y="18" width="46" height="46" rx="13" fill="{col}" fill-opacity="0.14" stroke="{col}" stroke-opacity="0.34" stroke-width="1.2"/>'
            f'<g transform="translate(27, 27)">{ui_icon(ik, col, 28)}</g>'
            f'<text x="78" y="34" font-family="{FONT_SANS}" font-size="14.5" font-weight="800" fill="{t["text_sec"]}" letter-spacing="0.08em">{esc(lbl)}</text>'
            f'<rect x="{tw - bw - 16:.1f}" y="16" width="{bw:.1f}" height="24" rx="12" fill="{col}" fill-opacity="0.14" stroke="{col}" stroke-opacity="0.35" stroke-width="1"/>'
            f'<text x="{tw - bw / 2 - 16:.1f}" y="32.5" text-anchor="middle" font-family="{FONT_SANS}" font-size="11.5" font-weight="800" fill="{col}" letter-spacing="0.06em">{esc(badge)}</text>'
            f'<text x="78" y="76" font-family="{FONT_SANS}" font-size="{vs}" font-weight="900" fill="{t["text"]}" letter-spacing="-0.02em">{esc(val)}</text>'
            f'<text x="18" y="{th - 11:.1f}" font-family="{FONT_SANS}" font-size="14" font-weight="500" fill="{t["text_muted"]}">{esc(sub)}</text>'
            f'</g>'
        )

    return f"{header}{''.join(tiles)}\n{footer}"


# ---------------------------------------------------------------------------
# 5. Language Reactor (Radial Ring + Authentic Icons + Exact Distribution)
# ---------------------------------------------------------------------------


def render_reactor_svg(profile: ProfileData, t: dict[str, Any]) -> str:
    W, H = 1200, 396
    header, footer = _card_shell(
        t, W, H, "reactor", t["cyan"], t["indigo"], rx=24,
        aria="Language Reactor — repository code byte distribution across owned non-fork repositories",
        title="Language Reactor — Repository Code Distribution",
    )

    total_bytes = sum(profile.language_bytes.values())
    ranked = sorted(profile.language_bytes.items(), key=lambda kv: kv[1], reverse=True)
    # Keep top 6 + group remainder into "Other" if > 7
    shown = ranked[:7] if len(ranked) <= 7 else ranked[:6] + [("Other", sum(v for _, v in ranked[6:]))]

    cx, cy, r = 200.0, 192.0, 118.0
    circ = 2.0 * math.pi * r
    ring_segs: list[str] = []
    offset_pct = 0.0

    if total_bytes > 0:
        for lang, b_count in shown:
            frac = b_count / total_bytes
            seg_len = max(2.5, frac * circ)
            col = TECH_COLORS.get(lang, t["slate"])
            ring_segs.append(
                f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{col}" stroke-width="28" '
                f'stroke-dasharray="{seg_len:.2f} {circ:.2f}" stroke-dashoffset="{-offset_pct * circ:.2f}" '
                f'transform="rotate(-90 {cx} {cy})"/>'
            )
            offset_pct += frac
    else:
        ring_segs.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{t["border"]}" stroke-width="24"/>')

    # Ranked horizontal bars with brand icons
    rows_svg: list[str] = []
    bar_x = 420.0
    bar_max_w = 390.0
    row_h = 40.0
    start_y = 66.0
    for idx, (lang, b_count) in enumerate(shown):
        ry = start_y + idx * row_h
        frac = (b_count / total_bytes) if total_bytes > 0 else 0.0
        pct = frac * 100.0
        pct_str = f"{pct:.1f}%" if pct >= 0.1 else "<0.1%"
        col = TECH_COLORS.get(lang, t["slate"])
        bw = max(6.0, frac * bar_max_w)
        rows_svg.append(
            f'<g transform="translate({bar_x}, {ry})">'
            f'<g transform="translate(0, 2)">{tech_icon(lang, 26)}</g>'
            f'<text x="38" y="21" font-family="{FONT_SANS}" font-size="18" font-weight="700" fill="{t["text"]}">{esc(lang)}</text>'
            f'<rect x="164" y="7" width="{bar_max_w:.0f}" height="15" rx="7.5" fill="{t["tile_hi"]}" stroke="{t["border_soft"]}" stroke-width="0.8"/>'
            f'<rect x="164" y="7" width="{bw:.1f}" height="15" rx="7.5" fill="{col}"/>'
            f'<text x="642" y="21" text-anchor="end" font-family="{FONT_MONO}" font-size="17" font-weight="800" fill="{col}">{esc(pct_str)}</text>'
            f'</g>'
        )
        # Right byte label (clean 84px gutter after percentage!)
        rows_svg.append(
            f'<text x="1164" y="{ry + 21}" text-anchor="end" font-family="{FONT_MONO}" font-size="15" font-weight="600" fill="{t["text_muted"]}">{esc(format_bytes(b_count))}</text>'
        )

    lang_count_txt = f"{len(ranked)}" if ranked else "0"
    size_txt = format_bytes(total_bytes) if total_bytes > 0 else "—"
    unavail_note = (
        f"; {profile.language_unavailable_count} unavailable"
        if profile.language_unavailable_count > 0
        else ""
    )
    note = (
        f"Code distribution across {profile.language_repo_count} owned non-fork repos{unavail_note} "
        "(excludes forks, profile repo & config files). Not skill proficiency."
    )

    body = f"""
    <circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{t['tile_hi']}" stroke-width="28"/>
    {''.join(ring_segs)}
    <circle class="a-pulse" cx="{cx}" cy="{cy}" r="{r - 28}" fill="none" stroke="{t['cyan']}" stroke-opacity="0.32" stroke-width="1.5" stroke-dasharray="8 8"/>
    <circle cx="{cx}" cy="{cy}" r="{r - 36}" fill="{t['tile']}" stroke="{t['border']}" stroke-width="1.2"/>
    <text x="{cx}" y="{cy - 4}" text-anchor="middle" font-family="{FONT_SANS}" font-size="48" font-weight="900" fill="{t['text']}">{esc(lang_count_txt)}</text>
    <text x="{cx}" y="{cy + 22}" text-anchor="middle" font-family="{FONT_SANS}" font-size="14" font-weight="800" fill="{t['cyan']}" letter-spacing="0.14em">LANGUAGES</text>
    <text x="{cx}" y="{cy + 44}" text-anchor="middle" font-family="{FONT_MONO}" font-size="14" font-weight="600" fill="{t['text_muted']}">{esc(size_txt)}</text>

    <text x="{bar_x}" y="44" font-family="{FONT_SANS}" font-size="20" font-weight="800" fill="{t['indigo']}" letter-spacing="0.08em">REPOSITORY CODE DISTRIBUTION</text>
    {''.join(rows_svg)}

    <line x1="36" y1="354" x2="{W - 36}" y2="354" stroke="{t['divider']}" stroke-width="1"/>
    <text x="{W / 2}" y="378" text-anchor="middle" font-family="{FONT_SANS}" font-size="14" font-weight="500" fill="{t['text_muted']}">{esc(note)}</text>"""
    return f"{header}{body}\n{footer}"


# ---------------------------------------------------------------------------
# 6. Developer Activity Pulse (Last 12 Weeks + Factual Trend Insights)
# ---------------------------------------------------------------------------


def render_pulse_svg(profile: ProfileData, t: dict[str, Any]) -> str:
    W, H = 1200, 324
    is_synced = profile.calendar_synced and profile.calendar_complete
    cal = compute_calendar_stats(profile.contribution_days if is_synced else [])

    header, footer = _card_shell(
        t, W, H, "pulse", t["indigo"], t["emerald"], rx=24,
        aria="Developer Activity Pulse — last 12 weeks of contribution totals and factual activity insights",
        title="Developer Activity Pulse",
    )

    weeks = cal["last_12_weeks"] or [(f"W{i + 1}", 0) for i in range(12)]
    max_w = max((c for _, c in weeks), default=0)
    bar_area_x, bar_area_y, bar_area_w, bar_area_h = 44.0, 74.0, 736.0, 186.0
    slot_w = bar_area_w / max(1, len(weeks))
    bw = slot_w * 0.62

    bars_svg: list[str] = [
        f'<line x1="{bar_area_x}" y1="{bar_area_y + bar_area_h}" x2="{bar_area_x + bar_area_w}" y2="{bar_area_y + bar_area_h}" stroke="{t["divider"]}" stroke-width="1.4"/>',
        f'<line x1="{bar_area_x}" y1="{bar_area_y + bar_area_h * 0.5}" x2="{bar_area_x + bar_area_w}" y2="{bar_area_y + bar_area_h * 0.5}" stroke="{t["divider"]}" stroke-opacity="0.45" stroke-dasharray="6 6" stroke-width="1"/>',
    ]
    for i, (lbl, cnt) in enumerate(weeks):
        bx = bar_area_x + i * slot_w + (slot_w - bw) * 0.5
        bh = max(6.0, (cnt / max_w) * (bar_area_h - 24)) if (max_w > 0 and cnt > 0) else 5.0
        by = bar_area_y + bar_area_h - bh
        norm = (cnt / max_w) if max_w > 0 else 0.0
        col = t["tile_hi"] if cnt <= 0 else (t["violet"] if norm > 0.72 else (t["cyan"] if norm > 0.36 else t["emerald"]))
        bars_svg.append(
            f'<g class="bw" style="animation-delay:{i * 0.05:.2f}s">'
            f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="7" fill="{col}"/>'
            f'<text x="{bx + bw / 2:.1f}" y="{by - 8:.1f}" text-anchor="middle" font-family="{FONT_MONO}" font-size="14" font-weight="700" fill="{t["text_sec"] if cnt > 0 else t["text_muted"]}">{cnt if is_synced else "—"}</text>'
            f'<text x="{bx + bw / 2:.1f}" y="{bar_area_y + bar_area_h + 24:.1f}" text-anchor="middle" font-family="{FONT_SANS}" font-size="12.5" font-weight="600" fill="{t["text_muted"]}">{esc(lbl)}</text>'
            f'</g>'
        )

    # Right 3 factual insight cards
    if is_synced:
        diff = cal["recent_4w"] - cal["prior_4w"]
        sign = "+" if diff > 0 else ""
        trend_val = f"{cal['recent_4w']} ({sign}{diff})"
        trend_sub = f"vs {cal['prior_4w']} in prior 4w"
        wd_val = cal["top_weekday"]
        wd_sub = f"{cal['top_weekday_total']} total commits/events"
        pk_val = f"{cal['peak_week_total']}"
        pk_sub = f"Week of {cal['peak_week_label']}"
    else:
        trend_val = wd_val = pk_val = "—"
        trend_sub = wd_sub = pk_sub = "Awaiting sync"

    panels = [
        ("MOST ACTIVE WEEKDAY", wd_val, wd_sub, t["emerald"]),
        ("PEAK WEEK (12W)", pk_val, pk_sub, t["violet"]),
        ("LAST 4W VS PRIOR 4W", trend_val, trend_sub, t["cyan"]),
    ]
    panel_svg = "".join(
        f'<g transform="translate(814, {32 + i * 88})">'
        f'<rect x="0" y="0" width="354" height="76" rx="16" fill="{t["tile"]}" stroke="{t["border"]}" stroke-width="1.2"/>'
        f'<rect x="0" y="16" width="4" height="44" rx="2" fill="{col}"/>'
        f'<text x="18" y="25" font-family="{FONT_SANS}" font-size="12.5" font-weight="800" fill="{col}" letter-spacing="0.10em">{lbl}</text>'
        f'<text x="18" y="57" font-family="{FONT_SANS}" font-size="28" font-weight="900" fill="{t["text"]}">{esc(val)}</text>'
        f'<text x="338" y="57" text-anchor="end" font-family="{FONT_SANS}" font-size="13.5" font-weight="500" fill="{t["text_muted"]}">{esc(sub)}</text>'
        f'</g>'
        for i, (lbl, val, sub, col) in enumerate(panels)
    )

    body = f"""
    <text x="44" y="46" font-family="{FONT_SANS}" font-size="20" font-weight="800" fill="{t['indigo']}" letter-spacing="0.08em">LAST 12 WEEKS ACTIVITY</text>
    <text x="780" y="46" text-anchor="end" font-family="{FONT_SANS}" font-size="14.5" font-weight="600" fill="{t['text_muted']}">Rolling 7-day totals</text>
    {''.join(bars_svg)}
    {panel_svg}"""
    return f"{header}{body}\n{footer}"


# ---------------------------------------------------------------------------
# 7. Open Source Mission Log (External PRs with Honest Status Badges)
# ---------------------------------------------------------------------------


def render_missions_svg(profile: ProfileData, t: dict[str, Any]) -> str:
    W = 1200
    ext_prs = [p for p in profile.recent_prs if p.is_external][:5]
    shown = ext_prs if ext_prs else profile.recent_prs[:4]

    open_cnt = sum(1 for p in ext_prs if p.status == "OPEN")
    merged_cnt = sum(1 for p in ext_prs if p.status == "MERGED")
    ext_repo_cnt = len({p.repo_full_name for p in ext_prs})

    row_h = 74
    top_pad = 92
    empty_h = 110
    H = top_pad + (len(shown) * row_h if shown else empty_h) + 56

    header, footer = _card_shell(
        t, W, H, "missions", t["violet"], t["emerald"], rx=24,
        aria="Open Source Mission Log — recent verified public pull requests",
        title="Open Source Mission Log",
    )

    status_colors = {
        "OPEN": t["emerald"],
        "MERGED": t["violet"],
        "CLOSED": t["coral"],
        "DRAFT": t["slate"],
    }

    chips = [
        (736, "OPEN", str(open_cnt) if profile.prs_synced else "—", t["emerald"]),
        (868, "MERGED", str(merged_cnt) if profile.prs_synced else "—", t["violet"]),
        (1022, "EXT REPOS", str(ext_repo_cnt) if profile.prs_synced else "—", t["cyan"]),
    ]
    chip_svg = "".join(
        f'<g transform="translate({cx}, 24)">'
        f'<rect x="0" y="0" width="{"122" if lbl != "EXT REPOS" else "146"}" height="42" rx="14" fill="{t["tile"]}" stroke="{col}" stroke-opacity="0.48" stroke-width="1.2"/>'
        f'<text x="16" y="27" font-family="{FONT_SANS}" font-size="22" font-weight="900" fill="{col}">{esc(val)}</text>'
        f'<text x="{"106" if lbl != "EXT REPOS" else "132"}" y="26" text-anchor="end" font-family="{FONT_SANS}" font-size="12" font-weight="800" fill="{t["text_muted"]}" letter-spacing="0.06em">{lbl}</text>'
        f'</g>'
        for cx, lbl, val, col in chips
    )

    rows_svg: list[str] = []
    if not shown:
        msg = UNSYNCED_MISSION_MARKER if not profile.prs_synced else "No recent public external pull requests found."
        rows_svg.append(
            f'<rect x="32" y="{top_pad}" width="{W - 64}" height="82" rx="16" fill="{t["tile"]}" stroke="{t["border"]}" stroke-width="1.2"/>'
            f'<text x="{W / 2}" y="{top_pad + 48}" text-anchor="middle" font-family="{FONT_SANS}" font-size="20" font-weight="600" fill="{t["text_muted"]}">{esc(msg)}</text>'
        )
    else:
        for i, pr in enumerate(shown):
            ry = top_pad + i * row_h
            col = status_colors.get(pr.status, t["slate"])
            repo_txt = truncate_text(pr.repo_full_name, 520, 19, bold=True)
            title_txt = truncate_text(pr.title, 860, 18.5)
            d_txt = format_date_short(pr.created_at)
            # Timeline rail
            rail = ""
            if i < len(shown) - 1:
                rail = f'<line x1="56" y1="{ry + 44}" x2="56" y2="{ry + row_h + 18}" stroke="{t["divider"]}" stroke-width="2"/>'
            rows_svg.append(
                f'{rail}'
                f'<rect x="86" y="{ry}" width="{W - 118}" height="62" rx="15" fill="{t["tile"]}" stroke="{t["border"]}" stroke-width="1.1"/>'
                f'<circle class="a-pulse" cx="56" cy="{ry + 31}" r="8" fill="{col}" fill-opacity="0.28"/>'
                f'<circle cx="56" cy="{ry + 31}" r="4.5" fill="{col}"/>'
                f'<text x="106" y="{ry + 25}" font-family="{FONT_MONO}" font-size="16" font-weight="700" fill="{col}">{esc(repo_txt)} #{pr.number}</text>'
                f'<text x="106" y="{ry + 49}" font-family="{FONT_SANS}" font-size="17.5" font-weight="600" fill="{t["text"]}">{esc(title_txt)}</text>'
                f'<rect x="{W - 236}" y="{ry + 18}" width="84" height="26" rx="13" fill="{col}" fill-opacity="0.16" stroke="{col}" stroke-opacity="0.5" stroke-width="1"/>'
                f'<text x="{W - 194}" y="{ry + 35.5}" text-anchor="middle" font-family="{FONT_SANS}" font-size="12" font-weight="800" fill="{col}" letter-spacing="0.06em">{pr.status}</text>'
                f'<text x="{W - 50}" y="{ry + 36}" text-anchor="end" font-family="{FONT_MONO}" font-size="13.5" font-weight="600" fill="{t["text_muted"]}">{esc(d_txt)}</text>'
            )

    body = f"""
    <g transform="translate(32, 30)">{ui_icon("pr", t["violet"], 28)}</g>
    <text x="72" y="52" font-family="{FONT_SANS}" font-size="22" font-weight="800" fill="{t['text']}" letter-spacing="0.06em">EXTERNAL CONTRIBUTIONS</text>
    {chip_svg}
    {''.join(rows_svg)}
    <text x="{W / 2}" y="{H - 22}" text-anchor="middle" font-family="{FONT_SANS}" font-size="14" font-weight="500" fill="{t['text_muted']}">Public authored pull requests from GitHub (latest API window; private repositories excluded). Links below are clickable.</text>"""
    return f"{header}{body}\n{footer}"


# ---------------------------------------------------------------------------
# 8. Landmarks — Premium Project Cards (Coordinated Accents + Tech Icons)
# ---------------------------------------------------------------------------


def render_project_card_svg(repo: RepoInfo, t: dict[str, Any]) -> str:
    W, H = 588, 286
    accent = t.get(repo.accent_key, t["cyan"])
    accent2 = t["indigo"] if repo.accent_key != "indigo" else t["emerald"]

    header, footer = _card_shell(
        t, W, H, f"proj_{repo.name}", accent, accent2, rx=22,
        aria=f"{repo.display_name} — {repo.description}",
        title=f"{repo.display_name} — Featured Repository",
    )

    title_size = fit_font_size(repo.display_name, 360, 30, 22, bold=True)
    desc_lines = wrap_lines(repo.description, max_chars=48, max_lines=3)
    desc_svg = "\n    ".join(
        f'<text x="28" y="{114 + i * 26}" font-family="{FONT_SANS}" font-size="19" font-weight="500" fill="{t["text_sec"]}">{esc(line)}</text>'
        for i, line in enumerate(desc_lines)
    )

    demo_badge = ""
    if repo.homepage:
        demo_badge = (
            f'<g transform="translate({W - 108}, 28)">'
            f'<rect x="0" y="0" width="80" height="30" rx="15" fill="{accent}" fill-opacity="0.16" stroke="{accent}" stroke-opacity="0.55" stroke-width="1.2"/>'
            f'<text x="40" y="20" text-anchor="middle" font-family="{FONT_SANS}" font-size="13" font-weight="800" fill="{accent}" letter-spacing="0.06em">DEMO</text>'
            f'</g>'
        )

    # Tech pills with recognizable brand icons
    px = 28.0
    py = 186
    tech_pills: list[str] = []
    for tag in repo.languages[:4]:
        tw = max(78.0, approx_text_width(tag, 14.5, bold=True) + 46)
        if px + tw > W - 24:
            break
        tc = TECH_COLORS.get(tag, accent)
        tech_pills.append(
            f'<g transform="translate({px:.1f}, {py})">'
            f'<rect x="0" y="0" width="{tw:.1f}" height="32" rx="16" fill="{t["tile"]}" stroke="{tc}" stroke-opacity="0.45" stroke-width="1.1"/>'
            f'<g transform="translate(8, 6)">{tech_icon(tag, 20)}</g>'
            f'<text x="34" y="21" font-family="{FONT_SANS}" font-size="14.5" font-weight="700" fill="{t["text"]}">{esc(tag)}</text>'
            f'</g>'
        )
        px += tw + 9

    lang_c = TECH_COLORS.get(repo.primary_language, accent)
    upd = format_month_year(repo.updated_at) if repo.updated_at else ""
    body = f"""
    <rect x="28" y="24" width="48" height="48" rx="14" fill="{accent}" fill-opacity="0.16" stroke="{accent}" stroke-opacity="0.44" stroke-width="1.4"/>
    <g transform="translate(38, 34)">{ui_icon(repo.icon_kind, accent, 28)}</g>
    <text x="90" y="57" font-family="{FONT_SANS}" font-size="{title_size}" font-weight="900" fill="{t['text']}" letter-spacing="-0.015em">{esc(repo.display_name)}</text>
    {demo_badge}

    {desc_svg}
    {''.join(tech_pills)}

    <line x1="28" y1="232" x2="{W - 28}" y2="232" stroke="{t['divider']}" stroke-width="1.2"/>
    <circle cx="35" cy="259" r="5.5" fill="{lang_c}"/>
    <text x="49" y="264.5" font-family="{FONT_SANS}" font-size="15.5" font-weight="700" fill="{t['text']}">{esc(repo.primary_language)}</text>

    <g transform="translate(174, 249)">{ui_icon("star", t["amber"], 19)}</g>
    <text x="199" y="264.5" font-family="{FONT_MONO}" font-size="15.5" font-weight="700" fill="{t['text_sec']}">{format_compact(repo.stars)}</text>

    <g transform="translate(248, 249)">{ui_icon("fork", t["cyan"], 19)}</g>
    <text x="273" y="264.5" font-family="{FONT_MONO}" font-size="15.5" font-weight="700" fill="{t['text_sec']}">{format_compact(repo.forks)}</text>

    <text x="{W - 28}" y="264.5" text-anchor="end" font-family="{FONT_SANS}" font-size="14.5" font-weight="700" fill="{accent}">{esc(f'Updated {upd}' if upd else 'View Repo →')}</text>"""
    return f"{header}{body}\n{footer}"


# ---------------------------------------------------------------------------
# 9. Automatic Milestone Collection (Strictly Verified Thresholds)
# ---------------------------------------------------------------------------


def render_milestones_svg(profile: ProfileData, t: dict[str, Any]) -> str:
    W, H = 1200, 224
    earned = compute_milestones(profile)

    header, footer = _card_shell(
        t, W, H, "milestones", t["amber"], t["violet"], rx=24,
        aria="Automatic profile milestones derived from verified GitHub activity",
        title="Profile Milestones",
    )

    if not earned:
        body = (
            f'<text x="{W / 2}" y="114" text-anchor="middle" font-family="{FONT_SANS}" font-size="20" font-weight="600" fill="{t["text_muted"]}">'
            'Milestones unlock automatically as verified GitHub thresholds are reached.</text>'
        )
        return f"{header}{body}\n{footer}"

    cols = len(earned)
    gap = 16
    pad_x = 28
    tw = (W - pad_x * 2 - gap * (cols - 1)) / cols
    cards: list[str] = []
    for i, m in enumerate(earned):
        mx = pad_x + i * (tw + gap)
        col = t.get(m["accent"], t["amber"])
        hx = tw / 2
        hy = 52
        # Custom metallic hexagon emblem
        hex_pts = f"{hx},{hy - 30} {hx + 26},{hy - 15} {hx + 26},{hy + 15} {hx},{hy + 30} {hx - 26},{hy + 15} {hx - 26},{hy - 15}"
        title_sz = fit_font_size(m["title"], tw - 18, 16.5, 13.5, bold=True)
        cards.append(
            f'<g transform="translate({mx:.1f}, 24)">'
            f'<rect x="0" y="0" width="{tw:.1f}" height="150" rx="18" fill="{t["tile"]}" stroke="{col}" stroke-opacity="0.46" stroke-width="1.3"/>'
            f'<polygon class="a-glow" style="animation-delay:{i * 0.45:.2f}s" points="{hex_pts}" fill="{col}" fill-opacity="0.16" stroke="{col}" stroke-width="1.8" stroke-linejoin="round"/>'
            f'<g transform="translate({hx - 14:.1f}, {hy - 14:.1f})">{ui_icon(m["icon"], col, 28)}</g>'
            f'<text x="{hx:.1f}" y="109" text-anchor="middle" font-family="{FONT_SANS}" font-size="{title_sz}" font-weight="800" fill="{t["text"]}">{esc(m["title"])}</text>'
            f'<text x="{hx:.1f}" y="131" text-anchor="middle" font-family="{FONT_SANS}" font-size="13.5" font-weight="600" fill="{t["text_muted"]}">{esc(m["detail"])}</text>'
            f'</g>'
        )

    body = f"""
    {''.join(cards)}
    <text x="{W / 2}" y="202" text-anchor="middle" font-family="{FONT_SANS}" font-size="13.5" font-weight="500" fill="{t['text_muted']}">Self-generated profile milestones derived from verified GitHub data — not official GitHub achievements.</text>"""
    return f"{header}{body}\n{footer}"


# ---------------------------------------------------------------------------
# 10. Visit — Social Buttons (Large Icons, Bold Type, Platform Accents)
# ---------------------------------------------------------------------------


def render_social_button_svg(kind: str, label: str, sublabel: str, t: dict[str, Any]) -> str:
    W, H = 286, 80
    accent_map = {
        "github": t["cyan"],
        "linkedin": "#0EA5E9" if t["name"] == "light" else "#38BDF8",
        "portfolio": t["emerald"],
        "email": t["coral"],
    }
    accent = accent_map.get(kind, t["cyan"])
    sub_txt = truncate_text(sublabel, 198, 15.0)
    bg_id = stable_id(f"socBg_{t['name']}", kind)

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-label="{esc(label)} — {esc(sublabel)}">
  <title>{esc(label)}: {esc(sublabel)}</title>
  <defs>
    <linearGradient id="{bg_id}" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="{t['surface_alt']}"/>
      <stop offset="100%" stop-color="{t['tile']}"/>
    </linearGradient>
  </defs>
  <rect x="1.5" y="1.5" width="{W - 3}" height="{H - 3}" rx="18" fill="url(#{bg_id})" stroke="{accent}" stroke-opacity="0.58" stroke-width="1.6"/>
  <rect x="14" y="14" width="52" height="52" rx="14" fill="{accent}" fill-opacity="0.16" stroke="{accent}" stroke-opacity="0.40" stroke-width="1.2"/>
  <g class="a-glow" transform="translate(24, 24)">{ui_icon(kind, accent, 32)}</g>
  <text x="80" y="36" font-family="{FONT_SANS}" font-size="22" font-weight="800" fill="{t['text']}">{esc(label)}</text>
  <text x="80" y="59" font-family="{FONT_SANS}" font-size="15" font-weight="600" fill="{t['text_muted']}">{esc(sub_txt)}</text>
</svg>
"""


# ---------------------------------------------------------------------------
# Dual-Theme Generation with Full Overwrite Protection
# ---------------------------------------------------------------------------


def generate_all(
    profile: ProfileData,
    out_dir: Path,
    config: dict[str, Any],
    *,
    allow_overwrite_unsynced: bool = False,
) -> tuple[list[Path], list[Path]]:
    written: list[Path] = []
    preserved: list[Path] = []

    for mode, t in THEMES.items():
        mdir = out_dir / mode
        mdir.mkdir(parents=True, exist_ok=True)

        # 1. Hero (preserve existing embedded avatar on transient failure)
        hp = mdir / "hero.svg"
        h_profile = profile
        if not profile.avatar_data_uri:
            existing_av = _extract_existing_avatar(hp)
            if existing_av:
                emit_warning(f"Preserving embedded avatar in {mode}/hero.svg.")
                h_profile = ProfileData(**{**profile.__dict__, "avatar_data_uri": existing_av})
        atomic_write_svg(hp, render_hero_svg(h_profile, t))
        written.append(hp)

        # 2. About Me & Tech Arsenal
        ap = mdir / "about.svg"
        atomic_write_svg(ap, render_about_svg(config, t))
        written.append(ap)

        # 3. Living Contribution City
        cp = mdir / "city.svg"
        city_valid_new = profile.calendar_synced and profile.calendar_complete
        if _existing_file_is_synced(cp, UNSYNCED_CITY_MARKER) and not city_valid_new and not allow_overwrite_unsynced:
            emit_warning(f"Preserving valid {mode}/city.svg (calendar missing or incomplete).")
            preserved.append(cp)
        else:
            atomic_write_svg(cp, render_city_svg(profile, t))
            written.append(cp)

        # 4. Population Stats
        sp = mdir / "stats.svg"
        stats_valid_new = city_valid_new and profile.pull_requests is not None and profile.issues is not None
        if _existing_file_is_synced(sp, UNSYNCED_STATS_MARKER) and not stats_valid_new and not allow_overwrite_unsynced:
            emit_warning(f"Preserving valid {mode}/stats.svg (partial stats response).")
            preserved.append(sp)
        else:
            atomic_write_svg(sp, render_stats_svg(profile, t))
            written.append(sp)

        # 5. Language Reactor (preserve if language_bytes empty and existing exists)
        rp = mdir / "reactor.svg"
        if not profile.language_bytes and rp.exists() and not allow_overwrite_unsynced:
            emit_warning(f"Preserving valid {mode}/reactor.svg (no language breakdown returned).")
            preserved.append(rp)
        else:
            atomic_write_svg(rp, render_reactor_svg(profile, t))
            written.append(rp)

        # 6. Developer Activity Pulse
        pp = mdir / "pulse.svg"
        if _existing_file_is_synced(pp, "Awaiting sync") and not city_valid_new and not allow_overwrite_unsynced:
            emit_warning(f"Preserving valid {mode}/pulse.svg (calendar missing or incomplete).")
            preserved.append(pp)
        else:
            atomic_write_svg(pp, render_pulse_svg(profile, t))
            written.append(pp)

        # 7. Open Source Mission Log
        mp = mdir / "missions.svg"
        if _existing_file_is_synced(mp, UNSYNCED_MISSION_MARKER) and not profile.prs_synced and not allow_overwrite_unsynced:
            emit_warning(f"Preserving valid {mode}/missions.svg (PR feed unavailable).")
            preserved.append(mp)
        else:
            atomic_write_svg(mp, render_missions_svg(profile, t))
            written.append(mp)

        # 8. Milestones
        mlp = mdir / "milestones.svg"
        atomic_write_svg(mlp, render_milestones_svg(profile, t))
        written.append(mlp)

        # 9. Featured Projects
        for repo in profile.featured_repos:
            prp = mdir / slug_filename(repo.name)
            if not repo.has_language_breakdown and prp.exists() and profile.data_source == "rest":
                emit_warning(f"Preserving existing {mode}/{prp.name} (REST languages unavailable).")
                preserved.append(prp)
                continue
            atomic_write_svg(prp, render_project_card_svg(repo, t))
            written.append(prp)

        # 10. Social Buttons
        social_meta = [
            ("github", "GitHub", f"@{profile.username}"),
            ("linkedin", "LinkedIn", profile.social_links.get("linkedin", "").split("/in/")[-1].strip("/") or "LinkedIn"),
            ("portfolio", "Portfolio", profile.social_links.get("portfolio", "").replace("https://", "").replace("http://", "").rstrip("/")),
            ("email", "Email", profile.social_links.get("email", "")),
        ]
        for kind, lbl, sub in social_meta:
            if kind in profile.social_links and profile.social_links[kind]:
                sbp = mdir / f"social-{kind}.svg"
                atomic_write_svg(sbp, render_social_button_svg(kind, lbl, sub, t))
                written.append(sbp)

    return written, preserved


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


def _replace_marker_block(text: str, marker: str, new_body: str) -> str:
    start_tag = f"<!-- AUTO:{marker}:START -->"
    end_tag = f"<!-- AUTO:{marker}:END -->"
    pattern = re.compile(rf"{re.escape(start_tag)}.*?{re.escape(end_tag)}", re.DOTALL)
    replacement = f"{start_tag}\n{new_body}\n{end_tag}"
    if not pattern.search(text):
        return text
    return pattern.sub(lambda _: replacement, text, count=1)


def build_missions_markdown(profile: ProfileData) -> str:
    ext_prs = [p for p in profile.recent_prs if p.is_external][:10]
    shown = ext_prs if ext_prs else profile.recent_prs[:5]
    if not shown:
        return (
            "<details>\n<summary><strong>View clickable pull request links</strong></summary>\n\n"
            "_No recent public external pull requests found in the latest GitHub API window._\n\n"
            "</details>"
        )
    lines = ["<details>", "<summary><strong>View clickable pull request links</strong></summary>", ""]
    for pr in shown:
        d_txt = format_date_short(pr.created_at)
        title = pr.title.replace("[", "\\[").replace("]", "\\]")
        lines.append(
            f"- **{pr.status}** — [{pr.repo_full_name}#{pr.number}]({pr.url}): {title} *({d_txt})*"
        )
    lines.extend(["", "</details>"])
    return "\n".join(lines)


def build_projects_markdown(profile: ProfileData, asset_prefix: str = "./assets") -> str:
    repos = profile.featured_repos[:4]
    blocks: list[str] = []
    for i in range(0, len(repos), 2):
        row = repos[i : i + 2]
        anchors: list[str] = []
        links: list[str] = []
        width = "49.2%" if len(row) == 2 else "49.2%"
        for r in row:
            fn = slug_filename(r.name)
            alt = esc(f"{r.display_name} — {r.description}")
            anchors.append(
                f'<a href="{esc(r.url)}"><picture>'
                f'<source media="(prefers-color-scheme: dark)" srcset="{asset_prefix}/dark/{fn}" />'
                f'<source media="(prefers-color-scheme: light)" srcset="{asset_prefix}/light/{fn}" />'
                f'<img src="{asset_prefix}/dark/{fn}" alt="{alt}" width="{width}" />'
                f'</picture></a>'
            )
            if r.homepage:
                links.append(
                    f'<strong>{esc(r.display_name)}:</strong> <a href="{esc(r.url)}">Source</a> &amp; <a href="{esc(r.homepage)}">Demo</a>'
                )
            else:
                links.append(f'<strong>{esc(r.display_name)}:</strong> <a href="{esc(r.url)}">Source</a>')
        blocks.append(f'<p align="center">{"&#32;".join(anchors)}</p>')
        blocks.append(f'<p align="center"><sub>{" &nbsp;·&nbsp; ".join(links)}</sub></p>')
    return "\n\n".join(blocks)


def build_socials_markdown(profile: ProfileData, asset_prefix: str = "./assets") -> str:
    items = [
        ("github", "GitHub", f"@{profile.username}", profile.social_links.get("github", "")),
        ("linkedin", "LinkedIn", profile.social_links.get("linkedin", "").split("/in/")[-1].strip("/") or "LinkedIn", profile.social_links.get("linkedin", "")),
        ("portfolio", "Portfolio", profile.social_links.get("portfolio", "").replace("https://", "").replace("http://", "").rstrip("/"), profile.social_links.get("portfolio", "")),
        ("email", "Email", profile.social_links.get("email", ""), f"mailto:{profile.social_links.get('email', '')}" if profile.social_links.get("email") else ""),
    ]
    active = [(k, lbl, sub, href) for k, lbl, sub, href in items if href and k in profile.social_links]
    if not active:
        return ""
    pct = f"{min(24.0, round(96.0 / len(active), 1))}%"
    anchors = [
        f'<a href="{esc(href)}"><picture>'
        f'<source media="(prefers-color-scheme: dark)" srcset="{asset_prefix}/dark/social-{k}.svg" />'
        f'<source media="(prefers-color-scheme: light)" srcset="{asset_prefix}/light/social-{k}.svg" />'
        f'<img src="{asset_prefix}/dark/social-{k}.svg" alt="{esc(lbl)} — {esc(sub)}" width="{pct}" />'
        f'</picture></a>'
        for k, lbl, sub, href in active
    ]
    md_links = " · ".join(f"[{lbl} ({sub})]({href})" for _, lbl, sub, href in active)
    return (
        f'<p align="center">{"&#32;".join(anchors)}</p>\n\n'
        f'<details>\n<summary><strong>Quick text links (mobile &amp; accessibility)</strong></summary>\n\n'
        f'{md_links}\n\n</details>'
    )


def update_readme_sections(readme_path: Path, profile: ProfileData, preserved_paths: list[Path] | None = None) -> bool:
    """Safely update AUTO marker blocks in README.md without wiping valid content on partial data."""
    if not readme_path.exists():
        return False
    original = readme_path.read_text(encoding="utf-8")
    updated = original
    preserved_names = {p.name for p in (preserved_paths or [])}

    if profile.prs_synced:
        updated = _replace_marker_block(updated, "MISSIONS", build_missions_markdown(profile))
    elif profile.recent_prs == []:
        emit_warning("Preserving existing README AUTO:MISSIONS block (PR feed unavailable).")

    if profile.featured_repos:
        proj_files = {slug_filename(r.name) for r in profile.featured_repos}
        if not (proj_files & preserved_names):
            updated = _replace_marker_block(updated, "PROJECTS", build_projects_markdown(profile))
        else:
            emit_warning("Preserving existing README AUTO:PROJECTS block (some project data unavailable).")

    if profile.social_links:
        updated = _replace_marker_block(updated, "SOCIALS", build_socials_markdown(profile))

    if updated == original:
        return False
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=readme_path.parent, suffix=".tmp", delete=False) as tmp:
        tmp.write(updated)
        tmp_path = Path(tmp.name)
    tmp_path.replace(readme_path)
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate Aurora Nexus GitHub Profile SVGs (dark + light).")
    parser.add_argument("--username", help="GitHub username (defaults to GITHUB_REPOSITORY_OWNER).")
    parser.add_argument("--output-dir", default="assets", help="Output directory (creates dark/ and light/ subdirs).")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="Path to profile-config.json.")
    parser.add_argument("--readme", help="Optional README.md path to update AUTO marker sections.")
    parser.add_argument("--input-json", help="Optional local JSON snapshot for offline generation/testing.")
    args = parser.parse_args()

    out_dir = Path(args.output_dir)
    config = load_config(Path(args.config))
    username = detect_username(args.username)

    try:
        if args.input_json:
            profile = load_from_snapshot(Path(args.input_json), config)
        else:
            token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
            if token:
                print(f"[info] Fetching GitHub GraphQL data for @{username}...")
                profile = fetch_via_graphql(username, token, config)
            else:
                emit_warning(f"No PROFILE_TOKEN/GITHUB_TOKEN set; using REST API fallback for @{username}.")
                profile = fetch_via_rest(username, config)
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="ignore")[:240]
        except Exception:
            pass
        if exc.code == 401:
            emit_error("GitHub API HTTP 401 Unauthorized. Check PROFILE_TOKEN. Existing SVGs preserved.")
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

    written, preserved = generate_all(profile, out_dir, config)
    readme_changed = False
    if args.readme:
        readme_changed = update_readme_sections(Path(args.readme), profile, preserved)
    print(f"[ok] Aurora Nexus generated {len(written)} SVG asset(s) across dark/ and light/ in {out_dir}")
    if readme_changed:
        print(f"[ok] Synchronized dynamic sections in {args.readme}")
    if preserved:
        print(f"[info] Preserved {len(preserved)} previously valid asset(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
