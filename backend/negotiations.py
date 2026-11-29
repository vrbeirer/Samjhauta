import hashlib
import hmac
import json
import os
import unicodedata
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

import httpx
from fastapi import APIRouter, Header, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.contracts import Side
from backend.scope import outside_scope
from backend.submissions import SideSubmission, SubmissionInput
from backend.supabase import (
    AccessToken,
    Client,
    VerifiedUser,
    required_setting,
    server_headers,
    user_headers,
)

router = APIRouter(prefix="/api/v1/negotiations", tags=["negotiations"])
State = Literal[
    "CREATED",
    "BOTH_SIDES_SUBMITTED",
    "VENDOR_GROUNDING",
    "NEGOTIATING",
    "ACCEPTED",
    "FLAGGED_GAP",
]
NEGOTIATION_FIELDS = "id,city,state,previous_attempt_id,outcome,created_at,updated_at"


class CreateNegotiation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    city: str = Field(max_length=120)
    side: Side


class Negotiation(BaseModel):
    id: UUID
    city: str
    state: State
    previous_attempt_id: UUID | None
    outcome: dict | None
    created_at: datetime
    updated_at: datetime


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


class NegotiationDetail(Negotiation):
    side: Side
    submissions: list[SideSubmission]
    run_retryable: bool = False


class StartedNegotiation(BaseModel):
    run_id: UUID
    state: State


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
    if not result.is_success:
        raise HTTPException(502, "Unable to update the negotiation.")
    return result


@router.put("/{negotiation_id}/submission")
async def submit_side(
    negotiation_id: UUID,
    body: SubmissionInput,
    idempotency_key: Annotated[UUID, Header()],
    user: VerifiedUser,
    client: Client,
    response: Response,
) -> SideSubmission:
    submission = body.model_dump(mode="json")
    blocked_field = next(
        (
            name
            for name in ("venue_preference", "flexibility_notes")
            if outside_scope(submission[name])
        ),
        None,
    )
    result = await negotiation_write(
        client,
        "submit_negotiation_side",
        {
            "p_negotiation_id": str(negotiation_id),
            "p_user_id": str(user.id),
            "p_key": str(idempotency_key),
            "p_request_hash": None
            if blocked_field
            else hashlib.sha256(
                json.dumps(submission, sort_keys=True).encode()
            ).hexdigest(),
            "p_submission": None if blocked_field else submission,
            "p_blocked_field": blocked_field,
        },
    )
    if blocked_field:
        raise HTTPException(422, "Keep submissions within wedding logistics.")
    try:
        saved = SideSubmission.model_validate_json(result.content)
    except ValidationError as error:
        raise HTTPException(
            502, "Negotiation service returned an invalid response."
        ) from error
    response.headers["Cache-Control"] = "no-store"
    return saved


@router.post("/{negotiation_id}/start", status_code=202)
async def start_negotiation(
    negotiation_id: UUID,
    user: VerifiedUser,
    client: Client,
    response: Response,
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
    return started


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
    if outside_scope(city):
        try:
            logged = await client.post(
                "/rest/v1/audit_log",
                headers=server_headers(),
                json={
                    "event_type": "scope_guard",
                    "payload": {"boundary": "input", "field": "city"},
                },
            )
            logged.raise_for_status()
        except httpx.HTTPError as error:
            raise HTTPException(503, "Negotiation service is unavailable.") from error
        raise HTTPException(422, "Enter a city name in scope for wedding logistics.")
    if (
        not 1 <= len(city) <= 120
        or not any(character.isalpha() for character in city)
        or any(
            unicodedata.category(character)[0] not in "LMN" and character not in " .'-’"
            for character in city
        )
    ):
        raise HTTPException(422, "Enter a valid city name.")

    secret = required_setting("NEGOTIATION_INVITE_SECRET").encode()
    try:
        ttl_seconds = int(os.getenv("NEGOTIATION_INVITE_TTL_SECONDS", "604800"))
    except ValueError as error:
        raise HTTPException(503, "Negotiation service is unavailable.") from error
    if len(secret) < 32 or not 1 <= ttl_seconds <= 2147483647:
        raise HTTPException(503, "Negotiation service is unavailable.")

    # A stable secret lets retries reproduce the token while storage retains only its digest.
    token = hmac.digest(
        secret, b"invite:" + user.id.bytes + idempotency_key.bytes, "sha256"
    ).hex()
    try:
        result = await client.post(
            "/rest/v1/rpc/create_negotiation",
            headers=server_headers(),
            json={
                "p_user_id": str(user.id),
                "p_city": city,
                "p_side": body.side,
                "p_key": str(idempotency_key),
                "p_invite_digest": hashlib.sha256(token.encode()).hexdigest(),
                "p_invite_ttl_seconds": ttl_seconds,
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
                "select": f"{NEGOTIATION_FIELDS},run_retryable,negotiation_members(side),side_submissions(*)",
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
        detail = NegotiationDetail.model_validate(
            {
                **row,
                "side": row["negotiation_members"][0]["side"],
                "submissions": row["side_submissions"],
            }
        )
    except (ValueError, TypeError, IndexError, KeyError) as error:
        raise HTTPException(
            502, "Negotiation service returned an invalid response."
        ) from error
    response.headers["Cache-Control"] = "no-store"
    return detail
