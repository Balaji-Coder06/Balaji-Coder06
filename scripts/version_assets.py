"""Refresh GitHub image cache keys after both SVG and GIF generation."""

import hashlib
import os
import re
from pathlib import Path


IMAGE = re.compile(
    r'((?:src|srcset)=")(?:\./|https://raw\.githubusercontent\.com/[\w.-]+/[\w.-]+/main/)'
    r'(assets/[\w./+-]+\.(?:svg|gif|png))(?:\?v=[a-f0-9]+)?"'
)


def version_assets(readme: Path, repository: str = "") -> None:
    # GitHub's /raw/main redirect discards query strings, including cache keys.
    base = f"https://raw.githubusercontent.com/{repository}/main/" if repository else "./"
    original = readme.read_text(encoding="utf-8")
    versions = {}

    def replace(match):
        prefix, src = match.groups()
        if src not in versions:
            path = readme.parent / src
            data = path.read_bytes()
            if not data:
                raise ValueError(f"Empty image: {src}")
            if path.suffix == ".svg":
                data = data.replace(b"\r\n", b"\n")
            versions[src] = hashlib.sha256(data).hexdigest()[:12]
        return f'{prefix}{base}{src}?v={versions[src]}"'

    updated = IMAGE.sub(replace, original)
    if original != updated:
        readme.write_text(updated, encoding="utf-8")


if __name__ == "__main__":
    version_assets(Path("README.md"), os.environ.get("GITHUB_REPOSITORY", ""))
