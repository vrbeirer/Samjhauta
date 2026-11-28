import hashlib
from uuid import uuid4

import httpx
import pytest

from backend.main import app
from backend.supabase import supabase_client

pytestmark = pytest.mark.anyio

NEGOTIATION_ID = str(uuid4())
USER_ID = str(uuid4())
URL = "/api/v1/negotiations"
BODY = {"city": "New Delhi", "side": "dulhan"}
USER_HEADERS = {"Authorization": "Bearer test-user", "Idempotency-Key": str(uuid4())}
NEGOTIATION = {
    "id": NEGOTIATION_ID,
    "city": "New Delhi",
    "state": "CREATED",
    "previous_attempt_id": None,
    "outcome": None,
    "created_at": "2026-11-28T00:00:00Z",
    "updated_at": "2026-11-28T00:00:00Z",
}


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def api_client(monkeypatch):
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "test-publishable")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "test-server")
    monkeypatch.setenv("NEGOTIATION_INVITE_SECRET", "test-" * 8)

    def connect(handler):
        async def mock_client():
            async with httpx.AsyncClient(
                base_url="https://supabase.test", transport=httpx.MockTransport(handler)
            ) as client:
                yield client

        monkeypatch.setitem(app.dependency_overrides, supabase_client, mock_client)
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        )

    return connect


@pytest.mark.parametrize(
    "provider_status, user, expected",
    [
        (401, {}, 401),
        (403, {}, 401),
        (200, {"email_confirmed_at": None}, 403),
        (200, {"is_anonymous": True}, 401),
        (503, {}, 503),
    ],
)
async def test_create_requires_eligible_account(
    api_client, provider_status, user, expected
):
    def handler(request):
        assert request.url.path == "/auth/v1/user"
        assert request.headers["authorization"] == "Bearer test-user"
        assert request.headers["apikey"] == "test-publishable"
        return httpx.Response(
            provider_status,
            json={
                "id": USER_ID,
                "role": "authenticated",
                "email_confirmed_at": "2026-11-28T00:00:00Z",
                **user,
            },
        )

    async with api_client(handler) as client:
        assert (
            await client.post(URL, json=BODY, headers=USER_HEADERS)
        ).status_code == expected


@pytest.mark.parametrize("provider", ["google", "email"])
async def test_create_stores_digest_and_replays_same_token(api_client, provider):
    calls = []

    def handler(request):
        if request.url.path == "/auth/v1/user":
            return httpx.Response(
                200,
                json={
                    "id": USER_ID,
                    "role": "authenticated",
                    "email_confirmed_at": "2026-11-28T00:00:00Z",
                    "app_metadata": {"provider": provider},
                },
            )
        assert request.url.path == "/rest/v1/rpc/create_negotiation"
        assert request.headers["apikey"] == "test-server"
        assert "authorization" not in request.headers
        calls.append(request)
        return httpx.Response(
            200,
            json={
                "negotiation": NEGOTIATION,
                "side": "dulhan",
                "replayed": len(calls) > 1,
                "invite_expires_at": "2026-12-05T00:00:00Z",
            },
        )

    async with api_client(handler) as client:
        created = await client.post(URL, json=BODY, headers=USER_HEADERS)
        replay = await client.post(URL, json=BODY, headers=USER_HEADERS)
    assert created.status_code == 201
    assert replay.status_code == 200
    assert replay.headers["cache-control"] == "no-store"
    assert created.json() == replay.json()
    token = created.json()["invite_token"]
    assert calls[0].content == calls[1].content
    assert token.encode() not in calls[0].content
    assert hashlib.sha256(token.encode()).hexdigest().encode() in calls[0].content


async def test_create_scope_guard_logs_only_redacted_metadata(api_client):
    paths = []

    def handler(request):
        paths.append(request.url.path)
        if request.url.path == "/auth/v1/user":
            return httpx.Response(
                200,
                json={
                    "id": USER_ID,
                    "role": "authenticated",
                    "email_confirmed_at": "2026-11-28T00:00:00Z",
                },
            )
        assert request.url.path == "/rest/v1/audit_log"
        assert b"ProhibitedCityFixture" not in request.content
        return httpx.Response(201)

    async with api_client(handler) as client:
        response = await client.post(
            URL,
            json={**BODY, "city": "ProhibitedCityFixture " + "do" + "wry"},
            headers=USER_HEADERS,
        )
    assert response.status_code == 422
    assert paths == ["/auth/v1/user", "/rest/v1/audit_log"]


async def test_read_preserves_rls_and_hides_missing_negotiation(api_client):
    def handler(request):
        assert request.url.path == "/rest/v1/negotiations"
        assert request.headers["apikey"] == "test-publishable"
        if request.headers["authorization"] != "Bearer test-user":
            return httpx.Response(200, json=[])
        return httpx.Response(
            200,
            json=[
                {
                    **NEGOTIATION,
                    "negotiation_members": [{"side": "dulhan"}],
                    "side_submissions": [],
                }
            ],
        )

    async with api_client(handler) as client:
        url = f"{URL}/{NEGOTIATION_ID}"
        assert (await client.get(url)).status_code == 401
        result = await client.get(url, headers=USER_HEADERS)
        assert result.status_code == 200
        assert result.json()["side"] == "dulhan"
        assert result.json()["submissions"] == []
        assert (
            await client.get(url, headers={"Authorization": "Bearer outsider"})
        ).status_code == 404
