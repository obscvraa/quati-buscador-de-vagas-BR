import httpx
import pytest

from quati.plugins.public_job_boards import (
    GlassdoorPublicPlugin,
    LinkedInPublicPlugin,
    parse_glassdoor_listings,
    parse_linkedin_listings,
)
from quati.services.discovery import (
    SearchRequest,
    build_assisted_search_targets,
    build_search_targets,
)

LINKEDIN_HTML = b"""
<div class="base-search-card" data-entity-urn="urn:li:jobPosting:123">
<h3 class="base-search-card__title">Assistente ADM</h3>
<h4 class="base-search-card__subtitle">Empresa A</h4>
<span class="job-search-card__location">Itu, SP</span>
<time datetime="2026-12-01"></time>
<a class="apply-button" href="https://acme.gupy.io/job/456?utm_source=linkedin">Apply</a>
</div>
"""
GLASSDOOR_HTML = b"""
<li data-test="jobListing" data-jobid="123">
<a data-test="job-title" href="https://www.glassdoor.com.br/job-listing/teste.htm?jl=123">
Assistente Administrativo</a>
<span class="EmployerProfile_compactEmployerName__x">Empresa B</span>
<div data-test="emp-location">Itu, SP</div>
<div data-test="descSnippet">Rotinas administrativas</div>
<div data-test="job-age">2 dias</div>
</li>
"""


def test_public_linkedin_parser_prefers_explicit_employer_link():
    job = parse_linkedin_listings(LINKEDIN_HTML)[0]
    assert job.source == "linkedin" and job.external_id == "123"
    assert job.url == "https://acme.gupy.io/job/456"
    assert job.title == "Assistente ADM"


def test_public_glassdoor_parser_preserves_job_identity():
    job = parse_glassdoor_listings(GLASSDOOR_HTML)[0]
    assert job.source == "glassdoor" and job.external_id == "123"
    assert job.company == "Empresa B" and job.location == "Itu, SP"
    assert "Rotinas administrativas" in job.description
    assert parse_glassdoor_listings(GLASSDOOR_HTML.replace(b"jl=123", b"jl=456")) == []


def test_both_automatic_and_easy_apply_independent():
    request = SearchRequest(
        "", roles=("assistente administrativo",),
        sources=("linkedin", "glassdoor", "linkedin_easy_apply"), broad=True,
    )
    targets = build_search_targets(request)
    assert sum(t.source == "linkedin" for t in targets) == 4
    assert sum(t.source == "glassdoor" for t in targets) == 4
    assisted = build_assisted_search_targets(request)
    assert len(assisted) == 1 and "f_AL=true" in assisted[0].url
    assert assisted[0].source == "linkedin_easy_apply"


@pytest.mark.parametrize(
    "plugin_cls,html,source",
    [(LinkedInPublicPlugin, LINKEDIN_HTML, "linkedin"),
     (GlassdoorPublicPlugin, GLASSDOOR_HTML, "glassdoor")],
)
def test_public_collection_stops_after_refusal(monkeypatch, plugin_cls, html, source):
    calls = []
    status = [200]
    original = httpx.Client

    def handler(request):
        calls.append(request.url)
        assert "cookie" not in request.headers
        assert "authorization" not in request.headers
        return httpx.Response(
            status[0], content=html, headers={"Content-Type": "text/html"},
        )

    monkeypatch.setattr(
        "quati.plugins.public_job_boards.httpx.Client",
        lambda **kw: original(transport=httpx.MockTransport(handler), **kw),
    )
    monkeypatch.setattr(
        "quati.plugins.public_job_boards.validate_public_hostname_resolution", lambda _: None,
    )
    monkeypatch.setattr("quati.plugins.public_job_boards.sleep", lambda _: None)
    monkeypatch.setattr(plugin_cls, "_last_request", 0.0)
    monkeypatch.setattr(plugin_cls, "_blocked_until", 0.0)
    request = SearchRequest("assistente administrativo", sources=(source,), broad=True)
    url = build_search_targets(request)[0].url
    plugin = plugin_cls()
    assert len(plugin.collect(None, url)) == 1
    status[0] = 403
    with pytest.raises(RuntimeError, match="HTTP 403"):
        plugin.collect(None, url)
    with pytest.raises(RuntimeError, match="temporariamente"):
        plugin.collect(None, url)
    assert len(calls) == 2
    with pytest.raises(ValueError):
        plugin.prepare_entry_url("https://example.invalid/jobs/assistente")
