"""Refresh GitHub image cache keys after both SVG and GIF generation."""

import subprocess
import os
import re
from pathlib import Path


IMAGE = re.compile(
    r'((?:src|srcset)=")(?:\./|https://raw\.githubusercontent\.com/[\w.-]+/[\w.-]+/(?:main|[a-f0-9]{40})/)'
    r'(assets/[\w./+-]+\.(?:svg|gif|png))(?:\?v=[a-f0-9]+)?"'
)


def version_assets(readme: Path, repository: str, revision: str) -> None:
    # Pin the entire snapshot to one immutable commit. CDN caches can ignore queries.
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("Expected an asset commit SHA")
    base = f"https://raw.githubusercontent.com/{repository}/{revision}/"
    original = readme.read_text(encoding="utf-8")

    def replace(match):
        prefix, src = match.groups()
        if not (readme.parent / src).stat().st_size:
            raise ValueError(f"Empty image: {src}")
        return f'{prefix}{base}{src}"'

    updated = IMAGE.sub(replace, original)
    if original != updated:
        readme.write_text(updated, encoding="utf-8")


if __name__ == "__main__":
    # Reuse the prior pin for metadata-only updates even on a shallow checkout.
    previous = subprocess.check_output(["git", "show", "HEAD:README.md"], encoding="utf-8")
    pin = re.search(r"raw\.githubusercontent\.com/[\w.-]+/[\w.-]+/([a-f0-9]{40})/assets/", previous)
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    if pin and subprocess.run(["git", "diff", "--quiet", "HEAD^", "HEAD", "--", "assets/"]).returncode == 0:
        revision = pin.group(1)
    version_assets(Path("README.md"), os.environ["GITHUB_REPOSITORY"], revision)
