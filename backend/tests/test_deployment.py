import asyncio

import httpx
import pytest
from starlette.requests import Request

from backend import vendor_refresh, worker
from backend.ingress import client_ip
from backend.main import app, create_app

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(autouse=True)
def clean_deployment_settings(monkeypatch):
    for name in (
        "SAMJHAUTA_DEPLOYMENT",
        "IS_PULL_REQUEST",
        "RENDER",
        "VERCEL",
        "VERCEL_ENV",
        "VERCEL_TARGET_ENV",
        "SUPABASE_URL",
        "SUPABASE_PUBLISHABLE_KEY",
        "SUPABASE_SERVICE_ROLE_KEY",
        "FRONTEND_ORIGIN",
        "TRUSTED_INGRESS_NETWORKS",
        "SAMJHAUTA_RUN_JOBS",
    ):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize(
    "environment",
    [
        {"RENDER": "true", "IS_PULL_REQUEST": "true"},
        {"RENDER": "true"},
        {"RENDER": "true", "IS_PULL_REQUEST": "invalid"},
        {"VERCEL": "1"},
        {"VERCEL_ENV": "preview"},
        {"VERCEL_ENV": "production", "VERCEL_TARGET_ENV": "staging"},
        {"SAMJHAUTA_DEPLOYMENT": "preview"},
        {"SAMJHAUTA_DEPLOYMENT": "staging"},
        {
            "SAMJHAUTA_DEPLOYMENT": "production",
            "RENDER": "true",
            "IS_PULL_REQUEST": "true",
        },
    ],
)
@pytest.mark.parametrize("has_inherited_credentials", [False, True])
async def test_preview_cannot_start(
    monkeypatch, environment, has_inherited_credentials
):
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("NODE_ENV", "production")
    if has_inherited_credentials:
        monkeypatch.setenv("SUPABASE_URL", "https://production.example.test")
        monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "synthetic-publishable-key")
        monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "synthetic-server-key")

    with pytest.raises(RuntimeError, match="cannot start in preview"):
        async with app.router.lifespan_context(app):
            pytest.fail("The preview served requests.")


@pytest.mark.parametrize(
    "environment",
    [
        {},
        {
            "SAMJHAUTA_DEPLOYMENT": "production",
            "RENDER": "true",
            "IS_PULL_REQUEST": "false",
        },
        {"VERCEL": "1", "VERCEL_ENV": "production", "VERCEL_TARGET_ENV": "production"},
    ],
)
async def test_health_is_public_and_docs_routes_are_absent(monkeypatch, environment):
    for name, value in environment.items():
        monkeypatch.setenv(name, value)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client,
    ):
        assert (await client.get("/health")).status_code == 200
        for path in ("/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"):
            assert (await client.get(path)).status_code == 404


async def test_cors_allows_the_production_origin_and_stream_headers(monkeypatch):
    monkeypatch.setenv("FRONTEND_ORIGIN", "https://samjhauta.example.test/")
    instance = create_app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=instance), base_url="http://testserver"
    ) as client:
        headers = {
            "Origin": "https://samjhauta.example.test",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization,last-event-id",
        }
        path = "/api/v1/negotiations/00000000-0000-0000-0000-000000000001/events"
        allowed = await client.options(path, headers=headers)
        assert allowed.status_code == 200
        assert allowed.headers["access-control-allow-origin"] == headers["Origin"]
        assert "Last-Event-ID" in allowed.headers["access-control-allow-headers"]
        rejected = await client.options(
            path, headers={**headers, "Origin": "https://preview.example.test"}
        )
        assert rejected.status_code == 400
        assert "access-control-allow-origin" not in rejected.headers


@pytest.mark.parametrize(
    ("peer", "headers", "expected"),
    [
        ("192.0.2.2", [(b"cf-connecting-ip", b"203.0.113.4")], "192.0.2.2"),
        (
            "198.51.100.2",
            [(b"cf-connecting-ip", b"203.0.113.4"), (b"x-forwarded-for", b"192.0.2.1")],
            "203.0.113.4",
        ),
        ("198.51.100.2", [(b"cf-connecting-ip", b"203.0.113.5")], "203.0.113.5"),
        (
            "198.51.100.2",
            [
                (b"cf-connecting-ip", b"203.0.113.4"),
                (b"cf-connecting-ip", b"203.0.113.5"),
            ],
            None,
        ),
        ("198.51.100.2", [(b"x-forwarded-for", b"203.0.113.4")], None),
    ],
)
async def test_only_trusted_peers_supply_the_client_address(
    monkeypatch, peer, headers, expected
):
    monkeypatch.setenv("TRUSTED_INGRESS_NETWORKS", "198.51.100.0/24")
    instance = create_app()
    async with instance.router.lifespan_context(instance):
        request = Request(
            {
                "type": "http",
                "app": instance,
                "client": (peer, 1234),
                "headers": headers,
            }
        )
        if expected is None:
            with pytest.raises(ValueError):
                client_ip(request)
        else:
            assert str(client_ip(request)) == expected


async def test_cannot_trust_every_ingress_address(monkeypatch):
    monkeypatch.setenv("TRUSTED_INGRESS_NETWORKS", "0.0.0.0/0")
    instance = create_app()
    with pytest.raises(RuntimeError, match="every address"):
        async with instance.router.lifespan_context(instance):
            pytest.fail("The application accepted a world-trusted ingress.")


async def test_embedded_jobs_wake_and_stop_with_the_app(monkeypatch):
    worker_ready = asyncio.Event()
    pricing_ready = asyncio.Event()
    worker_woken = asyncio.Event()
    stopped = set()

    async def fake_worker(wake):
        worker_ready.set()
        try:
            await wake.wait()
            worker_woken.set()
            await asyncio.Future()
        finally:
            stopped.add("worker")

    async def fake_pricing():
        pricing_ready.set()
        try:
            await asyncio.Future()
        finally:
            stopped.add("pricing")

    monkeypatch.setenv("SAMJHAUTA_RUN_JOBS", "1")
    monkeypatch.setattr(worker, "serve", fake_worker)
    monkeypatch.setattr(vendor_refresh, "serve", fake_pricing)
    instance = create_app()
    async with asyncio.timeout(2):
        async with instance.router.lifespan_context(instance):
            await worker_ready.wait()
            await pricing_ready.wait()
            assert not worker_woken.is_set()
            instance.state.wake_worker()
            await worker_woken.wait()
    assert stopped == {"worker", "pricing"}
    assert not hasattr(instance.state, "wake_worker")
