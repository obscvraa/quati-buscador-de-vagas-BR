"""Bounded read-only collection from the public Remotar listings."""
from __future__ import annotations

from datetime import UTC, datetime
from time import sleep
from urllib.parse import urlencode

from bs4 import BeautifulSoup

from quati.core.browser.interface import Browser
from quati.core.browser.url_safety import validate_public_https_url
from quati.domain import JobInput
from quati.domain.job import publication_datetime

from .base import JobPlugin

_ENDPOINT = "https://api.remotar.com.br/jobs"
_MAX_PAGES = 3


class RemotarPlugin(JobPlugin):
    name = "remotar"
    display_name = "Remotar"
    allowed_hosts = ("remotar.com.br",)

    def prepare_entry_url(self, entry_url: str) -> str:
        if validate_public_https_url(entry_url, self.allowed_hosts) != _ENDPOINT:
            raise ValueError("Use o endereço público configurado da Remotar.")
        return _ENDPOINT

    def collect(self, browser: Browser, entry_url: str) -> list[JobInput]:
        self.prepare_entry_url(entry_url)
        jobs = {}
        for page in range(1, _MAX_PAGES + 1):
            if page > 1:
                sleep(1)
            payload = browser.fetch_json(
                _ENDPOINT + "?" + urlencode({"page": page}), allowed_hosts=self.allowed_hosts,
            )
            if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
                raise ValueError("Resposta Remotar inválida.")
            for item in payload["data"][:50]:
                job = self.parse_job(item)
                if job:
                    jobs[job.external_id] = job
            meta = payload.get("meta")
            last = meta.get("last_page") if isinstance(meta, dict) else None
            if len(payload["data"]) < 50 or isinstance(last, int) and page >= last:
                break
        return list(jobs.values())

    @staticmethod
    def parse_job(item: object) -> JobInput | None:
        if not isinstance(item, dict) or item.get("active") is not True or item.get("expired"):
            return None
        if not item.get("id"):
            return None
        # Only known external destinations are retained; do not request or follow these URLs.
        try:
            url = validate_public_https_url(str(item.get("externalLink") or ""), (
                "remotar.com.br", "gupy.io", "solides.com.br", "solides.jobs",
                "greenhouse.io", "lever.co", "ashbyhq.com", "workable.com",
                "myworkdayjobs.com", "recruitee.com", "inhire.app", "smartrecruiters.com",
            ))
            expiry = publication_datetime(str(item.get("expiresAt") or ""))
            if expiry and expiry <= datetime.now(UTC):
                return None
            company = item.get("company")
            company = company if isinstance(company, dict) else {}
            mode = {"remote": "Remoto", "hybrid": "Híbrido", "onsite": "Presencial"}.get(
                str(item.get("type") or ""), ""
            )
            requirements = item.get("jobRequirements") or []
            if not isinstance(requirements, list):
                requirements = []
            description = " ".join([
                str(item.get("subtitle") or ""), str(item.get("description") or ""),
                *(str(row.get("description") or "") for row in requirements[:100]
                  if isinstance(row, dict)),
            ])
            return JobInput(
                source="remotar", external_id=str(item["id"]), title=str(item.get("title") or ""),
                company=str(item.get("companyDisplayName") or company.get("name") or ""),
                url=url, location=", ".join(
                    str(item[key]) for key in ("city", "state") if item.get(key)
                ),
                description=BeautifulSoup(description[:100_000], "html.parser").get_text(
                    " ", strip=True
                ) + (f" Modalidade: {mode}." if mode else ""),
                published_at=str(item.get("createdAt") or ""),
                expires_at=expiry.isoformat() if expiry else "",
            )
        except (TypeError, ValueError):
            return None
