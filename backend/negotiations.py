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
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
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
    created_by: UUID | None = None
    submissions: list[SideSubmission]
    run_retryable: bool = False
    run_budget_exhausted: bool = False


class StartedNegotiation(BaseModel):
    run_id: UUID
    state: State


class InviteToken(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(pattern=r"^[a-f0-9]{64}$")


class InviteMembership(BaseModel):
    negotiation_id: UUID
    side: Side


class CreatorInvite(BaseModel):
    status: Literal["active", "redeemed", "revoked", "expired", "unavailable"]
    expires_at: datetime | None
    token: str | None = None


class StoredInvite(CreatorInvite):
    creation_key: UUID


class ConfirmRevocation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    confirmed: Literal[True]


class NegotiationSummary(BaseModel):
    id: UUID
    city: str
    state: State
    side: Side


class NegotiationPage(BaseModel):
    items: list[NegotiationSummary]
    next_cursor: UUID | None = None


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
        address = ip_address(request.client.host if request.client else "")
    except ValueError as error:
        raise HTTPException(503, "Negotiation service is unavailable.") from error
    if isinstance(address, IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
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


@invites_router.post("/redeem")
async def redeem_invite(
    body: InviteToken, user: VerifiedUser, client: Client, response: Response
) -> InviteMembership:
    try:
        result = await negotiation_write(
            client,
            "redeem_negotiation_invite",
            {
                "p_digest": hashlib.sha256(body.token.encode()).hexdigest(),
                "p_user_id": str(user.id),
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
        "select": "id,city,state,negotiation_members(side)",
        "order": "id",
        "limit": str(limit + 1),
    }
    if cursor:
        params["id"] = f"gt.{cursor}"
    try:
        result = await client.get(
            "/rest/v1/negotiations", headers=user_headers(access_token), params=params
        )
        result.raise_for_status()
        items = [
            NegotiationSummary.model_validate(
                {**row, "side": row["negotiation_members"][0]["side"]}
            )
            for row in result.json()
        ]
    except httpx.RequestError as error:
        raise HTTPException(503, "Negotiation service is unavailable.") from error
    except httpx.HTTPStatusError as error:
        raise HTTPException(502, "Unable to list negotiations.") from error
    except (ValueError, IndexError, KeyError, TypeError) as error:
        raise HTTPException(
            502, "Negotiation service returned an invalid response."
        ) from error
    response.headers["Cache-Control"] = "no-store"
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
                "select": f"{NEGOTIATION_FIELDS},created_by,run_retryable,run_budget_exhausted,negotiation_members(side),side_submissions(*)",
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
