import httpx
import pytest

from backend.main import app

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
