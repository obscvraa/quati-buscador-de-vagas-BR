"""Optional JSearch free-tier API. Only public job fields, no account credentials."""
from __future__ import annotations

from threading import Lock
from time import monotonic
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from quati.core.browser.interface import Browser
from quati.core.browser.url_safety import (
    host_is_allowed,
    validate_public_hostname_resolution,
    validate_public_https_url,
)
from quati.domain import JobInput
from quati.services.jobspy_records import SITE_HOSTS, record_to_job

from .base import JobPlugin

_ENDPOINT = "https://api.openwebninja.com/jsearch/search-v2"
_HOST = "api.openwebninja.com"
_BOARDS = {key: SITE_HOSTS[key] for key in ("linkedin", "indeed", "glassdoor")}
_MAX_BYTES = 4 * 1024 * 1024


def parse_jsearch(payload: object) -> list[JobInput]:
    from dataclasses import replace

    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise ValueError("JSearch retornou uma estrutura inesperada.")
    result = {}
    for item in payload["data"][:100]:
        if not isinstance(item, dict):
            continue
        options = [{"apply_link": item.get("job_apply_link")}]
        alternatives = item.get("apply_options")
        if isinstance(alternatives, list):
            options.extend(alternatives[:20])
        for option in options:
            if not isinstance(option, dict):
                continue
            try:
                url = validate_public_https_url(str(option.get("apply_link") or ""))
                host = urlsplit(url).hostname or ""
                board = next(
                    (name for name, hosts in _BOARDS.items() if host_is_allowed(host, hosts)),
                    None,
                )
                if board is None:
                    continue
                job = record_to_job({
                    "site": board,
                    "job_url": url,
                    "title": item.get("job_title"),
                    "company": item.get("employer_name"),
                    "location": item.get("job_location") or {
                        "city": item.get("job_city"), "state": item.get("job_state"),
                        "country": item.get("job_country"),
                    },
                    "description": item.get("job_description"),
                    "date_posted": item.get("job_posted_at_datetime_utc"),
                    "is_remote": item.get("job_is_remote"),
                })
                job = replace(
                    job, source="jsearch", external_id=f"{board}:{job.external_id}",
                    description=f"Portal de origem: {board}. " + job.description,
                )
                result[job.external_id] = job
                # One canonical known-board link per result.
                break
            except (TypeError, ValueError):
                continue
    return list(result.values())


class JSearchPlugin(JobPlugin):
    name = "jsearch"
    display_name = "JSearch (LinkedIn, Indeed, Glassdoor)"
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
