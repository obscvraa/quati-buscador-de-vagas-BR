import base64
import json
from datetime import UTC, date, datetime

import pytest

from quati.domain import JobInput
from quati.domain.job_links import job_link_identity
from quati.plugins.ciber_catalog import CiberCatalogPlugin, parse_ciber_catalog
from quati.plugins.registry import build_plugins
from quati.services.discovery import (
    SearchRequest,
    build_search_targets,
    job_matches_search_terms,
)

TODAY = date(2026, 12, 26)
COMPANY = {
    "id": "acme", "nome": "Acme", "site": "https://www.acme.example/",
    "vagas": "https://www.acme.example/careers",
    "plataforma": {"nome": "greenhouse", "conta": "acme"},
}
ID = "53489964-8b64-43f9-8573-71ea7c6c7a0b"


def row(url, **fields):
    return {"titulo": "Information Security Analyst", "local": "São Paulo, SP",
            "url": url, **fields}


def snapshot(rows, *, read_on=TODAY.isoformat(), market=None):
    return {
        "atualizado": TODAY.isoformat() + "T10:00:00Z",
        "empresas": {"acme": {"lido": read_on, "vagas": rows}},
        "mercado": market or {},
    }


def test_catalog_combines_list_and_market_without_duplicate_ats_links():
    direct = row(f"https://acme.inhire.app/vagas/{ID}", remoto=True)
    slug = row(f"https://acme.inhire.app/vagas/{ID}/analyst", empresa="Alias")
    market = {"inhire": {"lido": TODAY.isoformat(), "vagas": [
        slug, row("https://other.gupy.io/jobs/123", empresa="Other"),
    ]}}
    result = parse_ciber_catalog([COMPANY], snapshot([direct], market=market), today=TODAY)
    assert len(result) == 2
    assert result[0].company == "Acme"
    assert result[0].description == "Modalidade: Remoto."
    assert result[0].published_at == result[0].updated_at == ""
    assert {job.company for job in result} == {"Acme", "Other"}


def test_catalog_excludes_stale_closed_foreign_and_unsafe_urls():
    valid = "https://acme.gupy.io/jobs/123"
    rows = [
        row(valid, fechada=True),
        row(valid, latam=True),
        row("http://acme.gupy.io/jobs/123"),
        row("https://127.0.0.1/jobs/123"),
        row("https://acme.gupy.io.evil.example/jobs/123"),
        row("https://acme.gupy.io/"),
    ]
    assert parse_ciber_catalog([COMPANY], snapshot(rows), today=TODAY) == []
    assert parse_ciber_catalog(
        [COMPANY], snapshot([row(valid)], read_on="2026-12-01"), today=TODAY
    ) == []
    with pytest.raises(ValueError, match="desatualizado"):
        parse_ciber_catalog([COMPANY], snapshot([row(valid)]), today=date(2027, 1, 5))


def test_greenhouse_custom_link_uses_catalog_tenant_and_job_identity():
    a = row("https://www.acme.example/careers?gh_jid=456")
    b = row("https://boards.greenhouse.io/acme/jobs/456?gh_jid=456")
    c = row("https://job-boards.greenhouse.io/acme/jobs/457")
    jobs = parse_ciber_catalog([COMPANY], snapshot([a, b, c]), today=TODAY)
    assert len(jobs) == 2
    assert jobs[0].url == "https://job-boards.greenhouse.io/acme/jobs/456"
    assert job_link_identity(jobs[0].url) == job_link_identity(b["url"])
    assert job_link_identity(jobs[0].url) != job_link_identity(c["url"])


def test_native_and_catalog_links_share_identity():
    native = JobInput("inhire", ID, "Analista", "Acme", "SP",
                      f"https://acme.inhire.app/vagas/{ID}")
    alternate = f"https://acme.inhire.app/vagas/{ID}/analista"
    assert job_link_identity(native.url) == job_link_identity(alternate)
    assert job_link_identity(native.url) != job_link_identity(
        f"https://other.inhire.app/vagas/{ID}"
    )


def github_file(path, value):
    raw = json.dumps(value).encode()
    return {"path": path, "encoding": "base64", "size": len(raw),
            "content": base64.encodebytes(raw).decode()}


class FakeBrowser:
    def __init__(self, payloads):
        self.payloads = iter(payloads)
        self.calls = []

    def fetch_json(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return next(self.payloads)


def test_feed_is_a_single_separate_target_and_cached(monkeypatch):
    for field, value in (("_cache", None), ("_expires", 0.0), ("_failed_until", 0.0)):
        monkeypatch.setattr(CiberCatalogPlugin, field, value)
    request = SearchRequest(
        "", roles=("Analista de Segurança da Informação", "SOC"),
        sources=("quem_contrata_ciber", "linkedin"), broad=True,
    )
    targets = build_search_targets(request)
    catalog = [target for target in targets if target.source == "quem_contrata_ciber"]
    assert len(catalog) == 1
    assert any(target.source == "linkedin" for target in targets)
    current = datetime.now(UTC).date().isoformat()
    data = {"atualizado": current + "T00:00:00Z",
            "empresas": {"acme": {"lido": current, "vagas": [
                row("https://acme.gupy.io/jobs/123"),
            ]}}, "mercado": {}}
    browser = FakeBrowser([github_file("dados/empresas.json", [COMPANY]),
                           github_file("dados/vagas.json", data)])
    plugin = build_plugins()["quem_contrata_ciber"]
    jobs = plugin.collect(browser, catalog[0].url)
    assert len(jobs) == 1 and job_matches_search_terms(jobs[0], request)
    assert plugin.collect(browser, catalog[0].url) == jobs
    assert len(browser.calls) == 2
    assert all(call[1]["allowed_hosts"] == ("api.github.com",) for call in browser.calls)
    with pytest.raises(ValueError):
        plugin.collect(browser, "https://example.com/vagas.json")

def test_reject_bad_github_envelope(monkeypatch):
    for field, value in (("_cache", None), ("_expires", 0.0), ("_failed_until", 0.0)):
        monkeypatch.setattr(CiberCatalogPlugin, field, value)
    request = SearchRequest("SOC", sources=("quem_contrata_ciber",))
    target = build_search_targets(request)[0]
    bad = github_file("dados/empresas.json", [COMPANY])
    bad["size"] += 1
    browser = FakeBrowser([bad])
    with pytest.raises(ValueError, match="Tamanho"):
        CiberCatalogPlugin().collect(browser, target.url)
    assert len(browser.calls) == 1
    with pytest.raises(RuntimeError, match="temporariamente"):
        CiberCatalogPlugin().collect(browser, target.url)
    assert len(browser.calls) == 1
