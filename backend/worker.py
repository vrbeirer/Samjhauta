import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Annotated, Self, TypeVar
from uuid import UUID

import httpx
from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    model_validator,
)

from backend.agents.mediator import (
    MAX_ROUNDS,
    NegotiationRound,
    VenueEstimate,
    mediate_round,
)
from backend.agents.routing import (
    AgentUnavailable,
    InvalidAgentOutput,
    LLMRouter,
    OutOfScope,
)
from backend.agents.schemas import Paise, Venue
from backend.contracts import Side, WeddingFunction
from backend.submissions import SideSubmission
from backend.supabase import server_headers, supabase_client

logger = logging.getLogger(__name__)
POLL_INTERVAL_SECONDS = 2
STEP_TIMEOUT_SECONDS = 120
VendorPage = TypeAdapter(list[VenueEstimate])
Result = TypeVar("Result")


class VendorCacheRow(BaseModel):
    model_config = ConfigDict(strict=True)

    venue_type: Venue
    function: WeddingFunction
    price_low_paise: Paise
    price_high_paise: Paise
    fetched_at: AwareDatetime


CachePage = TypeAdapter(list[VendorCacheRow])


class ClaimedRun(BaseModel):
    negotiation_id: UUID
    run_id: UUID
    lease_token: UUID
    city: str
    submissions: Annotated[list[SideSubmission], Field(min_length=2, max_length=2)]
    grounding: list[VenueEstimate] | None
    rounds: list[NegotiationRound]

    @model_validator(mode="after")
    def validate_checkpoint(self) -> Self:
        if {item.side for item in self.submissions} != {"dulhan", "dulha"}:
            raise ValueError("A run must have a submission from each side.")
        if len(self.rounds) >= MAX_ROUNDS or any(
            item.round_number != index
            for index, item in enumerate(self.rounds, start=1)
        ):
            raise ValueError("Run checkpoint has invalid round numbers.")
        return self


class GroundingUnavailable(RuntimeError):
    """The vendor cache has insufficient coverage for the submitted functions."""


async def rpc(
    database: httpx.AsyncClient, name: str, data: dict, result: TypeAdapter[Result]
) -> Result:
    response = await database.post(
        f"/rest/v1/rpc/{name}", headers=server_headers(), json=data
    )
    response.raise_for_status()
    return result.validate_json(response.content)


async def vendor_grounding(
    database: httpx.AsyncClient, run: ClaimedRun
) -> list[VenueEstimate]:
    functions = {function for item in run.submissions for function in item.functions}
    # Keep the newest available quoted band per venue and function, including stale prices.
    response = await database.get(
        "/rest/v1/vendor_price_cache",
        headers=server_headers(),
        params={
            "city": f"eq.{run.city}",
            "function": f"in.({','.join(sorted(functions))})",
            "select": "function,venue_type,price_low_paise,price_high_paise,fetched_at",
            "order": "fetched_at.desc,venue_type.asc,function.asc,source.asc",
            "limit": "100",
        },
    )
    response.raise_for_status()
    by_venue: dict[tuple[str, WeddingFunction], VenueEstimate] = {}
    for row in CachePage.validate_json(response.content):
        key = (row.venue_type, row.function)
        if key not in by_venue:
            by_venue[key] = VenueEstimate(
                venue_type=row.venue_type,
                function=row.function,
                estimated_cost_range_paise=(row.price_low_paise, row.price_high_paise),
                source_updated_at=row.fetched_at,
            )
    estimates = list(by_venue.values())
    required = {
        function for item in run.submissions for function in item.required_functions
    }
    if not estimates or not required <= {item.function for item in estimates}:
        raise GroundingUnavailable(
            "Vendor pricing is unavailable for one or more required functions."
        )
    return estimates


ClaimResult = TypeAdapter(ClaimedRun | None)
CheckpointResult = TypeAdapter(bool)


async def checkpoint(
    database: httpx.AsyncClient, run: ClaimedRun, step: str, data=None
) -> bool:
    return await rpc(
        database,
        "checkpoint_negotiation_run",
        {
            "p_negotiation_id": str(run.negotiation_id),
            "p_lease_token": str(run.lease_token),
            "p_step": step,
            "p_data": data,
        },
        CheckpointResult,
    )


async def process_available_run(
    database: httpx.AsyncClient, models: httpx.AsyncClient
) -> bool:
    run = await rpc(database, "claim_negotiation_run", {}, ClaimResult)
    if run is None:
        return False
    log_fields = {"negotiation_id": str(run.negotiation_id), "run_id": str(run.run_id)}
    router = LLMRouter(models, run.negotiation_id)
    submissions: dict[Side, SideSubmission] = {
        item.side: item for item in run.submissions
    }
    history = run.rounds
    try:
        grounding = run.grounding
        if grounding is None:
            grounding = await vendor_grounding(database, run)
            if not await checkpoint(
                database,
                run,
                "grounding",
                VendorPage.dump_python(grounding, mode="json"),
            ):
                return True
        while True:
            async with asyncio.timeout(STEP_TIMEOUT_SECONDS):
                completed = await mediate_round(
                    router, run.city, submissions, grounding, history
                )
            if not await checkpoint(
                database, run, "round", completed.model_dump(mode="json")
            ):
                return True
            if completed.terminal_state is not None:
                return True
            history.append(completed)
    except OutOfScope as error:
        audit = await database.post(
            "/rest/v1/audit_log",
            headers=server_headers(),
            json={
                "negotiation_id": str(run.negotiation_id),
                "event_type": "scope_guard",
                "payload": {"boundary": error.boundary},
            },
        )
        audit.raise_for_status()
        await checkpoint(database, run, "retry")
    except (
        AgentUnavailable,
        InvalidAgentOutput,
        GroundingUnavailable,
        ValidationError,
        TimeoutError,
    ):
        logger.warning("negotiation_step_retry", extra=log_fields)
        await checkpoint(database, run, "retry")
    return True


async def serve() -> None:
    async with httpx.AsyncClient(trust_env=False) as models:
        async with asynccontextmanager(supabase_client)() as database:
            while True:
                try:
                    if await process_available_run(database, models):
                        continue
                except (httpx.HTTPError, ValidationError):
                    logger.warning("negotiation_worker_database_failure")
                await asyncio.sleep(POLL_INTERVAL_SECONDS)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(serve())
