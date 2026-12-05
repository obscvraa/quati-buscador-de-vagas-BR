"""Native JobSpy-compatible records. No network or external code execution.

Adapted from JobSpy's JobPost/Location serializers and record formats
(speedyapply/JobSpy, c1be997b61d6acefec8328f5f56c968ceef7e28a).
Copyright (c) 2023 Cullen Watson. MIT; see THIRD_PARTY_NOTICES.md.
"""
from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from urllib.parse import parse_qs, urlencode, urlsplit

from bs4 import BeautifulSoup

from quati.core.browser.url_safety import host_is_allowed, validate_public_https_url
from quati.domain import JobInput
from quati.domain.job import clean_text, normalize_publication_date
from quati.storage import SQLiteJobRepository

MAX_BYTES = 8 * 1024 * 1024
MAX_ROWS = 5000
FORMATS = ("csv", "json", "jsonl")
# Site names and location serialization follow JobSpy's model and records.py.
SITE_HOSTS = {
    "linkedin": ("linkedin.com",),
    "indeed": ("indeed.com",),
    "glassdoor": ("glassdoor.com", "glassdoor.com.br", "glassdoor.co.uk"),
    "zip_recruiter": ("ziprecruiter.com",),
    "google": ("google.com", "google.com.br"),
    "seek": ("seek.com", "seek.co.nz", "jobstreet.com", "jobsdb.com"),
    "bayt": ("bayt.com",),
    "naukri": ("naukri.com",),
    "bdjobs": ("bdjobs.com",),
    "hellowork": ("hellowork.com",),
}
_ATS_HOSTS = {
    "gupy": ("gupy.io",),
    "solides": ("solides.com.br", "solides.jobs"),
    "greenhouse": ("greenhouse.io",),
    "lever": ("lever.co",),
    "ashby": ("ashbyhq.com",),
    "workday": ("myworkdayjobs.com",),
    "smartrecruiters": ("smartrecruiters.com",),
}
_JOB_TYPES = {
    "fulltime": "Tempo integral", "parttime": "Meio período", "contract": "Contrato",
    "temporary": "Temporário", "internship": "Estágio", "perdiem": "Diária",
    "volunteer": "Voluntariado", "other": "Outro",
}
_INTERVALS = {
    "hourly": "hora", "daily": "dia", "weekly": "semana",
    "monthly": "mês", "yearly": "ano",
}


def _text(value: object, limit: int = 500) -> str:
    if not isinstance(value, str):
        return ""
    result = clean_text(value, max_length=limit)
    return "" if result.lower() in {"nan", "none", "null", "<na>"} else result


def _location(value: object) -> str:
    if isinstance(value, dict):
        return ", ".join(
            part for name in ("city", "state", "country") if (part := _text(value.get(name)))
        )
    return _text(value)


def _amount(value: object) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    if len(str(value)) > 40:
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return number if number.is_finite() and 0 < number <= 10**10 else None


def _salary(record: dict) -> str:
    low, high = (_amount(record.get(name)) for name in ("min_amount", "max_amount"))
    currency = _text(record.get("currency"), 3).upper()
    period = _INTERVALS.get(_text(record.get("interval")).lower())
    if (low is None and high is None) or not re.fullmatch(r"[A-Z]{3}", currency) or not period:
        return ""
    if low is not None and high is not None and low > high:
        return ""
    origin = _text(record.get("salary_source")).lower()
    qualifier = {
        "direct_data": "informado pela fonte",
        "description": "extraído da descrição",
        "estimated": "estimativa do portal",
    }.get(origin, "origem não informada")
    if low is not None and high is not None and low != high:
        amount = f"{low:.2f} a {high:.2f}"
    else:
        amount = f"{low if low is not None else high:.2f}"
    return f"Remuneração ({qualifier}): {currency} {amount}/{period}."


def _identity(site: str, url: str) -> tuple[str, str, str]:
    safe = validate_public_https_url(url)
    p = urlsplit(safe)
    host = p.hostname or ""
    # Google Jobs may refer to another recognized board; retain the actual origin.
    if site == "google":
        for name, hosts in {**SITE_HOSTS, **_ATS_HOSTS}.items():
            if name != "google" and host_is_allowed(host, hosts):
                site = name
                break
    hosts = SITE_HOSTS.get(site) or _ATS_HOSTS.get(site)
    if not hosts or not host_is_allowed(host, hosts):
        raise ValueError("Origem do anúncio não reconhecida.")
    query = parse_qs(p.query)
    if site == "linkedin":
        match = re.fullmatch(r"/jobs/view/(?:[^/]*-)?(\d+)/?", p.path)
        if not match:
            raise ValueError("Link LinkedIn não é de uma vaga.")
        job_id = match[1]
        return site, job_id, f"https://www.linkedin.com/jobs/view/{job_id}"
    if site == "indeed":
        ids = query.get("jk", [])
        if (p.path != "/viewjob" or len(ids) != 1
                or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", ids[0])):
            raise ValueError("Link Indeed não é de uma vaga.")
        return site, ids[0], f"https://{host}/viewjob?" + urlencode({"jk": ids[0]})
    if site == "glassdoor":
        ids = query.get("jl", query.get("jobListingId", []))
        if len(ids) == 1 and ids[0].isdigit() and "/job-listing/" in p.path.lower():
            return site, ids[0], f"https://{host}/job-listing/j?" + urlencode({"jl": ids[0]})
        if not ("/job-listing/" in p.path.lower() or "/job/" in p.path.lower()):
            raise ValueError("Link Glassdoor não é de uma vaga.")
    if site == "google":
        raise ValueError("O resultado Google precisa apontar para um portal de vagas reconhecido.")
    # Keep required parameters on other sources; strip only known tracking fields.
    params = [
        (k, v) for k, values in query.items() for v in values
        if not k.lower().startswith("utm_") and k.lower() not in {"trk", "refid", "trackingid"}
    ]
    safe = p._replace(query=urlencode(params)).geturl()
    return site, sha256(safe.encode()).hexdigest()[:32], safe


def record_to_job(record: object) -> JobInput:
    if not isinstance(record, dict):
        raise ValueError("Registro inválido.")
    source = _text(record.get("site")).lower()
    if source not in SITE_HOSTS:
        raise ValueError("Fonte JobSpy desconhecida.")
    source, job_id, url = _identity(source, _text(record.get("job_url"), 2048))
    description = BeautifulSoup(
        _text(record.get("description"), 100_000), "html.parser"
    )
    for element in description(["script", "style", "noscript", "iframe", "object"]):
        element.decompose()
    metadata = []
    level = _text(record.get("job_level"), 80)
    if level:
        metadata.append(f"Nível declarado no registro: {level}.")
    mode = _text(record.get("work_from_home_type")).lower()
    if mode in {"hybrid", "híbrido", "hibrido"}:
        metadata.append("Modalidade: Híbrido.")
    elif mode in {"onsite", "on-site", "presencial"}:
        metadata.append("Modalidade: Presencial.")
    elif mode in {"remote", "remoto"} or str(record.get("is_remote")).lower() == "true":
        metadata.append("Modalidade: Remoto.")
    types = record.get("job_type")
    types = types if isinstance(types, list) else _text(types).split(",")
    labels = [_JOB_TYPES[t.strip().lower()] for t in types
              if isinstance(t, str) and t.strip().lower() in _JOB_TYPES]
    if labels:
        metadata.append("Contratação: " + ", ".join(dict.fromkeys(labels)) + ".")
    if salary := _salary(record):
        metadata.append(salary)
    # Do not import emails, logos, company profile, or direct redirects.
    return JobInput(
        source=source, external_id=job_id, title=_text(record.get("title")),
        company=_text(record.get("company")) or "Não informado",
        location=_location(record.get("location")), url=url,
        description=" ".join([*metadata, description.get_text(" ", strip=True)]),
        published_at=normalize_publication_date(_text(record.get("date_posted"), 100)),
    )


@dataclass(frozen=True, slots=True)
class ParsedRecords:
    jobs: tuple[JobInput, ...]
    rows: int
    rejected: int
    duplicates: int


def parse_records(data: bytes, format_name: str) -> ParsedRecords:
    if len(data) > MAX_BYTES or format_name not in FORMATS:
        raise ValueError("Use CSV, JSON ou JSONL de até 8 MB.")
    try:
        text = data.decode("utf-8-sig")
        if format_name == "csv":
            reader = csv.DictReader(io.StringIO(text, newline=""))
            if not reader.fieldnames or not {"site", "title", "job_url"} <= set(reader.fieldnames):
                raise ValueError("CSV sem as colunas site, title e job_url.")
            rows = reader
        elif format_name == "json":
            rows = json.loads(text)
            if not isinstance(rows, list):
                raise ValueError("JSON deve conter uma lista de anúncios.")
        else:
            rows = (json.loads(line) for line in text.splitlines() if line.strip())
        jobs = {}
        rejected = duplicates = total = 0
        for total, record in enumerate(rows, 1):
            if total > MAX_ROWS:
                raise ValueError("Máximo de 5.000 registros por arquivo.")
            try:
                job = record_to_job(record)
            except (ValueError, TypeError):
                rejected += 1
                continue
            key = (job.source, job.external_id)
            if key in jobs:
                duplicates += 1
                previous = jobs[key]
                if len(previous.description) > len(job.description):
                    job = replace(job, description=previous.description)
            jobs[key] = job
    except (UnicodeError, csv.Error, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("Arquivo inválido ou estrutura excessivamente complexa.") from exc
    return ParsedRecords(tuple(jobs.values()), total, rejected, duplicates)


def store_records(repository: SQLiteJobRepository, parsed: ParsedRecords) -> tuple[int, ...]:
    run = repository.start_run("jobspy_import", "Importação local de anúncios")
    try:
        outcomes = [repository.upsert_with_result(job, run_id=run.id) for job in parsed.jobs]
        repository.finish_run(
            run.id, found_count=len(outcomes), collected_count=parsed.rows,
            inserted_count=sum(item.inserted for item in outcomes),
            updated_count=sum(item.updated for item in outcomes),
            rejection_counts={"Registro inválido": parsed.rejected, "Duplicado": parsed.duplicates},
        )
    except Exception:
        repository.finish_run(run.id, error_message="Falha ao gravar a importação local.")
        raise
    return tuple(item.job_id for item in outcomes)
