"""Indeed public search only, subject to its conditional robots.txt permission."""
from __future__ import annotations

import re
from threading import Lock
from time import monotonic, sleep
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from quati.core.browser.interface import Browser
from quati.core.browser.url_safety import (
    validate_public_hostname_resolution,
    validate_public_https_url,
)
from quati.domain import JobInput
from quati.services.jobspy_html import parse_saved_html

from .base import JobPlugin

_HOST = "br.indeed.com"
_ENDPOINT = f"https://{_HOST}/jobs"
_AGENT = "QUATI"
_HEADERS = {"User-Agent": "QUATI/0.3 (local job search)"}
_LIMIT = 8 * 1024 * 1024


def robots_allows(text: str, url: str) -> bool:
    """Conservative robots gate: evaluate default and matching agent rules.

    Handle wildcard patterns and terminal $, including query restrictions.
    Never infer permission when the relevant group is missing.
    """
    groups = []
    agents: list[str] = []
    rules: list[tuple[bool, str]] = []
    for line in text.splitlines():
        key, sep, value = line.partition("#")[0].partition(":")
        if not sep:
            continue
        key, value = key.strip().lower(), value.strip()
        if key == "user-agent":
            if rules:
                groups.append((agents, rules))
                agents, rules = [], []
            agents.append(value.lower())
        elif key in {"allow", "disallow"} and agents and value:
            rules.append((key == "allow", value))
    if agents:
        groups.append((agents, rules))
    # If a specific agent is present, its restrictions are applied in addition to
    # defaults rather than using a more permissive fallback.
    applicable = [
        group for names, group in groups
        if "*" in names or any(name and name in _AGENT.lower() for name in names)
    ]
    if not applicable:
        return False
    parsed = urlsplit(url)
    path = parsed.path + ("?" + parsed.query if parsed.query else "")
    for group in applicable:
        matches = []
        for allowed, pattern in group:
            end = pattern.endswith("$")
            pattern = pattern[:-1] if end else pattern
            regex = re.escape(pattern).replace(r"\*", ".*")
            if re.match(regex + ("$" if end else ""), path):
                matches.append((len(pattern.replace("*", "")), allowed))
        if matches and not max(matches)[1]:
            return False
    return True


def _fetch(client: httpx.Client, url: str, content_type: str, limit: int) -> bytes:
    with client.stream("GET", url) as response:
        if response.status_code != 200:
            raise RuntimeError(
                f"A fonte pública recusou a consulta (HTTP {response.status_code})."
            )
        if content_type not in response.headers.get("content-type", "").lower():
            raise ValueError("A resposta pública Indeed tem formato inesperado.")
        body = bytearray()
        for chunk in response.iter_bytes():
            body.extend(chunk)
            if len(body) > limit:
                raise ValueError("Resposta pública Indeed excede o limite.")
        return bytes(body)


class IndeedPublicPlugin(JobPlugin):
    """Read the allowed public results page; do not fetch individual job pages."""

    name = "indeed"
    display_name = "Indeed"
    allowed_hosts = (_HOST,)
    _lock = Lock()
    _last_request = 0.0
    _robots: tuple[float, str] | None = None
    _blocked_until = 0.0

    def prepare_entry_url(self, entry_url: str) -> str:
        safe = validate_public_https_url(entry_url, self.allowed_hosts)
        parsed = urlsplit(safe)
        if parsed.hostname != _HOST or parsed.path != "/jobs":
            raise ValueError("Use somente a pesquisa pública Indeed.")
        query = parse_qs(parsed.query)
        term = query.get("q", [])
        if len(term) != 1 or not term[0].strip() or len(term[0]) > 300:
            raise ValueError("Informe um cargo válido para pesquisar no Indeed.")
        # No date, radius or modality constraints are applied during collection.
        return _ENDPOINT + "?" + urlencode({"q": term[0], "l": "Brasil"})

    def collect(self, browser: Browser, entry_url: str) -> list[JobInput]:
        url = self.prepare_entry_url(entry_url)
        cls = type(self)
        with cls._lock:
            if monotonic() < cls._blocked_until:
                raise RuntimeError("Indeed temporariamente indisponível após recusa de acesso.")
            validate_public_hostname_resolution(_HOST)
            try:
                with httpx.Client(
                    timeout=15, follow_redirects=False, trust_env=False, headers=_HEADERS,
                ) as client:
                    if cls._robots is None or cls._robots[0] <= monotonic():
                        robots = _fetch(client, f"https://{_HOST}/robots.txt", "text/plain", 512000)
                        cls._robots = (monotonic() + 3600, robots.decode("utf-8"))
                    if not robots_allows(cls._robots[1], url):
                        raise RuntimeError("Busca Indeed não permitida pelo robots.txt.")
                    sleep(max(0.0, 3.0 - (monotonic() - cls._last_request)))
                    cls._last_request = monotonic()
                    html = _fetch(client, url, "text/html", _LIMIT)
                    # The actual next links currently include radius/start patterns
                    # disallowed for general crawlers. Do not rewrite them to bypass rules.
                    return list(parse_saved_html(html, "indeed").jobs)
            except (RuntimeError, ValueError, httpx.HTTPError) as exc:
                cls._blocked_until = monotonic() + 3600
                if isinstance(exc, httpx.HTTPError):
                    raise RuntimeError("Falha na consulta pública Indeed.") from exc
                raise
