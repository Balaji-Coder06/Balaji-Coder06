"""Locally embedded vector icons for Aurora Nexus SVGs.

Includes recognizable simplified geometric brand marks for declared skills,
languages, social platforms, and UI iconography — zero external image URLs.
"""

from __future__ import annotations

# Official-inspired recognizable colors for technology marks
TECH_COLORS: dict[str, str] = {
    "C": "#659AD2",
    "C++": "#00599C",
    "Python": "#3776AB",
    "Java": "#EA8C2E",
    "HTML": "#E34F26",
    "CSS": "#38BDF8",
    "JavaScript": "#F7DF1E",
    "TypeScript": "#3178C6",
    "Vite": "#A855F7",
    "Docker": "#2496ED",
    "PHP": "#777BB4",
    "Go": "#00ADD8",
    "Rust": "#DEA584",
    "Shell": "#4EAA25",
    "Dockerfile": "#2496ED",
    "Kotlin": "#A97BFF",
    "Dart": "#0175C2",
    "Ruby": "#CC342D",
    "SQL": "#38BDF8",
}


def tech_icon(name: str, size: int = 32) -> str:
    """Return a clean self-contained SVG group scaled to `size x size`."""
    key = name.strip().lower()
    s = size / 24.0
    paths: dict[str, str] = {
        "c": (
            '<polygon points="12,1.8 20.8,6.9 20.8,17.1 12,22.2 3.2,17.1 3.2,6.9" fill="#004482" fill-opacity="0.92" stroke="#659AD2" stroke-width="1"/>'
            '<path d="M16.2,9.2 A5.2,5.2 0 1,0 16.2,14.8" fill="none" stroke="#FFFFFF" stroke-width="2.6" stroke-linecap="round"/>'
        ),
        "c++": (
            '<polygon points="12,1.8 20.8,6.9 20.8,17.1 12,22.2 3.2,17.1 3.2,6.9" fill="#00599C" stroke="#659AD2" stroke-width="1"/>'
            '<path d="M13.2,9.1 A4.6,4.6 0 1,0 13.2,14.9" fill="none" stroke="#FFFFFF" stroke-width="2.3" stroke-linecap="round"/>'
            '<path d="M14.8,12h2.8M16.2,10.6v2.8M18.6,12h2.2M19.7,10.9v2.2" stroke="#FFFFFF" stroke-width="1.35" stroke-linecap="round"/>'
        ),
        "python": (
            '<path d="M11.9,2C7.8,2,8.1,3.8,8.1,3.8V6h4.2v1H6.1S3,6.6,3,11.1s2.7,4.3,2.7,4.3h1.6v-2.1s-.1-2.7,2.7-2.7h4.6s2.6,0,2.6-2.5V4.6S17.6,2,11.9,2z" fill="#3776AB"/>'
            '<circle cx="9.6" cy="4.3" r="0.85" fill="#FFFFFF"/>'
            '<path d="M12.1,22c4.1,0,3.8-1.8,3.8-1.8V18h-4.2v-1h6.2s3.1.4,3.1-4.1-2.7-4.3-2.7-4.3h-1.6v2.1s.1,2.7-2.7,2.7H9.4s-2.6,0-2.6,2.5v3.5S6.4,22,12.1,22z" fill="#FFD43B"/>'
            '<circle cx="14.4" cy="19.7" r="0.85" fill="#0F172A"/>'
        ),
        "java": (
            '<path d="M9.6,16.4c0,0-.9.5.6.7,1.8.2,2.7.2,4.7-.2,0,0,.5.3,1.2.6-4.4,1.9-10-.1-6.5-1.1z" fill="#5382A1"/>'
            '<path d="M9.1,14.1c0,0-1,.7.5.9,1.9.2,3.4.2,6-.3,0,0,.4.4,1,.6-5.2,1.5-11,.1-7.5-1.2z" fill="#5382A1"/>'
            '<path d="M13.3,10.5c1.1,1.3-.3,2.4-.3,2.4s2.8-1.4,1.5-3.2c-1.2-1.7-2.1-2.5,2.9-5.4,0,0-7.8,1.9-4.1,6.2z" fill="#EA8C2E"/>'
            '<path d="M11.6,2.2s1.6,1.6-1.5,4.1c-2.5,2-.6,3.1,0,4.4-1.5-1.3-2.5-2.5-1.8-3.6C9.3,5.5,12.1,4.8,11.6,2.2z" fill="#EA8C2E"/>'
            '<path d="M17.5,14.2c1.4-.4,2.6-1.2,2.1-2.4-.5-1.1-2-.9-2.8-.6" fill="none" stroke="#5382A1" stroke-width="1.3" stroke-linecap="round"/>'
            '<path d="M6.8,19.3c3.3.9,8.4.8,10.5-.1" fill="none" stroke="#5382A1" stroke-width="1.4" stroke-linecap="round"/>'
        ),
        "html": (
            '<polygon points="3.5,2.2 20.5,2.2 19,19.2 12,21.5 5,19.2" fill="#E34F26"/>'
            '<polygon points="12,3.6 19,3.6 17.8,18.1 12,19.9" fill="#F06529"/>'
            '<path d="M7.1,6.8h9.8l-.2,2.3H9.4l.2,2.3h6.9l-.6,5.3L12,17.8l-3.9-1.1-.3-2.8h2.2l.1,1.3,1.9.5,1.9-.5.2-2H7.6z" fill="#FFFFFF"/>'
        ),
        "css": (
            '<polygon points="3.5,2.2 20.5,2.2 19,19.2 12,21.5 5,19.2" fill="#1572B6"/>'
            '<polygon points="12,3.6 19,3.6 17.8,18.1 12,19.9" fill="#33A9DC"/>'
            '<path d="M7.2,6.8h9.6l-.2,2.2H11.5l2.2.9h2.7l-.6,5.8-3.8,1.1-3.8-1.1-.2-2.6h2.1l.1,1.2,1.8.5,1.8-.5.2-2.1H7.9l-.2-2.1h4.1l-4.4-1.2z" fill="#FFFFFF"/>'
        ),
        "javascript": (
            '<rect x="2.2" y="2.2" width="19.6" height="19.6" rx="3.5" fill="#F7DF1E"/>'
            '<text x="19.5" y="19.2" text-anchor="end" font-family="Segoe UI, Arial, sans-serif" font-size="11.5" font-weight="900" fill="#0F172A">JS</text>'
        ),
        "typescript": (
            '<rect x="2.2" y="2.2" width="19.6" height="19.6" rx="3.5" fill="#3178C6"/>'
            '<text x="19.5" y="19.2" text-anchor="end" font-family="Segoe UI, Arial, sans-serif" font-size="11.5" font-weight="900" fill="#FFFFFF">TS</text>'
        ),
        "vite": (
            '<polygon points="21.2,4.4 12.1,20.8 2.8,4.4 12,6.2" fill="#646CFF"/>'
            '<polygon points="16.4,2.4 10.2,3.7 9.8,10.6 12.4,9.9 11.4,15.6 17.2,7.8 14.2,8.4" fill="#FFDD35" stroke="#FFFBEB" stroke-width="0.35"/>'
        ),
        "docker": (
            '<rect x="5" y="9" width="2.7" height="2.4" rx="0.3" fill="#2496ED"/>'
            '<rect x="8.1" y="9" width="2.7" height="2.4" rx="0.3" fill="#2496ED"/>'
            '<rect x="11.2" y="9" width="2.7" height="2.4" rx="0.3" fill="#2496ED"/>'
            '<rect x="8.1" y="6.2" width="2.7" height="2.4" rx="0.3" fill="#38BDF8"/>'
            '<rect x="11.2" y="6.2" width="2.7" height="2.4" rx="0.3" fill="#2496ED"/>'
            '<path d="M2.5,12.2h15.2c1.2,0,2.5-.9,3.1-1.9.7,1,.6,2.3-.2,3.1-1.1,1.1-2.5,1.2-3.5,1.2-.8,3.2-3.6,4.9-7.8,4.9-4.7,0-7.2-2.7-6.8-7.3z" fill="#2496ED"/>'
            '<circle cx="6.2" cy="14.9" r="0.7" fill="#FFFFFF"/>'
        ),
        "dockerfile": (
            '<rect x="5" y="9" width="2.7" height="2.4" rx="0.3" fill="#2496ED"/>'
            '<rect x="8.1" y="9" width="2.7" height="2.4" rx="0.3" fill="#2496ED"/>'
            '<rect x="11.2" y="9" width="2.7" height="2.4" rx="0.3" fill="#2496ED"/>'
            '<path d="M2.5,12.2h15.2c1.2,0,2.5-.9,3.1-1.9.7,1,.6,2.3-.2,3.1-1.1,1.1-2.5,1.2-3.5,1.2-.8,3.2-3.6,4.9-7.8,4.9-4.7,0-7.2-2.7-6.8-7.3z" fill="#2496ED"/>'
        ),
        "php": (
            '<ellipse cx="12" cy="12" rx="10" ry="6.2" fill="#777BB4"/>'
            '<text x="12" y="14.8" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="8.2" font-weight="900" fill="#FFFFFF">PHP</text>'
        ),
    }
    inner = paths.get(key)
    if inner is None:
        color = TECH_COLORS.get(name, "#22D3EE")
        abbr = (name[:2] or "?").upper()
        inner = (
            f'<rect x="2.5" y="2.5" width="19" height="19" rx="5" fill="{color}" fill-opacity="0.22" stroke="{color}" stroke-width="1.4"/>'
            f'<text x="12" y="15.8" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="9.5" font-weight="800" fill="{color}">{abbr}</text>'
        )
    return f'<g transform="scale({s:.4f})">{inner}</g>'


def ui_icon(kind: str, color: str, size: int = 24) -> str:
    """Crisp 24x24 vector UI iconography scaled cleanly to `size`."""
    s = size / 24.0
    icons = {
        "star": f'<polygon points="12,2.4 14.9,8.4 21.5,9.3 16.7,13.9 17.9,20.5 12,17.3 6.1,20.5 7.3,13.9 2.5,9.3 9.1,8.4" fill="{color}" fill-opacity="0.16" stroke="{color}" stroke-width="1.9" stroke-linejoin="round"/>',
        "repo": f'<path d="M5 3.5h11.5a2 2 0 0 1 2 2v15H6.5A1.5 1.5 0 0 1 5 19V3.5z" fill="{color}" fill-opacity="0.14" stroke="{color}" stroke-width="1.9" stroke-linejoin="round"/><path d="M5 16h13.5" stroke="{color}" stroke-width="1.7"/><line x1="9" y1="8.5" x2="14.5" y2="8.5" stroke="{color}" stroke-width="1.8" stroke-linecap="round"/>',
        "commit": f'<circle cx="12" cy="12" r="4.2" fill="{color}" fill-opacity="0.2" stroke="{color}" stroke-width="2"/><line x1="2.5" y1="12" x2="7.8" y2="12" stroke="{color}" stroke-width="2" stroke-linecap="round"/><line x1="16.2" y1="12" x2="21.5" y2="12" stroke="{color}" stroke-width="2" stroke-linecap="round"/>',
        "followers": f'<circle cx="9.2" cy="8.2" r="3.4" fill="{color}" fill-opacity="0.15" stroke="{color}" stroke-width="1.9"/><path d="M3 19.5c0-3.3 2.8-5.3 6.2-5.3s6.2 2 6.2 5.3" fill="none" stroke="{color}" stroke-width="1.9" stroke-linecap="round"/><circle cx="16.8" cy="9.2" r="2.3" fill="none" stroke="{color}" stroke-width="1.6"/><path d="M16.8 14.5c2.2.3 3.7 1.8 3.7 4.2" fill="none" stroke="{color}" stroke-width="1.6" stroke-linecap="round"/>',
        "following": f'<circle cx="10" cy="8" r="3.5" fill="{color}" fill-opacity="0.15" stroke="{color}" stroke-width="1.9"/><path d="M3.5 19.5c0-3.2 2.9-5.2 6.5-5.2s6.5 2 6.5 5.2" fill="none" stroke="{color}" stroke-width="1.9" stroke-linecap="round"/><path d="M16.5 11.5l2 2 3.5-4" fill="none" stroke="{color}" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/>',
        "pr": f'<circle cx="6.5" cy="5.5" r="2.4" fill="{color}" fill-opacity="0.18" stroke="{color}" stroke-width="1.9"/><circle cx="6.5" cy="18.5" r="2.4" fill="{color}" fill-opacity="0.18" stroke="{color}" stroke-width="1.9"/><circle cx="17.5" cy="18.5" r="2.4" fill="{color}" fill-opacity="0.18" stroke="{color}" stroke-width="1.9"/><line x1="6.5" y1="7.9" x2="6.5" y2="16.1" stroke="{color}" stroke-width="1.9"/><path d="M13 5.5h2a2.5 2.5 0 0 1 2.5 2.5v8.1" fill="none" stroke="{color}" stroke-width="1.9" stroke-linecap="round"/><polyline points="14.5,3.5 12.2,5.5 14.5,7.5" fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>',
        "issue": f'<circle cx="12" cy="12" r="8.8" fill="{color}" fill-opacity="0.12" stroke="{color}" stroke-width="1.9"/><circle cx="12" cy="12" r="2.2" fill="{color}"/>',
        "streak": f'<path d="M13.5,2.2 L5.5,13 h5.6 l-1,8.8 L18.5,10.8 h-5.6 z" fill="{color}" fill-opacity="0.2" stroke="{color}" stroke-width="1.9" stroke-linejoin="round"/>',
        "trophy": f'<path d="M7 4h10v5.5a5 5 0 0 1-10 0V4z" fill="{color}" fill-opacity="0.18" stroke="{color}" stroke-width="1.9" stroke-linejoin="round"/><path d="M7 6H4.4a2.2 2.2 0 0 0 0 4.4H7M17 6h2.6a2.2 2.2 0 0 1 0 4.4H17" fill="none" stroke="{color}" stroke-width="1.7" stroke-linecap="round"/><line x1="12" y1="14.5" x2="12" y2="19" stroke="{color}" stroke-width="1.9"/><line x1="8" y1="19.5" x2="16" y2="19.5" stroke="{color}" stroke-width="2" stroke-linecap="round"/>',
        "code": f'<polyline points="8.5,7 3.5,12 8.5,17" fill="none" stroke="{color}" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"/><polyline points="15.5,7 20.5,12 15.5,17" fill="none" stroke="{color}" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"/><line x1="13.5" y1="5" x2="10.5" y2="19" stroke="{color}" stroke-width="1.9" stroke-linecap="round"/>',
        "spark": f'<path d="M12 2.5 L14.4 9.6 L21.5 12 L14.4 14.4 L12 21.5 L9.6 14.4 L2.5 12 L9.6 9.6 Z" fill="{color}" fill-opacity="0.2" stroke="{color}" stroke-width="1.8" stroke-linejoin="round"/>',
        "compass": f'<circle cx="12" cy="12" r="8.8" fill="{color}" fill-opacity="0.12" stroke="{color}" stroke-width="1.9"/><polygon points="15.8,8.2 13.8,13.8 8.2,15.8 10.2,10.2" fill="{color}" fill-opacity="0.35" stroke="{color}" stroke-width="1.5" stroke-linejoin="round"/>',
        "bolt": f'<path d="M13.5 2L5 13h6l-1 9 9-11h-6z" fill="{color}" fill-opacity="0.2" stroke="{color}" stroke-width="1.8" stroke-linejoin="round"/>',
        "shield": f'<path d="M12 2.5l8 3.2v6c0 5-3.4 8.5-8 10-4.6-1.5-8-5-8-10v-6l8-3.2z" fill="{color}" fill-opacity="0.16" stroke="{color}" stroke-width="1.9" stroke-linejoin="round"/><polyline points="8.5,12.2 11,14.8 15.8,9.8" fill="none" stroke="{color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
        "cloud": f'<path d="M6.8 18.2h10.8a4 4 0 0 0 .5-7.95A5.8 5.8 0 0 0 7 9.1a3.8 3.8 0 0 0-.2 9.1z" fill="{color}" fill-opacity="0.16" stroke="{color}" stroke-width="1.9" stroke-linejoin="round"/>',
        "book": f'<path d="M3.5 5.2A2.5 2.5 0 0 1 6 3h5.5v16.5H6a2.5 2.5 0 0 0-2.5 2V5.2zM20.5 5.2A2.5 2.5 0 0 0 18 3h-5.5v16.5H18a2.5 2.5 0 0 1 2.5 2V5.2z" fill="{color}" fill-opacity="0.14" stroke="{color}" stroke-width="1.8" stroke-linejoin="round"/>',
        "users": f'<circle cx="9" cy="8.5" r="3" fill="{color}" fill-opacity="0.18" stroke="{color}" stroke-width="1.8"/><circle cx="16.5" cy="9.5" r="2.3" fill="none" stroke="{color}" stroke-width="1.7"/><path d="M3.5 19c0-2.9 2.5-4.8 5.5-4.8s5.5 1.9 5.5 4.8" fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round"/><path d="M16.2 14.5c2.5.4 4.3 2 4.3 4.5" fill="none" stroke="{color}" stroke-width="1.7" stroke-linecap="round"/>',
        "fork": f'<circle cx="6.5" cy="5.5" r="2.2" fill="none" stroke="{color}" stroke-width="1.9"/><circle cx="17.5" cy="5.5" r="2.2" fill="none" stroke="{color}" stroke-width="1.9"/><circle cx="12" cy="18.5" r="2.2" fill="none" stroke="{color}" stroke-width="1.9"/><path d="M6.5 7.7v2.3a3 3 0 0 0 3 3h5a3 3 0 0 0 3-3V7.7M12 13v3.3" fill="none" stroke="{color}" stroke-width="1.9"/>',
        "pin": f'<path d="M12 21s-6.5-5.6-6.5-10.5a6.5 6.5 0 1 1 13 0C18.5 15.4 12 21 12 21z" fill="{color}" fill-opacity="0.16" stroke="{color}" stroke-width="1.9"/><circle cx="12" cy="10.5" r="2.2" fill="{color}"/>',
        "github": f'<path d="M12 2a10 10 0 0 0-3.16 19.49c.5.09.68-.22.68-.48v-1.7c-2.78.6-3.37-1.34-3.37-1.34-.45-1.15-1.11-1.46-1.11-1.46-.91-.62.07-.6.07-.6 1 .07 1.53 1.03 1.53 1.03.89 1.52 2.34 1.08 2.91.83.09-.65.35-1.09.63-1.34-2.22-.25-4.55-1.11-4.55-4.94 0-1.09.39-1.98 1.03-2.68-.1-.25-.45-1.27.1-2.64 0 0 .84-.27 2.75 1.02a9.56 9.56 0 0 1 5 0c1.91-1.29 2.75-1.02 2.75-1.02.55 1.37.2 2.39.1 2.64.64.7 1.03 1.59 1.03 2.68 0 3.84-2.34 4.68-4.57 4.93.36.31.68.92.68 1.85v2.74c0 .27.18.58.69.48A10 10 0 0 0 12 2z" fill="{color}"/>',
        "linkedin": f'<rect x="2.5" y="2.5" width="19" height="19" rx="4" fill="{color}" fill-opacity="0.16" stroke="{color}" stroke-width="1.9"/><circle cx="7.6" cy="7.8" r="1.4" fill="{color}"/><line x1="7.6" y1="10.8" x2="7.6" y2="17" stroke="{color}" stroke-width="2.1" stroke-linecap="round"/><path d="M12 17v-3.5a2.4 2.4 0 0 1 4.8 0V17M12 10.8V17" fill="none" stroke="{color}" stroke-width="2.1" stroke-linecap="round"/>',
        "portfolio": f'<circle cx="12" cy="12" r="9" fill="{color}" fill-opacity="0.14" stroke="{color}" stroke-width="1.9"/><ellipse cx="12" cy="12" rx="4.2" ry="9" fill="none" stroke="{color}" stroke-width="1.7"/><line x1="3.4" y1="12" x2="20.6" y2="12" stroke="{color}" stroke-width="1.7"/>',
        "email": f'<rect x="2.5" y="5" width="19" height="14" rx="2.8" fill="{color}" fill-opacity="0.14" stroke="{color}" stroke-width="1.9"/><polyline points="3.2,6.2 12,13 20.8,6.2" fill="none" stroke="{color}" stroke-width="1.9" stroke-linejoin="round"/>',
    }
    return f'<g transform="scale({s:.4f})">{icons.get(kind, icons["spark"])}</g>'
