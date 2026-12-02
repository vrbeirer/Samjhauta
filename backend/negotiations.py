import hashlib
import hmac
import json
import os
import unicodedata
from datetime import datetime
from ipaddress import IPv6Address, ip_address
from typing import Annotated, Literal
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.contracts import Side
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
    run_budget_exhausted: bool = False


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
    if result.status_code == 429:
        raise HTTPException(429, "Negotiation request limit reached.")
    if not result.is_success:
        raise HTTPException(502, "Unable to update the negotiation.")
    return result


async def limit_negotiation_request(
    request: Request, _user: VerifiedUser, client: Client
) -> None:
    try:
        address = ip_address(request.client.host if request.client else "")
    except ValueError as error:
        raise HTTPException(503, "Negotiation service is unavailable.") from error
    if isinstance(address, IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    secret = required_setting("NEGOTIATION_INVITE_SECRET").encode()
    if len(secret) < 32:
        raise HTTPException(503, "Negotiation service is unavailable.")
    key = hmac.digest(secret, b"request-limit:" + address.packed, "sha256").hex()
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
) -> SideSubmission:
    submission = body.model_dump(mode="json")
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
    if hits := blocked_filters(city):
        try:
            logged = await client.post(
                "/rest/v1/audit_log",
                headers=server_headers(),
                json=[
                    {
                        "event_type": name,
                        "payload": {
                            "boundary": "input",
                            "field": "city",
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
            trace_filter(name, "input", field="city")
        raise HTTPException(422, "Please rephrase the city name.")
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
                "select": f"{NEGOTIATION_FIELDS},run_retryable,run_budget_exhausted,negotiation_members(side),side_submissions(*)",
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
