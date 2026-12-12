import asyncio
import json

import httpx
import pytest

from backend.app.providers.base import ProviderError
from backend.app.providers.jooble import JoobleProvider


def test_jooble_maps_documented_fields_and_broad_searches_with_mock_transport(monkeypatch) -> None:
    monkeypatch.delenv("JOOBLE_API_BASE_URL", raising=False)
    monkeypatch.delenv("JOOBLE_KEYWORDS", raising=False)
    monkeypatch.delenv("JOOBLE_LOCATIONS", raising=False)
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "jobs": [
                    {
                        "title": "Kelnerka",
                        "company": "Demo Bistro",
                        "location": "Kraków",
                        "link": "https://jobs.example/oferta/1",
                        "snippet": "Praca w kawiarni",
                        "source": "Partner",
                        "salary": "30 zł/h",
                        "id": 321,
                        "updated": "2026-01-01T13:00:00+01:00",
                        "type": "Praca tymczasowa",
                    },
                    {"title": "Niebezpieczny link", "link": "http://jobs.example/oferta/2"},
                    {"title": "Nieprawidłowy link", "link": "https://[broken"},
                    {"title": "Link bez domeny", "link": "https:///oferta/2"},
                    {"title": "Brak tytułu", "link": "https://jobs.example/oferta/3"},
                    None,
                ]
            },
        )

    async def fetch() -> list[object]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = JoobleProvider(api_key="test-key", client=client)
            return await provider.fetch_jobs()

    jobs = asyncio.run(fetch())

    assert len(requests) == 45
    assert all(request.method == "POST" for request in requests)
    assert all(str(request.url) == "https://pl.jooble.org/api/test-key" for request in requests)
    assert [json.loads(request.content)["location"] for request in requests[:9]] == [
        "Kraków",
        "Warszawa",
        "Wrocław",
        "Poznań",
        "Gdańsk",
        "Łódź",
        "Katowice",
        "Lublin",
        "Polska",
    ]
    assert [json.loads(request.content)["keywords"] for request in requests[::9]] == [
        "praca", "student", "bez doświadczenia", "dorywcza", "weekend",
    ]
    assert all(
        json.loads(request.content)["page"] == "1"
        and json.loads(request.content)["ResultOnPage"] == 20
        for request in requests
    )
    assert len(jobs) == 90
    assert jobs[0].title == "Kelnerka"
    assert jobs[0].company == "Demo Bistro"
    assert jobs[0].city == "Kraków"
    assert jobs[0].url == "https://jobs.example/oferta/1"
    assert jobs[0].description == "Praca w kawiarni"
    assert jobs[0].source == "Partner"
    assert jobs[0].salary_raw == "30 zł/h"
    assert jobs[0].provider_id == "jooble:321"
    assert jobs[0].source_updated_at.isoformat() == "2026-01-01T12:00:00+00:00"
    assert jobs[0].employment_type == "Praca tymczasowa"
    assert jobs[1].company == "Nie podano"


def test_jooble_http_failure_is_safe_and_does_not_expose_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text="secret=test-key")

    async def fetch() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await JoobleProvider(api_key="test-key", client=client).fetch_jobs()

    with pytest.raises(ProviderError, match="Jooble returned HTTP 403") as error:
        asyncio.run(fetch())
    assert "test-key" not in str(error.value)


def test_jooble_unexpected_response_is_reported_as_provider_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"results": []})

    async def fetch() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await JoobleProvider(api_key="test-key", client=client).fetch_jobs()

    with pytest.raises(ProviderError, match="Jooble returned an unexpected response"):
        asyncio.run(fetch())


def test_jooble_does_not_make_requests_without_api_key() -> None:
    async def fetch() -> list[object]:
        def unexpected_request(request: httpx.Request) -> httpx.Response:
            pytest.fail("unexpected request")

        async with httpx.AsyncClient(transport=httpx.MockTransport(unexpected_request)) as client:
            return await JoobleProvider(api_key="", client=client).fetch_jobs()

    assert asyncio.run(fetch()) == []
