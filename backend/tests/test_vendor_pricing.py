import json
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from pydantic import ValidationError

from backend import vendor_mcp, worker
from backend.agents.schemas import VenueEstimate
from backend.submissions import SideSubmission
from backend.vendor_pricing import CACHE_PATH, PricingLookup, cached_prices
from backend.vendor_refresh import (
    KOLHAPUR_TARIFF,
    REFRESH_PATH,
    ROBOTS,
    SOURCE,
    SourceFailure,
    celebration_park_rent,
    full_day_rent,
    kolhapur_hall_rent,
    refresh_prices,
)


@pytest.fixture
def anyio_backend():
    return "asyncio"


def test_celebration_park_reads_only_the_published_per_event_wedding_rate():
    page = (
        "<title>Pricing &amp; Rental Rates | Celebration Park</title>"
        "<div><h2>Other events</h2><p>₹75,000</p></div>"
        "<div><h2>Weddings &amp; Receptions</h2><p>₹2,50,000</p>"
        "<p>+ applicable GST, per event</p></div>"
    )
    assert celebration_park_rent(page) == (25_000_000, 25_000_000)
    with pytest.raises(SourceFailure, match="basis changed"):
        celebration_park_rent(page.replace("per event", "per guest"))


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


@pytest.mark.anyio
async def test_kolhapur_refresh_uses_only_separate_hall_rental():
    html = (
        f"<title>{KOLHAPUR_TARIFF.venue} - wedding venue, Kolhapur</title>"
        + "".join(
            f'<div role="button">{event}</div>'
            for event in (
                "Wedding ceremony",
                "Wedding reception",
                "Sangeet",
                "Engagement",
            )
        )
        + "".join(
            f'<div class="UIDotLine__wrap--test"><div><span>{label}</span></div><div>{value}</div></div>'
            for label, value in (
                ("Capacity", "160 – 700 people"),
                ("Seating capacity", "400 people"),
                ("Possible to rent without food", "Yes, ₹30,000"),
            )
        )
    )
    assert kolhapur_hall_rent(html) == (3_000_000, 3_000_000)
    with pytest.raises(SourceFailure, match="event coverage"):
        kolhapur_hall_rent(html.replace("Sangeet", "Other"))
    with pytest.raises(SourceFailure, match="seating limits"):
        kolhapur_hall_rent(html.replace("400 people", "300 people"))
    with pytest.raises(SourceFailure, match="hall rent"):
        kolhapur_hall_rent(html.replace("Yes, ₹30,000", "No"))
    rows = []

    def database(request):
        if request.url.path.endswith("/claim_vendor_refresh"):
            return httpx.Response(200, json=0)
        if request.url.path == CACHE_PATH:
            rows.extend(json.loads(request.content))
        return httpx.Response(201)

    def source(request):
        if str(request.url) == KOLHAPUR_TARIFF.robots:
            return httpx.Response(200, text="User-agent: *\nDisallow:\n")
        assert str(request.url) == KOLHAPUR_TARIFF.url
        return httpx.Response(200, text=html)

    async with (
        httpx.AsyncClient(
            base_url="http://db.test", transport=httpx.MockTransport(database)
        ) as db,
        httpx.AsyncClient(transport=httpx.MockTransport(source)) as client,
    ):
        assert await refresh_prices(db, client, KOLHAPUR_TARIFF) == "updated"
    assert len(rows) == 4
    assert all(
        row["city"] == "Kolhapur" and row["price_low_paise"] == 3_000_000
        for row in rows
    )


@pytest.mark.anyio
@pytest.mark.parametrize("guest_limit,priced", [(200, True), (100, False)])
async def test_uncached_kolhapur_run_refreshes_only_when_listing_fits(
    monkeypatch, guest_limit, priced
):
    now = datetime.now(UTC)
    quote = VenueEstimate(
        function="wedding",
        venue_type=KOLHAPUR_TARIFF.venue,
        estimated_cost_range_paise=(3_000_000, 3_000_000),
        source_updated_at=now,
        source=KOLHAPUR_TARIFF.url,
        cost_basis="venue_rental",
    )
    cache = AsyncMock(side_effect=[[], [quote]])
    refresh = AsyncMock()
    monkeypatch.setattr(worker, "cached_prices", cache)
    monkeypatch.setattr(worker, "refresh_kolhapur_prices", refresh)
    run = worker.ClaimedRun(
        negotiation_id=uuid4(),
        run_id=uuid4(),
        lease_token=uuid4(),
        city="KOLHAPUR",
        grounding=None,
        rounds=[],
        submissions=[
            SideSubmission(
                side=side,
                budget_paise=5_000_000,
                functions=["wedding"],
                required_functions=["wedding"],
                guest_count=guest_limit,
                minimum_guest_count=90,
                venue_preference="Banquet hall",
                flexibility_notes=None,
                submitted_at=now,
            )
            for side in ("dulha", "dulhan")
        ],
    )
    async with httpx.AsyncClient() as db:
        assert await worker.vendor_grounding(db, run) == ([quote] if priced else None)
    assert refresh.await_count == int(priced)
