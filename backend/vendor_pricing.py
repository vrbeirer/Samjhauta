import unicodedata
from datetime import UTC, datetime
from typing import Annotated

import httpx
from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    field_validator,
)

from backend.agents.schemas import CostBasis, Paise, Venue, VenueEstimate
from backend.contracts import WeddingFunction
from backend.scope import outside_scope
from backend.supabase import server_headers

CACHE_PATH = "/rest/v1/vendor_price_cache"
MUMBAI_LISTING = "https://www.panjiwadi.com/tariff-packages.html"
KOLHAPUR_LISTING = "https://kolhapur.wedding.net/venues/456707/"
KOLHAPUR_VENUE = "Supreme Shubharambh Lawns & Banquet Hall"
KOLHAPUR_GUEST_RANGE = (160, 400)
CELEBRATION_PARK_LISTING = "https://planawedding.in/venues/celebration-park/pricing"
SEATED_GUEST_RANGES = {
    # The priced package includes the first-floor hall. Use its published seated limit.
    MUMBAI_LISTING: (1, 450),
    KOLHAPUR_LISTING: KOLHAPUR_GUEST_RANGE,
    CELEBRATION_PARK_LISTING: (1, 300),
}


def fits_seated_capacity(source: str, minimum: int, maximum: int) -> bool:
    limits = SEATED_GUEST_RANGES.get(source)
    return limits is None or max(minimum, limits[0]) <= min(maximum, limits[1])


class GroundingUnavailable(RuntimeError):
    """The cache cannot supply a usable quote for the lookup."""


class PricingLookup(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    city: Annotated[str, Field(min_length=1, max_length=120)]
    functions: Annotated[list[WeddingFunction], Field(min_length=1, max_length=4)]
    venue_type: Venue | None = None

    @field_validator("city")
    @classmethod
    def valid_city(cls, value: str) -> str:
        city = " ".join(unicodedata.normalize("NFKC", value).split())
        if (
            not city
            or not any(char.isalpha() for char in city)
            or outside_scope(city)
            or any(
                unicodedata.category(char)[0] not in "LMN" and char not in " .'-’"
                for char in city
            )
        ):
            raise ValueError("Enter a valid city name.")
        return city

    @field_validator("venue_type")
    @classmethod
    def valid_venue(cls, value: str | None) -> str | None:
        if value and outside_scope(value):
            raise ValueError("Enter a venue type within wedding logistics.")
        return value


class CacheRow(BaseModel):
    model_config = ConfigDict(strict=True)

    function: WeddingFunction
    venue_type: Venue
    source: str
    price_low_paise: Paise
    price_high_paise: Paise
    fetched_at: AwareDatetime
    expires_at: AwareDatetime
    cost_basis: CostBasis


CachePage = TypeAdapter(list[CacheRow])
VendorPage = TypeAdapter(list[VenueEstimate])


def covers_functions(
    estimates: list[VenueEstimate], required: set[WeddingFunction]
) -> bool:
    choices: dict[tuple[str, CostBasis], set[WeddingFunction]] = {}
    for quote in estimates:
        choices.setdefault((quote.venue_type, quote.cost_basis), set()).add(
            quote.function
        )
    return any(required <= functions for functions in choices.values())


async def cached_prices(
    database: httpx.AsyncClient, lookup: PricingLookup, *, verified_only: bool = False
) -> list[VenueEstimate]:
    params = {
        "city": f"ilike.{lookup.city}",
        "function": f"in.({','.join(sorted(set(lookup.functions)))})",
        "select": ",".join(CacheRow.model_fields),
        "order": "fetched_at.desc,venue_type.asc,function.asc,source.asc,city.asc",
    }
    if lookup.venue_type is not None:
        params["venue_type"] = f"eq.{lookup.venue_type}"

    quotes: dict[tuple[str, WeddingFunction, str | None], VenueEstimate] = {}
    now = datetime.now(UTC)
    # A failed refresh leaves the last usable quote, including its original dates.
    page_size = 100
    for offset in range(0, 1000, page_size):
        response = await database.get(
            CACHE_PATH,
            headers=server_headers(),
            params={**params, "limit": page_size, "offset": offset},
        )
        response.raise_for_status()
        page = CachePage.validate_json(response.content)
        for row in page:
            if verified_only and (
                row.fetched_at > now
                or row.price_high_paise == 0
                or not row.source.startswith("https://")
            ):
                continue
            if (
                verified_only
                or row.source in {KOLHAPUR_LISTING, CELEBRATION_PARK_LISTING}
            ) and row.expires_at <= now:
                continue
            key = (row.venue_type, row.function, row.source if verified_only else None)
            if key not in quotes:
                quotes[key] = VenueEstimate(
                    function=row.function,
                    venue_type=row.venue_type,
                    source=row.source,
                    source_updated_at=row.fetched_at,
                    expires_at=row.expires_at,
                    cost_basis=row.cost_basis,
                    estimated_cost_range_paise=(
                        row.price_low_paise,
                        row.price_high_paise,
                    ),
                )
        if len(page) < page_size:
            return list(quotes.values())
    raise GroundingUnavailable("Vendor cache lookup exceeded its row limit.")
