"""Exercise the default worker path against a dedicated local Supabase stack."""

import os
import secrets
from uuid import uuid4

import httpx
import pytest

from backend.main import app
from backend.worker import process_available_run
from supabase.tests.test_negotiation_flow import (
    AUTH_URL,
    PAYLOAD,
    account,
    add_vendor_quote,
    headers_for_submission,
)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("second", "priced", "kind", "reason"),
    [
        ({}, True, "fit", None),
        (
            {"minimum_guest_count": 100, "guest_count": 120},
            False,
            "conflict",
            "guest_count",
        ),
        ({"budget_paise": 60_000}, True, "conflict", "budget"),
        ({}, False, "unpriced", "venue"),
    ],
)
async def test_negotiation_outcome(monkeypatch, second, priced, kind, reason):
    monkeypatch.setenv("SUPABASE_URL", AUTH_URL)
    monkeypatch.setenv("NEGOTIATION_INVITE_SECRET", secrets.token_hex(32))
    monkeypatch.setenv("GROQ_API_KEY", "unused-test-key")
    operator_token = secrets.token_hex(32)
    monkeypatch.setenv("SAMJHAUTA_OPERATOR_TOKEN", operator_token)
    city = f"Outcome eval {uuid4().hex}"
    users = []
    negotiation_id = None

    def unexpected_model_call(request):
        pytest.fail(f"Deterministic decision called {request.url.host}")

    async with (
        httpx.AsyncClient(
            base_url=AUTH_URL,
            headers={"apikey": os.environ["SUPABASE_SERVICE_ROLE_KEY"]},
        ) as db,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(
                app=app,
                client=(
                    f"198.18.{secrets.randbelow(256)}.{secrets.randbelow(256)}",
                    1234,
                ),
            ),
            base_url="http://testserver",
        ) as api,
        httpx.AsyncClient(
            transport=httpx.MockTransport(unexpected_model_call)
        ) as models,
    ):
        try:
            baseline = (
                (await db.get("/rest/v1/negotiation_funnel"))
                .raise_for_status()
                .json()[0]
            )
            users = [await account(db), await account(db)]
            creator, guest = [headers for _, headers in users]
            created = (
                (
                    await api.post(
                        "/api/v1/negotiations",
                        headers=headers_for_submission(creator),
                        json={"city": city, "side": "dulhan"},
                    )
                )
                .raise_for_status()
                .json()
            )
            negotiation_id = created["negotiation"]["id"]
            # The earlier deterministic outcomes remain part of the compatibility gate.
            (
                await db.patch(
                    "/rest/v1/negotiations",
                    params={"id": f"eq.{negotiation_id}"},
                    json={"decision_version": 2},
                )
            ).raise_for_status()
            url = f"/api/v1/negotiations/{negotiation_id}"
            row = {"negotiation_id": f"eq.{negotiation_id}"}
            joined = (
                (
                    await api.post(
                        "/api/v1/invites/redeem",
                        headers=guest,
                        json={"token": created["invite_token"]},
                    )
                )
                .raise_for_status()
                .json()
            )
            assert joined == {"negotiation_id": negotiation_id, "side": "dulha"}
            if priced:
                await add_vendor_quote(db, city)
            (
                await api.put(
                    f"{url}/submission",
                    headers=headers_for_submission(creator),
                    json=PAYLOAD,
                )
            ).raise_for_status()
            detail = (await api.get(url, headers=guest)).raise_for_status().json()
            assert detail["execution"]["status"] == "waiting"
            assert detail["other_submitted"] is True
            assert detail["submissions"] == []
            (
                await api.put(
                    f"{url}/submission",
                    headers=headers_for_submission(guest),
                    json={**PAYLOAD, **second},
                )
            ).raise_for_status()
            before = (
                (await api.get(f"{url}/snapshot", headers=guest))
                .raise_for_status()
                .json()
            )
            assert before["progress"]["execution"]["status"] == "queued"

            assert await process_available_run(db, models)
            result = (
                (await api.get(f"{url}/outcome", headers=guest))
                .raise_for_status()
                .json()
            )
            snapshot = (
                (await api.get(f"{url}/snapshot", headers=creator))
                .raise_for_status()
                .json()
            )
            assert snapshot["progress"]["execution"]["status"] == "done"
            assert snapshot["rounds"] == [] and snapshot["outcome"] == result
            assert result["result_facts"]["kind"] == kind
            costs = (
                (
                    await db.get(
                        "/rest/v1/negotiation_runs",
                        params={**row, "select": "model_attempts"},
                    )
                )
                .raise_for_status()
                .json()
            )
            assert costs == [{"model_attempts": 0}]
            if reason:
                assert result["state"] == "FLAGGED_GAP"
                assert result["outcome"]["conflicting_constraints"] == [reason]
            else:
                assert result["state"] == "ACCEPTED"
                assert result["outcome"]["total_paise"] == 150_000
                assert result["outcome"]["dulha_contribution_paise"] == 75_000
                assert result["outcome"]["dulhan_contribution_paise"] == 75_000
            summary = await api.post(
                f"{url}/export?view=summary",
                headers={**guest, "Accept": "application/pdf"},
                json={
                    "negotiation_id": negotiation_id,
                    "action": "export",
                    "confirmed": True,
                },
            )
            if kind == "fit":
                assert summary.raise_for_status().content.startswith(b"%PDF-")
                assert (
                    await api.get("/internal/status", headers=guest)
                ).status_code == 401
                metrics = (
                    (
                        await api.get(
                            "/internal/status",
                            headers={"Authorization": f"Bearer {operator_token}"},
                        )
                    )
                    .raise_for_status()
                    .json()
                )
                assert metrics["last_worker_claim_at"]
                assert set(metrics) == {
                    "queue_depth",
                    "last_worker_claim_at",
                    "retries_last_24h",
                    "last_errors",
                }
                funnel = (
                    (await db.get("/rest/v1/negotiation_funnel"))
                    .raise_for_status()
                    .json()[0]
                )
                for stage in ("created", "started", "frozen", "completed", "fit"):
                    assert funnel[stage] - baseline[stage] == 1
            else:
                assert summary.status_code == 409
            feedback = await api.post(
                f"{url}/feedback", headers=guest, json={"helpful": True}
            )
            assert feedback.status_code == 204
        finally:
            if negotiation_id:
                (
                    await db.delete(
                        "/rest/v1/negotiations",
                        params={"id": f"eq.{negotiation_id}"},
                    )
                ).raise_for_status()
            (
                await db.delete(
                    "/rest/v1/vendor_price_cache",
                    params={"city": f"eq.{city}"},
                )
            ).raise_for_status()
            for user_id, _ in users:
                (await db.delete(f"/auth/v1/admin/users/{user_id}")).raise_for_status()
