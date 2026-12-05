"""Optional JSearch free-tier API. Only public job fields, no account credentials."""
from __future__ import annotations

import re
from hashlib import sha256
from threading import Lock
from time import monotonic
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit

import httpx
from bs4 import BeautifulSoup

from quati.core.browser.interface import Browser
from quati.core.browser.url_safety import (
    host_is_allowed,
    validate_public_hostname_resolution,
    validate_public_https_url,
)
from quati.domain import JobInput
from quati.domain.job import clean_text, normalize_publication_date

from .base import JobPlugin

_ENDPOINT = "https://api.openwebninja.com/jsearch/search-v2"
_HOST = "api.openwebninja.com"
# Known employer recruiting systems. Only job-specific paths are accepted.
_ATS_PATHS = {
    "gupy.io": r"/jobs?/\d+/?",
    "greenhouse.io": r"/[^/]+/jobs/\d+/?",
    "lever.co": r"/[^/]+/[0-9a-fA-F-]{36}(?:/apply)?/?",
    "ashbyhq.com": r"/[^/]+/[0-9a-fA-F-]{36}(?:/application)?/?",
    "smartrecruiters.com": r"/[^/]+/\d+[^/]*",
    "myworkdayjobs.com": r"/(?:[^/]+/)*job/[^?]+",
    "solides.com.br": r"/vaga/\d+/?",
    "recruitee.com": r"/o/[^/]+/?",
    "workable.com": r"/j/[A-Za-z0-9]+/?",
}
_MAX_BYTES = 4 * 1024 * 1024


def direct_application_url(url: str) -> str:
    """Canonicalize recognized ATS job links without contacting the destination."""
    safe = validate_public_https_url(url)
    parsed = urlsplit(safe)
    host = parsed.hostname or ""
    if not any(
        host_is_allowed(host, (domain,)) and re.fullmatch(pattern, parsed.path)
        for domain, pattern in _ATS_PATHS.items()
    ):
        raise ValueError("Destino de candidatura não reconhecido.")
    # These job-specific paths carry the identity themselves. Reject unexpected
    # parameters instead of forwarding session tokens or redirect destinations.
    for key, _ in parse_qsl(parsed.query, keep_blank_values=True):
        if not key.lower().startswith("utm_") and key.lower() not in {
            "source", "ref", "trk", "gh_src", "lever-source", "refid", "trackingid",
        }:
            raise ValueError("Parâmetro de candidatura não reconhecido.")
    return parsed._replace(query="", path=parsed.path.rstrip("/")).geturl()


def _field(item: dict, key: str, maximum: int = 500) -> str:
    value = item.get(key)
    return clean_text(value, max_length=maximum) if isinstance(value, str) else ""


def parse_jsearch(payload: object) -> list[JobInput]:
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise ValueError("JSearch retornou uma estrutura inesperada.")
    result = {}
    for item in payload["data"][:100]:
        if not isinstance(item, dict):
            continue
        options = [{
            "apply_link": item.get("job_apply_link"),
            "is_direct": item.get("job_apply_is_direct"),
        }]
        alternatives = item.get("apply_options")
        if isinstance(alternatives, list):
            options.extend(alternatives[:20])
        for option in options:
            if not isinstance(option, dict) or option.get("is_direct") is not True:
                continue
            try:
                url = direct_application_url(str(option.get("apply_link") or ""))
                description = BeautifulSoup(
                    _field(item, "job_description", 100_000), "html.parser"
                )
                for node in description(["script", "style", "iframe", "object", "noscript"]):
                    node.decompose()
                publisher = _field(item, "job_publisher", 80)
                metadata = [f"Origem informada pela JSearch: {publisher}."] if publisher else []
                arrangement = _field(item, "work_arrangement").lower()
                mode = {"hybrid": "Híbrido", "onsite": "Presencial",
                        "on-site": "Presencial", "remote": "Remoto"}.get(arrangement)
                if mode or item.get("job_is_remote") is True:
                    metadata.append(f"Modalidade: {mode or 'Remoto'}.")
                job = JobInput(
                    source="jsearch", external_id=sha256(url.encode()).hexdigest()[:32],
                    title=_field(item, "job_title"),
                    company=_field(item, "employer_name") or "Não informado",
                    location=_field(item, "job_location") or ", ".join(
                        part for key in ("job_city", "job_state", "job_country")
                        if (part := _field(item, key))
                    ),
                    url=url,
                    description=" ".join([*metadata, description.get_text(" ", strip=True)]),
                    published_at=normalize_publication_date(
                        _field(item, "job_posted_at_datetime_utc", 100)
                    ),
                )
                result[job.external_id] = job
                break
            except (TypeError, ValueError):
                continue
    return list(result.values())


class JSearchPlugin(JobPlugin):
    name = "jsearch"
    display_name = "JSearch — candidatura direta"
    allowed_hosts = (_HOST,)

    def __init__(self, api_key: str = "") -> None:
        self._api_key = api_key
        self._blocked_until = 0.0
        self._lock = Lock()

    def prepare_entry_url(self, entry_url: str) -> str:
        url = validate_public_https_url(entry_url, self.allowed_hosts)
        p = urlsplit(url)
        term = parse_qs(p.query).get("query", [])
        if p.hostname != _HOST or p.path != "/jsearch/search-v2" or len(term) != 1:
            raise ValueError("Use somente a API JSearch configurada.")
        if not term[0].strip() or len(term[0]) > 330:
            raise ValueError("Cargo inválido para JSearch.")
        # Only one page, to preserve the free-tier quota.
        return _ENDPOINT + "?" + urlencode({
            "query": term[0], "country": "br", "language": "pt",
        })

    def collect(self, browser: Browser, entry_url: str) -> list[JobInput]:
        url = self.prepare_entry_url(entry_url)
        if not self._api_key:
            raise ValueError("Configure a chave do plano gratuito JSearch.")
        with self._lock:
            if monotonic() < self._blocked_until:
                raise RuntimeError("JSearch indisponível após recusa de acesso.")
            validate_public_hostname_resolution(_HOST)
            try:
                with httpx.Client(timeout=20, follow_redirects=False, trust_env=False) as client:
                    with client.stream(
                        "GET", url, headers={"x-api-key": self._api_key},
                    ) as response:
                        if response.status_code != 200:
                            self._blocked_until = monotonic() + 3600
                            raise RuntimeError(
                                f"A fonte pública recusou a consulta (HTTP {response.status_code})."
                            )
                        if "json" not in response.headers.get("content-type", "").lower():
                            raise ValueError("Formato JSearch inválido.")
                        body = bytearray()
                        for chunk in response.iter_bytes():
                            body.extend(chunk)
                            if len(body) > _MAX_BYTES:
                                raise ValueError("Resposta JSearch excede o limite.")
                import json

                return parse_jsearch(json.loads(body))
            except httpx.HTTPError as exc:
                raise RuntimeError("Falha de comunicação com JSearch.") from exc
