"""Run explicitly with Pytest against a dedicated local Supabase stack."""

import json
import os
import secrets
from uuid import uuid4

import httpx
import pytest

from backend.agents.routing import PROVIDERS
from backend.main import app
from backend.worker import process_available_run
from supabase.tests.test_negotiation_flow import (
    AUTH_URL,
    PAYLOAD,
    account,
    add_vendor_quote,
    headers_for_submission,
    make_run_available,
)


@pytest.fixture
def anyio_backend():
    return "asyncio"


def model_fixture(city, conflict, explanation):
    def respond(request):
        instruction, data = json.loads(request.content)["messages"]
        context = json.loads(data["content"])
        assert context["city"] == city
        task = instruction["content"]
        if task.startswith("Propose"):
            assert len(context["past_rounds"]) == context["round_number"] - 1
            output = {
                "plan": {
                    "allocations_paise": {"wedding": 140_000},
                    "total_paise": 140_000,
                    "dulha_contribution_paise": 70_000,
                    "dulhan_contribution_paise": 70_000,
                    "guest_count": 95
                    if not conflict and context["round_number"] == 1
                    else 80,
                    "venue_type": "Hall",
                }
            }
        elif task.startswith("Assess"):
            # Even two positive model votes must not override hard limits.
            output = {
                "accepted": True,
                "position": {
                    key: context["submission"][key]
                    for key in (
                        "budget_paise",
                        "functions",
                        "guest_count",
                        "venue_preference",
                        "flexibility_notes",
                    )
                },
                "reason": "We reviewed the wedding proposal.",
            }
        elif task.startswith("Summarize"):
            output = {
                "note": "Both sides reviewed the proposal within their submitted limits."
            }
        else:
            assert task.startswith("Explain")
            assert context["hard_conflicts"] == [conflict]
            output = {"conflicting_constraints": [conflict], "explanation": explanation}
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps(output)},
                    }
                ]
            },
        )

    return httpx.MockTransport(respond)


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("dulhan_overrides", "dulha_overrides", "conflict", "explanation"),
    [
        pytest.param(
            {"budget_paise": 70_000},
            {"minimum_guest_count": 80},
            None,
            None,
            id="accept-at-budget-and-guest-boundaries",
        ),
        pytest.param(
            {},
            {"minimum_guest_count": 100, "guest_count": 120},
            "guest_count",
            "One side can host at most 90 guests and the other needs at least 100 guests.",
            id="gap-for-disjoint-guest-ranges",
        ),
        pytest.param(
            {"budget_paise": 60_000},
            {"budget_paise": 60_000},
            "budget",
            "The combined limit is 120000 paise. Hall rent starts at 125000 paise.",
            id="gap-when-budget-is-below-quote",
        ),
    ],
)
async def test_negotiation_outcome(
    monkeypatch, dulhan_overrides, dulha_overrides, conflict, explanation
):
    monkeypatch.setenv("SUPABASE_URL", AUTH_URL)
    monkeypatch.setenv("NEGOTIATION_INVITE_SECRET", secrets.token_hex(32))
    for provider in PROVIDERS:
        monkeypatch.delenv(f"{provider.name.upper()}_API_KEY", raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "synthetic-eval-key")
    city = f"Outcome eval {uuid4().hex}"
    sides = {
        "dulhan": {**PAYLOAD, **dulhan_overrides},
        "dulha": {**PAYLOAD, **dulha_overrides},
    }
    users = []
    negotiation_id = None
    async with (
        httpx.AsyncClient(
            base_url=AUTH_URL,
            headers={"apikey": os.environ["SUPABASE_SERVICE_ROLE_KEY"]},
        ) as db,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as api,
        httpx.AsyncClient(
            transport=model_fixture(city, conflict, explanation)
        ) as models,
    ):
        try:
            for _ in sides:
                users.append(await account(db))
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
            await add_vendor_quote(db, city)
            for (side, submission), (_, headers) in zip(
                sides.items(), users, strict=True
            ):
                stored = (
                    (
                        await api.put(
                            f"{url}/submission",
                            headers=headers_for_submission(headers),
                            json=submission,
                        )
                    )
                    .raise_for_status()
                    .json()
                )
                assert stored["side"] == side

            await make_run_available(db, row)
            assert await process_available_run(db, models)
            result = (
                (await api.get(f"{url}/outcome", headers=creator))
                .raise_for_status()
                .json()
            )
            assert (
                await api.get(f"{url}/outcome", headers=guest)
            ).raise_for_status().json() == result
            rounds = (
                (
                    await db.get(
                        "/rest/v1/negotiation_rounds",
                        params={**row, "order": "round_number"},
                    )
                )
                .raise_for_status()
                .json()
            )
            outcome = result["outcome"]
            if conflict:
                assert result["state"] == "FLAGGED_GAP"
                assert outcome == {
                    "conflicting_constraints": [conflict],
                    "explanation": (
                        "The guest ranges do not overlap."
                        if conflict == "guest_count"
                        else "Review contribution limits."
                    ),
                }
                assert [item["round_number"] for item in rounds] == [1, 2, 3, 4]
                assert all(
                    not item["side_reactions"]["dulha"]["accepted"] for item in rounds
                )
            else:
                assert result["state"] == "ACCEPTED"
                assert [item["round_number"] for item in rounds] == [1, 2]
                assert not rounds[0]["side_reactions"]["dulhan"]["accepted"]
                assert all(
                    reaction["accepted"]
                    for reaction in rounds[-1]["side_reactions"].values()
                )
                assert outcome == rounds[-1]["proposal"]
                allocations = outcome["allocations_paise"]
                assert set(allocations) == {"wedding"}
                assert 125_000 <= allocations["wedding"] <= 150_000
                assert outcome["venue_type"] == "Hall"
                assert outcome["total_paise"] == sum(allocations.values())
                assert outcome["total_paise"] == sum(
                    outcome[f"{side}_contribution_paise"] for side in sides
                )
                for side, submission in sides.items():
                    assert (
                        0
                        <= outcome[f"{side}_contribution_paise"]
                        <= submission["budget_paise"]
                    )
                    assert (
                        submission["minimum_guest_count"]
                        <= outcome["guest_count"]
                        <= submission["guest_count"]
                    )
                    assert set(submission["required_functions"]) <= allocations.keys()
        finally:
            if negotiation_id:
                (
                    await db.delete(
                        "/rest/v1/negotiations", params={"id": f"eq.{negotiation_id}"}
                    )
                ).raise_for_status()
            (
                await db.delete(
                    "/rest/v1/vendor_price_cache", params={"city": f"eq.{city}"}
                )
            ).raise_for_status()
            for user_id, _ in users:
                (await db.delete(f"/auth/v1/admin/users/{user_id}")).raise_for_status()
