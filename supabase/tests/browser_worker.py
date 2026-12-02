"""Run a single browser-test negotiation with the scripted provider fixture."""

import asyncio
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from uuid import UUID, uuid4

import httpx

from backend import worker
from backend.agents.routing import PROVIDERS
from supabase.tests.test_negotiation_flow import (
    AUTH_URL,
    add_vendor_quote,
    scripted_models,
)


async def run_browser_negotiation(negotiation_id: UUID) -> None:
    for provider in PROVIDERS:
        os.environ.pop(f"{provider.name.upper()}_API_KEY", None)
    os.environ["GROQ_API_KEY"] = "synthetic-browser-test-key"
    row = {"negotiation_id": f"eq.{negotiation_id}"}
    lease = str(uuid4())
    original_rpc = worker.rpc

    async with httpx.AsyncClient(
        base_url=AUTH_URL, headers={"apikey": os.environ["SUPABASE_SERVICE_ROLE_KEY"]}
    ) as database:
        negotiation = (
            (
                await database.get(
                    "/rest/v1/negotiations",
                    params={
                        "id": f"eq.{negotiation_id}",
                        "select": "city,side_submissions(*)",
                    },
                )
            )
            .raise_for_status()
            .json()[0]
        )
        city = negotiation["city"]
        if not city.startswith("Mumbai browser "):
            raise ValueError("Expected a browser-test fixture.")
        await add_vendor_quote(database, city)

        async def claim_target(client, name, arguments, model):
            if name != "claim_negotiation_run":
                return await original_rpc(client, name, arguments, model)
            result = await client.patch(
                "/rest/v1/negotiation_runs",
                params={**row, "lease_token": "is.null"},
                headers={"Prefer": "return=representation"},
                json={
                    "lease_token": lease,
                    "available_at": (
                        datetime.now(UTC) + timedelta(minutes=3)
                    ).isoformat(),
                },
            )
            run = result.raise_for_status().json()[0]
            return model.validate_python(
                {
                    "negotiation_id": negotiation_id,
                    "run_id": run["id"],
                    "lease_token": lease,
                    "city": city,
                    "submissions": negotiation["side_submissions"],
                    "rounds": [],
                    "grounding": None,
                }
            )

        scripted = scripted_models(gap=True, crash=False, observed=[])

        async def reply(request):
            messages = json.loads(request.content)["messages"]
            if (
                messages[0]["content"].startswith("Propose")
                and json.loads(messages[1]["content"])["round_number"] == 2
            ):
                await asyncio.sleep(4)
            return await scripted.handle_async_request(request)

        try:
            async with httpx.AsyncClient(
                transport=httpx.MockTransport(reply)
            ) as models:
                with patch.object(worker, "rpc", claim_target):
                    if not await worker.process_available_run(database, models):
                        raise RuntimeError("The browser fixture run was not processed.")
        finally:
            (
                await database.delete(
                    "/rest/v1/vendor_price_cache", params={"city": f"eq.{city}"}
                )
            ).raise_for_status()


if __name__ == "__main__":
    asyncio.run(run_browser_negotiation(UUID(sys.argv[1])))
