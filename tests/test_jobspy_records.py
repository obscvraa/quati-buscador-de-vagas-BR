import json
from pathlib import Path

import pytest

from quati.ai.matching import detect_seniority, detect_work_mode
from quati.services.jobspy_html import parse_saved_html
from quati.services.jobspy_records import (
    MAX_BYTES,
    parse_records,
    record_to_job,
    store_records,
)
from quati.storage import SQLiteJobRepository


def row(**kwargs):
    record = {
        "site": "linkedin",
        "title": "Assistente Administrativo",
        "company": "Empresa A",
        "job_url": "https://www.linkedin.com/jobs/view/assistente-administrativo-123?trk=x",
        "location": {"city": "Itu", "state": "SP", "country": "Brasil"},
        "description": "<p>Atividades administrativas</p><script>ignore()</script>",
        "job_level": "entry level",
        "work_from_home_type": "hybrid",
        "is_remote": True,
        "currency": "BRL",
        "interval": "monthly",
        "min_amount": 2500,
        "max_amount": 3500,
        "salary_source": "estimated",
        "emails": ["private@example.invalid"],
        "date_posted": "2026-12-01",
    }
    record.update(kwargs)
    return record


def test_native_record_normalization():
    job = record_to_job(row())
    assert job.external_id == "123"
    assert job.url == "https://www.linkedin.com/jobs/view/123"
    assert job.location == "Itu, SP, Brasil"
    assert "Híbrido" in job.description
    assert "Modalidade: Remoto" not in job.description
    assert "estimativa do portal" in job.description
    assert "BRL 2500.00 a 3500.00/mês" in job.description
    assert "ignore()" not in job.description
    assert "private@example.invalid" not in job.description
    assert detect_seniority(job) == "Júnior"
    assert detect_work_mode(job) == "Híbrido"


def test_import_formats_and_deduplication(tmp_path: Path):
    first = row()
    second = row(job_url="https://br.linkedin.com/jobs/view/123?refId=z")
    third = row(site="google", job_url="https://br.indeed.com/viewjob?jk=abc&from=google")
    bad = row(job_url="https://example.invalid/job/123")
    parsed = parse_records(json.dumps([first, second, third, bad]).encode(), "json")
    assert (parsed.rows, len(parsed.jobs), parsed.duplicates, parsed.rejected) == (4, 2, 1, 1)
    assert {job.source for job in parsed.jobs} == {"linkedin", "indeed"}
    assert len(parse_records(json.dumps(first).encode(), "jsonl").jobs) == 1
    csv_data = (
        "site,title,company,job_url\n"
        "linkedin,Assistente,Empresa,https://www.linkedin.com/jobs/view/123\n"
    )
    assert len(parse_records(csv_data.encode(), "csv").jobs) == 1
    repo = SQLiteJobRepository(tmp_path / "test.sqlite3")
    try:
        ids = store_records(repo, parsed)
        assert store_records(repo, parsed) == ids
        assert len(repo.list_jobs_by_ids(ids)) == 2
        run = repo.list_runs()[0]
        assert run.found_count == 2 and run.collected_count == 4
        assert run.rejection_counts == {"Registro inválido": 1, "Duplicado": 1}
    finally:
        repo.close()


@pytest.mark.parametrize("url", [
    "http://www.linkedin.com/jobs/view/123",
    "https://linkedin.com.example.invalid/jobs/view/123",
    "https://www.linkedin.com/in/123",
    "https://www.linkedin.com/jobs/search/?keywords=assistente",
])
def test_rejects_invalid_destination(url):
    with pytest.raises(ValueError):
        record_to_job(row(job_url=url))


def test_rejects_large_or_malformed_files():
    with pytest.raises(ValueError):
        parse_records(b"x" * (MAX_BYTES + 1), "csv")
    with pytest.raises(ValueError):
        parse_records(b'{"site": "linkedin"}', "json")
    with pytest.raises(ValueError):
        parse_records(b"{bad}", "jsonl")
    with pytest.raises(ValueError):
        parse_records(b"x,y\n1,2", "csv")


def test_linkedin_saved_html_cards_and_details():
    html = b'''
    <div class="base-search-card" data-entity-urn="urn:li:jobPosting:123">
      <h3 class="base-search-card__title">Assistente ADM</h3>
      <h4 class="base-search-card__subtitle">Empresa A</h4>
      <span class="job-search-card__location">Itu, SP</span>
      <time datetime="2026-12-01"></time>
    </div>
    '''
    parsed = parse_saved_html(html, "linkedin")
    assert len(parsed.jobs) == 1
    assert parsed.jobs[0].external_id == "123"
    detail = b'''
    <link rel="canonical" href="https://www.linkedin.com/jobs/view/123">
    <h1 class="top-card-layout__title">Assistente</h1>
    <a class="topcard__org-name-link">Empresa A</a>
    <div class="show-more-less-html__markup">Descricao completa</div>
    <h3 class="description__job-criteria-subheader">Seniority level</h3>
    <span class="description__job-criteria-text">Entry level</span>
    '''
    job = parse_saved_html(detail, "linkedin").jobs[0]
    assert detect_seniority(job) == "Júnior"
    assert "Descricao completa" in job.description


def test_indeed_saved_html():
    html = b'''
    <div class="job_seen_beacon">
      <h2 class="jobTitle"><a data-jk="abc123">Assistente</a></h2>
      <span data-testid="company-name">Empresa A</span>
      <div data-testid="text-location">Itu, SP</div>
    </div>
    '''
    job = parse_saved_html(html, "indeed").jobs[0]
    assert job.external_id == "abc123"
    assert job.url == "https://br.indeed.com/viewjob?jk=abc123"


def test_google_links_only_recognized_board():
    with pytest.raises(ValueError):
        record_to_job(row(site="google", job_url="https://www.google.com/search?q=jobs"))
    job = record_to_job(row(site="google", job_url="https://br.indeed.com/viewjob?jk=abc"))
    assert job.source == "indeed"


def test_glassdoor_actual_jobspy_url():
    job = record_to_job(row(
        site="glassdoor", job_url="https://www.glassdoor.com.br/job-listing/j?jl=123&trk=x",
    ))
    assert job.external_id == "123"
    assert job.url == "https://www.glassdoor.com.br/job-listing/j?jl=123"


def test_discovery_parallel_by_source_and_serial_per_source(tmp_path, monkeypatch):
    from threading import Barrier, Lock

    from quati.plugins.base import JobPlugin
    from quati.services import discovery

    barrier = Barrier(2, timeout=5)
    lock = Lock()
    calls = {}

    class Plugin(JobPlugin):
        display_name = "Test"
        allowed_hosts = ("example.com",)

        def __init__(self, name):
            self.name = name

        def collect(self, browser, entry_url):
            with lock:
                number = calls.get(self.name, 0)
                calls[self.name] = number + 1
            if number == 0:
                barrier.wait()
            if self.name == "empregos":
                raise RuntimeError("A fonte pública recusou a consulta (HTTP 429).")
            return []

    targets = tuple(
        discovery.SearchTarget(source, f"https://example.com/jobs/{index}")
        for source in ("empregos", "mindsight") for index in range(2)
    )
    monkeypatch.setattr(discovery, "build_search_targets", lambda request: targets)
    monkeypatch.setattr(discovery, "build_company_targets", lambda request: ())
    repo = SQLiteJobRepository(tmp_path / "parallel.sqlite3")
    try:
        request = discovery.SearchRequest("assistente", sources=("empregos", "mindsight"))
        result = discovery.MultiSourceDiscovery(repo, None).collect(
            request, {source: Plugin(source) for source in request.sources},
        )
        assert calls == {"empregos": 1, "mindsight": 2}
        assert len(result.sources) == 3
        assert len(result.assisted) == 1
        assert len(repo.list_runs()) == 3
    finally:
        repo.close()
