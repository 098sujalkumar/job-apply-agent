import httpx
import pytest

from job_agent.sources.arbeitnow import fetch_arbeitnow
from job_agent.sources.ashby import fetch_ashby_board
from job_agent.sources.greenhouse import fetch_greenhouse_board
from job_agent.sources.himalayas import fetch_himalayas
from job_agent.sources.jobicy import fetch_jobicy
from job_agent.sources.lever import fetch_lever_board
from job_agent.sources.remoteok import fetch_remoteok
from job_agent.sources.remotive import fetch_remotive


@pytest.mark.asyncio
async def test_sources_parse_public_api_payloads():
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "greenhouse.io" in url:
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "id": 123,
                            "title": "Software Engineer",
                            "absolute_url": "https://boards.greenhouse.io/acme/jobs/123",
                            "location": {"name": "Remote - India"},
                            "departments": [{"name": "Engineering"}],
                            "content": "<p>Python &amp; React role</p>",
                        }
                    ]
                },
            )
        if "api.lever.co" in url:
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "abc",
                        "text": "Full Stack Engineer",
                        "hostedUrl": "https://jobs.lever.co/acme/abc",
                        "applyUrl": "https://jobs.lever.co/acme/abc/apply",
                        "categories": {"location": "Bengaluru", "team": "Product"},
                        "workplaceType": "remote",
                        "description": "<p>TypeScript & Node.js</p>",
                    }
                ],
            )
        if "api.ashbyhq.com" in url:
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "id": "xyz",
                            "title": "AI Engineer",
                            "jobUrl": "https://jobs.ashbyhq.com/acme/xyz",
                            "applyUrl": "https://jobs.ashbyhq.com/acme/xyz/application",
                            "location": "Remote",
                            "isRemote": True,
                            "descriptionHtml": "<p>Python ML</p>",
                        }
                    ]
                },
            )
        if "remoteok.com" in url:
            return httpx.Response(
                200,
                json=[
                    {"legal": "notice"},
                    {
                        "id": "999",
                        "position": "Backend Python Developer",
                        "company": "CloudCo",
                        "url": "https://remoteok.com/remote-jobs/999",
                        "tags": ["python", "fastapi"],
                        "description": "<p>API engineering</p>",
                    },
                ],
            )
        if "remotive.com" in url:
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "id": 777,
                            "title": "Python Engineer",
                            "company_name": "RemCo",
                            "url": "https://remotive.com/remote-jobs/777",
                            "candidate_required_location": "Worldwide",
                            "description": "<p>Django & SQL</p>",
                        }
                    ]
                },
            )
        if "himalayas.app" in url:
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "guid": "him-1",
                            "title": "AI Automation Engineer",
                            "companyName": "AutoFlow",
                            "applicationLink": "https://himalayas.app/jobs/autoflow/ai-automation",
                            "locationRestrictions": [],
                            "description": "<p>n8n & Python</p>",
                        }
                    ]
                },
            )
        if "jobicy.com" in url:
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "id": 555,
                            "jobTitle": "LLM Engineer",
                            "companyName": "PromptLab",
                            "url": "https://jobicy.com/jobs/555",
                            "jobGeo": "Anywhere",
                            "jobDescription": "<p>RAG & FastAPI</p>",
                        }
                    ]
                },
            )
        if "arbeitnow.com" in url:
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "slug": "ai-dev-1",
                            "title": "Python AI Developer",
                            "company_name": "EuroAI",
                            "url": "https://arbeitnow.com/jobs/ai-dev-1",
                            "remote": True,
                            "location": "Remote",
                            "description": "<p>Python LLMs</p>",
                        }
                    ]
                },
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        gh = await fetch_greenhouse_board(client, "acme")
        lv = await fetch_lever_board(client, "acme")
        ab = await fetch_ashby_board(client, "acme")
        ro = await fetch_remoteok(client)
        rm = await fetch_remotive(client, ["software-dev"])
        hm = await fetch_himalayas(client)
        jb = await fetch_jobicy(client, ["dev"])
        ar = await fetch_arbeitnow(client, pages=1)

    assert len(gh) == 1 and gh[0].remote is True and "Python & React" in gh[0].description
    assert len(lv) == 1 and lv[0].apply_url.endswith("/apply")
    assert len(ab) == 1 and ab[0].source == "ashby"
    assert len(ro) == 1 and ro[0].company == "CloudCo"
    assert len(rm) == 1 and rm[0].company == "RemCo"
    assert len(hm) == 1 and hm[0].remote is True
    assert len(jb) == 1 and jb[0].company == "PromptLab"
    assert len(ar) == 1 and ar[0].company == "EuroAI"
