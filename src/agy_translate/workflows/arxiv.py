"""Direct arXiv identifier/URL parsing and PDF downloading."""

from __future__ import annotations

import re
from pathlib import Path

import httpx

from agy_translate import __version__

_ARXIV_NEW_RE = re.compile(r"^(?:arXiv:)?(\d{4}\.\d{4,5}(?:v\d+)?)$", re.IGNORECASE)
_ARXIV_OLD_RE = re.compile(
    r"^(?:arXiv:)?([a-z-]+(?:\.[a-z-]+)?/\d{7}(?:v\d+)?)$",
    re.IGNORECASE,
)
_ARXIV_URL_RE = re.compile(
    r"^https?://(?:export\.)?arxiv\.org/(?:abs|pdf)/([a-z-]+(?:\.[a-z-]+)?/\d{7}(?:v\d+)?|\d{4}\.\d{4,5}(?:v\d+)?)(?:\.pdf)?(?:\?.*)?$",
    re.IGNORECASE,
)


def parse_arxiv_identifier(raw: str) -> str | None:
    """Extract canonical arXiv ID from an ID string or arxiv.org URL, or return None."""
    cleaned = raw.strip()
    if not cleaned:
        return None
    for pattern in (_ARXIV_NEW_RE, _ARXIV_OLD_RE, _ARXIV_URL_RE):
        match = pattern.match(cleaned)
        if match:
            return match.group(1)
    return None


def download_arxiv_pdf(
    identifier_or_url: str,
    dest_dir: Path,
    *,
    client: httpx.Client | None = None,
) -> Path:
    """Download an arXiv paper PDF atomically into dest_dir and verify PDF signature."""
    arxiv_id = parse_arxiv_identifier(identifier_or_url)
    if arxiv_id is None:
        raise ValueError(f"Invalid arXiv identifier or URL: {identifier_or_url}")

    dest_dir.mkdir(parents=True, exist_ok=True)
    safe_name = arxiv_id.replace("/", "_") + ".pdf"
    dest_path = (dest_dir / safe_name).resolve()
    tmp_path = dest_path.with_suffix(".pdf.part")
    url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"
    headers = {"User-Agent": f"agy-translate/{__version__}"}

    def _fetch(http: httpx.Client) -> bytes:
        resp = http.get(url, headers=headers)
        resp.raise_for_status()
        return resp.content

    if client is not None:
        content = _fetch(client)
    else:
        with httpx.Client(follow_redirects=True, timeout=60.0) as owned_client:
            content = _fetch(owned_client)

    if not content.startswith(b"%PDF-"):
        raise ValueError(
            f"Downloaded content from {url} is not a valid PDF (missing %PDF- header)."
        )

    tmp_path.write_bytes(content)
    tmp_path.replace(dest_path)
    return dest_path
