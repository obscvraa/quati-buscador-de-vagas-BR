from __future__ import annotations

from threading import Lock
from time import monotonic

from bs4 import BeautifulSoup

from quati.core.browser.interface import Browser
from quati.core.browser.url_safety import validate_public_https_url
from quati.domain import JobInput

from .base import JobPlugin
from .jobicy import remote_region

_ENDPOINT = "https://remoteok.com/api"
_CACHE_SECONDS = 3600


class RemoteOKPlugin(JobPlugin):
    """Feed JSON oficial; mantém nome e link de atribuição da fonte."""

    name = "remoteok"
    display_name = "Remote OK"
    allowed_hosts = ("remoteok.com",)
    _lock = Lock()
    _cached: tuple[JobInput, ...] | None = None
    _expires = 0.0
    _failed_until = 0.0

    def prepare_entry_url(self, entry_url: str) -> str:
        safe_url = validate_public_https_url(entry_url, self.allowed_hosts)
        if safe_url != _ENDPOINT:
            raise ValueError("Use a URL oficial do feed Remote OK.")
        return safe_url

    def collect(self, browser: Browser, entry_url: str) -> list[JobInput]:
        self.prepare_entry_url(entry_url)
        cls = type(self)
        with cls._lock:
            now = monotonic()
            if cls._cached is not None and now < cls._expires:
                return list(cls._cached)
            if now < cls._failed_until:
                raise RuntimeError("Remote OK temporariamente indisponível.")
            cls._failed_until = now + _CACHE_SECONDS
            payload = browser.fetch_json(
                _ENDPOINT, allowed_hosts=self.allowed_hosts,
                headers={"accept": "application/json"},
            )
            if not isinstance(payload, list):
                raise ValueError("Resposta do Remote OK inválida.")
            jobs: dict[str, JobInput] = {}
            for item in payload[:201]:
                if not isinstance(item, dict) or not item.get("id"):
                    continue
                region = remote_region(str(item.get("location") or ""))
                if region == "Restrita ou não confirmada":
                    continue
                try:
                    job = JobInput(
                        source=self.name,
                        external_id=str(item["id"]),
                        title=str(item.get("position") or ""),
                        company=str(item.get("company") or ""),
                        location=f"Remoto — {region}",
                        url=validate_public_https_url(
                            str(item.get("url") or ""), self.allowed_hosts
                        ),
                        description=BeautifulSoup(
                            str(item.get("description") or "")[:100_000], "html.parser"
                        ).get_text(" ", strip=True),
                        published_at=str(item.get("date") or ""),
                    )
                except ValueError:
                    continue
                jobs[job.external_id] = job
            cls._cached = tuple(jobs.values())
            cls._expires = monotonic() + _CACHE_SECONDS
            return list(cls._cached)
