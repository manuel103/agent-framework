"""Parse `owner/repo` out of a GitHub repo URL.

Accepts the shapes GitHub itself emits across the API + clone URLs:
    https://github.com/owner/repo
    https://github.com/owner/repo.git
    git@github.com:owner/repo.git
    https://github.com/owner/repo/
"""
from __future__ import annotations

import re

_PATTERNS = [
    # https://github.com/owner/repo(.git)?(/)?
    re.compile(r"^https?://(?:www\.)?github\.com/([^/\s]+)/([^/\s]+?)(?:\.git)?/?$"),
    # git@github.com:owner/repo(.git)?
    re.compile(r"^git@github\.com:([^/\s]+)/([^/\s]+?)(?:\.git)?$"),
]


def parse_github_full_name(url: str | None) -> str | None:
    """Return `owner/repo` from a GitHub URL, or None for non-GitHub URLs."""
    if not url:
        return None
    url = url.strip()
    for pat in _PATTERNS:
        match = pat.match(url)
        if match:
            owner, repo = match.group(1), match.group(2)
            return f"{owner}/{repo}"
    return None
