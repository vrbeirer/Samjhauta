"""Process the actual queued decision created by the two-browser integration test."""

import asyncio
import os
import sys
from uuid import UUID

import httpx

from backend.worker import process_available_run
from supabase.tests.test_negotiation_flow import AUTH_URL


async def run_browser_negotiation(
    negotiation_id: UUID, expected_round: int = 0
) -> None:
    def unexpected_model(request):
        raise AssertionError(f"Unexpected model request to {request.url.host}")

    async with (
        httpx.AsyncClient(
            base_url=AUTH_URL,
            headers={"apikey": os.environ["SUPABASE_SERVICE_ROLE_KEY"]},
        ) as database,
        httpx.AsyncClient(transport=httpx.MockTransport(unexpected_model)) as models,
    ):
        target = {
            "id": f"eq.{negotiation_id}",
            "select": "city,state,decision_version,wedding_rounds",
        }
        row = (
            (await database.get("/rest/v1/negotiations", params=target))
            .raise_for_status()
            .json()[0]
        )
        if not row["city"].startswith(("Mumbai browser ", "Bengaluru browser ")) or (
            row["state"] not in {"VENDOR_GROUNDING", "NEGOTIATING"}
        ):
            raise ValueError("Expected a queued browser-test fixture.")
        if not await process_available_run(database, models):
            raise RuntimeError("The browser fixture worker did not claim a run.")
        row = (
            (await database.get("/rest/v1/negotiations", params=target))
            .raise_for_status()
            .json()[0]
        )
        if expected_round and (
            row["state"] != "NEGOTIATING"
            or row["decision_version"] != 3
            or len(row["wedding_rounds"]) != expected_round
        ):
            raise RuntimeError("The expected collaborative proposal was not saved.")
        if not expected_round and row["state"] != "FLAGGED_GAP":
            raise RuntimeError("The browser fixture did not reach a terminal conflict.")


if __name__ == "__main__":
    asyncio.run(
        run_browser_negotiation(
            UUID(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 0
        )
    )
