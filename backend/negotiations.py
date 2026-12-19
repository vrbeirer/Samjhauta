import asyncio
import hashlib
import hmac
import json
import logging
import os
import unicodedata
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    TypeAdapter,
    ValidationError,
    model_validator,
)

from backend.agents.schemas import GapReport, NegotiationRound, Plan
from backend.contracts import Side
from backend.ingress import client_ip
from backend.negotiation_pdf import pdf_disposition, wedding_pdf
from backend.result_engine import ResultFacts
from backend.scope import FILTER_VERSION, blocked_filters, trace_filter
from backend.submissions import SideSubmission, SubmissionInput
from backend.supabase import (
    AccessToken,
    Client,
    VerifiedUser,
    required_setting,
    server_headers,
    user_headers,
)
from backend.wedding_rounds import MAX_WEDDING_ROUNDS, WeddingProposal, WeddingRound

router = APIRouter(prefix="/api/v1/negotiations", tags=["negotiations"])
invites_router = APIRouter(prefix="/api/v1/invites", tags=["invites"])
State = Literal[
    "CREATED",
    "BOTH_SIDES_SUBMITTED",
    "VENDOR_GROUNDING",
    "NEGOTIATING",
    "ACCEPTED",
    "FLAGGED_GAP",
]
NEGOTIATION_FIELDS = "id,city,state,previous_attempt_id,outcome,created_at,updated_at"
LIVE_FIELDS = (
    "state,outcome,result_facts,wedding_rounds,run_retryable,run_budget_exhausted,"
    "negotiation_rounds(round_number,proposal,side_reactions,mediator_note)"
)
RUN_FIELDS = "negotiation_runs(queued_at,claimed_at,active_lease,available_at,execution_attempts,resume_count)"
logger = logging.getLogger(__name__)


class CreateNegotiation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    city: str = Field(max_length=120)
    side: Side
    host_name: str | None = Field(default=None, max_length=80)


class Negotiation(BaseModel):
    id: UUID
    city: str
    host_name: str | None = None
    state: State
    previous_attempt_id: UUID | None
    outcome: dict | None
    created_at: datetime
    updated_at: datetime


class RunTiming(BaseModel):
    queued_at: datetime
    claimed_at: datetime | None
    active_lease: bool
    available_at: datetime | None
    execution_attempts: int
    resume_count: int


class Execution(BaseModel):
    status: Literal["waiting", "queued", "running", "stuck", "done"]
    can_resume: bool = False
    retry_at: datetime | None = None


def execution_status(
    state: State, run: RunTiming | None, retryable: bool, decision_version: int = 2
) -> Execution:
    if state == "CREATED":
        return Execution(status="waiting")
    if state in ("ACCEPTED", "FLAGGED_GAP"):
        return Execution(status="done")
    if (
        decision_version == 3
        and state == "NEGOTIATING"
        and run
        and run.available_at is None
        and not retryable
    ):
        return Execution(status="waiting")
    now = datetime.now(UTC)
    if retryable or (
        run
        and run.execution_attempts >= 3
        and (not run.available_at or run.available_at <= now)
    ):
        return Execution(status="stuck", can_resume=not run or run.resume_count == 0)
    if run and run.active_lease and run.available_at and run.available_at > now:
        return Execution(status="running")
    if run and max(run.queued_at, run.claimed_at or run.queued_at) < now - timedelta(
        minutes=4
    ):
        return Execution(status="stuck", can_resume=run.resume_count == 0)
    return Execution(
        status="queued",
        retry_at=run.available_at
        if run and run.available_at and run.available_at > now
        else None,
    )


class CreationResult(BaseModel):
    negotiation: Negotiation
    side: Side
    replayed: bool
    invite_expires_at: datetime | None


class CreatedNegotiation(BaseModel):
    negotiation: Negotiation
    side: Side
    invite_token: str | None
    invite_expires_at: datetime | None


class VenueReference(BaseModel):
    name: str
    source: str
    vegetarian_paise: int
    non_vegetarian_paise: int


def published_venue_reference(
    city: str, submissions: list[SideSubmission]
) -> VenueReference | None:
    if city.casefold() not in {"bengaluru", "bangalore"}:
        return None
    for submission in submissions:
        venue = submission.venue_preference.casefold()
        if "radisson blu" in venue and any(
            area in venue for area in ("marathalli", "marathahalli", "outer ring road")
        ):
            # The listing is a catering reference and cannot be used as a function quote.
            return VenueReference(
                name="Radisson Blu Bengaluru Outer Ring Road",
                source="https://www.wedmegood.com/wedding-venues/Radisson-Blu-Outer-Ring-Road-21541",
                vegetarian_paise=265_000,
                non_vegetarian_paise=275_000,
            )
    return None


class NegotiationDetail(Negotiation):
    side: Side
    created_by: UUID | None = None
    submissions: list[SideSubmission]
    run_retryable: bool = False
    run_budget_exhausted: bool = False
    venue_reference: VenueReference | None = None
    member_names: dict[Side, str] = Field(default_factory=dict)
    execution: Execution
    other_submitted: bool = False
    decision_version: Literal[1, 2, 3] = 2


class StartedNegotiation(BaseModel):
    run_id: UUID
    state: State


class InviteToken(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(pattern=r"^[a-f0-9]{64}$")


class InviteRedemption(InviteToken):
    display_name: str | None = Field(default=None, max_length=80)


class InviteMembership(BaseModel):
    negotiation_id: UUID
    side: Side


class InvitePreview(BaseModel):
    host_name: str | None
    side: Side


InvitePreviewResult = TypeAdapter(InvitePreview | None)


class CreatorInvite(BaseModel):
    status: Literal["active", "redeemed", "revoked", "expired", "unavailable"]
    expires_at: datetime | None
    token: str | None = None


class StoredInvite(CreatorInvite):
    creation_key: UUID


class ConfirmRevocation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    confirmed: Literal[True]


DataAction = Literal["export", "delete"]


class ConfirmDataAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    negotiation_id: UUID
    action: DataAction
    confirmed: StrictBool


class NegotiationSummary(BaseModel):
    submitted: bool = False
    round_number: int | None = Field(default=None, ge=1, le=4)
    responded: bool = False
    id: UUID
    city: str
    state: State
    side: Side
    host_name: str | None = None
    member_names: dict[Side, str] = Field(default_factory=dict)
    created_at: datetime | None = None
    result_kind: Literal["fit", "conflict", "unpriced"] | None = None
    execution: Execution | None = None
    decision_version: Literal[1, 2, 3] = 2


class NegotiationPage(BaseModel):
    items: list[NegotiationSummary]
    next_cursor: UUID | None = None


class FreshAttempt(BaseModel):
    negotiation_id: UUID


class AttemptResult(FreshAttempt):
    replayed: bool


class LiveState(BaseModel):
    state: State
    run_retryable: bool
    run_budget_exhausted: bool
    round_number: int | None
    execution: Execution


class AcceptedOutcome(BaseModel):
    state: Literal["ACCEPTED"] = "ACCEPTED"
    outcome: Plan
    result_facts: ResultFacts | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    wedding_plan: WeddingProposal | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class FlaggedOutcome(BaseModel):
    state: Literal["FLAGGED_GAP"] = "FLAGGED_GAP"
    outcome: GapReport
    result_facts: ResultFacts | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


Outcome = AcceptedOutcome | FlaggedOutcome


class LiveSnapshot(BaseModel):
    state: State
    run_retryable: bool
    run_budget_exhausted: bool
    negotiation_rounds: list[NegotiationRound]
    outcome: dict | None
    result_facts: ResultFacts | None = None
    negotiation_runs: RunTiming | None = None
    wedding_rounds: list[WeddingRound] = Field(default_factory=list)

    def progress(self) -> LiveState:
        return LiveState(
            state=self.state,
            run_retryable=self.run_retryable,
            run_budget_exhausted=self.run_budget_exhausted,
            execution=Execution(status="waiting")
            if (
                self.state == "NEGOTIATING"
                and self.wedding_rounds
                and len(self.wedding_rounds[-1].responses) < 2
            )
            else execution_status(
                self.state, self.negotiation_runs, self.run_retryable
            ),
            round_number=(len(self.wedding_rounds) or len(self.negotiation_rounds) + 1)
            if self.state == "NEGOTIATING"
            else None,
        )

    def terminal(self) -> Outcome | None:
        if self.state == "ACCEPTED":
            return AcceptedOutcome(
                outcome=Plan.model_validate(self.outcome),
                result_facts=self.result_facts,
                wedding_plan=self.wedding_rounds[-1].proposal
                if self.wedding_rounds
                else None,
            )
        if self.state == "FLAGGED_GAP":
            return FlaggedOutcome(
                outcome=GapReport.model_validate(self.outcome),
                result_facts=self.result_facts,
            )
        return None


class NegotiationExport(BaseModel):
    negotiation_id: UUID
    city: str
    state: State
    submission: SideSubmission | None
    rounds: list[NegotiationRound]
    outcome: Plan | GapReport | None
    result_facts: ResultFacts | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    wedding_rounds: list[WeddingRound] = Field(
        default_factory=list, exclude_if=lambda value: not value
    )


class WeddingResponseInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    round_number: int = Field(ge=1, le=MAX_WEDDING_ROUNDS)
    action: Literal["confirm", "revise"]
    revision: SubmissionInput | None = None
    acknowledge_costs: StrictBool = False

    @model_validator(mode="after")
    def validate_response(self):
        if self.action == "confirm" and (self.revision or not self.acknowledge_costs):
            raise ValueError(
                "Acknowledge all costs before confirming the exact proposal."
            )
        return self


class ResultFeedback(BaseModel):
    model_config = ConfigDict(extra="forbid")
    helpful: StrictBool
    comment: str | None = Field(default=None, max_length=240, pattern=r"^[^\r\n\x00]*$")


STREAM_INTERVAL_SECONDS = 2
STREAM_POLLS = 30


def invite_secret() -> bytes:
    secret = required_setting("NEGOTIATION_INVITE_SECRET").encode()
    if len(secret) < 32:
        raise HTTPException(503, "Negotiation service is unavailable.")
    return secret


def invite_token(user_id: UUID, creation_key: UUID) -> str:
    return hmac.digest(
        invite_secret(), b"invite:" + user_id.bytes + creation_key.bytes, "sha256"
    ).hex()


async def negotiation_write(
    client: httpx.AsyncClient, operation: str, payload: dict
) -> httpx.Response:
    try:
        result = await client.post(
            f"/rest/v1/rpc/{operation}", headers=server_headers(), json=payload
        )
    except httpx.RequestError as error:
        raise HTTPException(503, "Negotiation service is unavailable.") from error
    if result.status_code == 404:
        raise HTTPException(404, "Negotiation unavailable.")
    if result.status_code == 409:
        raise HTTPException(
            409, "The negotiation state or idempotency key conflicts with this request."
        )
    if result.status_code == 429:
        raise HTTPException(429, "Negotiation request limit reached.")
    if not result.is_success:
        raise HTTPException(502, "Unable to update the negotiation.")
    return result


async def limit_negotiation_request(
    request: Request, _user: VerifiedUser, client: Client
) -> None:
    try:
        address = client_ip(request)
    except ValueError as error:
        raise HTTPException(503, "Negotiation service is unavailable.") from error
    key = hmac.digest(
        invite_secret(), b"request-limit:" + address.packed, "sha256"
    ).hex()
    await negotiation_write(client, "limit_negotiation_request", {"p_key": key})


@router.put(
    "/{negotiation_id}/submission", dependencies=[Depends(limit_negotiation_request)]
)
async def submit_side(
    negotiation_id: UUID,
    body: SubmissionInput,
    idempotency_key: Annotated[UUID, Header()],
    user: VerifiedUser,
    client: Client,
    response: Response,
    request: Request,
) -> SideSubmission:
    submission = body.model_dump(
        mode="json",
        exclude={"wedding_preferences"} if body.wedding_preferences is None else None,
    )
    hits = [
        {"field": field, "filter_name": name}
        for field in ("venue_preference", "flexibility_notes")
        for name in blocked_filters(submission[field])
    ]
    if hits:
        await negotiation_write(
            client,
            "audit_submission_filters",
            {
                "p_negotiation_id": str(negotiation_id),
                "p_user_id": str(user.id),
                "p_hits": hits,
                "p_version": FILTER_VERSION,
            },
        )
        for hit in hits:
            trace_filter(
                hit["filter_name"],
                "input",
                negotiation_id=str(negotiation_id),
                field=hit["field"],
            )
        raise HTTPException(422, "Please rephrase the flagged submission text.")
    result = await negotiation_write(
        client,
        "submit_negotiation_side",
        {
            "p_negotiation_id": str(negotiation_id),
            "p_user_id": str(user.id),
            "p_key": str(idempotency_key),
            "p_request_hash": hashlib.sha256(
                json.dumps(submission, sort_keys=True).encode()
            ).hexdigest(),
            "p_submission": submission,
            "p_blocked_field": None,
        },
    )
    try:
        saved = SideSubmission.model_validate_json(result.content)
    except ValidationError as error:
        raise HTTPException(
            502, "Negotiation service returned an invalid response."
        ) from error
    response.headers["Cache-Control"] = "no-store"
    if wake_worker := getattr(request.app.state, "wake_worker", None):
        wake_worker()
    return saved


@router.post(
    "/{negotiation_id}/start",
    status_code=202,
    dependencies=[Depends(limit_negotiation_request)],
)
async def start_negotiation(
    negotiation_id: UUID,
    user: VerifiedUser,
    client: Client,
    response: Response,
    request: Request,
) -> StartedNegotiation:
    result = await negotiation_write(
        client,
        "start_negotiation",
        {"p_negotiation_id": str(negotiation_id), "p_user_id": str(user.id)},
    )
    try:
        started = StartedNegotiation.model_validate_json(result.content)
    except ValidationError as error:
        raise HTTPException(
            502, "Negotiation service returned an invalid response."
        ) from error
    response.headers["Cache-Control"] = "no-store"
    if wake_worker := getattr(request.app.state, "wake_worker", None):
        wake_worker()
    return started


def clean_display_name(value: str | None) -> str | None:
    if value is None:
        return None
    name = " ".join(unicodedata.normalize("NFKC", value).split())
    if (
        not 1 <= len(name) <= 80
        or not any(char.isalpha() for char in name)
        or any(
            unicodedata.category(char)[0] not in "LM" and char not in " .'-’"
            for char in name
        )
    ):
        raise HTTPException(422, "Enter a valid display name.")
    return name


MemberNames = TypeAdapter(dict[UUID, dict[Side, str]])


async def read_member_names(
    client: httpx.AsyncClient, user_id: UUID, ids: list[UUID]
) -> dict[UUID, dict[Side, str]]:
    if not ids:
        return {}
    try:
        response = await negotiation_write(
            client,
            "negotiation_member_names",
            {
                "p_user_id": str(user_id),
                "p_ids": [str(id_) for id_ in ids],
            },
        )
        return MemberNames.validate_json(response.content)
    except (HTTPException, ValidationError):
        logger.warning("negotiation_member_names_unavailable")
        return {}


@router.post(
    "", status_code=201, responses={200: {"description": "Existing negotiation"}}
)
async def create_negotiation(
    body: CreateNegotiation,
    idempotency_key: Annotated[UUID, Header()],
    user: VerifiedUser,
    client: Client,
    response: Response,
) -> CreatedNegotiation:
    city = " ".join(unicodedata.normalize("NFKC", body.city).split())
    host_name = clean_display_name(body.host_name)
    blocked_field = "city"
    hits = blocked_filters(city)
    if not hits and host_name:
        blocked_field = "host_name"
        hits = blocked_filters(host_name)
    if hits:
        try:
            logged = await client.post(
                "/rest/v1/audit_log",
                headers=server_headers(),
                json=[
                    {
                        "event_type": name,
                        "payload": {
                            "boundary": "input",
                            "field": blocked_field,
                            "filter_version": FILTER_VERSION,
                        },
                    }
                    for name in hits
                ],
            )
            logged.raise_for_status()
        except httpx.HTTPError as error:
            raise HTTPException(503, "Negotiation service is unavailable.") from error
        for name in hits:
            trace_filter(name, "input", field=blocked_field)
        raise HTTPException(
            422,
            "Please rephrase the city name."
            if blocked_field == "city"
            else "Enter a name suitable for your invitation.",
        )
    if (
        not 1 <= len(city) <= 120
        or not any(character.isalpha() for character in city)
        or any(
            unicodedata.category(character)[0] not in "LMN" and character not in " .'-’"
            for character in city
        )
    ):
        raise HTTPException(422, "Enter a valid city name.")

    try:
        ttl_seconds = int(os.getenv("NEGOTIATION_INVITE_TTL_SECONDS", "604800"))
    except ValueError as error:
        raise HTTPException(503, "Negotiation service is unavailable.") from error
    if not 1 <= ttl_seconds <= 2147483647:
        raise HTTPException(503, "Negotiation service is unavailable.")

    # A stable secret lets retries reproduce the token while storage retains only its digest.
    token = invite_token(user.id, idempotency_key)
    try:
        result = await client.post(
            "/rest/v1/rpc/create_named_negotiation",
            headers=server_headers(),
            json={
                "p_user_id": str(user.id),
                "p_city": city,
                "p_side": body.side,
                "p_key": str(idempotency_key),
                "p_invite_digest": hashlib.sha256(token.encode()).hexdigest(),
                "p_invite_ttl_seconds": ttl_seconds,
                "p_host_name": host_name,
            },
        )
    except httpx.RequestError as error:
        raise HTTPException(503, "Negotiation service is unavailable.") from error
    if result.status_code == 409:
        raise HTTPException(409, "Idempotency key is already in use.")
    if result.status_code == 429:
        raise HTTPException(429, "Negotiation creation limit reached.")
    if not result.is_success:
        raise HTTPException(502, "Unable to create the negotiation.")
    try:
        created = CreationResult.model_validate_json(result.content)
    except ValidationError as error:
        raise HTTPException(
            502, "Negotiation service returned an invalid response."
        ) from error
    if created.replayed:
        response.status_code = 200
    response.headers["Cache-Control"] = "no-store"
    return CreatedNegotiation(
        negotiation=created.negotiation,
        side=created.side,
        invite_token=token if created.invite_expires_at else None,
        invite_expires_at=created.invite_expires_at,
    )


@invites_router.post("/preview")
async def preview_invite(
    body: InviteToken, client: Client, response: Response
) -> InvitePreview:
    result = await negotiation_write(
        client,
        "preview_negotiation_invite",
        {
            "p_digest": hashlib.sha256(body.token.encode()).hexdigest(),
        },
    )
    try:
        preview = InvitePreviewResult.validate_json(result.content)
    except ValidationError as error:
        raise HTTPException(502, "Invitation details are unavailable.") from error
    if preview is None:
        raise HTTPException(404, "This invite is unavailable.")
    response.headers["Cache-Control"] = "no-store"
    return preview


@invites_router.post("/redeem")
async def redeem_invite(
    body: InviteRedemption, user: VerifiedUser, client: Client, response: Response
) -> InviteMembership:
    name = clean_display_name(body.display_name)
    if name and (hits := blocked_filters(name)):
        for hit in hits:
            trace_filter(hit, "input", field="display_name")
        raise HTTPException(422, "Enter a name suitable for your invitation.")
    try:
        result = await negotiation_write(
            client,
            "redeem_named_negotiation_invite" if name else "redeem_negotiation_invite",
            {
                "p_digest": hashlib.sha256(body.token.encode()).hexdigest(),
                "p_user_id": str(user.id),
                **({"p_display_name": name} if name else {}),
            },
        )
        membership = InviteMembership.model_validate_json(result.content)
    except HTTPException as error:
        if error.status_code == 404:
            raise HTTPException(404, "This invite is unavailable.") from error
        raise
    except ValidationError as error:
        raise HTTPException(
            502, "Negotiation service returned an invalid response."
        ) from error
    response.headers["Cache-Control"] = "no-store"
    return membership


@router.get("/{negotiation_id}/invite")
async def get_invite(
    negotiation_id: UUID, user: VerifiedUser, client: Client, response: Response
) -> CreatorInvite:
    result = await negotiation_write(
        client,
        "read_creator_invite",
        {"p_negotiation_id": str(negotiation_id), "p_user_id": str(user.id)},
    )
    if result.content == b"null" or result.status_code == 204:
        raise HTTPException(404, "Invite unavailable.")
    try:
        stored = StoredInvite.model_validate_json(result.content)
    except ValidationError as error:
        raise HTTPException(
            502, "Negotiation service returned an invalid response."
        ) from error
    response.headers["Cache-Control"] = "no-store"
    return CreatorInvite(
        status=stored.status,
        expires_at=stored.expires_at,
        token=invite_token(user.id, stored.creation_key)
        if stored.status == "active"
        else None,
    )


@router.post("/{negotiation_id}/invite/revoke", status_code=204)
async def revoke_invite(
    negotiation_id: UUID, body: ConfirmRevocation, user: VerifiedUser, client: Client
) -> Response:
    await negotiation_write(
        client,
        "revoke_creator_invite",
        {"p_negotiation_id": str(negotiation_id), "p_user_id": str(user.id)},
    )
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.get("")
async def list_negotiations(
    access_token: AccessToken,
    _user: VerifiedUser,
    client: Client,
    response: Response,
    cursor: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> NegotiationPage:
    params = {
        "select": (
            "id,city,state,host_name,created_at,decision_version,result_facts,run_retryable,"
            "negotiation_members(side),side_submissions(side),round_number:wedding_rounds->-1->number,"
            "dulha_action:wedding_rounds->-1->responses->dulha->action,"
            f"dulhan_action:wedding_rounds->-1->responses->dulhan->action,{RUN_FIELDS}"
        ),
        "order": "created_at.desc,id.desc",
        "limit": str(limit + 1),
    }
    try:
        if cursor:
            anchor = await client.get(
                "/rest/v1/negotiations",
                headers=user_headers(access_token),
                params={"id": f"eq.{cursor}", "select": "created_at"},
            )
            anchor.raise_for_status()
            if not anchor.json():
                raise HTTPException(404, "The history page is no longer available.")
            timestamp = datetime.fromisoformat(
                anchor.json()[0]["created_at"]
            ).isoformat()
            params["or"] = (
                f"(created_at.lt.{timestamp},and(created_at.eq.{timestamp},id.lt.{cursor}))"
            )
        result = await client.get(
            "/rest/v1/negotiations", headers=user_headers(access_token), params=params
        )
        result.raise_for_status()
        items = []
        for row in result.json():
            run = (
                RunTiming.model_validate(row["negotiation_runs"])
                if row.get("negotiation_runs")
                else None
            )
            kind = (row.get("result_facts") or {}).get("kind")
            side = row["negotiation_members"][0]["side"]
            items.append(
                NegotiationSummary.model_validate(
                    {
                        **row,
                        "side": side,
                        "submitted": any(
                            entry["side"] == side
                            for entry in row.get("side_submissions", [])
                        ),
                        "responded": row.get(f"{side}_action") in ("confirm", "revise"),
                        "result_kind": kind,
                        "execution": execution_status(
                            row["state"],
                            run,
                            row.get("run_retryable", False),
                            row.get("decision_version", 2),
                        ),
                    }
                )
            )
    except httpx.RequestError as error:
        raise HTTPException(503, "Negotiation service is unavailable.") from error
    except httpx.HTTPStatusError as error:
        raise HTTPException(502, "Unable to list negotiations.") from error
    except (ValueError, IndexError, KeyError, TypeError) as error:
        raise HTTPException(
            502, "Negotiation service returned an invalid response."
        ) from error
    response.headers["Cache-Control"] = "no-store"
    names = await read_member_names(
        client, _user.id, [item.id for item in items[:limit]]
    )
    for item in items[:limit]:
        item.member_names = names.get(item.id, {})
    return NegotiationPage(
        items=items[:limit],
        next_cursor=items[limit - 1].id if len(items) > limit else None,
    )


@router.get("/{negotiation_id}")
async def get_negotiation(
    negotiation_id: UUID,
    access_token: AccessToken,
    _user: VerifiedUser,
    client: Client,
    response: Response,
) -> NegotiationDetail:
    try:
        result = await client.get(
            "/rest/v1/negotiations",
            headers=user_headers(access_token),
            params={
                "id": f"eq.{negotiation_id}",
                "select": f"{NEGOTIATION_FIELDS},created_by,host_name,decision_version,submitted_sides,run_retryable,run_budget_exhausted,negotiation_members(side),side_submissions(*),{RUN_FIELDS}",
            },
        )
    except httpx.RequestError as error:
        raise HTTPException(503, "Negotiation service is unavailable.") from error
    if result.status_code in (401, 403):
        raise HTTPException(
            401, "Sign in to continue.", headers={"WWW-Authenticate": "Bearer"}
        )
    if not result.is_success:
        raise HTTPException(502, "Unable to read the negotiation.")
    try:
        rows = result.json()
        if rows == []:
            raise HTTPException(404, "Negotiation unavailable.")
        row = rows[0]
        run = (
            RunTiming.model_validate(row["negotiation_runs"])
            if row.get("negotiation_runs")
            else None
        )
        side = row["negotiation_members"][0]["side"]
        own_submitted = any(item["side"] == side for item in row["side_submissions"])
        detail = NegotiationDetail.model_validate(
            {
                **row,
                "side": side,
                "submissions": row["side_submissions"],
                "execution": execution_status(
                    row["state"],
                    run,
                    row.get("run_retryable", False),
                    row.get("decision_version", 2),
                ),
                "other_submitted": row.get("submitted_sides", 0) > int(own_submitted),
            }
        )
        if detail.state != "CREATED":
            detail.venue_reference = published_venue_reference(
                detail.city, detail.submissions
            )
    except (ValueError, TypeError, IndexError, KeyError) as error:
        raise HTTPException(
            502, "Negotiation service returned an invalid response."
        ) from error
    detail.member_names = (
        await read_member_names(client, _user.id, [negotiation_id])
    ).get(negotiation_id, {})
    response.headers["Cache-Control"] = "no-store"
    return detail


@router.post("/{negotiation_id}/attempts", status_code=201)
async def create_fresh_attempt(
    negotiation_id: UUID, user: VerifiedUser, client: Client, response: Response
) -> FreshAttempt:
    result = await negotiation_write(
        client,
        "create_negotiation_attempt",
        {"p_previous_id": str(negotiation_id), "p_user_id": str(user.id)},
    )
    try:
        attempt = AttemptResult.model_validate_json(result.content)
    except ValidationError as error:
        raise HTTPException(
            502, "Negotiation service returned an invalid response."
        ) from error
    response.status_code = 200 if attempt.replayed else 201
    response.headers["Cache-Control"] = "no-store"
    return FreshAttempt(negotiation_id=attempt.negotiation_id)


async def read_snapshot_row(
    client: httpx.AsyncClient, negotiation_id: UUID, access_token: str, fields: str
) -> dict:
    try:
        result = await client.get(
            "/rest/v1/negotiations",
            headers=user_headers(access_token),
            params={
                "id": f"eq.{negotiation_id}",
                "select": fields,
                "negotiation_rounds.order": "round_number",
            },
        )
        if result.status_code in (401, 403):
            raise HTTPException(401, "Sign in to continue.")
        result.raise_for_status()
        rows = result.json()
        if rows == []:
            raise HTTPException(404, "Negotiation unavailable.")
        return rows[0]
    except httpx.RequestError as error:
        raise HTTPException(503, "Negotiation service is unavailable.") from error
    except (
        httpx.HTTPStatusError,
        ValueError,
        IndexError,
        KeyError,
        TypeError,
    ) as error:
        raise HTTPException(
            502, "Unable to read the negotiation transcript."
        ) from error


async def live_snapshot(
    client: httpx.AsyncClient, negotiation_id: UUID, access_token: str
) -> LiveSnapshot:
    row = await read_snapshot_row(
        client, negotiation_id, access_token, f"{LIVE_FIELDS},{RUN_FIELDS}"
    )
    try:
        snapshot = LiveSnapshot.model_validate_json(json.dumps(row))
        # Validate the terminal result before any headers or events reach the browser.
        snapshot.terminal()
    except ValidationError as error:
        raise HTTPException(
            502, "Unable to read the negotiation transcript."
        ) from error
    return snapshot


def require_action_target(
    negotiation_id: UUID, action: DataAction, confirmation: ConfirmDataAction
) -> None:
    if (
        not confirmation.confirmed
        or confirmation.negotiation_id != negotiation_id
        or confirmation.action != action
    ):
        raise HTTPException(422, "Confirm the action for this negotiation.")


async def record_data_action(
    client: httpx.AsyncClient, negotiation_id: UUID, user_id: UUID, action: DataAction
) -> None:
    await negotiation_write(
        client,
        "confirm_negotiation_data_action",
        {
            "p_negotiation_id": str(negotiation_id),
            "p_user_id": str(user_id),
            "p_action": action,
        },
    )


@router.post("/{negotiation_id}/export")
async def export_negotiation(
    negotiation_id: UUID,
    confirmation: ConfirmDataAction,
    access_token: AccessToken,
    user: VerifiedUser,
    client: Client,
    accept: Annotated[str, Header()] = "",
    view: Literal["record", "summary"] = "record",
) -> Response:
    require_action_target(negotiation_id, "export", confirmation)
    extension = "pdf" if "application/pdf" in accept else "json"
    try:
        row = await read_snapshot_row(
            client,
            negotiation_id,
            access_token,
            f"{LIVE_FIELDS},city,host_name,created_by,previous_attempt_id,negotiation_members(side),side_submissions(*)",
        )
        side = row["negotiation_members"][0]["side"]
        own_submission = next(
            (item for item in row["side_submissions"] if item["side"] == side), None
        )
        snapshot = LiveSnapshot.model_validate_json(json.dumps(row))
        terminal = snapshot.terminal()
        facts = terminal.result_facts if terminal else None
        if view == "summary" and (
            extension != "pdf"
            or not isinstance(terminal, AcceptedOutcome)
            or not (
                terminal.wedding_plan
                or facts
                and facts.kind == "fit"
                and facts.pricing == "verified"
                and facts.quotes
            )
        ):
            raise HTTPException(
                409, "A verified plan is required to download a summary."
            )
        document = NegotiationExport(
            negotiation_id=negotiation_id,
            city=row["city"],
            state=snapshot.state,
            submission=own_submission,
            rounds=snapshot.negotiation_rounds,
            outcome=terminal.outcome if terminal else None,
            result_facts=facts,
            wedding_rounds=snapshot.wedding_rounds,
        )
        disposition = f'attachment; filename="samjhauta-{negotiation_id}.json"'
        if extension == "pdf":
            names = (await read_member_names(client, user.id, [negotiation_id])).get(
                negotiation_id, {}
            )
            inviter = row.get("host_name")
            # A retry can be opened by either member. It inherits the original host name.
            is_host = (
                inviter == names.get(side)
                if row.get("previous_attempt_id")
                else str(row.get("created_by")) == str(user.id)
            )
            if is_host:
                if inviter:
                    names.setdefault(side, inviter)
                inviter = None
            disposition = pdf_disposition(names)
        content = (
            await asyncio.to_thread(
                wedding_pdf,
                document.city,
                document.state,
                side,
                document.submission,
                document.rounds,
                document.outcome,
                inviter,
                names,
                facts,
                view == "summary",
                document.wedding_rounds,
            )
            if extension == "pdf"
            else document.model_dump_json(
                indent=2,
                exclude={
                    "rounds": {"__all__": {"side_reactions": {"__all__": {"position"}}}}
                },
            )
        )
        # Recheck membership under the same row lock as deletion before releasing the file.
        await record_data_action(client, negotiation_id, user.id, "export")
    except HTTPException as error:
        if error.status_code == 404:
            logger.info("negotiation_data_action_denied", extra={"action": "export"})
        raise
    except (ValueError, IndexError, KeyError, TypeError) as error:
        raise HTTPException(502, "Unable to prepare the negotiation export.") from error
    return Response(
        content,
        media_type=f"application/{extension}",
        headers={
            "Cache-Control": "no-store",
            "Vary": "Accept",
            "Content-Disposition": disposition,
        },
    )


@router.post("/{negotiation_id}/delete", status_code=204)
async def delete_negotiation(
    negotiation_id: UUID,
    confirmation: ConfirmDataAction,
    user: VerifiedUser,
    client: Client,
) -> Response:
    require_action_target(negotiation_id, "delete", confirmation)
    try:
        await record_data_action(client, negotiation_id, user.id, "delete")
    except HTTPException as error:
        if error.status_code == 404:
            logger.info("negotiation_data_action_denied", extra={"action": "delete"})
        raise
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.get("/{negotiation_id}/outcome")
async def get_outcome(
    negotiation_id: UUID,
    access_token: AccessToken,
    _user: VerifiedUser,
    client: Client,
    response: Response,
) -> Outcome:
    snapshot = await live_snapshot(client, negotiation_id, access_token)
    outcome = snapshot.terminal()
    if outcome is None:
        raise HTTPException(409, "The negotiation has no final outcome yet.")
    response.headers["Cache-Control"] = "no-store"
    return outcome


@router.get("/{negotiation_id}/snapshot")
async def negotiation_snapshot(
    negotiation_id: UUID,
    access_token: AccessToken,
    _user: VerifiedUser,
    client: Client,
    response: Response,
) -> dict:
    snapshot = await live_snapshot(client, negotiation_id, access_token)
    response.headers["Cache-Control"] = "no-store"
    return {
        "progress": snapshot.progress(),
        "rounds": snapshot.negotiation_rounds,
        "outcome": snapshot.terminal(),
        "wedding_rounds": snapshot.wedding_rounds,
    }


@router.post("/{negotiation_id}/proposal-response", status_code=204)
async def respond_to_proposal(
    negotiation_id: UUID,
    body: WeddingResponseInput,
    user: VerifiedUser,
    client: Client,
    request: Request,
) -> Response:
    revision = body.revision.model_dump(mode="json") if body.revision else None
    if revision:
        filters = blocked_filters(revision)
        for name in filters:
            trace_filter(
                name,
                "input",
                negotiation_id=str(negotiation_id),
                field="proposal_revision",
            )
        if filters:
            raise HTTPException(422, "Please rephrase the flagged revision text.")
    await negotiation_write(
        client,
        "respond_to_wedding_round",
        {
            "p_negotiation_id": str(negotiation_id),
            "p_user_id": str(user.id),
            "p_number": body.round_number,
            "p_response": {"action": body.action, "revision": revision},
        },
    )
    if wake_worker := getattr(request.app.state, "wake_worker", None):
        wake_worker()
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.post("/{negotiation_id}/feedback", status_code=204)
async def save_feedback(
    negotiation_id: UUID,
    feedback: ResultFeedback,
    user: VerifiedUser,
    client: Client,
) -> Response:
    comment = feedback.comment.strip() if feedback.comment else None
    filters = blocked_filters(comment) if comment else []
    for name in filters:
        trace_filter(name, "input", negotiation_id=str(negotiation_id))
    if filters:
        raise HTTPException(422, "Please rephrase your feedback.")
    await negotiation_write(
        client,
        "save_negotiation_feedback",
        {
            "p_negotiation_id": str(negotiation_id),
            "p_user_id": str(user.id),
            "p_helpful": feedback.helpful,
            "p_comment": comment or None,
        },
    )
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


def sse_event(name: str, payload: BaseModel, event_id: int | None = None) -> str:
    cursor = f"id: {event_id}\n" if event_id is not None else ""
    return f"{cursor}event: {name}\ndata: {payload.model_dump_json()}\n\n"


@router.get("/{negotiation_id}/events")
async def negotiation_events(
    negotiation_id: UUID,
    request: Request,
    access_token: AccessToken,
    _user: VerifiedUser,
    client: Client,
    last_event_id: Annotated[int, Header(ge=0, le=5)] = 0,
) -> StreamingResponse:
    initial = await live_snapshot(client, negotiation_id, access_token)

    async def stream() -> AsyncIterator[str]:
        snapshot = initial
        sent_round = last_event_id
        progress = None
        for poll in range(STREAM_POLLS):
            if await request.is_disconnected():
                return
            next_progress = snapshot.progress()
            if progress != next_progress:
                progress = next_progress
                yield sse_event("state", progress)
            for item in snapshot.negotiation_rounds:
                if item.round_number > sent_round:
                    yield sse_event("round", item, item.round_number)
                    sent_round = item.round_number
            if terminal := snapshot.terminal():
                yield sse_event("outcome", terminal)
                return
            if next_progress.execution.status == "stuck" or poll + 1 == STREAM_POLLS:
                return
            if poll and poll % 5 == 0:
                yield ": heartbeat\n\n"
            await asyncio.sleep(STREAM_INTERVAL_SECONDS)
            try:
                snapshot = await live_snapshot(client, negotiation_id, access_token)
            except HTTPException:
                # Reconnection runs the HTTP authorization check again.
                return

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"},
    )
