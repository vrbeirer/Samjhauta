import asyncio
import logging
import os
import re
from datetime import UTC, datetime
from typing import Literal

import httpx
from pydantic import AwareDatetime, BaseModel, TypeAdapter, ValidationError

from backend.agents.schemas import Paise
from backend.contracts import WeddingFunction
from backend.supabase import server_headers
from backend.vendor_pricing import CACHE_PATH, fits_seated_capacity
from backend.vendor_refresh import (
    REFRESH_INTERVAL,
    REFRESH_PATH,
    TARIFFS_BY_CITY,
    ClaimResult,
)

PROJECT = "888560"
SPIDER = "public_venue_tariffs"
logger = logging.getLogger(__name__)


class TariffItem(BaseModel):
    city: str
    function: WeddingFunction
    venue_type: str
    source: str
    currency: Literal["INR"]
    price_low_paise: Paise
    price_high_paise: Paise
    fetched_at: AwareDatetime
    cost_basis: Literal["venue_rental"]


TariffItems = TypeAdapter(list[TariffItem])


async def collect_tariffs(client: httpx.AsyncClient, city: str) -> list[TariffItem]:
    async with asyncio.timeout(45):
        scheduled = await client.post(
            "https://app.zyte.com/api/run.json",
            data={"project": PROJECT, "spider": SPIDER, "units": "1", "city": city},
        )
        scheduled.raise_for_status()
        job = scheduled.json().get("jobid")
        if not isinstance(job, str) or not re.fullmatch(
            rf"{PROJECT}/[0-9]+/[0-9]+", job
        ):
            return []
        while True:
            status = await client.get(
                "https://app.zyte.com/api/jobs/list.json",
                params={"project": PROJECT, "job": job},
            )
            status.raise_for_status()
            jobs = status.json().get("jobs", [])
            if jobs and jobs[0].get("id") == job and jobs[0].get("state") == "finished":
                if jobs[0].get("close_reason") != "finished":
                    return []
                break
            await asyncio.sleep(2)
        response = await client.get(
            f"https://storage.zyte.com/items/{job}",
            params={"format": "json", "count": 5},
        )
        response.raise_for_status()
        return TariffItems.validate_json(response.content)


async def refresh_cloud_tariffs(
    database: httpx.AsyncClient,
    city: str,
    required: set[WeddingFunction],
    minimum: int,
    maximum: int,
) -> bool:
    key = os.getenv("ZYTE_SCRAPY_CLOUD_KEY")
    entry = TARIFFS_BY_CITY.get(city.casefold())
    if not key or entry is None or minimum > maximum:
        return False
    tariff, functions = entry
    if not required.issubset(functions) or not fits_seated_capacity(
        tariff.url, minimum, maximum
    ):
        return False
    headers = server_headers()
    claim_key = f"scrapy-cloud:{tariff.url}"
    claim = await database.post(
        "/rest/v1/rpc/claim_vendor_refresh",
        headers=headers,
        json={"p_source": claim_key},
    )
    claim.raise_for_status()
    if ClaimResult.validate_json(claim.content) is None:
        return False
    try:
        async with httpx.AsyncClient(
            auth=(key, ""), timeout=7, trust_env=False
        ) as client:
            items = await collect_tariffs(client, tariff.city)
    except (httpx.HTTPError, TimeoutError, ValueError, ValidationError):
        logger.warning("Scrapy Cloud tariff job did not return a usable result")
        return False

    now = datetime.now(UTC)
    if len(items) != len(functions) or {item.function for item in items} != set(
        functions
    ):
        return False
    if any(
        item.source != tariff.url
        or item.city != tariff.city
        or item.venue_type != tariff.venue
        or not now - REFRESH_INTERVAL < item.fetched_at <= now
        or not 0 < item.price_low_paise <= item.price_high_paise
        for item in items
    ):
        return False

    headers["Prefer"] = "resolution=merge-duplicates"
    saved = await database.post(
        CACHE_PATH,
        headers=headers,
        json=[
            {
                **item.model_dump(mode="json", exclude={"currency"}),
                "expires_at": (item.fetched_at + REFRESH_INTERVAL).isoformat(),
            }
            for item in items
        ],
    )
    saved.raise_for_status()
    refreshed = await database.post(
        REFRESH_PATH,
        headers=headers,
        json={
            "source": claim_key,
            "failures": 0,
            "next_attempt_at": min(
                item.fetched_at + REFRESH_INTERVAL for item in items
            ).isoformat(),
            "suspended": False,
        },
    )
    refreshed.raise_for_status()
    return True
