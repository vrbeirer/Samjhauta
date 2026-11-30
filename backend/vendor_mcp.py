from contextlib import asynccontextmanager
from typing import Literal

from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel

from backend.agents.schemas import VenueEstimate
from backend.supabase import supabase_client
from backend.vendor_pricing import PricingLookup, cached_prices, covers_functions

mcp = FastMCP("Samjhauta vendor pricing")


class PricingResult(BaseModel):
    status: Literal["available", "partial", "unavailable"]
    estimates: list[VenueEstimate]


@mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": False})
async def lookup_vendor_prices(lookup: PricingLookup) -> PricingResult:
    """Read cached INR paise ranges for one city and optionally one venue type."""
    async with asynccontextmanager(supabase_client)() as database:
        estimates = await cached_prices(database, lookup)
    if not estimates:
        return PricingResult(status="unavailable", estimates=[])
    if covers_functions(estimates, set(lookup.functions)):
        return PricingResult(status="available", estimates=estimates)
    return PricingResult(status="partial", estimates=estimates)


if __name__ == "__main__":
    mcp.run()
