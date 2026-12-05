import json

import httpx

from quati.plugins.gupy_mcp import GupyMCPClient, parse_mcp_jobs
from quati.plugins.remotar import RemotarPlugin
from quati.plugins.structured import SolidesPlugin


def test_gupy_mcp_handshake_and_nested_payload():
    calls = []
    item = {
        "id": 123, "name": "Assistente administrativo",
        "careerPageName": "ACME", "jobUrl": "https://acme.gupy.io/job/123",
        "workplaceType": "hybrid", "description": "<p>Rotinas administrativas</p>",
        "disabilities": True,
    }

    def handler(request):
        msg = json.loads(request.content)
        calls.append(msg["method"])
        assert request.url.host == "candidates.mcp.api.gupy.io"
        if msg["method"] == "initialize":
            result = {"protocolVersion": "2025-03-26"}
        elif msg["method"] == "notifications/initialized":
            assert request.headers["mcp-session-id"] == "session-test"
            return httpx.Response(202)
        else:
            assert msg["params"]["name"] == "search_jobs"
            assert msg["params"]["arguments"]["offset"] == 100
            result = {"content": [{"type": "text", "text": json.dumps({
                "data": {"data": [item], "pagination": {"total": 200}}
            })}]}
        body = json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result})
        return httpx.Response(
            200, headers={"Content-Type": "text/event-stream", "Mcp-Session-Id": "session-test"},
            text=f"event: message\ndata: {body}\n\n",
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        mcp = GupyMCPClient(client)
        mcp.initialize()
        jobs, total, raw = parse_mcp_jobs(mcp.search("assistente administrativo", 100))
    assert calls == ["initialize", "notifications/initialized", "tools/call"]
    assert total == 200 and raw == 1 and len(jobs) == 1
    assert "Híbrido" in jobs[0].description and "PCD" in jobs[0].description


def test_solides_portal_parser_preserves_modalities_and_pcd():
    jobs, total = SolidesPlugin().parse_portal_payload({"totalPages": 2, "data": [
        {"id": 1, "title": "Assistente", "companyName": "Acme",
         "jobType": "presencial", "pcdOnly": True, "receivingResume": True},
        {"id": 2, "title": "Assistente", "companyName": "Acme", "isHiddenJob": True},
    ]})
    assert total == 2 and len(jobs) == 1
    assert jobs[0].url == "https://vagas.solides.com.br/vaga/1"
    assert "PCD" in jobs[0].description and "presencial" in jobs[0].description


def test_remotar_rejects_expired_jobs():
    item = {"id": 1, "title": "Assistente", "company": {"name": "ACME"},
            "active": True, "externalLink": "https://acme.gupy.io/job/1", "type": "hybrid"}
    job = RemotarPlugin.parse_job(item)
    assert job and "Híbrido" in job.description
    assert RemotarPlugin.parse_job(dict(item, expired=True)) is None
