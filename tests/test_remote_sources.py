from datetime import UTC, datetime, timedelta

import pytest

from quati.domain.job import JobInput, normalize_publication_date
from quati.plugins.jobicy import JobicyPlugin, remote_region
from quati.plugins.remoteok import RemoteOKPlugin
from quati.services.discovery import SearchRequest, build_search_targets, job_matches_result


@pytest.mark.parametrize(
    "location, expected",
    [
        ("Worldwide", "Global"),
        ("Anywhere", "Global"),
        ("Latin America", "América Latina"),
        ("Brazil", "Brasil"),
        ("US Only", "Restrita ou não confirmada"),
        ("", "Restrita ou não confirmada"),
        ("Remote", "Restrita ou não confirmada"),
    ],
)
def test_remote_geographic_eligibility(location, expected):
    assert remote_region(location) == expected


class FakeBrowser:
    def __init__(self, payloads):
        self.payloads = iter(payloads)
        self.calls = []

    def fetch_json(self, url, **kwargs):
        self.calls.append(url)
        return next(self.payloads)


def jobicy_item(job_id, location):
    return {
        "id": job_id,
        "jobTitle": "Junior Security Analyst",
        "companyName": "Acme",
        "jobGeo": location,
        "url": f"https://jobicy.com/jobs/{job_id}-security",
        "jobLevel": "Junior",
        "jobDescription": "<p>Security operations</p>",
        "pubDate": datetime.now(UTC).isoformat(),
    }


@pytest.fixture(autouse=True)
def clear_remote_cache(monkeypatch):
    for plugin in (JobicyPlugin, RemoteOKPlugin):
        monkeypatch.setattr(plugin, "_cached", None)
        monkeypatch.setattr(plugin, "_expires", 0.0)
        monkeypatch.setattr(plugin, "_failed_until", 0.0)


def test_jobicy_pagination_dedup_cache_and_geo():
    browser = FakeBrowser([
        {"jobs": [jobicy_item(1, "Worldwide"), jobicy_item(2, "US Only")],
         "nextCursor": "opaque-cursor", "hasMore": True},
        {"jobs": [jobicy_item(1, "Worldwide"), jobicy_item(3, "Latin America")],
         "nextCursor": None, "hasMore": False},
    ])
    request = SearchRequest("Security", sources=("jobicy",), remote_only=True, levels=("Júnior",))
    target = build_search_targets(request)[0]
    jobs = JobicyPlugin().collect(browser, target.url)
    assert len(jobs) == 2
    assert len(browser.calls) == 2
    assert "cursor=opaque-cursor" in browser.calls[1]
    assert all(job_matches_result(job, request) for job in jobs)
    assert JobicyPlugin().collect(browser, target.url) == jobs
    assert len(browser.calls) == 2
    assert {job.location for job in jobs} == {"Remoto — Global", "Remoto — América Latina"}


def test_remoteok_skips_metadata_and_restricted_jobs():
    def item(job_id, location):
        return {
            "id": job_id, "company": "Acme", "position": "Security Analyst",
            "location": location, "url": f"https://remoteok.com/remote-jobs/{job_id}",
            "date": datetime.now(UTC).isoformat(), "description": "<p>Security</p>",
        }

    browser = FakeBrowser([[{"legal": "attribution"}, item(1, "Worldwide"),
                            item(2, "US Only"), item(3, ""), item(4, "Brazil")]])
    request = SearchRequest("security", sources=("remoteok",), remote_only=True)
    jobs = RemoteOKPlugin().collect(browser, build_search_targets(request)[0].url)
    assert {job.external_id for job in jobs} == {"1", "4"}
    assert all(job_matches_result(job, request) for job in jobs)


def test_recency_seniority_and_source_filter():
    now = datetime.now(UTC)
    request = SearchRequest("security", sources=("jobicy",), remote_only=True,
                            levels=("Júnior",), recency="7d")
    def item(title, published, source="jobicy"):
        return JobInput(source, "1", title, "Acme", "Remoto — Global",
                        "https://jobicy.com/jobs/1", published_at=published)
    assert job_matches_result(item("Junior Security Analyst", now.isoformat()), request)
    assert not job_matches_result(item("Senior Security Analyst", now.isoformat()), request)
    assert not job_matches_result(item("Junior Security Analyst", ""), request)
    assert not job_matches_result(
        item("Junior Security Analyst", (now - timedelta(days=15)).isoformat()), request
    )
    assert not job_matches_result(
        item("Junior Security Analyst", now.isoformat(), source="remoteok"), request
    )
    assert not job_matches_result(item("Junior Accountant", now.isoformat()), request)


def test_normalize_relative_publication_date_at_collection():
    now = datetime(2026, 12, 3, 13, 0, tzinfo=UTC)
    assert normalize_publication_date("Publicada há 2 dias", now=now).startswith("2026-12-01")
    assert normalize_publication_date("01/12/2026", now=now).startswith("2026-12-01")
    assert normalize_publication_date("", now=now) == ""
