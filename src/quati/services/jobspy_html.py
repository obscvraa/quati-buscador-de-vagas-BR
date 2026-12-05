"""Parse authorized, already saved HTML without browser or network access.

LinkedIn criteria extraction adapted from JobSpy jobspy/linkedin/util.py,
Copyright (c) 2023 Cullen Watson, MIT (see THIRD_PARTY_NOTICES.md).
"""
from __future__ import annotations

import re

from bs4 import BeautifulSoup

from .jobspy_records import MAX_BYTES, MAX_ROWS, ParsedRecords, record_to_job


def criteria(soup: BeautifulSoup, heading: str) -> str | None:
    """Value under a job page criteria heading, adapted from JobSpy."""
    h3_tag = soup.find(
        "h3",
        class_="description__job-criteria-subheader",
        string=lambda text: text is not None and heading.casefold() in text.casefold(),
    )
    span = (
        h3_tag.find_next_sibling("span", class_="description__job-criteria-text")
        if h3_tag
        else None
    )
    return span.get_text(strip=True) if span else None


def _text(node, selector: str) -> str:
    item = node.select_one(selector)
    return item.get_text(" ", strip=True) if item else ""


def _linkedin_rows(soup: BeautifulSoup) -> list[dict]:
    rows = []
    for card in soup.select(".base-search-card")[:MAX_ROWS]:
        job_id = str(card.get("data-entity-urn", "")).split(":")[-1]
        if not re.fullmatch(r"\d+", job_id):
            continue
        time = card.find("time")
        rows.append({
            "site": "linkedin",
            "job_url": f"https://www.linkedin.com/jobs/view/{job_id}",
            "title": _text(card, "h3.base-search-card__title"),
            "company": _text(card, "h4.base-search-card__subtitle"),
            "location": _text(card, ".job-search-card__location"),
            "date_posted": str(time.get("datetime", "")) if time else "",
            "description": _text(card, ".job-search-card__snippet"),
        })
    if not rows:
        canonical = soup.select_one('link[rel="canonical"]')
        if canonical:
            rows.append({
                "site": "linkedin",
                "job_url": str(canonical.get("href", "")),
                "title": _text(soup, "h1.top-card-layout__title, h1.topcard__title"),
                "company": _text(soup, ".topcard__org-name-link, .topcard__flavor"),
                "location": _text(soup, ".topcard__flavor--bullet"),
                "description": _text(soup, ".show-more-less-html__markup"),
                "job_level": criteria(soup, "Seniority level")
                or criteria(soup, "Nível de experiência"),
                "job_type": criteria(soup, "Employment type"),
            })
    return rows


def _indeed_rows(soup: BeautifulSoup) -> list[dict]:
    rows = []
    for card in soup.select("div.job_seen_beacon, div.cardOutline")[:MAX_ROWS]:
        link = card.select_one("a[data-jk], a.jcs-JobTitle")
        if not link:
            continue
        job_id = str(link.get("data-jk", ""))
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", job_id):
            continue
        rows.append({
            "site": "indeed", "job_url": f"https://br.indeed.com/viewjob?jk={job_id}",
            "title": link.get_text(" ", strip=True),
            "company": _text(card, '[data-testid="company-name"], .companyName'),
            "location": _text(card, '[data-testid="text-location"], .companyLocation'),
            "description": _text(card, '[data-testid="job-snippet"], .job-snippet'),
            "date_posted": _text(card, '[data-testid="myJobsStateDate"], .date'),
        })
    return rows


def parse_saved_html(data: bytes, site: str) -> ParsedRecords:
    if len(data) > MAX_BYTES or site not in {"linkedin", "indeed"}:
        raise ValueError("Use HTML de LinkedIn ou Indeed de até 8 MB.")
    try:
        soup = BeautifulSoup(data.decode("utf-8-sig"), "html.parser")
    except UnicodeError as exc:
        raise ValueError("Use HTML em UTF-8.") from exc
    rows = _linkedin_rows(soup) if site == "linkedin" else _indeed_rows(soup)
    jobs = {}
    rejected = duplicates = 0
    for row in rows:
        try:
            job = record_to_job(row)
        except ValueError:
            rejected += 1
            continue
        key = (job.source, job.external_id)
        if key in jobs:
            duplicates += 1
        jobs[key] = job
    return ParsedRecords(tuple(jobs.values()), len(rows), rejected, duplicates)
