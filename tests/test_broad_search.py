from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest

from quati.domain import JobInput
from quati.plugins.base import JobPlugin
from quati.services.discovery import (
    MultiSourceDiscovery,
    SearchRequest,
    build_search_targets,
    job_matches_result,
    job_role_match,
)
from quati.storage import SQLiteJobRepository


def job(title, description="", **kwargs):
    fields = dict(
        source="empregos", external_id=title, title=title, company="Empresa",
        location="São Paulo, SP", url="https://empregos.com.br/vagas/1",
        description=description,
    )
    fields.update(kwargs)
    return JobInput(**fields)


@pytest.mark.parametrize("title,description,expected", [
    ("Assistente Administrativo", "", "Título"),
    ("Assistente ADM.", "", "Título"),
    ("Assistente Administrativa", "", "Título"),
    ("Assis. Adm.", "", "Título"),
    ("Assistentes Administrativos", "", "Título"),
    ("Assistente de Rotinas Administrativas", "", "Título"),
    ("Auxiliar de escritório", "Experiência como assistente administrativo.", "Descrição"),
    ("Gerente", "Apoiar o assis. adm.", "Descrição"),
    ("Analista Administrativo", "", ""),
    ("Assistente comercial", "", ""),
    ("Gerente", "Assistente comercial. Outros departamentos realizam controle administrativo.", ""),
])
def test_role_variants(title, description, expected):
    assert job_role_match(job(title, description), ("assistente administrativo",)) == expected


def test_international_role_translation():
    assert job_role_match(
        job("Administrative Assistant", source="himalayas"),
        ("assistente administrativo",),
    ) == "Título"
    assert job_role_match(
        job("Admin Assistant", source="himalayas"),
        ("assis adm",),
    ) == "Título"


def test_broad_search_ignores_optional_metadata_and_expands_query():
    request = SearchRequest(
        "", roles=("assistente administrativo",), sources=("empregos", "empregando_brasil"),
        location="Itu, SP", recency="24h", remote_only=True, levels=("Sênior",),
        work_modes=("Remoto",), pcd_only=True, broad=True,
    )
    assert request.location == "" and request.recency == "any" and not request.levels
    assert not request.remote_only and not request.pcd_only and not request.work_modes
    targets = build_search_targets(request)
    assert len(targets) == 8
    assert any("assis-adm" in target.url for target in targets)
    assert all("published" not in parse_qs(urlsplit(t.url).query) for t in targets)
    assert job_matches_result(job("Assistente ADM.", location="Recife, PE"), request)
    assert job_matches_result(job(
        "Assistente Administrativa Jr",
        published_at=(datetime.now(UTC) - timedelta(days=45)).isoformat(),
    ), request)


class FixturePlugin(JobPlugin):
    name = "empregos"
    display_name = "Empregos"
    allowed_hosts = ("empregos.com.br",)

    def collect(self, browser, entry_url):
        return [
            job("Assistente ADM.", external_id="1"),
            job("Assistente Administrativa Jr", external_id="2", location="Recife, PE"),
            job("Secretária", "Experiência como assis. adm.", external_id="3"),
            job("Analista Administrativo", external_id="4"),
        ]


def test_broad_collect_persists_matches_and_merges_variations(tmp_path):
    repo = SQLiteJobRepository(tmp_path / "audit.sqlite3")
    request = SearchRequest(
        "", roles=("assistente administrativo",), sources=("empregos",), broad=True,
    )
    result = MultiSourceDiscovery(repo, None).collect(request, {"empregos": FixturePlugin()})
    ids = tuple(job_id for item in result.sources for job_id in item.collection.job_ids)
    assert len(repo.list_jobs_by_ids(ids)) == 3
    assert repo.stats()["total_jobs"] == 3
    assert result.inserted == 3
    repo.close()


def test_ui_filtering_does_not_recollect_or_delete(tmp_path, monkeypatch):
    from pathlib import Path

    from streamlit.testing.v1 import AppTest

    from quati.services import MultiSourceDiscovery

    database = tmp_path / "ui.sqlite3"
    monkeypatch.setenv("QUATI_DB", str(database))
    original_collect = MultiSourceDiscovery.collect
    calls = []

    def fake_collect(self, request, plugins):
        calls.append(request)
        return original_collect(self, request, {"empregos": FixturePlugin()})

    # Distinct links represent distinct postings even if fields overlap.
    def fixture_collect(self, browser, entry_url):
        return [
            job("Assistente ADM.", external_id="1", url="https://empregos.com.br/vagas/1"),
            job("Assistente Administrativa Jr", external_id="2", location="Recife, PE",
                url="https://empregos.com.br/vagas/2"),
            job("Secretária", "Experiência como assis. adm.", external_id="3",
                url="https://empregos.com.br/vagas/3"),
        ]

    monkeypatch.setattr(FixturePlugin, "collect", fixture_collect)
    monkeypatch.setattr(MultiSourceDiscovery, "collect", fake_collect)
    root = Path(__file__).resolve().parents[1]
    app = AppTest.from_file(root / "app_pages/jobs.py").run(timeout=20)
    next(w for w in app.text_input if w.label == "Palavras adicionais (opcional)").set_value(
        "assistente administrativo"
    )
    next(w for w in app.multiselect if w.label == "Coleta automática").set_value(["empregos"])
    next(w for w in app.multiselect if w.label == "Busca assistida ou por link").set_value([])
    app.run(timeout=20)
    next(w for w in app.button if w.label == "Buscar vagas").click()
    app.run(timeout=20)
    assert not app.exception
    assert len(app.dataframe[-1].value) == 3
    next(w for w in app.get("button_group") if w.key == "result_levels").set_value(["Júnior"])
    app.run(timeout=20)
    assert len(app.dataframe[-1].value) == 1
    next(w for w in app.button if w.label == "Limpar filtros").click()
    app.run(timeout=20)
    assert not app.exception
    assert len(app.dataframe[-1].value) == 3
    assert len(calls) == 1
    repo = SQLiteJobRepository(database)
    assert repo.stats()["total_jobs"] == 3
    repo.close()
