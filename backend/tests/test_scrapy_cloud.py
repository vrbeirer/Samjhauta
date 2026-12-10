import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import httpx
import pytest

from backend import scrapy_cloud
from backend.vendor_pricing import CACHE_PATH, CELEBRATION_PARK_LISTING


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
@pytest.mark.parametrize("currency", ["INR", "GBP"])
async def test_cloud_job_only_imports_verified_rupee_tariffs(monkeypatch, currency):
    monkeypatch.setenv("ZYTE_SCRAPY_CLOUD_KEY", "cloud-test")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "db-test")
    now = datetime.now(UTC).isoformat()
    rows = [
        {
            "city": "Bengaluru",
            "function": function,
            "venue_type": "Celebration Park",
            "source": CELEBRATION_PARK_LISTING,
            "currency": currency,
            "price_low_paise": 25_000_000,
            "price_high_paise": 25_000_000,
            "fetched_at": now,
            "cost_basis": "venue_rental",
        }
        for function in ("wedding", "reception")
    ]
    cloud_requests = []

    def cloud(request):
        cloud_requests.append(request)
        assert request.headers["authorization"].startswith("Basic ")
        if request.url.path == "/api/run.json":
            assert request.url.host == "app.zyte.com"
            assert b"units=1" in request.content
            assert b"city=Bengaluru" in request.content
            return httpx.Response(200, json={"jobid": "888560/1/7"})
        if request.url.path == "/api/jobs/list.json":
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "id": "888560/1/7",
                            "state": "finished",
                            "close_reason": "finished",
                        }
                    ]
                },
            )
        assert request.url.host == "storage.zyte.com"
        assert request.url.path == "/items/888560/1/7"
        return httpx.Response(200, json=rows)

    writes = []

    def db(request):
        if request.url.path.endswith("claim_vendor_refresh"):
            return httpx.Response(200, json=0)
        if request.url.path == CACHE_PATH:
            writes.extend(json.loads(request.content))
        return httpx.Response(201)

    client_class = httpx.AsyncClient
    async with client_class(
        base_url="https://db.test", transport=httpx.MockTransport(db)
    ) as database:
        monkeypatch.setattr(
            scrapy_cloud.httpx,
            "AsyncClient",
            lambda **kwargs: client_class(
                transport=httpx.MockTransport(cloud), **kwargs
            ),
        )
        assert await scrapy_cloud.refresh_cloud_tariffs(
            database, "Bengaluru", {"wedding"}, 200, 200
        ) is (currency == "INR")

    assert len(cloud_requests) == 3
    assert [row["function"] for row in writes] == (
        ["wedding", "reception"] if currency == "INR" else []
    )


@pytest.mark.anyio
async def test_cloud_job_skips_when_negotiation_needs_an_unpriced_function(monkeypatch):
    monkeypatch.setenv("ZYTE_SCRAPY_CLOUD_KEY", "cloud-test")
    database = AsyncMock()
    assert (
        await scrapy_cloud.refresh_cloud_tariffs(
            database, "Bengaluru", {"engagement"}, 200, 200
        )
        is False
    )
    database.post.assert_not_awaited()
