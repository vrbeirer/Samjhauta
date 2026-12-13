import os
import secrets
from uuid import uuid4

import httpx

from backend.main import app
from backend.worker import process_available_run
from supabase.tests.test_negotiation_flow import (
    AUTH_URL,
    PAYLOAD,
    account,
    headers_for_submission,
    pytestmark,
)

__all__ = ["pytestmark"]


async def test_four_round_limit_and_immutable_family_confirmations(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", AUTH_URL)
    monkeypatch.setenv("NEGOTIATION_INVITE_SECRET", secrets.token_hex(32))
    users = []
    negotiation_id = None

    def reject_model_calls(request):
        raise AssertionError(f"Unexpected model call to {request.url.host}")

    async with (
        httpx.AsyncClient(
            base_url=AUTH_URL,
            headers={"apikey": os.environ["SUPABASE_SERVICE_ROLE_KEY"]},
        ) as db,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(
                app=app,
                client=(
                    f"198.20.{secrets.randbelow(256)}.{secrets.randbelow(256)}",
                    1234,
                ),
            ),
            base_url="http://testserver",
        ) as api,
        httpx.AsyncClient(transport=httpx.MockTransport(reject_model_calls)) as models,
    ):
        try:
            for _ in range(3):
                users.append(await account(db))
            creator, guest, outsider = [headers for _, headers in users]
            created = (
                (
                    await api.post(
                        "/api/v1/negotiations",
                        headers=headers_for_submission(creator),
                        json={"city": "Wedding test", "side": "dulhan"},
                    )
                )
                .raise_for_status()
                .json()
            )
            negotiation_id = created["negotiation"]["id"]
            base = f"/api/v1/negotiations/{negotiation_id}"
            (
                await api.post(
                    "/api/v1/invites/redeem",
                    headers=guest,
                    json={"token": created["invite_token"]},
                )
            ).raise_for_status()
            one = {
                **PAYLOAD,
                "budget_paise": 50_000_000,
                "minimum_guest_count": 80,
                "guest_count": 120,
                "venue_preference": "Garden",
                "wedding_preferences": {
                    "city": "Bengaluru",
                    "venue_per_event_paise": 4_000_000,
                },
            }
            two = {
                **PAYLOAD,
                "budget_paise": 70_000_000,
                "minimum_guest_count": 105,
                "guest_count": 145,
                "functions": ["reception"],
                "required_functions": ["reception"],
                "venue_preference": "Ballroom",
                "wedding_preferences": {
                    "city": "Mumbai",
                    "venue_per_event_paise": 5_000_000,
                },
            }
            saved = (
                (
                    await api.put(
                        base + "/submission",
                        headers=headers_for_submission(creator),
                        json=one,
                    )
                )
                .raise_for_status()
                .json()
            )
            assert saved["wedding_preferences"]["city"] == "Bengaluru"
            private = (await api.get(base, headers=guest)).raise_for_status().json()
            assert private["submissions"] == []
            (
                await api.put(
                    base + "/submission",
                    headers=headers_for_submission(guest),
                    json=two,
                )
            ).raise_for_status()
            assert (
                await api.get(base + "/snapshot", headers=outsider)
            ).status_code == 404

            for number in range(1, 5):
                assert await process_available_run(db, models)
                snapshot = (
                    (await api.get(base + "/snapshot", headers=guest))
                    .raise_for_status()
                    .json()
                )
                assert len(snapshot["wedding_rounds"]) == number
                assert snapshot["outcome"] is None
                current = snapshot["wedding_rounds"][-1]
                assert current["responses"] == {}
                assert current["proposal"]["can_confirm"]
                path = base + "/proposal-response"
                confirm = {
                    "round_number": number,
                    "action": "confirm",
                    "acknowledge_costs": True,
                }
                revise = {"round_number": number, "action": "revise"}
                assert (
                    await api.post(path, headers=outsider, json=confirm)
                ).status_code == 404
                assert (
                    await api.post(
                        path,
                        headers=guest,
                        json={**confirm, "acknowledge_costs": False},
                    )
                ).status_code == 422
                if number > 1:
                    assert (
                        await api.post(
                            path,
                            headers=guest,
                            json={**confirm, "round_number": number - 1},
                        )
                    ).status_code == 409
                assert (
                    await api.post(path, headers=guest, json=confirm)
                ).status_code == 204
                assert (
                    await api.post(path, headers=guest, json=confirm)
                ).status_code == 204
                assert (
                    await api.post(path, headers=guest, json=revise)
                ).status_code == 409
                assert (
                    await api.get(base + "/outcome", headers=guest)
                ).status_code == 409
                assert (
                    await api.post(path, headers=creator, json=revise)
                ).status_code == 204

            assert not await process_available_run(db, models)
            final = (
                (await api.get(base + "/snapshot", headers=creator))
                .raise_for_status()
                .json()
            )
            assert final["outcome"]["state"] == "FLAGGED_GAP"
            assert len(final["wedding_rounds"]) == 4
            assert (
                await api.post(base + "/attempts", headers=creator)
            ).status_code == 201
        finally:
            if negotiation_id:
                params = {"previous_attempt_id": f"eq.{negotiation_id}"}
                (
                    await db.delete("/rest/v1/negotiations", params=params)
                ).raise_for_status()
                (
                    await db.delete(
                        "/rest/v1/negotiations", params={"id": f"eq.{negotiation_id}"}
                    )
                ).raise_for_status()
            for user_id, _ in users:
                (await db.delete(f"/auth/v1/admin/users/{user_id}")).raise_for_status()
