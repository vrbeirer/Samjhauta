import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Annotated, Literal, Self, TypeVar
from uuid import UUID

import httpx
from pydantic import (
    BaseModel,
    Field,
    TypeAdapter,
    ValidationError,
    model_validator,
)

from backend.agents.mediator import MAX_ROUNDS, mediate_round
from backend.agents.routing import (
    AgentUnavailable,
    ContentBlocked,
    LLMRouter,
    ModelBudgetUnavailable,
)
from backend.agents.schemas import NegotiationRound, VenueEstimate
from backend.contracts import Side
from backend.result_engine import decide_result, guest_interval
from backend.scope import FILTER_VERSION, blocked_filters
from backend.submissions import SideSubmission
from backend.supabase import server_headers, supabase_client
from backend.telemetry import traced
from backend.vendor_pricing import (
    GroundingUnavailable,
    PricingLookup,
    VendorPage,
    cached_prices,
    covers_functions,
    fits_seated_capacity,
)
from backend.wedding_rounds import (
    WeddingRound,
    build_round,
    city_for,
    positions_for_round,
)

logger = logging.getLogger(__name__)
POLL_INTERVAL_SECONDS = 2
EMBEDDED_POLL_INTERVAL_SECONDS = 30
STEP_TIMEOUT_SECONDS = 120
Result = TypeVar("Result")


class ClaimedRun(BaseModel):
    negotiation_id: UUID
    run_id: UUID
    lease_token: UUID
    city: str
    submissions: Annotated[list[SideSubmission], Field(min_length=2, max_length=2)]
    grounding: list[VenueEstimate] | None
    rounds: list[NegotiationRound]
    round_limit: Literal[4, 5] = MAX_ROUNDS
    decision_version: Literal[1, 2, 3] = 1
    wedding_rounds: list[WeddingRound] = Field(default_factory=list, max_length=4)

    @model_validator(mode="after")
    def validate_checkpoint(self) -> Self:
        if {item.side for item in self.submissions} != {"dulhan", "dulha"}:
            raise ValueError("A run must have a submission from each side.")
        if len(self.rounds) >= self.round_limit or any(
            item.round_number != index
            for index, item in enumerate(self.rounds, start=1)
        ):
            raise ValueError("Run checkpoint has invalid round numbers.")
        return self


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
) -> list[VenueEstimate] | None:
    functions = sorted(
        {function for item in run.submissions for function in item.functions}
    )
    lookup = PricingLookup(city=run.city, functions=functions)
    estimates = await cached_prices(database, lookup)
    required = {
        function for item in run.submissions for function in item.required_functions
    }
    minimum = max(side.minimum_guest_count for side in run.submissions)
    maximum = min(side.guest_count for side in run.submissions)
    eligible = [
        quote
        for quote in estimates
        if fits_seated_capacity(quote.source, minimum, maximum)
    ]
    return eligible if covers_functions(eligible, required) else None


ClaimResult = TypeAdapter(ClaimedRun | None)
CheckpointResult = TypeAdapter(bool)


async def process_wedding_round(database: httpx.AsyncClient, run: ClaimedRun) -> None:
    target = {
        "p_negotiation_id": str(run.negotiation_id),
        "p_lease_token": str(run.lease_token),
    }
    try:
        positions = positions_for_round(run.submissions, run.wedding_rounds)
        functions = sorted(
            {f for position in positions.values() for f in position.functions}
        )
        cities = {
            city_for(position, run.city).casefold(): city_for(position, run.city)
            for position in positions.values()
        }
        estimates = await asyncio.gather(
            *(
                cached_prices(
                    database,
                    PricingLookup(city=city, functions=functions),
                    verified_only=True,
                )
                for city in cities.values()
            )
        )
        safe_quotes = {
            city: [q for q in quotes if not blocked_filters(q.model_dump(mode="json"))]
            for city, quotes in zip(cities, estimates, strict=True)
        }
        with traced(
            "negotiation.wedding_round", round_number=len(run.wedding_rounds) + 1
        ):
            completed = build_round(
                run.city, positions, safe_quotes, run.wedding_rounds
            )
        data = completed.model_dump(mode="json")
        if blocked_filters(data):
            raise GroundingUnavailable("The proposal did not pass the output filter.")
        await rpc(
            database,
            "save_wedding_round",
            {**target, "p_round": data},
            CheckpointResult,
        )
    except (httpx.HTTPError, GroundingUnavailable, ValidationError):
        logger.warning(
            "negotiation_wedding_round_retry", extra={"run_id": str(run.run_id)}
        )
        await rpc(database, "retry_negotiation_decision", target, CheckpointResult)


async def process_decision(database: httpx.AsyncClient, run: ClaimedRun) -> None:
    submissions = {item.side: item for item in run.submissions}
    minimum, maximum = guest_interval(submissions)
    target = {
        "p_negotiation_id": str(run.negotiation_id),
        "p_lease_token": str(run.lease_token),
    }
    try:
        quotes = []
        if minimum <= maximum:
            lookup = PricingLookup(
                city=run.city,
                functions=sorted(
                    {f for item in run.submissions for f in item.functions}
                ),
            )
            quotes = await cached_prices(database, lookup, verified_only=True)
        result = decide_result(
            submissions,
            [
                quote
                for quote in quotes
                if not blocked_filters(quote.model_dump(mode="json"))
            ],
        )
        await rpc(
            database,
            "finish_negotiation_decision",
            {
                **target,
                "p_kind": result.facts.kind,
                "p_outcome": result.outcome.model_dump(mode="json"),
                "p_facts": result.facts.model_dump(mode="json"),
            },
            CheckpointResult,
        )
    except (httpx.HTTPError, GroundingUnavailable, ValidationError):
        logger.warning("negotiation_decision_retry", extra={"run_id": str(run.run_id)})
        await rpc(database, "retry_negotiation_decision", target, CheckpointResult)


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
    if run.decision_version == 3:
        await process_wedding_round(database, run)
        return True
    if run.decision_version == 2:
        await process_decision(database, run)
        return True
    log_fields = {"negotiation_id": str(run.negotiation_id), "run_id": str(run.run_id)}

    async def reserve_attempt() -> bool:
        return await rpc(
            database,
            "reserve_negotiation_model_attempt",
            {
                "p_negotiation_id": str(run.negotiation_id),
                "p_lease_token": str(run.lease_token),
            },
            CheckpointResult,
        )

    router = LLMRouter(models, run.negotiation_id, reserve_attempt)
    submissions: dict[Side, SideSubmission] = {
        item.side: item for item in run.submissions
    }
    history = run.rounds
    try:
        grounding = run.grounding
        if grounding is None:
            with traced(
                "agent.call", agent_role="vendor", round_number=1, **log_fields
            ):
                grounding = await vendor_grounding(database, run)
            if grounding is None:
                await checkpoint(database, run, "unpriced")
                return True
            if not await checkpoint(
                database,
                run,
                "grounding",
                VendorPage.dump_python(grounding, mode="json"),
            ):
                return True
        while True:
            with traced(
                "negotiation.round", round_number=len(history) + 1, **log_fields
            ):
                async with asyncio.timeout(STEP_TIMEOUT_SECONDS):
                    completed = await mediate_round(
                        router,
                        run.city,
                        submissions,
                        grounding,
                        history,
                        run.round_limit,
                    )
                if not await checkpoint(
                    database, run, "round", completed.model_dump(mode="json")
                ):
                    return True
            if completed.terminal_state is not None:
                return True
            history.append(completed)
    except ContentBlocked as error:
        if await rpc(
            database,
            "audit_negotiation_agent_filters",
            {
                "p_negotiation_id": str(run.negotiation_id),
                "p_lease_token": str(run.lease_token),
                "p_filters": error.filters,
                "p_version": FILTER_VERSION,
                "p_boundary": error.boundary,
            },
            CheckpointResult,
        ):
            await checkpoint(database, run, "retry")
    except ModelBudgetUnavailable:
        logger.warning("negotiation_model_budget_unavailable", extra=log_fields)
    except AgentUnavailable:
        logger.warning("negotiation_providers_unavailable", extra=log_fields)
        await checkpoint(database, run, "provider_unavailable")
    except (
        GroundingUnavailable,
        ValidationError,
        TimeoutError,
    ):
        logger.warning("negotiation_step_retry", extra=log_fields)
        await checkpoint(database, run, "retry")
    return True


async def serve(wake: asyncio.Event | None = None) -> None:
    async with httpx.AsyncClient(trust_env=False) as models:
        async with asynccontextmanager(supabase_client)() as database:
            while True:
                try:
                    if await process_available_run(database, models):
                        continue
                except (httpx.HTTPError, ValidationError):
                    logger.warning("negotiation_worker_database_failure")
                if wake is None:
                    await asyncio.sleep(POLL_INTERVAL_SECONDS)
                else:
                    try:
                        await asyncio.wait_for(
                            wake.wait(), timeout=EMBEDDED_POLL_INTERVAL_SECONDS
                        )
                    except TimeoutError:
                        pass
                    wake.clear()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(serve())
