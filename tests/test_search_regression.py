from datetime import UTC, datetime, timedelta
from pathlib import Path

from quati.domain import JobInput
from quati.plugins.base import JobPlugin
from quati.plugins.himalayas import HimalayasPlugin
from quati.plugins.remotive import RemotivePlugin
from quati.services.collector import JobCollector
from quati.services.discovery import (
    SearchRequest,
    build_search_targets,
    job_matches_result,
    job_rejection_reason,
)
from quati.storage import SQLiteJobRepository


def admin(title="Assistente Administrativo", **kwargs):
    fields = dict(
        source="empregos", external_id=title, title=title, company="Empresa",
        location="São Paulo, SP", url="https://www.empregos.com.br/vagas/1",
        published_at=datetime.now(UTC).isoformat(),
    )
    fields.update(kwargs)
    return JobInput(**fields)


def test_all_modalities_and_missing_level_no_longer_eliminate_exact_role():
    request = SearchRequest(
        "", roles=("assistente administrativo",), levels=("Pleno", "Sênior"),
        work_modes=("Presencial", "Híbrido", "Remoto"), sources=("empregos",),
    )
    assert job_matches_result(admin(), request)
    assert not job_matches_result(admin("Assistente Administrativo Júnior"), request)
    assert job_rejection_reason(admin("Analista de Segurança"), request) == "Cargo/palavras"


def test_strict_metadata_and_recency():
    request = SearchRequest(
        "", roles=("assistente administrativo",), levels=("Pleno",),
        work_modes=("Presencial", "Híbrido", "Remoto"), sources=("empregos",),
        include_unknown_metadata=False,
    )
    assert job_rejection_reason(admin(), request) == "Nível não informado"
    assert job_rejection_reason(
        admin("Assistente Administrativo Pleno", published_at=""), request
    ) == "Data não informada"
    old = (datetime.now(UTC) - timedelta(days=12)).isoformat()
    assert job_rejection_reason(
        admin("Assistente Administrativo Pleno", published_at=old), request
    ) == "Fora do período"


def test_remote_only_does_not_assume_unspecified_modality():
    request = SearchRequest(
        "assistente administrativo", sources=("empregos",), remote_only=True,
    )
    assert not job_matches_result(admin(), request)


class FixturePlugin(JobPlugin):
    name = "empregos"
    display_name = "Empregos"
    allowed_hosts = ("empregos.com.br",)

    def collect(self, browser, entry_url):
        return [admin(), admin("Assistente Administrativo Jr"), admin("Engenheiro de Software")]


def test_collection_persists_rejection_totals(tmp_path):
    repo = SQLiteJobRepository(tmp_path / "audit.sqlite3")
    request = SearchRequest(
        "assistente administrativo", levels=("Pleno", "Sênior"), sources=("empregos",),
    )
    result = JobCollector(repo, None).collect(
        FixturePlugin(), "https://empregos.com.br/vagas",
        rejection_reason=lambda job: job_rejection_reason(job, request),
    )
    assert result.found == 1 and result.filtered == 2
    run = repo.get_run(result.run_id)
    assert run.collected_count == 3
    assert run.rejection_counts == {"Nível incompatível": 1, "Cargo/palavras": 1}
    repo.close()


class FakeBrowser:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def fetch_json(self, url, **kwargs):
        self.calls.append(url)
        return self.payload


def test_himalayas_eligibility_translation_date_and_expiry(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(HimalayasPlugin, "_cache", {})
    monkeypatch.setattr(HimalayasPlugin, "_failed_until", 0.0)
    now = datetime.now(UTC)
    item = {
        "title": "Administrative Assistant", "companyName": "Acme",
        "guid": "himalayas-acme-admin",
        "applicationLink": "https://himalayas.app/companies/acme/jobs/admin?utm_source=api",
        "locationRestrictions": ["Brazil"], "timezoneRestrictions": [-3],
        "seniority": ["Mid-level"], "description": "Administrative assistant",
        "pubDate": int(now.timestamp()), "expiryDate": int((now + timedelta(days=2)).timestamp()),
    }
    browser = FakeBrowser({"jobs": [item, dict(item, locationRestrictions=["United States"]),
                                   dict(item, expiryDate=int(now.timestamp()) - 1)],
                           "totalCount": 3})
    request = SearchRequest(
        "", roles=("assistente administrativo",), sources=("himalayas",),
        levels=("Pleno",), remote_only=True,
    )
    target = build_search_targets(request)[0]
    assert "q=administrative+assistant" in target.url
    jobs = HimalayasPlugin().collect(browser, target.url)
    assert len(jobs) == 1 and job_matches_result(jobs[0], request)
    assert not jobs[0].published_at and jobs[0].updated_at
    assert jobs[0].expires_at
    repo = SQLiteJobRepository(tmp_path / "expiry.sqlite3")
    repo.upsert(jobs[0])
    assert repo.list_jobs()[0].updated_at == jobs[0].updated_at
    assert repo.archive_stale_jobs(now=now + timedelta(days=3)) == 1
    assert repo.list_jobs()[0].status == "archived"
    repo.close()


def test_remotive_official_feed_filters_eligibility_and_caches(monkeypatch):
    monkeypatch.setattr(RemotivePlugin, "_next_request", 0.0)
    monkeypatch.setattr(RemotivePlugin, "_cache", ())
    item = {
        "id": 1, "title": "Administrative Assistant", "company_name": "Acme",
        "candidate_required_location": "Worldwide",
        "publication_date": datetime.now(UTC).isoformat(),
        "url": "https://remotive.com/remote-jobs/admin/1",
        "description": "<p>Administrative Assistant</p>",
    }
    browser = FakeBrowser({"jobs": [item, dict(item, id=2, candidate_required_location="US Only")]})
    request = SearchRequest(
        "", roles=("assistente administrativo",), sources=("remotive",), remote_only=True,
    )
    target = build_search_targets(request)[0]
    jobs = RemotivePlugin().collect(browser, target.url)
    assert len(jobs) == 1 and job_matches_result(jobs[0], request)
    assert RemotivePlugin().collect(browser, target.url) == jobs
    assert len(browser.calls) == 1
