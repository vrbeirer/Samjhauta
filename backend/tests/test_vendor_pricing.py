import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from pydantic import ValidationError

from backend import vendor_mcp
from backend.vendor_pricing import CACHE_PATH, PricingLookup, cached_prices
from backend.vendor_refresh import (
    REFRESH_PATH,
    ROBOTS,
    SOURCE,
    SourceFailure,
    full_day_rent,
    refresh_prices,
)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(autouse=True)
def server_key(monkeypatch):
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "test-key")


@pytest.fixture
def tariff_page():
    rows = "".join(
        f"<tr><td>{number}</td><td>Package @</td><td>{rupees}</td>"
        "<td>5,000</td><td>4,000</td><td>3,000</td><td>2,000</td><td>1,000</td></tr>"
        for number, rupees in enumerate(("1,23,456/-", "98,000", "73,000", "92,000"), 1)
    )
    return (
        "<table><tr><th>Timewise Rent (Rs. excluding GST)</th></tr>"
        "<tr><th>Hall Details</th><th>Full Day (8 AM to 10 PM)</th></tr>"
        f"{rows}</table>"
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("tariff_status", "robots_rules", "result", "request_count"),
    [
        (200, "", "updated", 2),
        (200, "/tariff-packages.html", "suspended", 1),
        (403, "", "suspended", 2),
        (429, "", "deferred", 2),
        (200, "changed_markup", "deferred", 2),
    ],
)
async def test_refresh_records_prices_or_leaves_last_good_untouched(
    tariff_page, tariff_status, robots_rules, result, request_count
):
    paths = []
    writes = {}

    def source_handler(request):
        paths.append(str(request.url))
        if str(request.url) == ROBOTS:
            disallow = "" if robots_rules == "changed_markup" else robots_rules
            return httpx.Response(200, text=f"User-agent: *\nDisallow: {disallow}\n")
        assert str(request.url) == SOURCE
        page = (
            "<html>Missing tariff</html>"
            if robots_rules == "changed_markup"
            else tariff_page
        )
        return httpx.Response(tariff_status, text=page, headers={"Retry-After": "7200"})

    def db_handler(request):
        assert request.method == "POST"
        if request.url.path.endswith("/claim_vendor_refresh"):
            return httpx.Response(200, json=0)
        writes[request.url.path] = json.loads(request.content)
        return httpx.Response(201)

    started = datetime.now(UTC)
    async with (
        httpx.AsyncClient(
            base_url="http://db.test", transport=httpx.MockTransport(db_handler)
        ) as db,
        httpx.AsyncClient(transport=httpx.MockTransport(source_handler)) as source,
    ):
        assert await refresh_prices(db, source) == result
    assert paths == [ROBOTS, SOURCE][:request_count]
    state = writes[REFRESH_PATH]
    assert state["suspended"] is (result == "suspended")
    if result == "updated":
        assert state["failures"] == 0
        assert {row["function"] for row in writes[CACHE_PATH]} == {
            "engagement",
            "sangeet",
            "wedding",
            "reception",
        }
        for row in writes[CACHE_PATH]:
            assert row["source"] == SOURCE
            assert row["cost_basis"] == "venue_rental"
            assert (row["price_low_paise"], row["price_high_paise"]) == (
                7_300_000,
                12_345_600,
            )
            assert datetime.fromisoformat(row["expires_at"]) - datetime.fromisoformat(
                row["fetched_at"]
            ) == timedelta(days=7)
    else:
        assert state["failures"] == 1
        assert CACHE_PATH not in writes
        wait_hours = 2 if tariff_status == 429 else 1
        assert datetime.fromisoformat(state["next_attempt_at"]) >= started + timedelta(
            hours=wait_hours
        )


@pytest.mark.anyio
async def test_skipped_refresh_never_calls_source():
    def unclaimed(request):
        assert request.url.path == "/rest/v1/rpc/claim_vendor_refresh"
        return httpx.Response(200, content=b"null")

    def unexpected_source(request):
        pytest.fail("A refresh without a claim must skip the source.")

    async with (
        httpx.AsyncClient(
            base_url="http://db.test", transport=httpx.MockTransport(unclaimed)
        ) as db,
        httpx.AsyncClient(transport=httpx.MockTransport(unexpected_source)) as source,
    ):
        assert await refresh_prices(db, source) == "skipped"


@pytest.mark.anyio
async def test_cache_and_tool_report_coverage_with_stale_source_dates(monkeypatch):
    now = datetime.now(UTC)
    fetched = now - timedelta(days=14)
    expired = now - timedelta(days=7)
    newest = now - timedelta(days=10)
    row = {
        "function": "wedding",
        "venue_type": "Banquet hall",
        "source": SOURCE,
        "cost_basis": "venue_rental",
        "price_low_paise": 7_300_000,
        "price_high_paise": 12_345_600,
        "fetched_at": fetched.isoformat(),
        "expires_at": expired.isoformat(),
    }

    def db_handler(request):
        assert request.method == "GET"
        assert request.url.path == CACHE_PATH
        assert request.url.params["venue_type"] == "eq.Banquet hall"
        assert "expires_at" not in request.url.params
        if request.url.params["city"] == "ilike.Pune":
            return httpx.Response(200, json=[])
        assert request.url.params["city"] == "ilike.mumbai"
        return httpx.Response(
            200,
            json=[
                {**row, "fetched_at": newest.isoformat(), "price_low_paise": 8_000_000},
                row,
            ],
        )

    async with httpx.AsyncClient(
        base_url="http://db.test", transport=httpx.MockTransport(db_handler)
    ) as db:

        async def local_database():
            yield db

        monkeypatch.setattr(vendor_mcp, "supabase_client", local_database)
        lookup = PricingLookup(
            city="mumbai", venue_type="Banquet hall", functions=["wedding"]
        )
        estimates = await cached_prices(db, lookup)
        assert len(estimates) == 1
        quote = estimates[0]
        assert quote.source_updated_at == newest
        assert quote.expires_at == expired
        assert quote.estimated_cost_range_paise == (8_000_000, 12_345_600)
        available = await vendor_mcp.lookup_vendor_prices(lookup)
        assert available.status == "available"
        assert available.estimates == estimates
        partial = await vendor_mcp.lookup_vendor_prices(
            lookup.model_copy(update={"functions": ["wedding", "engagement"]})
        )
        assert partial.status == "partial"
        unavailable = await vendor_mcp.lookup_vendor_prices(
            lookup.model_copy(update={"city": "Pune"})
        )
        assert unavailable.status == "unavailable"
        assert unavailable.estimates == []


def test_lookup_rejects_wildcard_city_and_unknown_function():
    for city, functions in (("Mum%", ["wedding"]), ("Mumbai", ["party"])):
        with pytest.raises(ValidationError):
            PricingLookup(city=city, functions=functions)


def test_tariff_column_reordering_is_rejected(tariff_page):
    changed = tariff_page.replace(
        "<th>Hall Details</th>", "<th>Hall Details</th><th>Extra fee</th>"
    )
    with pytest.raises(SourceFailure, match="tariff columns changed"):
        full_day_rent(changed)
