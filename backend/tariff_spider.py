from datetime import UTC, datetime

import httpx
from scrapy import Spider

from backend.vendor_refresh import (
    TARIFFS_BY_CITY,
    SourceFailure,
    fetch_tariff,
)


class PublicVenueTariffs(Spider):
    name = "public_venue_tariffs"

    def __init__(self, city: str | None = None, **kwargs):
        super().__init__(**kwargs)
        city_key = city.strip().casefold() if city else None
        if city_key is not None and city_key not in TARIFFS_BY_CITY:
            raise ValueError(f"Choose one of: {', '.join(TARIFFS_BY_CITY)}")
        self.tariffs = (
            (TARIFFS_BY_CITY[city_key],) if city_key else TARIFFS_BY_CITY.values()
        )

    async def start(self):
        async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
            for tariff, functions in self.tariffs:
                try:
                    low, high = await fetch_tariff(client, tariff)
                except (httpx.RequestError, TimeoutError, SourceFailure) as error:
                    self.logger.warning(
                        "Could not collect %s (%s)", tariff.url, type(error).__name__
                    )
                    continue
                fetched_at = datetime.now(UTC).isoformat()
                for function in functions:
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
