import asyncio
import logging
import re
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Literal, get_args
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup
from pydantic import AwareDatetime, BaseModel, TypeAdapter, ValidationError

from backend.agents.schemas import MAX_PAISE
from backend.contracts import WeddingFunction
from backend.supabase import server_headers, supabase_client
from backend.vendor_pricing import (
    CACHE_PATH,
    CELEBRATION_PARK_LISTING,
    KOLHAPUR_GUEST_RANGE,
    KOLHAPUR_LISTING,
    KOLHAPUR_VENUE,
    MUMBAI_LISTING,
)

logger = logging.getLogger(__name__)

SOURCE = MUMBAI_LISTING
ROBOTS = "https://www.panjiwadi.com/robots.txt"
USER_AGENT = "SamjhautaPricing"
REFRESH_PATH = "/rest/v1/vendor_price_refresh"
REFRESH_INTERVAL = timedelta(days=7)
MAX_RESPONSE_BYTES = 512 * 1024

RefreshResult = Literal["updated", "skipped", "deferred", "suspended"]
ClaimResult = TypeAdapter(int | None)


class RefreshState(BaseModel):
    failures: int = 0
    next_attempt_at: AwareDatetime
    suspended: bool = False


class SourceFailure(RuntimeError):
    def __init__(
        self, reason: str, *, blocked: bool = False, retry_after: str | None = None
    ) -> None:
        super().__init__(reason)
        self.blocked = blocked
        self.retry_after = retry_after


async def source_text(client: httpx.AsyncClient, url: str) -> str:
    async with client.stream(
        "GET", url, headers={"User-Agent": USER_AGENT}, follow_redirects=False
    ) as response:
        if response.status_code in {401, 403, 451} or response.headers.get(
            "cf-mitigated"
        ):
            raise SourceFailure("source access blocked", blocked=True)
        if response.is_redirect:
            raise SourceFailure("source URL changed", blocked=True)
        if response.status_code != 200:
            raise SourceFailure(
                f"source HTTP {response.status_code}",
                retry_after=response.headers.get("Retry-After"),
            )
        body = bytearray()
        async for chunk in response.aiter_bytes(chunk_size=8192):
            body.extend(chunk)
            if len(body) > MAX_RESPONSE_BYTES:
                raise SourceFailure("source response exceeded size limit")
        return body.decode(response.encoding or "utf-8", errors="replace")


def full_day_rent(html: str) -> tuple[int, int]:
    page = BeautifulSoup(html, "html.parser")
    heading = page.find(
        "th", string=re.compile(r"^\s*Timewise Rent \(Rs\. excluding GST\)\s*$")
    )
    if heading is None:
        raise SourceFailure("tariff table changed")
    table = heading.find_parent("table")
    if table is None:
        raise SourceFailure("tariff table changed")
    full_day = table.find(
        "th", string=re.compile(r"^\s*Full Day \(8 AM to 10 PM\)\s*$")
    )
    if full_day is None:
        raise SourceFailure("tariff columns changed")
    header = full_day.find_parent("tr")
    columns = header.find_all(["th", "td"], recursive=False) if header else []
    if len(columns) < 2 or columns[1] is not full_day:
        raise SourceFailure("tariff columns changed")

    prices: dict[str, int] = {}
    for row in header.find_next_siblings("tr"):
        cells = row.find_all("td", recursive=False)
        if not cells:
            continue
        number = cells[0].get_text(strip=True)
        if number not in {"1", "2", "3", "4"}:
            continue
        if len(cells) != 8 or number in prices:
            raise SourceFailure("tariff rows changed")
        package = cells[1].get_text(" ", strip=True)
        rupees = cells[2].get_text(strip=True)
        if not package.endswith("@") or not re.fullmatch(
            r"[1-9]\d{0,2}(?:,\d{2})*,\d{3}(?:/-)?", rupees
        ):
            raise SourceFailure("standard full-day price changed")
        digits = rupees.removesuffix("/-").replace(",", "")
        if len(digits) > 14:
            raise SourceFailure("standard full-day price out of range")
        paise = int(digits) * 100
        if paise > MAX_PAISE:
            raise SourceFailure("standard full-day price out of range")
        prices[number] = paise

    if len(prices) != 4:
        raise SourceFailure("standard tariff packages missing")
    return min(prices.values()), max(prices.values())


@dataclass(frozen=True)
class TariffSource:
    url: str
    robots: str
    city: str
    venue: str
    price_range: Callable[[str], tuple[int, int]]


def kolhapur_hall_rent(html: str) -> tuple[int, int]:
    page = BeautifulSoup(html, "html.parser")
    title = page.find("title")
    if (
        title is None
        or title.get_text(" ", strip=True)
        != f"{KOLHAPUR_VENUE} - wedding venue, Kolhapur"
    ):
        raise SourceFailure("listing venue changed")
    for event in ("Wedding ceremony", "Wedding reception", "Sangeet", "Engagement"):
        if page.find(attrs={"role": "button"}, string=event) is None:
            raise SourceFailure("listing event coverage changed")

    def value(label: str) -> str:
        matches = page.find_all("span", string=label)
        if len(matches) != 1:
            raise SourceFailure("listing price or capacity labels changed")
        row = matches[0].find_parent("div", class_=re.compile("^UIDotLine__wrap--"))
        if row is None:
            raise SourceFailure("listing row changed")
        return (
            " ".join(row.get_text(" ", strip=True).split()).removeprefix(label).strip()
        )

    capacity = re.fullmatch(r"([0-9]+) [–-] ([0-9]+) people", value("Capacity"))
    seating = re.fullmatch(r"([0-9]+) people", value("Seating capacity"))
    if (
        not capacity
        or not seating
        or (int(capacity[1]), min(int(capacity[2]), int(seating[1])))
        != KOLHAPUR_GUEST_RANGE
    ):
        raise SourceFailure("listing seating limits changed")
    rent = re.fullmatch(
        r"Yes, ₹([1-9][0-9]{0,2}(?:,[0-9]{3}){1,3})",
        value("Possible to rent without food"),
    )
    if not rent:
        raise SourceFailure("separate hall rent unavailable")
    amount = int(rent[1].replace(",", "")) * 100
    if amount > MAX_PAISE:
        raise SourceFailure("listing rent out of range")
    return amount, amount


MUMBAI_TARIFF = TariffSource(SOURCE, ROBOTS, "Mumbai", "Banquet hall", full_day_rent)
KOLHAPUR_TARIFF = TariffSource(
    KOLHAPUR_LISTING,
    "https://kolhapur.wedding.net/robots.txt",
    "Kolhapur",
    KOLHAPUR_VENUE,
    kolhapur_hall_rent,
)


def celebration_park_rent(html: str) -> tuple[int, int]:
    page = BeautifulSoup(html, "html.parser")
    heading = page.find("h2", string="Weddings & Receptions")
    if (
        page.title is None
        or page.title.get_text(strip=True)
        != "Pricing & Rental Rates | Celebration Park"
        or heading is None
    ):
        raise SourceFailure("wedding tariff card missing")
    price = heading.find_next_sibling()
    basis = price.find_next_sibling() if price else None
    if (
        price is None
        or price.name != "p"
        or basis is None
        or basis.get_text(strip=True) != "+ applicable GST, per event"
    ):
        raise SourceFailure("wedding tariff basis changed")
    match = re.fullmatch(
        r"₹([1-9][0-9]?(?:,[0-9]{2})*,[0-9]{3})", price.get_text(strip=True)
    )
    if match is None:
        raise SourceFailure("wedding rental amount unavailable")
    amount = int(match[1].replace(",", "")) * 100
    if amount > MAX_PAISE:
        raise SourceFailure("wedding rental amount out of range")
    return amount, amount


CELEBRATION_PARK_TARIFF = TariffSource(
    CELEBRATION_PARK_LISTING,
    "https://planawedding.in/robots.txt",
    "Bengaluru",
    "Celebration Park",
    celebration_park_rent,
)

TARIFFS_BY_CITY = {
    "mumbai": (MUMBAI_TARIFF, get_args(WeddingFunction)),
    "kolhapur": (KOLHAPUR_TARIFF, get_args(WeddingFunction)),
    "bengaluru": (CELEBRATION_PARK_TARIFF, ("wedding", "reception")),
}

kolhapur_refresh_lock = asyncio.Lock()


async def fetch_tariff(
    client: httpx.AsyncClient, tariff: TariffSource
) -> tuple[int, int]:
    async with asyncio.timeout(25):
        robots_text = await source_text(client, tariff.robots)
        if not re.search(r"^\s*user-agent\s*:", robots_text, re.I | re.M):
            raise SourceFailure("robots rules unavailable")
        robots = RobotFileParser(tariff.robots)
        robots.parse(robots_text.splitlines())
        if not robots.can_fetch(USER_AGENT, tariff.url):
            raise SourceFailure("robots disallows tariff path", blocked=True)
        return tariff.price_range(await source_text(client, tariff.url))


def retry_time(now: datetime, failures: int, retry_after: str | None) -> datetime:
    backoff = now + timedelta(hours=min(24, 2 ** min(failures - 1, 5)))
    if retry_after:
        try:
            retry_at = (
                now + timedelta(seconds=int(retry_after))
                if retry_after.isascii() and retry_after.isdecimal()
                else parsedate_to_datetime(retry_after)
            )
            if retry_at.tzinfo is not None:
                return max(backoff, retry_at)
        except (OverflowError, ValueError):
            pass
    return backoff


async def refresh_prices(
    database: httpx.AsyncClient,
    source_client: httpx.AsyncClient,
    tariff: TariffSource = MUMBAI_TARIFF,
) -> RefreshResult:
    headers = server_headers()
    claimed = await database.post(
        "/rest/v1/rpc/claim_vendor_refresh",
        headers=headers,
        json={"p_source": tariff.url},
    )
    claimed.raise_for_status()
    prior_failures = ClaimResult.validate_json(claimed.content)
    if prior_failures is None:
        return "skipped"

    upsert_headers = {**headers, "Prefer": "resolution=merge-duplicates"}
    try:
        low, high = await fetch_tariff(source_client, tariff)
    except (httpx.RequestError, TimeoutError, SourceFailure) as error:
        reason = (
            str(error) if isinstance(error, SourceFailure) else type(error).__name__
        )
        blocked = isinstance(error, SourceFailure) and error.blocked
        retry_after = error.retry_after if isinstance(error, SourceFailure) else None
        failures = prior_failures + 1
        state = RefreshState(
            failures=failures,
            next_attempt_at=retry_time(datetime.now(UTC), failures, retry_after),
            suspended=blocked,
        )
        result = "suspended" if blocked else "deferred"
        logger.warning("Vendor refresh %s for %s (%s)", result, tariff.url, reason)
    else:
        now = datetime.now(UTC)
        state = RefreshState(next_attempt_at=now + REFRESH_INTERVAL)
        saved = await database.post(
            CACHE_PATH,
            headers=upsert_headers,
            json=[
                {
                    "city": tariff.city,
                    "function": function,
                    "venue_type": tariff.venue,
                    "source": tariff.url,
                    "price_low_paise": low,
                    "price_high_paise": high,
                    "fetched_at": now.isoformat(),
                    "expires_at": state.next_attempt_at.isoformat(),
                    "cost_basis": "venue_rental",
                }
                for function in TARIFFS_BY_CITY[tariff.city.casefold()][1]
            ],
        )
        saved.raise_for_status()
        result = "updated"
        logger.info("Refreshed vendor pricing from %s", tariff.url)

    saved_state = await database.post(
        REFRESH_PATH,
        headers=upsert_headers,
        json={"source": tariff.url, **state.model_dump(mode="json")},
    )
    saved_state.raise_for_status()
    return result


async def refresh_kolhapur_prices(database: httpx.AsyncClient) -> RefreshResult:
    async with (
        kolhapur_refresh_lock,
        httpx.AsyncClient(timeout=10, trust_env=False) as source_client,
    ):
        return await refresh_prices(database, source_client, KOLHAPUR_TARIFF)


async def main() -> None:
    from backend.scrapy_cloud import refresh_cloud_tariffs

    async with (
        asynccontextmanager(supabase_client)() as database,
        httpx.AsyncClient(timeout=10, trust_env=False) as source_client,
    ):
        await refresh_prices(database, source_client)
        await refresh_kolhapur_prices(database)
        tariff, functions = TARIFFS_BY_CITY["bengaluru"]
        if not await refresh_cloud_tariffs(
            database, tariff.city, set(functions), 1, 300
        ):
            await refresh_prices(database, source_client, tariff)


async def serve() -> None:
    while True:
        try:
            await main()
        except (httpx.HTTPError, ValidationError):
            logger.warning("vendor_refresh_database_failure")
        await asyncio.sleep(3600)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
