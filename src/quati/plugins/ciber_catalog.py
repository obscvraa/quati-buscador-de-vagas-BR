"""Read-only integration with the daily Quem Contrata Ciber public dataset."""
from __future__ import annotations

import base64
import binascii
import json
import re
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from threading import Lock
from time import monotonic
from urllib.parse import parse_qsl, urlsplit

from quati.core.browser.interface import Browser
from quati.core.browser.url_safety import host_is_allowed, validate_public_https_url
from quati.domain import JobInput
from quati.domain.job_links import job_link_identity

from .base import JobPlugin

_BASE = "https://api.github.com/repos/marianabsctba/Quem_Contrata_Ciber/contents/dados/"
_COMPANIES = _BASE + "empresas.json?ref=main"
_JOBS = _BASE + "vagas.json?ref=main"
_MAX_AGE = timedelta(days=7)
_MAX_FILE = 1_000_000
_MAX_COMPANIES = 1_000
_MAX_JOBS = 10_000
_CACHE_SECONDS = 1800
_HOSTS = ("api.github.com",)
_ATS_PATHS = {
    "gupy.io": r"/jobs/\d+/?",
    "inhire.app": r"/vagas/[0-9a-fA-F-]{36}(?:/[^/]+)?/?",
    "solides.com.br": r"/vaga/\d+/?",
    "greenhouse.io": r"/[^/]+/jobs/\d+/?",
    "lever.co": r"/[^/]+/[0-9a-fA-F-]{36}/?",
    "ashbyhq.com": r"/[^/]+/[0-9a-fA-F-]{36}/?",
    "smartrecruiters.com": r"/[^/]+/\d+[^/]*/?",
    "myworkdayjobs.com": r"/(?:[^/]+/)*job/[^?]+",
    "quickin.io": r"/[^/]+/jobs/[0-9a-fA-F]{24}/?",
    "oraclecloud.com": r"/hcmUI/CandidateExperience/[^/]+/sites/[^/]+/job/\d+/?",
    "recruitee.com": r"/o/[^/]+/?",
    "workable.com": r"/j/[a-zA-Z0-9]+/?",
    "breezy.hr": r"/p/[^/]+/?",
    "bamboohr.com": r"/careers/\d+/?",
}


def _field(item: dict, key: str) -> str:
    value = item.get(key)
    return value.strip() if isinstance(value, str) else ""


def _fresh(value: object, today: date) -> bool:
    if not isinstance(value, str):
        return False
    try:
        observed = date.fromisoformat(value)
    except ValueError:
        return False
    return today - _MAX_AGE <= observed <= today


def _read_document(browser: Browser, endpoint: str, path: str) -> object:
    # The GitHub Contents API returns JSON, unlike the raw text endpoint.
    result = browser.fetch_json(
        endpoint, allowed_hosts=_HOSTS, headers={"accept": "application/vnd.github+json"}
    )
    if (
        not isinstance(result, dict)
        or result.get("path") != path
        or result.get("encoding") != "base64"
        or not isinstance(result.get("content"), str)
        or type(result.get("size")) is not int
        or not 0 < result["size"] <= _MAX_FILE
        or len(result["content"]) > 1_400_000
    ):
        raise ValueError("Arquivo público do catálogo de empresas inválido.")
    try:
        decoded = base64.b64decode("".join(result["content"].split()), validate=True)
        if len(decoded) != result["size"]:
            raise ValueError("Tamanho do arquivo público inválido.")
        return json.loads(decoded.decode("utf-8"))
    except (UnicodeError, binascii.Error, json.JSONDecodeError) as exc:
        raise ValueError("JSON do catálogo de empresas inválido.") from exc


def _application_url(item: dict, company: dict) -> str:
    url = validate_public_https_url(_field(item, "url"))
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    params = parse_qsl(parsed.query, keep_blank_values=True)
    allowed = any(
        host_is_allowed(host, (domain,)) and re.fullmatch(pattern, parsed.path)
        for domain, pattern in _ATS_PATHS.items()
    )
    # Some Greenhouse employers publish the ID on their own careers domain.
    platform = company.get("plataforma")
    if not allowed and isinstance(platform, dict) and platform.get("nome") == "greenhouse":
        account = _field(platform, "conta")
        ids = {value for key, value in params if key == "gh_jid"}
        company_hosts = set()
        for field in ("site", "vagas"):
            try:
                company_hosts.add(urlsplit(validate_public_https_url(
                    _field(company, field)
                )).hostname)
            except ValueError:
                continue
        if (
            host in company_hosts and len(ids) == 1 and re.fullmatch(r"\d+", next(iter(ids)))
            and re.fullmatch(r"[a-zA-Z0-9_-]+", account)
        ):
            # Keep an official ATS link rather than trusting arbitrary destinations.
            job_id = next(iter(ids))
            return f"https://job-boards.greenhouse.io/{account}/jobs/{job_id}"
    if not allowed:
        raise ValueError("Destino de candidatura não reconhecido no catálogo.")
    # Drop tracking and other query parameters; these paths already identify the job.
    return parsed._replace(query="", path=parsed.path.rstrip("/")).geturl()


def parse_ciber_catalog(
    companies: object, snapshot: object, *, today: date | None = None
) -> list[JobInput]:
    today = today or datetime.now(UTC).date()
    if (
        not isinstance(companies, list) or len(companies) > _MAX_COMPANIES
        or not isinstance(snapshot, dict)
        or not isinstance(snapshot.get("empresas"), dict)
        or not isinstance(snapshot.get("mercado"), dict)
    ):
        raise ValueError("Estrutura do catálogo de empresas inválida.")
    try:
        published = datetime.fromisoformat(_field(snapshot, "atualizado")).date()
    except ValueError as exc:
        raise ValueError("Data do catálogo de empresas inválida.") from exc
    if not _fresh(published.isoformat(), today):
        raise ValueError("Catálogo de empresas desatualizado.")

    names = {
        _field(company, "id"): company for company in companies
        if isinstance(company, dict) and _field(company, "id") and _field(company, "nome")
    }
    jobs: dict[str, JobInput] = {}

    def add(rows: object, company: dict, read_on: object) -> None:
        if not _fresh(read_on, today) or not isinstance(rows, list):
            return
        for item in rows[:_MAX_JOBS]:
            if len(jobs) >= _MAX_JOBS:
                return
            if not isinstance(item, dict) or item.get("fechada") or item.get("latam"):
                continue
            try:
                url = _application_url(item, company)
                key = job_link_identity(url) or url
                job = JobInput(
                    source="quem_contrata_ciber",
                    external_id=sha256(key.encode()).hexdigest()[:32],
                    title=_field(item, "titulo"),
                    company=_field(company, "nome") or _field(item, "empresa"),
                    location=_field(item, "local"),
                    url=url,
                    description="Modalidade: Remoto." if item.get("remoto") is True else "",
                )
            except ValueError:
                continue
            # Prefer the catalog's human-curated company name over the market copy.
            jobs.setdefault(key, job)

    for company_id, record in snapshot["empresas"].items():
        if company_id in names and isinstance(record, dict):
            add(record.get("vagas"), names[company_id], record.get("lido"))
    for source in ("gupy", "solides", "inhire"):
        record = snapshot["mercado"].get(source)
        if isinstance(record, dict):
            add(record.get("vagas"), {}, record.get("lido"))
    return list(jobs.values())


class CiberCatalogPlugin(JobPlugin):
    name = "quem_contrata_ciber"
    display_name = "Quem Contrata Ciber — catálogo de empresas"
    allowed_hosts = _HOSTS
    _lock = Lock()
    _cache: tuple[JobInput, ...] | None = None
    _expires = 0.0
    _failed_until = 0.0

    def prepare_entry_url(self, entry_url: str) -> str:
        if entry_url != _JOBS:
            raise ValueError("Use somente o catálogo público Quem Contrata Ciber.")
        return entry_url

    def collect(self, browser: Browser, entry_url: str) -> list[JobInput]:
        self.prepare_entry_url(entry_url)
        cls = type(self)
        with cls._lock:
            now = monotonic()
            if cls._cache is not None and now < cls._expires:
                return list(cls._cache)
            if now < cls._failed_until:
                raise RuntimeError("Catálogo de empresas temporariamente indisponível.")
            cls._failed_until = now + 300
            companies = _read_document(browser, _COMPANIES, "dados/empresas.json")
            snapshot = _read_document(browser, _JOBS, "dados/vagas.json")
            jobs = parse_ciber_catalog(companies, snapshot)
            cls._cache = tuple(jobs)
            cls._expires = monotonic() + _CACHE_SECONDS
            cls._failed_until = 0.0
            return list(jobs)
