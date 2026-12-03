from __future__ import annotations

from datetime import UTC, datetime
from threading import Lock
from time import monotonic
from urllib.parse import urlencode

from bs4 import BeautifulSoup

from quati.core.browser.interface import Browser
from quati.core.browser.url_safety import validate_public_https_url
from quati.domain import JobInput
from quati.domain.job import normalized_key

from .base import JobPlugin

_ENDPOINT = "https://jobicy.com/api/jobs"
_FEED_URL = _ENDPOINT + "?count=50&geo=brazil&order=newest"
_CACHE_SECONDS = 3600
_MAX_PAGES = 3
_WORLD = {"anywhere", "worldwide", "global", "anywhere in the world", "worldwide remote"}
_LATAM = {"latin america", "latam", "south america"}


def remote_region(value: str) -> str:
    """Classificação conservadora; não presume que remoto significa mundial."""
    key = normalized_key(value)
    if key in _WORLD:
        return "Global"
    if key in _LATAM:
        return "América Latina"
    if key in {"brazil", "brasil"}:
        return "Brasil"
    return "Restrita ou não confirmada"


def _text(value: object) -> str:
    return BeautifulSoup(str(value or "")[:100_000], "html.parser").get_text(" ", strip=True)


def _job(item: object) -> JobInput | None:
    if not isinstance(item, dict):
        return None
    geo = str(item.get("jobGeo") or "")
    region = remote_region(geo)
    if region == "Restrita ou não confirmada":
        return None
    if item.get("expiryDate"):
        try:
            expiry = datetime.fromisoformat(str(item["expiryDate"]).replace("Z", "+00:00"))
            if expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=UTC)
            if expiry <= datetime.now(UTC):
                return None
        except ValueError:
            return None
    try:
        return JobInput(
            source="jobicy",
            external_id=str(item.get("id") or ""),
            title=str(item.get("jobTitle") or ""),
            company=str(item.get("companyName") or ""),
            location=f"Remoto — {region}",
            url=validate_public_https_url(str(item.get("url") or ""), ("jobicy.com",)),
            description=(
                f"Elegibilidade declarada: {geo}. Nível: {item.get('jobLevel') or ''}. "
                + _text(item.get("jobDescription") or item.get("jobExcerpt"))
            ),
            published_at=str(item.get("pubDate") or ""),
        )
    except ValueError:
        return None


class JobicyPlugin(JobPlugin):
    """API oficial pública. Links originais e atribuição são preservados."""

    name = "jobicy"
    display_name = "Jobicy — remoto internacional"
    allowed_hosts = ("jobicy.com",)
    _lock = Lock()
    _cached: tuple[JobInput, ...] | None = None
    _expires = 0.0
    _failed_until = 0.0

    def prepare_entry_url(self, entry_url: str) -> str:
        safe_url = validate_public_https_url(entry_url, self.allowed_hosts)
        if safe_url != _FEED_URL:
            raise ValueError("Use a consulta pública configurada do Jobicy.")
        return safe_url

    def collect(self, browser: Browser, entry_url: str) -> list[JobInput]:
        self.prepare_entry_url(entry_url)
        cls = type(self)
        with cls._lock:
            now = monotonic()
            if cls._cached is not None and now < cls._expires:
                return list(cls._cached)
            if now < cls._failed_until:
                raise RuntimeError("Jobicy temporariamente indisponível; aguarde uma hora.")
            # Não execute novas sincronizações automáticas antes de uma hora.
            cls._failed_until = now + _CACHE_SECONDS
            jobs: dict[str, JobInput] = {}
            cursors: set[str] = set()
            url = _FEED_URL
            for _ in range(_MAX_PAGES):
                payload = browser.fetch_json(url, allowed_hosts=self.allowed_hosts)
                if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
                    raise ValueError("Resposta pública do Jobicy inválida.")
                for item in payload["jobs"][:50]:
                    job = _job(item)
                    if job is not None:
                        jobs[job.external_id] = job
                cursor = payload.get("nextCursor")
                if not payload.get("hasMore") or not cursor:
                    break
                if not isinstance(cursor, str) or cursor in cursors or len(cursor) > 1400:
                    break
                cursors.add(cursor)
                url = _FEED_URL + "&" + urlencode({"cursor": cursor})
            cls._cached = tuple(jobs.values())
            cls._expires = monotonic() + _CACHE_SECONDS
            return list(cls._cached)
