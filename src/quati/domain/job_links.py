"""Identidades de anúncios que variam entre links de um mesmo ATS."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from quati.core.browser.url_safety import host_is_allowed, validate_public_https_url


def job_link_identity(url: str) -> str | None:
    """Une aliases do mesmo anúncio sem confundir vagas diferentes pelo título."""
    parsed = urlsplit(validate_public_https_url(url))
    host = parsed.hostname or ""
    if host_is_allowed(host, ("greenhouse.io",)):
        match = re.fullmatch(r"/[^/]+/jobs/(\d+)/?", parsed.path)
        if match:
            return f"greenhouse:{match[1]}"
    if host_is_allowed(host, ("inhire.app",)):
        match = re.fullmatch(
            r"/vagas/([0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})"
            r"(?:/[^/]+)?/?", parsed.path,
        )
        if match:
            return f"inhire:{host}:{match[1].lower()}"
    return None
