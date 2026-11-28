import os
from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

import httpx
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ValidationError

bearer = HTTPBearer(auto_error=False)


class SupabaseUser(BaseModel):
    id: UUID
    role: str
    email_confirmed_at: str | None = None
    is_anonymous: bool = False


def required_setting(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise HTTPException(503, "Negotiation service is unavailable.")
    return value


async def supabase_client() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        base_url=required_setting("SUPABASE_URL"), timeout=5
    ) as client:
        yield client


Client = Annotated[httpx.AsyncClient, Depends(supabase_client)]


def user_headers(access_token: str) -> dict[str, str]:
    return {
        "apikey": required_setting("SUPABASE_PUBLISHABLE_KEY"),
        "Authorization": f"Bearer {access_token}",
    }


def server_headers() -> dict[str, str]:
    key = required_setting("SUPABASE_SERVICE_ROLE_KEY")
    return {"apikey": key}


async def require_bearer(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> str:
    if credentials is None:
        raise HTTPException(
            401, "Sign in to continue.", headers={"WWW-Authenticate": "Bearer"}
        )
    return credentials.credentials


AccessToken = Annotated[str, Depends(require_bearer)]


async def require_verified_user(
    access_token: AccessToken, client: Client
) -> SupabaseUser:
    try:
        response = await client.get("/auth/v1/user", headers=user_headers(access_token))
    except httpx.RequestError as error:
        raise HTTPException(503, "Sign-in verification is unavailable.") from error
    if response.status_code in (401, 403):
        raise HTTPException(
            401, "Sign in to continue.", headers={"WWW-Authenticate": "Bearer"}
        )
    if not response.is_success:
        raise HTTPException(503, "Sign-in verification is unavailable.")
    try:
        user = SupabaseUser.model_validate_json(response.content)
    except ValidationError as error:
        raise HTTPException(
            502, "Sign-in verification returned an invalid response."
        ) from error
    if user.role != "authenticated" or user.is_anonymous:
        raise HTTPException(
            401, "Sign in to continue.", headers={"WWW-Authenticate": "Bearer"}
        )
    if not user.email_confirmed_at:
        raise HTTPException(403, "Verify your email address to continue.")
    return user


VerifiedUser = Annotated[SupabaseUser, Depends(require_verified_user)]
