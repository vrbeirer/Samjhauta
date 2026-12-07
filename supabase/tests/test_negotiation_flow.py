import asyncio
import json
import os
import secrets
from uuid import uuid4

import httpx
import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from backend import telemetry
from backend.agents.routing import PROVIDERS
from backend.main import app
from backend import worker
from backend.vendor_pricing import GroundingUnavailable
from backend.worker import process_available_run

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.skipif(
        os.getenv("RUN_SUPABASE_INTEGRATION") != "1", reason="requires local Supabase"
    ),
]
AUTH_URL = "http://127.0.0.1:54321"
PAYLOAD = {
    "budget_paise": 100_000,
    "functions": ["wedding"],
    "required_functions": ["wedding"],
    "minimum_guest_count": 70,
    "guest_count": 90,
    "venue_preference": "Hall",
}


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def account(database):
    email = f"negotiation-{uuid4().hex}@example.com"
    password = secrets.token_urlsafe(20)
    user = await database.post(
        "/auth/v1/admin/users",
        json={
            "email": email,
            "password": password,
            "email_confirm": True,
        },
    )
    signed_in = await database.post(
        "/auth/v1/token?grant_type=password",
        json={
            "email": email,
            "password": password,
        },
        headers={"apikey": os.environ["SUPABASE_PUBLISHABLE_KEY"]},
    )
    return user.raise_for_status().json()["id"], {
        "Authorization": f"Bearer {signed_in.raise_for_status().json()['access_token']}"
    }


def headers_for_submission(headers):
    return {**headers, "Idempotency-Key": str(uuid4())}


async def add_vendor_quote(database, city):
    response = await database.post(
        "/rest/v1/vendor_price_cache",
        json={
            "city": city,
            "function": "wedding",
            "venue_type": "Hall",
            "source": "https://example.test/fixture",
            "price_low_paise": 125_000,
            "price_high_paise": 150_000,
            "fetched_at": "2026-11-28T00:00:00Z",
            "expires_at": "2026-11-28T01:00:00Z",
        },
    )
    response.raise_for_status()


async def make_run_available(database, row):
    response = await database.patch(
        "/rest/v1/negotiation_runs",
        params=row,
        json={
            "available_at": "2000-01-01T00:00:00Z",
        },
    )
    response.raise_for_status()


def scripted_models(gap, crash, observed):
    def respond(request):
        instruction, data = json.loads(request.content)["messages"]
        context = json.loads(data["content"])
        task = instruction["content"]
        if task.startswith("Propose"):
            round_number = context["round_number"]
            observed.append(round_number)
            if round_number == 2 and crash:
                raise asyncio.CancelledError
            if round_number > 1:
                assert len(context["past_rounds"]) == round_number - 1
            output = {
                "plan": {
                    "allocations_paise": {"wedding": 140_000},
                    "total_paise": 140_000,
                    "dulha_contribution_paise": 70_000,
                    "dulhan_contribution_paise": 70_000,
                    "guest_count": 80,
                    "venue_type": "Hall",
                }
            }
        elif task.startswith("Assess"):
            assert "submissions" not in context
            position = context["submission"]
            output = {
                "accepted": gap or observed[-1] > 1,
                "position": {
                    key: position[key]
                    for key in (
                        "budget_paise",
                        "functions",
                        "guest_count",
                        "venue_preference",
                        "flexibility_notes",
                    )
                },
                "reason": "We reviewed the guest count and contribution.",
            }
        elif task.startswith("Summarize"):
            output = {"note": "The sides reviewed the proposal."}
        else:
            assert task.startswith("Explain") and context["hard_conflicts"] == [
                "guest_count"
            ]
            output = {
                "conflicting_constraints": ["guest_count"],
                "explanation": "The guest ranges do not overlap.",
            }
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps(output)},
                    }
                ],
            },
        )

    return httpx.MockTransport(respond)


@pytest.mark.parametrize(
    "gap", [False, True], ids=["accept-after-restart", "gap-at-round-five"]
)
async def test_two_sides_run_through_fastapi_and_local_supabase(monkeypatch, gap):
    monkeypatch.setenv("SUPABASE_URL", AUTH_URL)
    monkeypatch.setenv("NEGOTIATION_INVITE_SECRET", secrets.token_hex(32))
    for provider in PROVIDERS:
        monkeypatch.delenv(f"{provider.name.upper()}_API_KEY", raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "synthetic-test-key")
    exporter = InMemorySpanExporter()
    monkeypatch.setattr(telemetry, "tracer", telemetry.application_tracer(exporter))
    city = f"Sample {uuid4().hex}"
    user_ids = []
    negotiation_id = None
    successor_id = None
    async with (
        httpx.AsyncClient(
            base_url=AUTH_URL,
            headers={"apikey": os.environ["SUPABASE_SERVICE_ROLE_KEY"]},
        ) as db,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as api,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=("192.0.2.2", 1234)),
            base_url="http://testserver",
        ) as peer_api,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=("192.0.2.3", 1234)),
            base_url="http://testserver",
        ) as quota_api,
    ):
        try:
            for _ in range(3):
                user_ids.append(await account(db))
            (
                (_, creator_headers),
                (second, second_headers),
                (_, outsider_headers),
            ) = user_ids
            base = "/api/v1/negotiations"
            created = await api.post(
                base,
                headers=headers_for_submission(creator_headers),
                json={"city": city, "side": "dulhan"},
            )
            negotiation_id = created.raise_for_status().json()["negotiation"]["id"]
            url = f"{base}/{negotiation_id}"
            row = {"negotiation_id": f"eq.{negotiation_id}"}
            # Invite redemption is a later milestone. Seed the authenticated member slot directly.
            (
                await db.post(
                    "/rest/v1/negotiation_members",
                    json={
                        "negotiation_id": negotiation_id,
                        "side": "dulha",
                        "user_id": second,
                    },
                )
            ).raise_for_status()

            assert (
                await api.post(f"{url}/start", headers=creator_headers)
            ).status_code == 409
            assert (
                await peer_api.post(f"{url}/start", headers=outsider_headers)
            ).status_code == 404
            assert (
                await peer_api.put(
                    f"{url}/submission",
                    headers=headers_for_submission(outsider_headers),
                    json=PAYLOAD,
                )
            ).status_code == 404
            creator_key = headers_for_submission(creator_headers)
            submitted = await api.put(
                f"{url}/submission", headers=creator_key, json=PAYLOAD
            )
            original = submitted.raise_for_status().json()
            assert original["side"] == "dulhan"
            assert (await api.get(url, headers=second_headers)).json()[
                "submissions"
            ] == []
            export_confirmation = {
                "action": "export",
                "negotiation_id": negotiation_id,
                "confirmed": True,
            }
            if not gap:
                for headers, expected_submission in (
                    (creator_headers, original),
                    (second_headers, None),
                ):
                    file = (
                        await api.post(
                            f"{url}/export", headers=headers, json=export_confirmation
                        )
                    ).raise_for_status()
                    assert file.headers["cache-control"] == "no-store"
                    assert file.headers["content-disposition"].endswith(
                        f'"samjhauta-{negotiation_id}.json"'
                    )
                    data = file.json()
                    assert data["submission"] == expected_submission
                    assert data["rounds"] == [] and data["outcome"] is None
            blocked = {**PAYLOAD, "flexibility_notes": "fixture text " + "da" + "hej"}
            rejected = await peer_api.put(
                f"{url}/submission",
                headers=headers_for_submission(second_headers),
                json=blocked,
            )
            assert rejected.status_code == 422
            audits = (
                (await db.get("/rest/v1/audit_log", params=row))
                .raise_for_status()
                .json()
            )
            assert [
                (entry["event_type"], entry["payload"])
                for entry in audits
                if entry["event_type"] != "negotiation_export"
            ] == [
                (
                    "scope_guard",
                    {
                        "boundary": "input",
                        "field": "flexibility_notes",
                        "filter_version": "1",
                    },
                )
            ]
            edit = {**PAYLOAD, "budget_paise": 105_000}
            assert (
                await api.put(f"{url}/submission", headers=creator_key, json=edit)
            ).status_code == 409
            assert (
                await api.put(
                    f"{url}/submission",
                    headers=headers_for_submission(creator_headers),
                    json=edit,
                )
            ).raise_for_status().json()["budget_paise"] == 105_000

            second_key = headers_for_submission(second_headers)
            second_payload = {
                **PAYLOAD,
                **({"minimum_guest_count": 100, "guest_count": 120} if gap else {}),
            }
            one, duplicate, start = await asyncio.gather(
                peer_api.put(
                    f"{url}/submission", headers=second_key, json=second_payload
                ),
                peer_api.put(
                    f"{url}/submission", headers=second_key, json=second_payload
                ),
                api.post(f"{url}/start", headers=creator_headers),
            )
            assert one.raise_for_status().json() == duplicate.raise_for_status().json()
            assert start.status_code in {202, 409}
            new_start, repeated_start = await asyncio.gather(
                api.post(f"{url}/start", headers=creator_headers),
                peer_api.post(f"{url}/start", headers=second_headers),
            )
            assert new_start.status_code == repeated_start.status_code == 202
            assert new_start.json() == repeated_start.json()
            run_id = new_start.json()["run_id"]
            assert new_start.json()["state"] == "VENDOR_GROUNDING"
            assert (
                len((await api.get(url, headers=second_headers)).json()["submissions"])
                == 2
            )
            assert (
                await api.put(f"{url}/submission", headers=creator_key, json=PAYLOAD)
            ).json() == original
            assert (
                await api.put(
                    f"{url}/submission",
                    headers=headers_for_submission(creator_headers),
                    json=edit,
                )
            ).status_code == 409
            observed = []
            if gap:

                async def transient_lookup_failure(*_):
                    raise GroundingUnavailable("Temporary vendor cache failure")

                with monkeypatch.context() as patch:
                    patch.setattr(worker, "vendor_grounding", transient_lookup_failure)
                    async with httpx.AsyncClient(
                        transport=scripted_models(gap, False, observed)
                    ) as models:
                        for attempt in range(3):
                            if attempt:
                                await make_run_available(db, row)
                            assert await process_available_run(db, models)
                            assert not await process_available_run(db, models)
                            status = (
                                (await api.get(url, headers=second_headers))
                                .raise_for_status()
                                .json()
                            )
                            assert status["run_retryable"] is (attempt == 2)
                assert not observed
                paused = (
                    (await api.get(url, headers=second_headers))
                    .raise_for_status()
                    .json()
                )
                assert paused["state"] == "VENDOR_GROUNDING" and paused["run_retryable"]
                await add_vendor_quote(db, city)
                resumed = await peer_api.post(f"{url}/start", headers=second_headers)
                assert resumed.raise_for_status().json()["run_id"] == run_id
            else:
                await add_vendor_quote(db, city)

                def flagged_response(_):
                    note = "Private output fixture " + "id" + "iot " + "da" + "hej"
                    return httpx.Response(
                        200,
                        json={
                            "choices": [
                                {"finish_reason": "stop", "message": {"content": note}}
                            ]
                        },
                    )

                async with httpx.AsyncClient(
                    transport=httpx.MockTransport(flagged_response)
                ) as models:
                    assert await process_available_run(db, models)
                audits = (
                    (
                        await db.get(
                            "/rest/v1/audit_log",
                            params={**row, "payload->>boundary": "eq.output"},
                        )
                    )
                    .raise_for_status()
                    .json()
                )
                assert {item["event_type"] for item in audits} == {
                    "scope_guard",
                    "abuse_filter",
                }
                assert all(
                    item["payload"] == {"boundary": "output", "filter_version": "1"}
                    for item in audits
                )
                await make_run_available(db, row)
                async with httpx.AsyncClient(
                    transport=scripted_models(gap, True, observed)
                ) as models:
                    with pytest.raises(asyncio.CancelledError):
                        await process_available_run(db, models)
                interrupted = (
                    (await db.get("/rest/v1/negotiation_runs", params=row))
                    .raise_for_status()
                    .json()
                )
                assert len(interrupted) == 1 and interrupted[0]["id"] == run_id
                async with httpx.AsyncClient(
                    transport=scripted_models(gap, False, observed)
                ) as models:
                    assert not await process_available_run(db, models)
                await make_run_available(db, row)
                (
                    await db.delete(
                        "/rest/v1/vendor_price_cache", params={"city": f"eq.{city}"}
                    )
                ).raise_for_status()
                # A timed-out worker is fenced out even if it returns after the deadline.
                stale = await db.post(
                    "/rest/v1/rpc/checkpoint_negotiation_run",
                    json={
                        "p_negotiation_id": negotiation_id,
                        "p_lease_token": interrupted[0]["lease_token"],
                        "p_step": "retry",
                        "p_data": None,
                    },
                )
                assert stale.raise_for_status().json() is False
            async with httpx.AsyncClient(
                transport=scripted_models(gap, False, observed)
            ) as models:
                assert await process_available_run(db, models)
                assert not await process_available_run(db, models)

            final = (
                (await api.get(url, headers=creator_headers)).raise_for_status().json()
            )
            assert not final["run_retryable"]
            assert not final["run_budget_exhausted"]
            completed_run = (
                (await db.get("/rest/v1/negotiation_runs", params=row))
                .raise_for_status()
                .json()[0]
            )
            assert completed_run["model_attempts"] == (21 if gap else 10)
            spans = exporter.get_finished_spans()
            assert {
                "negotiation.round",
                "agent.call",
                "agent.provider_attempt",
                "content_filter.trigger",
            } <= {span.name for span in spans}
            assert all(not span.events for span in spans)
            serialized_spans = "".join(span.to_json() for span in spans)
            for sensitive in (city, "Private output fixture", "synthetic-test-key"):
                assert sensitive not in serialized_spans
            transitions = (
                (
                    await db.get(
                        "/rest/v1/audit_log",
                        params={**row, "event_type": "eq.state_transition"},
                    )
                )
                .raise_for_status()
                .json()
            )
            assert {entry["payload"]["to"] for entry in transitions} == {
                "BOTH_SIDES_SUBMITTED",
                "VENDOR_GROUNDING",
                "NEGOTIATING",
                final["state"],
            }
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
            if gap:
                assert final["state"] == "FLAGGED_GAP"
                assert final["outcome"]["conflicting_constraints"] == ["guest_count"]
                assert (
                    [item["round_number"] for item in rounds]
                    == observed
                    == [1, 2, 3, 4, 5]
                )
                assert all(
                    not item["side_reactions"]["dulha"]["accepted"] for item in rounds
                )
            else:
                assert final["state"] == "ACCEPTED"
                assert final["outcome"]["total_paise"] == 140_000
                assert [item["round_number"] for item in rounds] == [1, 2]
                assert observed == [1, 2, 2]
            assert (await api.post(f"{url}/start", headers=creator_headers)).json()[
                "run_id"
            ] == run_id
            assert (await api.get(url, headers=outsider_headers)).status_code == 404
            for endpoint in ("events", "outcome"):
                assert (
                    await api.get(f"{url}/{endpoint}", headers=outsider_headers)
                ).status_code == 404
            outcome = (
                (await api.get(f"{url}/outcome", headers=second_headers))
                .raise_for_status()
                .json()
            )
            assert outcome == {"state": final["state"], "outcome": final["outcome"]}
            if not gap:
                exported = (
                    (
                        await api.post(
                            f"{url}/export",
                            headers=second_headers,
                            json=export_confirmation,
                        )
                    )
                    .raise_for_status()
                    .json()
                )
                assert exported["submission"]["side"] == "dulha"
                assert exported["outcome"] == outcome["outcome"]
                assert len(exported["rounds"]) == 2
                assert set(exported["rounds"][0]["side_reactions"]["dulhan"]) == {
                    "accepted",
                    "reason",
                }
                export_audits = (
                    (
                        await db.get(
                            "/rest/v1/audit_log",
                            params={
                                **row,
                                "event_type": "eq.negotiation_export",
                                "order": "created_at.desc",
                            },
                        )
                    )
                    .raise_for_status()
                    .json()
                )
                assert export_audits[0]["payload"] == {
                    "actor_side": "dulha",
                    "authorization": "allowed",
                    "confirmed": True,
                    "result": "prepared",
                }
            stream = (
                await api.get(f"{url}/events", headers=creator_headers)
            ).raise_for_status()
            assert stream.headers["content-type"].startswith("text/event-stream")
            assert "no-store" in stream.headers["cache-control"]
            frames = stream.text.strip().split("\n\n")
            assert sum("event: round" in frame for frame in frames) == len(rounds)
            assert json.loads(frames[-1].split("data: ", 1)[1]) == outcome
            resumed = (
                await api.get(
                    f"{url}/events",
                    headers={**second_headers, "Last-Event-ID": "1"},
                )
            ).raise_for_status()
            assert "id: 1\n" not in resumed.text
            assert "id: 2\nevent: round" in resumed.text
            assert "event: outcome" in resumed.text
            assert (
                await api.post(f"{url}/attempts", headers=outsider_headers)
            ).status_code == 404
            if gap:
                own, other = await asyncio.gather(
                    api.post(f"{url}/attempts", headers=creator_headers),
                    peer_api.post(f"{url}/attempts", headers=second_headers),
                )
                assert sorted([own.status_code, other.status_code]) == [200, 201]
                successor_id = own.json()["negotiation_id"]
                assert other.json()["negotiation_id"] == successor_id
                retry_url = f"{base}/{successor_id}"
                for auth, side in (
                    (creator_headers, "dulhan"),
                    (second_headers, "dulha"),
                ):
                    fresh = (
                        (await api.get(retry_url, headers=auth))
                        .raise_for_status()
                        .json()
                    )
                    assert fresh["previous_attempt_id"] == negotiation_id
                    assert fresh["side"] == side and fresh["state"] == "CREATED"
                    assert fresh["submissions"] == [] and fresh["outcome"] is None
                assert (
                    await api.get(retry_url, headers=outsider_headers)
                ).status_code == 404
                assert (
                    await api.get(f"{retry_url}/outcome", headers=creator_headers)
                ).status_code == 409
            if not gap:
                assert (
                    await api.post(f"{url}/attempts", headers=creator_headers)
                ).status_code == 409
                limited = await asyncio.gather(
                    *[
                        quota_api.post(f"{url}/start", headers=creator_headers)
                        for _ in range(6)
                    ],
                    *[
                        quota_api.put(
                            f"{url}/submission", headers=creator_key, json=PAYLOAD
                        )
                        for _ in range(5)
                    ],
                )
                assert sum(response.status_code == 429 for response in limited) == 1
                assert sum(response.is_success for response in limited) == 10
            if not gap:
                for action in ("export", "delete"):
                    assert (
                        await api.post(
                            f"{url}/{action}",
                            headers=outsider_headers,
                            json={**export_confirmation, "action": action},
                        )
                    ).status_code == 404
                assert (
                    await api.post(
                        f"{url}/delete",
                        headers=second_headers,
                        json={**export_confirmation, "action": "delete"},
                    )
                ).status_code == 204
                for headers in (creator_headers, second_headers):
                    assert (await api.get(url, headers=headers)).status_code == 404
                    assert (
                        await api.post(
                            f"{url}/export", headers=headers, json=export_confirmation
                        )
                    ).status_code == 404
                    assert (
                        await api.get(f"{url}/events", headers=headers)
                    ).status_code == 404
        finally:
            if successor_id:
                (
                    await db.delete(
                        "/rest/v1/negotiations", params={"id": f"eq.{successor_id}"}
                    )
                ).raise_for_status()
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
            for user_id, _ in user_ids:
                (await db.delete(f"/auth/v1/admin/users/{user_id}")).raise_for_status()


@pytest.mark.parametrize(
    ("creator_side", "guest_side"), [("dulhan", "dulha"), ("dulha", "dulhan")]
)
async def test_invites_are_private_single_use_expiring_and_revocable(
    monkeypatch, creator_side, guest_side
):
    monkeypatch.setenv("SUPABASE_URL", AUTH_URL)
    monkeypatch.setenv("NEGOTIATION_INVITE_SECRET", secrets.token_hex(32))
    monkeypatch.setenv("NEGOTIATION_INVITE_TTL_SECONDS", "86400")
    users = []
    targets = []
    base = "/api/v1/negotiations"
    redeem = "/api/v1/invites/redeem"
    async with (
        httpx.AsyncClient(
            base_url=AUTH_URL,
            headers={"apikey": os.environ["SUPABASE_SERVICE_ROLE_KEY"]},
        ) as db,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as api,
    ):
        try:
            for _ in range(3):
                users.append(await account(db))
            (_, owner), (_, recipient), (_, competitor) = users
            invites = []
            for city in ("Mumbai", "Pune", "Delhi"):
                result = (
                    (
                        await api.post(
                            base,
                            headers=headers_for_submission(owner),
                            json={
                                "city": city,
                                "side": creator_side,
                                "host_name": "Asha Rao",
                            },
                        )
                    )
                    .raise_for_status()
                    .json()
                )
                targets.append(result["negotiation"]["id"])
                invites.append({"token": result["invite_token"]})
            first, revoked, expired = targets
            preview = await api.post("/api/v1/invites/preview", json=invites[0])
            assert preview.raise_for_status().json() == {
                "host_name": "Asha Rao",
                "side": guest_side,
            }
            assert preview.headers["cache-control"] == "no-store"
            assert (await api.post(redeem, json=invites[0])).status_code == 401
            assert (
                await api.post(redeem, json=invites[0], headers=owner)
            ).status_code == 404
            assert (
                await api.get(f"{base}/{first}/invite", headers=recipient)
            ).status_code == 404
            creator_invite = (
                await api.get(f"{base}/{first}/invite", headers=owner)
            ).raise_for_status()
            assert creator_invite.json()["token"] == invites[0]["token"]
            assert creator_invite.headers["cache-control"] == "no-store"
            target_row = {"negotiation_id": f"eq.{first}"}
            stored = (
                await db.get("/rest/v1/negotiation_invites", params=target_row)
            ).raise_for_status()
            assert invites[0]["token"] not in stored.text
            assert stored.json()[0]["token_digest"] != invites[0]["token"]

            first_join, competing_join = await asyncio.gather(
                api.post(redeem, json=invites[0], headers=recipient),
                api.post(redeem, json=invites[0], headers=competitor),
            )
            assert sorted([first_join.status_code, competing_join.status_code]) == [
                200,
                404,
            ]
            winner, outsider = (
                (recipient, competitor)
                if first_join.is_success
                else (competitor, recipient)
            )
            assert (await api.post(redeem, json=invites[0], headers=winner)).json() == {
                "negotiation_id": first,
                "side": guest_side,
            }
            assert (
                await api.get(f"{base}/{first}", headers=outsider)
            ).status_code == 404
            guest_detail = (await api.get(f"{base}/{first}", headers=winner)).json()
            assert guest_detail["submissions"] == []
            assert guest_detail["side"] == guest_side
            assert guest_detail["host_name"] == "Asha Rao"
            assert (
                await api.post("/api/v1/invites/preview", json=invites[0])
            ).status_code == 404
            assert (await api.get(f"{base}/{first}", headers=owner)).json()[
                "side"
            ] == creator_side
            assert (
                await api.get(f"{base}/{first}/invite", headers=winner)
            ).status_code == 404
            assert (await api.get(f"{base}/{first}/invite", headers=owner)).json()[
                "status"
            ] == "redeemed"
            assert (
                await api.post(
                    f"{base}/{first}/invite/revoke",
                    headers=owner,
                    json={"confirmed": True},
                )
            ).status_code == 409

            page = (
                (await api.get(base, params={"limit": 1}, headers=owner))
                .raise_for_status()
                .json()
            )
            assert (
                len(page["items"]) == 1
                and page["next_cursor"] == page["items"][0]["id"]
            )
            next_page = (
                (
                    await api.get(
                        base, params={"cursor": page["next_cursor"]}, headers=owner
                    )
                )
                .raise_for_status()
                .json()
            )
            assert len(next_page["items"]) == 2 and next_page["next_cursor"] is None
            assert (await api.get(base, headers=outsider)).json()["items"] == []
            assert [
                row["id"]
                for row in (await api.get(base, headers=winner)).json()["items"]
            ] == [first]

            revoke = f"{base}/{revoked}/invite/revoke"
            assert (
                await api.post(revoke, headers=owner, json={"confirmed": False})
            ).status_code == 422
            assert (
                await api.post(revoke, headers=winner, json={"confirmed": True})
            ).status_code == 404
            for _ in range(2):
                assert (
                    await api.post(revoke, headers=owner, json={"confirmed": True})
                ).status_code == 204
            assert (await api.get(f"{base}/{revoked}/invite", headers=owner)).json()[
                "status"
            ] == "revoked"
            assert (
                await api.post(redeem, json=invites[1], headers=winner)
            ).status_code == 404

            expired_row = {"negotiation_id": f"eq.{expired}"}
            (
                await db.patch(
                    "/rest/v1/negotiation_invites",
                    params=expired_row,
                    json={
                        "created_at": "2000-01-01T00:00:00Z",
                        "expires_at": "2000-01-02T00:00:00Z",
                    },
                )
            ).raise_for_status()
            assert (await api.get(f"{base}/{expired}/invite", headers=owner)).json()[
                "status"
            ] == "expired"
            assert (
                await api.post(redeem, json=invites[2], headers=winner)
            ).status_code == 404
            for target, event in (
                (first, "invite_redeemed"),
                (revoked, "invite_revoked"),
            ):
                rows = (
                    (
                        await db.get(
                            "/rest/v1/audit_log",
                            params={
                                "negotiation_id": f"eq.{target}",
                                "event_type": f"eq.{event}",
                            },
                        )
                    )
                    .raise_for_status()
                    .json()
                )
                assert len(rows) == 1
                assert all(
                    invite["token"] not in json.dumps(rows) for invite in invites
                )
        finally:
            for target in targets:
                (
                    await db.delete(
                        "/rest/v1/negotiations", params={"id": f"eq.{target}"}
                    )
                ).raise_for_status()
            for user_id, _ in users:
                (await db.delete(f"/auth/v1/admin/users/{user_id}")).raise_for_status()
