from __future__ import annotations

from datetime import UTC, datetime
from threading import Lock
from time import monotonic
from urllib.parse import parse_qs, urlencode, urlsplit

from quati.core.browser.interface import Browser
from quati.core.browser.url_safety import validate_public_https_url
from quati.domain import JobInput

from .base import JobPlugin
from .jobicy import _text

_ENDPOINT = "https://himalayas.app/jobs/api/search"
_CACHE_SECONDS = 3600
_MAX_PAGES = 3
_BRAZIL_TIMEZONES = {-5, -4, -3, -2}


def _job(item: object) -> JobInput | None:
    if not isinstance(item, dict):
        return None
    countries = item.get("locationRestrictions")
    zones = item.get("timezoneRestrictions")
    if not isinstance(countries, list) or not isinstance(zones, list):
        return None
    if countries and "Brazil" not in countries:
        return None
    if zones and not any(isinstance(z, (float, int)) and z in _BRAZIL_TIMEZONES for z in zones):
        return None
    region = "Global" if not countries and not zones else "Brasil"
    try:
        expires = datetime.fromtimestamp(int(item["expiryDate"]), UTC)
        updated = datetime.fromtimestamp(int(item["pubDate"]), UTC)
        if expires <= datetime.now(UTC):
            return None
        level = item.get("seniority")
        level_text = ", ".join(str(value) for value in level) if isinstance(level, list) else ""
        return JobInput(
            source="himalayas",
            external_id=str(item.get("guid") or ""),
            title=str(item.get("title") or ""),
            company=str(item.get("companyName") or ""),
            location=f"Remoto — {region}",
            url=validate_public_https_url(
                str(item.get("applicationLink") or ""), ("himalayas.app",)
            ),
            description=(
                f"Elegibilidade declarada: {region}. Nível: {level_text}. "
                + _text(item.get("description") or item.get("excerpt"))
            ),
            # Documentation defines pubDate as last update, not original publication.
            published_at="",
            updated_at=updated.isoformat(),
            expires_at=expires.isoformat(),
        )
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return None


class HimalayasPlugin(JobPlugin):
    name = "himalayas"
    display_name = "Himalayas"
    allowed_hosts = ("himalayas.app",)
    _lock = Lock()
    _cache: dict[str, tuple[float, tuple[JobInput, ...]]] = {}
    _failed_until = 0.0

    def prepare_entry_url(self, entry_url: str) -> str:
        safe = validate_public_https_url(entry_url, self.allowed_hosts)
        parsed = urlsplit(safe)
        query = parse_qs(parsed.query)
        if (
            parsed.scheme + "://" + parsed.netloc + parsed.path != _ENDPOINT
            or set(query) != {"q", "country", "sort", "page"}
            or query["country"] != ["BR"] or query["sort"] != ["recent"]
            or query["page"] != ["1"] or len(query["q"]) != 1
            or len(query["q"][0]) > 300
        ):
            raise ValueError("Use a pesquisa oficial do Himalayas com country=BR.")
        return _ENDPOINT + "?" + urlencode({
            "q": query["q"][0], "country": "BR", "sort": "recent", "page": 1,
        })

    def collect(self, browser: Browser, entry_url: str) -> list[JobInput]:
        url = self.prepare_entry_url(entry_url)
        cls = type(self)
        with cls._lock:
            now = monotonic()
            cached = cls._cache.get(url)
            if cached and cached[0] > now:
                return [job for job in cached[1] if job.expires_at > datetime.now(UTC).isoformat()]
            if now < cls._failed_until:
                raise RuntimeError("Himalayas temporariamente indisponível.")
            jobs = {}
            try:
                for page in range(1, _MAX_PAGES + 1):
                    payload = browser.fetch_json(
                        url.rsplit("page=", 1)[0] + f"page={page}",
                        allowed_hosts=self.allowed_hosts,
                    )
                    if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
                        raise ValueError("Resposta Himalayas inválida.")
                    batch = payload["jobs"]
                    for item in batch[:20]:
                        job = _job(item)
                        if job:
                            jobs[job.external_id] = job
                    if len(batch) < 20 or page * 20 >= int(payload.get("totalCount") or 0):
                        break
            except (ValueError, RuntimeError):
                cls._failed_until = now + _CACHE_SECONDS
                raise
            cls._cache = {
                key: value for key, value in cls._cache.items() if value[0] > now
            }
            if len(cls._cache) >= 32:
                cls._cache.pop(next(iter(cls._cache)))
            cls._cache[url] = (now + _CACHE_SECONDS, tuple(jobs.values()))
            return list(jobs.values())
