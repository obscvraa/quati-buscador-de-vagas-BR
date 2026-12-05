
import httpx
import pytest

from quati.config.job_sources import JobSourceConfiguration, JobSourceConfigurationVault
from quati.plugins.indeed_public import IndeedPublicPlugin, robots_allows
from quati.plugins.jsearch import JSearchPlugin, parse_jsearch
from quati.services.discovery import (
    SearchRequest,
    build_assisted_search_targets,
    build_search_targets,
)

ROBOTS = """User-agent: *
Allow: /
Disallow: /viewjob
Disallow: /*radius=
Disallow: /*&start=
Allow: /*&start=10&
User-agent: OtherBot
Disallow: /
"""


def test_robots_guard():
    base = "https://br.indeed.com"
    assert robots_allows(ROBOTS, base + "/jobs?q=assistente")
    assert not robots_allows(ROBOTS, base + "/viewjob?jk=123")
    assert not robots_allows(ROBOTS, base + "/jobs?q=assistente&radius=25&start=10")
    assert not robots_allows(ROBOTS, base + "/jobs?q=assistente&start=10")
    assert not robots_allows("User-agent: OtherBot\nAllow: /", base + "/jobs")


def test_indeed_direct_automatic_collection(monkeypatch):
    calls = []
    html = b"""
    <div class="job_seen_beacon">
      <h3 class="jobTitle"><a data-jk="abc123">Assistente ADM</a></h3>
      <span data-testid="company-name">Empresa A</span>
      <div data-testid="text-location">Itu, SP</div>
    </div>"""
    original = httpx.Client

    def handler(request):
        calls.append(request.url.path)
        assert request.headers["user-agent"].startswith("QUATI/")
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=ROBOTS, headers={"Content-Type": "text/plain"})
        assert request.url.path == "/jobs"
        assert request.url.params["q"] == "assistente administrativo"
        assert request.url.params["l"] == "Brasil"
        return httpx.Response(200, content=html, headers={"Content-Type": "text/html"})

    monkeypatch.setattr(
        "quati.plugins.indeed_public.httpx.Client",
        lambda **kw: original(transport=httpx.MockTransport(handler), **kw),
    )
    monkeypatch.setattr(
        "quati.plugins.indeed_public.validate_public_hostname_resolution", lambda _: None,
    )
    monkeypatch.setattr(IndeedPublicPlugin, "_robots", None)
    monkeypatch.setattr(IndeedPublicPlugin, "_last_request", 0.0)
    monkeypatch.setattr(IndeedPublicPlugin, "_blocked_until", 0.0)
    r = SearchRequest("assistente administrativo", sources=("indeed",), broad=True)
    assert not build_assisted_search_targets(r)
    jobs = IndeedPublicPlugin().collect(None, build_search_targets(r)[0].url)
    assert calls == ["/robots.txt", "/jobs"]
    assert jobs[0].url == "https://br.indeed.com/viewjob?jk=abc123"


def test_jsearch_public_results_and_key(monkeypatch):
    payload = {"data": [{
        "job_title": "Assistente Administrativo", "employer_name": "ACME",
        "job_apply_link": "https://www.linkedin.com/jobs/view/assistente-123",
        "job_apply_is_direct": False,
        "job_publisher": "LinkedIn",
        "apply_options": [{"apply_link": "https://acme.gupy.io/job/123?utm_source=linkedin",
                           "is_direct": True}],
        "job_location": "Itu, SP", "job_description": "Atividades administrativas",
        "job_posted_at_datetime_utc": "2026-12-01T00:00:00Z",
    }, {
        "job_title": "Assistente", "employer_name": "ACME",
        "job_apply_link": "https://unknown.example/job/1",
        "job_publisher": "Glassdoor",
        "apply_options": [{"apply_link": "https://jobs.lever.co/acme/12345678-1234-1234-1234-123456789abc",
                           "is_direct": True}],
    }]}
    jobs = parse_jsearch(payload)
    assert len(jobs) == 2 and all(j.source == "jsearch" for j in jobs)
    assert jobs[0].url == "https://acme.gupy.io/job/123"
    assert "LinkedIn" in jobs[0].description
    assert "lever.co" in jobs[1].url
    original = httpx.Client

    def handler(request):
        assert request.url.host == "api.openwebninja.com"
        assert request.headers["x-api-key"] == "fake-test-key"
        assert request.url.params["country"] == "br"
        assert "fake-test-key" not in str(request.url)
        return httpx.Response(200, json=payload)

    monkeypatch.setattr(
        "quati.plugins.jsearch.httpx.Client",
        lambda **kw: original(transport=httpx.MockTransport(handler), **kw),
    )
    monkeypatch.setattr("quati.plugins.jsearch.validate_public_hostname_resolution", lambda _: None)
    r = SearchRequest("assistente", sources=("jsearch",), broad=True)
    target = build_search_targets(r)[0]
    assert JSearchPlugin("fake-test-key").collect(None, target.url) == jobs
    with pytest.raises(ValueError, match="chave"):
        JSearchPlugin().collect(None, target.url)


def test_jsearch_vault_migration(tmp_path):
    vault = JobSourceConfigurationVault(tmp_path / "vault.enc")
    vault._vault.save({
        "version": 1, "adzuna_app_id": "id", "adzuna_app_key": "key",
    }, "local-password")
    old = vault.load("local-password")
    assert old.adzuna_enabled and not old.jsearch_enabled
    config = JobSourceConfiguration("id", "key", "fake-test-key")
    vault.save(config, "local-password")
    assert vault.load("local-password") == config
    assert b"fake-test-key" not in (tmp_path / "vault.enc").read_bytes()


@pytest.mark.parametrize("url", [
    "https://www.linkedin.com/jobs/view/123",
    "https://www.glassdoor.com.br/job-listing/j?jl=123",
    "https://acme.gupy.io/job/123?redirect=https://example.invalid",
    "https://acme.gupy.io.evil.example/job/123",
    "https://acme.gupy.io/",
    "http://acme.gupy.io/job/123",
])
def test_jsearch_rejects_intermediaries_and_untrusted_links(url):
    assert parse_jsearch({"data": [{
        "job_title": "Assistente",
        "employer_name": "Acme",
        "job_apply_link": url,
        "job_apply_is_direct": True,
    }]}) == []


def test_jsearch_requires_explicit_direct_and_deduplicates_tracking_links():
    base = {
        "job_title": "Assistente administrativo", "employer_name": "Acme",
        "job_publisher": "LinkedIn",
        "job_apply_link": "https://acme.gupy.io/job/123?utm_source=linkedin",
    }
    assert parse_jsearch({"data": [base]}) == []
    jobs = parse_jsearch({"data": [
        dict(base, job_apply_is_direct=True),
        dict(base, job_publisher="Glassdoor", job_apply_is_direct=True,
             job_apply_link="https://acme.gupy.io/job/123?utm_source=glassdoor"),
    ]})
    assert len(jobs) == 1 and jobs[0].url == "https://acme.gupy.io/job/123"


def test_linkedin_easy_apply_remains_when_jsearch_selected():
    r = SearchRequest("assistente", sources=("jsearch", "linkedin_easy_apply"), broad=True)
    assert len(build_search_targets(r)) == 1
    targets = build_assisted_search_targets(r)
    assert len(targets) == 1
    assert "f_AL=true" in targets[0].url
