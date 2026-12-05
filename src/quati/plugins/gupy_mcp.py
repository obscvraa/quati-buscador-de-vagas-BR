"""Read-only client for the official Gupy candidate MCP."""
from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
from bs4 import BeautifulSoup

from quati.core.browser.interface import Browser
from quati.core.browser.url_safety import (
    validate_public_hostname_resolution,
    validate_public_https_url,
)
from quati.domain import JobInput
from quati.domain.job import publication_datetime

from .structured import GupyPlugin

MCP_URL = "https://candidates.mcp.api.gupy.io/mcp"
_HOST = "candidates.mcp.api.gupy.io"
_PROTOCOL = "2025-03-26"
_MAX_BODY = 16 * 1024 * 1024
_PAGE_SIZE = 100
_MAX_PAGES = 5


class GupyMCPClient:
    def __init__(self, client: httpx.Client) -> None:
        self.client = client
        self.headers = {"Accept": "application/json, text/event-stream"}
        self.request_id = 0

    def _post(self, method: str, params: dict, *, notification: bool = False) -> dict:
        self.request_id += 1
        message = {"jsonrpc": "2.0", "method": method, "params": params}
        if not notification:
            message["id"] = self.request_id
        try:
            with self.client.stream("POST", MCP_URL, json=message, headers=self.headers) as res:
                if res.status_code >= 300:
                    raise RuntimeError(
                        f"A fonte pública recusou a consulta (HTTP {res.status_code})."
                    )
                session = res.headers.get("Mcp-Session-Id")
                if session:
                    if len(session) > 512 or not session.isascii() or not session.isprintable():
                        raise ValueError("Identificador de sessão MCP inválido.")
                    self.headers["Mcp-Session-Id"] = session
                if notification:
                    return {}
                content_type = res.headers.get("content-type", "").split(";")[0].strip()
                if content_type == "text/event-stream":
                    body = self._read_event(res.iter_lines())
                elif content_type == "application/json":
                    chunks = bytearray()
                    for chunk in res.iter_bytes():
                        chunks.extend(chunk)
                        if len(chunks) > _MAX_BODY:
                            raise ValueError("Resposta MCP excede o limite.")
                    body = json.loads(chunks)
                else:
                    raise ValueError("Formato de resposta MCP inesperado.")
        except httpx.HTTPError as exc:
            raise RuntimeError("Falha de comunicação com MCP Gupy.") from exc
        if not isinstance(body, dict) or body.get("id") != self.request_id:
            raise ValueError("Resposta MCP não corresponde à consulta.")
        if body.get("error") or not isinstance(body.get("result"), dict):
            raise RuntimeError("MCP Gupy retornou erro na consulta.")
        return body["result"]

    def _read_event(self, lines: Iterator[str]) -> dict:
        parts: list[str] = []
        size = 0
        for line in lines:
            size += len(line.encode("utf-8"))
            if size > _MAX_BODY:
                raise ValueError("Resposta MCP excede o limite.")
            if line.startswith("data:"):
                parts.append(line[5:].lstrip())
            elif not line and parts:
                event = json.loads("\n".join(parts))
                parts.clear()
                if isinstance(event, dict) and event.get("id") == self.request_id:
                    return event
        raise RuntimeError("MCP Gupy encerrou a resposta sem resultado.")

    def initialize(self) -> None:
        result = self._post("initialize", {
            "protocolVersion": _PROTOCOL,
            "capabilities": {},
            "clientInfo": {"name": "quati", "version": "0.3.0"},
        })
        version = result.get("protocolVersion")
        if version not in {_PROTOCOL, "2025-06-18", "2025-11-25"}:
            raise RuntimeError("Versão MCP não suportada.")
        self.headers["MCP-Protocol-Version"] = version
        self._post("notifications/initialized", {}, notification=True)

    def search(self, term: str, offset: int) -> dict:
        result = self._post("tools/call", {
            "name": "search_jobs",
            "arguments": {"term": term, "limit": _PAGE_SIZE, "offset": offset},
        })
        if result.get("isError"):
            raise RuntimeError("Ferramenta search_jobs retornou erro.")
        structured = result.get("structuredContent")
        if isinstance(structured, dict):
            return structured
        content = result.get("content")
        if isinstance(content, list):
            for item in content:
                if isinstance(item, dict) and item.get("type") == "text":
                    try:
                        data = json.loads(item.get("text", ""))
                    except (ValueError, TypeError):
                        continue
                    if isinstance(data, dict):
                        return data
        raise ValueError("Resposta search_jobs sem dados estruturados.")


def parse_mcp_jobs(payload: dict) -> tuple[list[JobInput], int | None, int]:
    data = payload.get("data", payload.get("jobs"))
    if isinstance(data, dict):
        payload = data
        data = payload.get("data", payload.get("jobs"))
    if not isinstance(data, list):
        raise ValueError("Lista de vagas ausente na resposta MCP.")
    pagination = payload.get("pagination", {})
    total = pagination.get("total") if isinstance(pagination, dict) else None
    jobs = []
    for item in data[:_PAGE_SIZE]:
        if not isinstance(item, dict):
            continue
        try:
            url = validate_public_https_url(str(item.get("jobUrl") or ""), ("gupy.io",))
            if "/job/" not in urlsplit(url).path and "/jobs/" not in urlsplit(url).path:
                continue
            deadline = str(item.get("applicationDeadline") or "")
            expiry = publication_datetime(deadline)
            if expiry and len(deadline) == 10:
                # Calendar deadline includes the specified day (Brazil time).
                expiry += timedelta(days=1, hours=3)
            if expiry and expiry <= datetime.now(UTC):
                continue
            description = BeautifulSoup(
                str(item.get("description") or "")[:100_000], "html.parser"
            ).get_text(" ", strip=True)
            mode = str(item.get("workplaceType") or "")
            if mode:
                description += " Modalidade: " + {
                    "on-site": "Presencial", "hybrid": "Híbrido", "remote": "Remoto",
                }.get(mode, mode) + "."
            if item.get("disabilities") is True or item.get("isPcd") is True:
                description += " Vaga elegível para PCD."
            jobs.append(JobInput(
                source="gupy",
                external_id=str(item.get("id") or item.get("jobId") or ""),
                title=str(item.get("name") or ""),
                company=str(
                    "Vagas Confidenciais" if item.get("isConfidentialCareerPage")
                    else item.get("careerPageName") or item.get("companyName") or "Não informado"
                ),
                location=", ".join(
                    str(item[key]) for key in ("city", "state") if item.get(key)
                ),
                url=url,
                description=description,
                published_at=str(item.get("publishedDate") or ""),
                expires_at=expiry.isoformat() if expiry else "",
            ))
        except (ValueError, TypeError):
            continue
    count = total if isinstance(total, int) and not isinstance(total, bool) else None
    return jobs, count, len(data)


class GupyMCPPlugin(GupyPlugin):
    """Official searches plus the existing public company-page parser."""

    def prepare_entry_url(self, entry_url: str) -> str:
        safe = validate_public_https_url(entry_url, self.allowed_hosts)
        parsed = urlsplit(safe)
        if parsed.hostname == _HOST:
            query = parse_qs(parsed.query)
            if parsed.path != "/mcp" or len(query.get("jobName", [])) != 1:
                raise ValueError("Endereço MCP Gupy inválido.")
            if len(query["jobName"][0]) > 300:
                raise ValueError("Termo Gupy excede o limite.")
        elif parsed.hostname == "portal.gupy.io" and parsed.path == "/api/job-search/jobs":
            query = parse_qs(parsed.query)
            if len(query.get("jobName", [])) != 1 or len(query["jobName"][0]) > 300:
                raise ValueError("Informe um cargo válido para a busca pública Gupy.")
        elif parsed.hostname == "employability-portal.gupy.io":
            raise ValueError("Use a busca oficial MCP da Gupy.")
        return safe

    def collect(self, browser: Browser, entry_url: str) -> list[JobInput]:
        safe = self.prepare_entry_url(entry_url)
        parsed = urlsplit(safe)
        if parsed.hostname == "portal.gupy.io" and parsed.path == "/api/job-search/jobs":
            term = parse_qs(parsed.query)["jobName"][0]
            jobs: dict[str, JobInput] = {}
            for page in range(5):
                url = "https://portal.gupy.io/api/job-search/jobs?" + urlencode({
                    "jobName": term, "limit": 20, "offset": page * 20,
                })
                batch, _, raw_count = parse_mcp_jobs(
                    browser.fetch_json(url, allowed_hosts=("portal.gupy.io",))
                )
                jobs.update((job.external_id, job) for job in batch)
                if raw_count < 20:
                    break
            return list(jobs.values())
        if parsed.hostname != _HOST:
            return super().collect(browser, safe)
        validate_public_hostname_resolution(_HOST)
        term = parse_qs(parsed.query)["jobName"][0]
        jobs: dict[str, JobInput] = {}
        with httpx.Client(timeout=25, follow_redirects=False, trust_env=False) as client:
            mcp = GupyMCPClient(client)
            mcp.initialize()
            for page in range(_MAX_PAGES):
                offset = page * _PAGE_SIZE
                batch, _, raw_count = parse_mcp_jobs(mcp.search(term, offset))
                before = len(jobs)
                jobs.update((job.external_id, job) for job in batch)
                if not raw_count or raw_count < _PAGE_SIZE:
                    break
                # The server may report a page-capped total despite additional pages.
                if batch and len(jobs) == before:
                    break
        return list(jobs.values())
