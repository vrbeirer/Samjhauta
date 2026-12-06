import asyncio
import logging
import re
from contextlib import asynccontextmanager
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
from backend.vendor_pricing import CACHE_PATH

logger = logging.getLogger(__name__)

SOURCE = "https://www.panjiwadi.com/tariff-packages.html"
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
    database: httpx.AsyncClient, source_client: httpx.AsyncClient
) -> RefreshResult:
    headers = server_headers()
    claimed = await database.post(
        "/rest/v1/rpc/claim_vendor_refresh", headers=headers, json={"p_source": SOURCE}
    )
    claimed.raise_for_status()
    prior_failures = ClaimResult.validate_json(claimed.content)
    if prior_failures is None:
        return "skipped"

    upsert_headers = {**headers, "Prefer": "resolution=merge-duplicates"}
    try:
        async with asyncio.timeout(25):
            robots_text = await source_text(source_client, ROBOTS)
            if not re.search(r"^\s*user-agent\s*:", robots_text, re.I | re.M):
                raise SourceFailure("robots rules unavailable")
            robots = RobotFileParser(ROBOTS)
            robots.parse(robots_text.splitlines())
            if not robots.can_fetch(USER_AGENT, SOURCE):
                raise SourceFailure("robots disallows tariff path", blocked=True)
            low, high = full_day_rent(await source_text(source_client, SOURCE))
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
        logger.warning("Vendor refresh %s for %s (%s)", result, SOURCE, reason)
    else:
        now = datetime.now(UTC)
        state = RefreshState(next_attempt_at=now + REFRESH_INTERVAL)
        saved = await database.post(
            CACHE_PATH,
            headers=upsert_headers,
            json=[
                {
                    "city": "Mumbai",
                    "function": function,
                    "venue_type": "Banquet hall",
                    "source": SOURCE,
                    "price_low_paise": low,
                    "price_high_paise": high,
                    "fetched_at": now.isoformat(),
                    "expires_at": state.next_attempt_at.isoformat(),
                    "cost_basis": "venue_rental",
                }
                for function in get_args(WeddingFunction)
            ],
        )
        saved.raise_for_status()
        result = "updated"
        logger.info("Refreshed vendor pricing from %s", SOURCE)

    saved_state = await database.post(
        REFRESH_PATH,
        headers=upsert_headers,
        json={"source": SOURCE, **state.model_dump(mode="json")},
    )
    saved_state.raise_for_status()
    return result


async def main() -> None:
    async with (
        asynccontextmanager(supabase_client)() as database,
        httpx.AsyncClient(timeout=10, trust_env=False) as source_client,
    ):
        await refresh_prices(database, source_client)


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
