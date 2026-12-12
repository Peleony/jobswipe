import asyncio
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import httpx

from backend.app import main
from backend.app.cleaner import clean_job
from backend.app.database import CLASSIFICATION_STATE_KEY, JobRepository
from backend.app.main import RefreshService
from backend.app.models import RawJob
from backend.app.providers.jooble import JoobleProvider


def make_entries(location: str, page: int, count: int = 20) -> list[dict[str, str]]:
    return [
        {
            "id": f"{location}-{page}-{index}",
            "title": f"Praca {location} {page}-{index}",
            "company": f"Firma {index}",
            "location": location,
            "link": f"https://jobs.example/{location}/{page}/{index}",
            "snippet": "Oferta dla studenta.",
            "salary": "30 zł/h",
            "source": "Partner",
        }
        for index in range(count)
    ]


def test_jooble_import_rotates_and_resumes_pages(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("JOOBLE_REQUESTS_PER_REFRESH", "3")
    monkeypatch.setenv("JOOBLE_DAILY_REQUEST_LIMIT", "90")
    requests: list[tuple[str, int]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        location, page = body["location"], int(body["page"])
        requests.append((location, page))
        return httpx.Response(200, json={"totalCount": 200, "jobs": make_entries(location, page)})

    async def scenario() -> None:
        repository = JobRepository(tmp_path / "jobs.db")
        repository.initialize()
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = JoobleProvider(
                api_key="fake", client=client, keywords="praca",
                locations=["Kraków", "Warszawa"],
            )
            service = RefreshService(repository, [provider])
            first = await service.refresh()
            second = await service.refresh()
        assert first["inserted"] == 60
        assert first["total"] == 60
        assert first["jooble"]["results_received"] == 60
        assert first["jooble"]["requests_this_refresh"] == 3
        assert first["jooble"]["status"] == "batch_complete"
        assert second["inserted"] == 60
        assert second["total"] == 120

    asyncio.run(scenario())
    assert requests == [
        ("Kraków", 1), ("Warszawa", 1), ("Kraków", 2),
        ("Warszawa", 2), ("Kraków", 3), ("Warszawa", 3),
    ]


def test_jooble_failed_page_is_retained_and_retried_manually(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("JOOBLE_REQUESTS_PER_REFRESH", "5")
    requests: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        page = int(json.loads(request.content)["page"])
        requests.append(page)
        if page == 2 and requests.count(2) == 1:
            raise httpx.ConnectError("offline", request=request)
        return httpx.Response(
            200,
            json={
                "totalCount": 40,
                "jobs": make_entries("Kraków", page),
            },
        )

    async def scenario() -> None:
        repository = JobRepository(tmp_path / "jobs.db")
        repository.initialize()
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = RefreshService(
                repository,
                [JoobleProvider(api_key="fake", client=client, keywords="praca", locations=["Kraków"])],
            )
            first = await service.refresh()
            assert first["inserted"] == 20
            assert first["jooble"]["requests_this_refresh"] == 2
            assert "ConnectError" in first["provider_errors"][0]
            state = repository.load_provider_state("jooble")
            search = state["searches"][JoobleProvider.search_key(("praca", "Kraków"))]
            assert search["page"] == 2
            assert repository.count() == 20
            second = await service.refresh()
            assert second["inserted"] == 20
            assert second["total"] == 40
            assert second["jooble"]["status"] == "complete"

    asyncio.run(scenario())
    assert requests == [1, 2, 2]


def test_jooble_local_budget_and_utc_reset_preserve_cursor(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("JOOBLE_DAILY_REQUEST_LIMIT", "2")
    monkeypatch.setenv("JOOBLE_REQUESTS_PER_REFRESH", "10")
    monkeypatch.setattr(main, "_utc_today", lambda: date(2026, 3, 10))
    requests: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        page = int(json.loads(request.content)["page"])
        requests.append(page)
        return httpx.Response(
            200,
            json={"totalCount": 60, "jobs": make_entries("Kraków", page)},
        )

    async def scenario() -> None:
        repository = JobRepository(tmp_path / "jobs.db")
        repository.initialize()
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = RefreshService(
                repository,
                [JoobleProvider(api_key="fake", client=client, keywords="praca", locations=["Kraków"])],
            )
            first = await service.refresh()
            second = await service.refresh()
            assert first["jooble"]["status"] == "daily_limit"
            assert first["jooble"]["requests_remaining"] == 0
            assert second["jooble"]["requests_this_refresh"] == 0

            state = repository.load_provider_state("jooble")
            state["day"] = "2026-03-09"
            monkeypatch.setattr(main, "_utc_today", lambda: date(2026, 3, 11))
            repository.save_provider_state("jooble", state)
            next_day = await service.refresh()
            assert next_day["jooble"]["requests_today"] == 1
            assert next_day["jooble"]["requests_this_refresh"] == 1

    asyncio.run(scenario())
    assert requests == [1, 2, 3]


def test_daily_budget_rolls_over_inside_a_refresh(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("JOOBLE_DAILY_REQUEST_LIMIT", "2")
    monkeypatch.setenv("JOOBLE_REQUESTS_PER_REFRESH", "2")
    current_day = [date(2026, 3, 10)]
    monkeypatch.setattr(main, "_utc_today", lambda: current_day[0])
    requests: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        page = int(json.loads(request.content)["page"])
        requests.append(page)
        current_day[0] = date(2026, 3, 11)
        return httpx.Response(
            200,
            json={"totalCount": 200, "jobs": make_entries("Kraków", page)},
        )

    async def scenario() -> None:
        repository = JobRepository(tmp_path / "jobs.db")
        repository.initialize()
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = RefreshService(
                repository,
                [JoobleProvider(api_key="fake", client=client, keywords="praca", locations=["Kraków"])],
            )
            result = await service.refresh()
            state = repository.load_provider_state("jooble")
            assert result["jooble"]["requests_this_refresh"] == 2
            assert result["jooble"]["requests_today"] == 1
            assert state["day"] == "2026-03-11"

    asyncio.run(scenario())
    assert requests == [1, 2]


def test_daily_budget_setting_is_capped_at_official_limit(monkeypatch) -> None:
    monkeypatch.setenv("JOOBLE_DAILY_REQUEST_LIMIT", "500")
    assert main._bounded_setting("JOOBLE_DAILY_REQUEST_LIMIT", 90, 100) == 100


def test_refresh_budget_is_capped_at_twenty_requests(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("JOOBLE_DAILY_REQUEST_LIMIT", "90")
    monkeypatch.setenv("JOOBLE_REQUESTS_PER_REFRESH", "200")
    requests: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        page = int(json.loads(request.content)["page"])
        requests.append(page)
        return httpx.Response(
            200,
            json={"totalCount": 1000, "jobs": make_entries("Kraków", page)},
        )

    async def scenario() -> None:
        repository = JobRepository(tmp_path / "jobs.db")
        repository.initialize()
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = RefreshService(
                repository,
                [JoobleProvider(api_key="fake", client=client, keywords="praca", locations=["Kraków"])],
            )
            result = await service.refresh()
            assert result["jooble"]["requests_this_refresh"] == 20
            assert result["jooble"]["requests_today"] == 20
            assert result["jooble"]["status"] == "batch_complete"

    asyncio.run(scenario())
    assert requests == list(range(1, 21))


def test_jooble_429_pauses_until_utc_reset_and_retries_same_page(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("JOOBLE_REQUESTS_PER_REFRESH", "5")
    monkeypatch.setattr(main, "_utc_today", lambda: date(2026, 3, 10))
    requests: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(int(json.loads(request.content)["page"]))
        if len(requests) == 1:
            return httpx.Response(429)
        return httpx.Response(
            200,
            json={"totalCount": 1, "jobs": make_entries("Kraków", 1, count=1)},
        )

    async def scenario() -> None:
        repository = JobRepository(tmp_path / "jobs.db")
        repository.initialize()
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = RefreshService(
                repository,
                [JoobleProvider(api_key="fake", client=client, keywords="praca", locations=["Kraków"])],
            )
            limited = await service.refresh()
            assert limited["jooble"]["status"] == "rate_limited"
            assert "00:00 UTC" in limited["jooble"]["paused_reason"]
            paused = await service.refresh()
            assert paused["jooble"]["requests_this_refresh"] == 0

            monkeypatch.setattr(main, "_utc_today", lambda: date(2026, 3, 11))
            resumed = await service.refresh()
            assert resumed["inserted"] == 1
            assert resumed["jooble"]["status"] == "complete"

    asyncio.run(scenario())
    assert requests == [1, 1]


def test_repeated_page_fingerprint_stops_without_duplicate_import(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("JOOBLE_REQUESTS_PER_REFRESH", "5")
    requests: list[int] = []
    same_page = make_entries("Kraków", 1)

    def handler(request: httpx.Request) -> httpx.Response:
        page = int(json.loads(request.content)["page"])
        requests.append(page)
        return httpx.Response(200, json={
            "totalCount": 100,
            "jobs": same_page if page == 1 else list(reversed(same_page)),
        })

    async def scenario() -> None:
        repository = JobRepository(tmp_path / "jobs.db")
        repository.initialize()
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = RefreshService(
                repository,
                [JoobleProvider(api_key="fake", client=client, keywords="praca", locations=["Kraków"])],
            )
            result = await service.refresh()
            assert result["inserted"] == 20
            assert result["total"] == 20
            assert result["jooble"]["status"] == "complete"
            assert result["jooble"]["requests_this_refresh"] == 2
            await service.refresh()

            state = repository.load_provider_state("jooble")
            state["day"] = "2026-03-09"
            repository.save_provider_state("jooble", state)
            monkeypatch.setattr(main, "_utc_today", lambda: date(2026, 3, 11))
            restarted = await service.refresh()
            assert restarted["jooble"]["requests_this_refresh"] == 2
            assert restarted["jooble"]["status"] == "complete"

    asyncio.run(scenario())
    assert requests == [1, 2, 1, 2]


def test_refresh_lease_is_exclusive_between_repository_instances(tmp_path) -> None:
    path = tmp_path / "jobs.db"
    first = JobRepository(path)
    second = JobRepository(path)
    first.initialize()

    def acquire(owner: str) -> bool:
        repository = first if owner == "first" else second
        return repository.acquire_refresh_lease("jooble", owner)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(acquire, ["first", "second"]))
    assert sorted(results) == [False, True]


def test_updated_classification_rules_retag_existing_jobs(tmp_path) -> None:
    path = tmp_path / "jobs.db"
    repository = JobRepository(path)
    repository.initialize()
    job = clean_job(RawJob(
        title="Kierowca dostawczy", company="Firma", city="Kraków",
        url="https://example.org/driver", description="Wymagane prawo jazdy kat. B.", source="test",
    ))
    repository.upsert_many([job])
    with sqlite3.connect(path) as connection:
        connection.execute("UPDATE jobs SET tags_json = '[]'")
        connection.execute("DELETE FROM provider_state WHERE provider_name = ?", (CLASSIFICATION_STATE_KEY,))

    repository.initialize()
    assert "kat_b" in repository.list_jobs()[0].tags


def test_legacy_duplicates_keep_both_exclusion_hashes(tmp_path) -> None:
    path = tmp_path / "legacy.db"
    repository = JobRepository(path)
    raw = RawJob(title="Kelner/ka", company="Bistro", city="Warszawa, Mazowieckie",
                 url="https://example.org/first", source="test")
    first = clean_job(raw)
    second = clean_job(raw.model_copy(update={
        "title": "Kelner (K/M)", "city": "Warszawa", "url": "https://example.org/second",
    }))
    with sqlite3.connect(path) as connection:
        connection.execute("""CREATE TABLE jobs (
            job_hash TEXT PRIMARY KEY, title TEXT, company TEXT, city TEXT, url TEXT,
            description TEXT, summary TEXT, source TEXT, industries_json TEXT, tags_json TEXT,
            salary_json TEXT, updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")
        for job in (first, second):
            connection.execute("""INSERT INTO jobs (
                job_hash, title, company, city, url, description, summary, source, industries_json,
                tags_json, updated_at
            ) VALUES (?, ?, ?, ?, ?, '', '', 'test', '[]', '[]', ?)""",
                (job.hash, job.title, job.company, raw.city if job == first else job.city,
                 job.url, "2026-01-01 12:00:00"))
    repository.initialize()
    repository.initialize()
    assert repository.count() == 1
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT last_seen_at FROM jobs").fetchone()[0] == "2026-01-01 12:00:00"
    by_url = clean_job(raw.model_copy(update={"title": "Obsługa sali", "provider_id": "jooble:123"}))
    by_id = clean_job(raw.model_copy(update={
        "title": "Obsługa gości", "url": "https://example.org/third", "provider_id": "jooble:123",
    }))
    assert repository.upsert_many([by_url, by_id]) == (0, 1)
    for job in (first, second, by_url, by_id):
        assert repository.list_jobs(exclude_hashes=[job.hash]) == []


def test_prune_only_after_successful_import(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("JOB_MAX_AGE_DAYS", "21")
    path = tmp_path / "jobs.db"
    repository = JobRepository(path)
    repository.initialize()
    stale = clean_job(RawJob(title="Stara", company="Firma", city="Kraków",
                             url="https://example.org/stale", source="test"))
    repository.upsert_many([stale])
    with sqlite3.connect(path) as connection:
        connection.execute("UPDATE jobs SET last_seen_at = datetime('now', '-22 days')")
    responses = iter([
        httpx.Response(403),
        httpx.Response(200, json={"totalCount": 2, "jobs": [
            {**make_entries("Kraków", 1, 1)[0], "updated": "2000-01-01T00:00:00Z"},
            *make_entries("Kraków", 2, 1),
        ]}),
    ])

    async def scenario() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: next(responses))) as client:
            provider = JoobleProvider(api_key="fake", client=client, keywords="praca", locations=["Kraków"])
            service = RefreshService(repository, [provider])
            failed = await service.refresh()
            assert failed["provider_errors"] and failed["total"] == 1
            succeeded = await service.refresh()
            assert not succeeded["provider_errors"] and succeeded["total"] == 1

    asyncio.run(scenario())
    assert repository.list_jobs()[0].title == "Praca Kraków 2-0"


def test_alias_seen_on_two_search_pages_is_reported_once(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("JOOBLE_REQUESTS_PER_REFRESH", "2")
    repository = JobRepository(tmp_path / "jobs.db")
    repository.initialize()
    rows = make_entries("Kraków", 1, 1)

    def handler(request: httpx.Request) -> httpx.Response:
        keyword = json.loads(request.content)["keywords"]
        return httpx.Response(200, json={
            "totalCount": 1, "jobs": [{**rows[0], "title": f"Praca ({keyword})"}],
        })

    async def scenario() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = JoobleProvider(api_key="fake", client=client, keywords="praca,student",
                                      locations=["Kraków"])
            result = await RefreshService(repository, [provider]).refresh()
        assert (result["fetched"], result["inserted"], result["updated"], result["total"]) == (2, 1, 0, 1)

    asyncio.run(scenario())
