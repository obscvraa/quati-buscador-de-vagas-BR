"""Bounded public HTML listings for LinkedIn and Glassdoor.

No account sessions, redirects, private APIs, or retries after refusals.
"""
from __future__ import annotations

import re
from dataclasses import replace
from threading import Lock
from time import monotonic, sleep
from urllib.parse import unquote, urlsplit

import httpx
from bs4 import BeautifulSoup

from quati.core.browser.interface import Browser
from quati.core.browser.url_safety import (
    validate_public_hostname_resolution,
    validate_public_https_url,
)
from quati.domain import JobInput
from quati.services.jobspy_html import parse_saved_html
from quati.services.jobspy_records import record_to_job

from .base import JobPlugin
from .jsearch import direct_application_url

_MAX_BYTES = 8 * 1024 * 1024
_HEADERS = {"User-Agent": "QUATI/0.3 (local job search)"}


def _text(card, selector: str) -> str:
    node = card.select_one(selector)
    return node.get_text(" ", strip=True) if node else ""


def _direct_link(card) -> str:
    # Only explicit application anchors inside this job card. Do not follow them.
    for anchor in card.select(
        'a[data-test="apply-link"][href], a[data-test="job-apply-link"][href], '
        'a.apply-button[href], a[data-test="apply-button"][href]'
    ):
        try:
            return direct_application_url(str(anchor.get("href", "")))
        except ValueError:
            continue
    return ""


def parse_linkedin_listings(html: bytes) -> list[JobInput]:
    jobs = parse_saved_html(html, "linkedin").jobs
    soup = BeautifulSoup(html, "html.parser")
    direct = {}
    for card in soup.select(".base-search-card")[:100]:
        job_id = str(card.get("data-entity-urn", "")).split(":")[-1]
        if url := _direct_link(card):
            direct[job_id] = url
    return [
        replace(job, url=direct[job.external_id]) if job.external_id in direct else job
        for job in jobs
    ]


def parse_glassdoor_listings(html: bytes) -> list[JobInput]:
    soup = BeautifulSoup(html, "html.parser")
    jobs = {}
    for card in soup.select('[data-test="jobListing"][data-jobid]')[:100]:
        anchor = card.select_one('a[data-test="job-title"][href]')
        if anchor is None:
            continue
        try:
            job = record_to_job({
                "site": "glassdoor", "job_url": str(anchor.get("href", "")),
                "title": anchor.get_text(" ", strip=True),
                "company": _text(card, '[class*="compactEmployerName"]'),
                "location": _text(card, '[data-test="emp-location"]'),
                "description": _text(card, '[data-test="descSnippet"]'),
                "date_posted": _text(card, '[data-test="job-age"]'),
            })
            if job.external_id != str(card.get("data-jobid", "")):
                continue
            if url := _direct_link(card):
                job = replace(job, url=url)
            jobs[job.external_id] = job
        except (ValueError, TypeError):
            continue
    return list(jobs.values())


class _PublicListings(JobPlugin):
    _lock: Lock
    _last_request = 0.0
    _blocked_until = 0.0
    host: str

    def parse_listings(self, html: bytes) -> list[JobInput]:
        raise NotImplementedError

    def collect(self, browser: Browser, entry_url: str) -> list[JobInput]:
        url = self.prepare_entry_url(entry_url)
        cls = type(self)
        with cls._lock:
            if monotonic() < cls._blocked_until:
                raise RuntimeError("Fonte temporariamente indisponível após recusa de acesso.")
            validate_public_hostname_resolution(self.host)
            sleep(max(0.0, 3.0 - (monotonic() - cls._last_request)))
            cls._last_request = monotonic()
            try:
                with httpx.Client(
                    timeout=15, follow_redirects=False, trust_env=False, headers=_HEADERS,
                ) as client:
                    with client.stream("GET", url) as response:
                        if response.status_code != 200:
                            raise RuntimeError(
                                "A fonte pública recusou a consulta "
                                f"(HTTP {response.status_code})."
                            )
                        if "text/html" not in response.headers.get("content-type", "").lower():
                            raise ValueError("Formato de listagem pública inesperado.")
                        body = bytearray()
                        for chunk in response.iter_bytes():
                            body.extend(chunk)
                            if len(body) > _MAX_BYTES:
                                raise ValueError("Listagem pública excede o limite.")
                jobs = self.parse_listings(bytes(body))
                if not jobs:
                    raise RuntimeError("Listagem pública sem anúncios reconhecidos.")
                return jobs
            except (RuntimeError, ValueError, httpx.HTTPError) as exc:
                cls._blocked_until = monotonic() + 3600
                if isinstance(exc, httpx.HTTPError):
                    raise RuntimeError("Falha na consulta pública.") from exc
                raise


class LinkedInPublicPlugin(_PublicListings):
    name = "linkedin"
    display_name = "LinkedIn"
    host = "br.linkedin.com"
    allowed_hosts = (host,)
    _lock = Lock()

    def prepare_entry_url(self, entry_url: str) -> str:
        safe = validate_public_https_url(entry_url, self.allowed_hosts)
        parsed = urlsplit(safe)
        if parsed.hostname != self.host or parsed.query or not re.fullmatch(
            r"/jobs/[a-z0-9-]{1,160}-vagas/?", parsed.path
        ):
            raise ValueError("Use a listagem pública brasileira do LinkedIn.")
        return safe

    def parse_listings(self, html: bytes) -> list[JobInput]:
        return parse_linkedin_listings(html)


class GlassdoorPublicPlugin(_PublicListings):
    name = "glassdoor"
    display_name = "Glassdoor"
    host = "www.glassdoor.com.br"
    allowed_hosts = (host,)
    _lock = Lock()

    def prepare_entry_url(self, entry_url: str) -> str:
        safe = validate_public_https_url(entry_url, self.allowed_hosts)
        parsed = urlsplit(safe)
        match = re.fullmatch(
            r"/Vaga/([a-z0-9-]{1,160})-vagas-SRCH_KO0,(\d{1,3})\.htm",
            unquote(parsed.path),
        )
        if parsed.hostname != self.host or parsed.query or not match:
            raise ValueError("Use a listagem pública brasileira do Glassdoor.")
        if int(match[2]) != len(match[1]):
            raise ValueError("Termo de busca Glassdoor inválido.")
        return safe

    def parse_listings(self, html: bytes) -> list[JobInput]:
        return parse_glassdoor_listings(html)
