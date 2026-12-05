from __future__ import annotations

from threading import Lock
from time import monotonic

from quati.core.browser.interface import Browser
from quati.core.browser.url_safety import validate_public_https_url
from quati.domain import JobInput

from .base import JobPlugin
from .jobicy import _text, remote_region

_ENDPOINT = "https://remotive.com/api/remote-jobs"
_CACHE_SECONDS = 6 * 3600


class RemotivePlugin(JobPlugin):
    """Public feed for local display, with source attribution and no onward distribution."""

    name = "remotive"
    display_name = "Remotive"
    allowed_hosts = ("remotive.com",)
    _lock = Lock()
    _cache: tuple[JobInput, ...] = ()
    _next_request = 0.0
    _failed = False

    def prepare_entry_url(self, entry_url: str) -> str:
        if validate_public_https_url(entry_url, self.allowed_hosts) != _ENDPOINT:
            raise ValueError("Use o endereço oficial da API pública Remotive.")
        return _ENDPOINT

    def collect(self, browser: Browser, entry_url: str) -> list[JobInput]:
        self.prepare_entry_url(entry_url)
        cls = type(self)
        with cls._lock:
            if monotonic() < cls._next_request:
                if cls._failed:
                    raise RuntimeError("Remotive temporariamente indisponível.")
                return list(cls._cache)
            cls._next_request = monotonic() + _CACHE_SECONDS
            cls._failed = True
            payload = browser.fetch_json(_ENDPOINT, allowed_hosts=self.allowed_hosts)
            if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
                raise ValueError("Resposta Remotive inválida.")
            jobs = []
            for item in payload["jobs"][:500]:
                if not isinstance(item, dict):
                    continue
                region = remote_region(str(item.get("candidate_required_location") or ""))
                if region == "Restrita ou não confirmada":
                    continue
                try:
                    jobs.append(JobInput(
                        source=self.name,
                        external_id=str(item.get("id") or ""),
                        title=str(item.get("title") or ""),
                        company=str(item.get("company_name") or ""),
                        location=f"Remoto — {region}",
                        url=validate_public_https_url(
                            str(item.get("url") or ""), self.allowed_hosts
                        ),
                        description=_text(item.get("description")),
                        published_at=str(item.get("publication_date") or ""),
                    ))
                except ValueError:
                    continue
            cls._cache = tuple(jobs)
            cls._failed = False
            return jobs
