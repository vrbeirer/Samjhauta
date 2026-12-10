from datetime import UTC, datetime
from typing import get_args

import httpx
from scrapy import Spider

from backend.contracts import WeddingFunction
from backend.vendor_refresh import (
    KOLHAPUR_TARIFF,
    MUMBAI_TARIFF,
    SourceFailure,
    fetch_tariff,
)


class PublicVenueTariffs(Spider):
    name = "public_venue_tariffs"

    async def start(self):
        async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
            for tariff in (MUMBAI_TARIFF, KOLHAPUR_TARIFF):
                try:
                    low, high = await fetch_tariff(client, tariff)
                except (httpx.RequestError, TimeoutError, SourceFailure) as error:
                    self.logger.warning(
                        "Could not collect %s (%s)", tariff.url, type(error).__name__
                    )
                    continue
                fetched_at = datetime.now(UTC).isoformat()
                for function in get_args(WeddingFunction):
                    yield {
                        "city": tariff.city,
                        "function": function,
                        "venue_type": tariff.venue,
                        "source": tariff.url,
                        "currency": "INR",
                        "price_low_paise": low,
                        "price_high_paise": high,
                        "fetched_at": fetched_at,
                        "cost_basis": "venue_rental",
                    }
