from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace

from quati.core.browser.interface import Browser
from quati.domain import JobInput
from quati.domain.job import normalize_publication_date
from quati.plugins.base import JobPlugin
from quati.storage import SQLiteJobRepository


@dataclass(frozen=True, slots=True)
class CollectionResult:
    found: int
    inserted: int
    updated: int
    run_id: int
    filtered: int = 0
    job_ids: tuple[int, ...] = ()
    rejection_counts: tuple[tuple[str, int], ...] = ()


class JobCollector:
    def __init__(self, repository: SQLiteJobRepository, browser: Browser) -> None:
        self.repository = repository
        self.browser = browser

    def collect(
        self,
        plugin: JobPlugin,
        entry_url: str,
        *,
        job_filter: Callable[[JobInput], bool] | None = None,
        rejection_reason: Callable[[JobInput], str] | None = None,
    ) -> CollectionResult:
        safe_entry_url = plugin.prepare_entry_url(entry_url)
        run = self.repository.start_run(plugin.name, safe_entry_url)
        try:
            collected_jobs = [
                replace(job, published_at=normalize_publication_date(job.published_at))
                for job in plugin.collect(self.browser, safe_entry_url)
            ]
            # Evita gravar repetidamente a mesma ID retornada por páginas sobrepostas.
            collected_jobs = list(
                {(job.source, job.external_id): job for job in collected_jobs}.values()
            )
            rejected: Counter[str] = Counter()
            jobs = []
            for job in collected_jobs:
                reason = rejection_reason(job) if rejection_reason else ""
                if not reason and job_filter is not None and not job_filter(job):
                    reason = "Filtro"
                if reason:
                    rejected[reason] += 1
                else:
                    jobs.append(job)
            outcomes = [self.repository.upsert_with_result(job, run_id=run.id) for job in jobs]
            for job, outcome in zip(jobs, outcomes, strict=True):
                if outcome.inserted:
                    self.repository.create_alert(
                        outcome.job_id,
                        run_id=run.id,
                        kind="new",
                        message=f"Nova vaga: {job.title} — {job.company}",
                    )
                elif outcome.updated:
                    self.repository.create_alert(
                        outcome.job_id,
                        run_id=run.id,
                        kind="changed",
                        message=f"Vaga atualizada: {job.title} — {job.company}",
                    )
            inserted = sum(outcome.inserted for outcome in outcomes)
            updated = sum(outcome.updated for outcome in outcomes)
            self.repository.finish_run(
                run.id,
                found_count=len(jobs),
                collected_count=len(collected_jobs),
                rejection_counts=dict(rejected),
                inserted_count=inserted,
                updated_count=updated,
            )
            return CollectionResult(
                found=len(jobs),
                inserted=inserted,
                updated=updated,
                run_id=run.id,
                filtered=len(collected_jobs) - len(jobs),
                job_ids=tuple(outcome.job_id for outcome in outcomes),
                rejection_counts=tuple(rejected.items()),
            )
        except Exception as exc:
            self.repository.finish_run(run.id, error_message=str(exc))
            raise
