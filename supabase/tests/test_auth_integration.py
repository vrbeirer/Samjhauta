import asyncio
import os
import re
import secrets
import time
from uuid import uuid4

import httpx
import pytest

from backend.main import app

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_SUPABASE_INTEGRATION") != "1",
    reason="requires the local Supabase and Mailpit stack",
)
AUTH_URL = f"http://127.0.0.1:{int(os.getenv('SAMJHAUTA_TEST_API_PORT', '54321'))}"
MAILPIT_URL = f"http://127.0.0.1:{int(os.getenv('SAMJHAUTA_TEST_MAIL_PORT', '54324'))}"


def email_code(mailpit, email, subject):
    seen_subjects = set()
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        result = mailpit.get("/api/v1/messages")
        result.raise_for_status()
        for message in result.json()["messages"]:
            if not any(recipient["Address"] == email for recipient in message["To"]):
                continue
            seen_subjects.add(message["Subject"])
            if message["Subject"] == subject:
                body = mailpit.get(f"/api/v1/message/{message['ID']}")
                body.raise_for_status()
                match = re.search(r"<strong>(\d{6})</strong>", body.json()["HTML"])
                assert match, "expected a six-digit code"
                return match[1]
        time.sleep(0.25)
    pytest.fail(f"Expected Mailpit subject {subject!r}, got {sorted(seen_subjects)!r}")


def test_signup_verification_recovery_and_member_access(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", AUTH_URL)
    monkeypatch.setenv("NEGOTIATION_INVITE_SECRET", secrets.token_hex(32))
    assert os.environ["SUPABASE_SERVICE_ROLE_KEY"].startswith(("sb_secret_", "ey"))
    unique_user = uuid4().hex
    email = f"day-two-{unique_user}@example.com"
    password = secrets.token_urlsafe(24)
    replacement = secrets.token_urlsafe(24)
    with (
        httpx.Client(
            base_url=f"{AUTH_URL}/auth/v1",
            headers={"apikey": os.environ["SUPABASE_PUBLISHABLE_KEY"]},
        ) as auth,
        httpx.Client(base_url=MAILPIT_URL) as mailpit,
    ):
        blocked = auth.post(
            "/signup",
            json={"email": f"{unique_user}@sub.mailinator.com", "password": password},
        )
        assert blocked.status_code == 422
        assert "Use a permanent email address" in blocked.text

        signup = auth.post("/signup", json={"email": email, "password": password})
        signup.raise_for_status()
        assert not signup.json().get("access_token")
        login = auth.post(
            "/token?grant_type=password", json={"email": email, "password": password}
        )
        assert login.status_code == 400
        assert login.json()["error_code"] == "email_not_confirmed"

        code = email_code(mailpit, email, "Verify your Samjhauta email address")
        verified = auth.post(
            "/verify", json={"email": email, "token": code, "type": "email"}
        )
        verified.raise_for_status()
        login = auth.post(
            "/token?grant_type=password", json={"email": email, "password": password}
        )
        login.raise_for_status()
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        async def create_and_read():
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://testserver",
            ) as client:
                create_headers = {**headers, "Idempotency-Key": str(uuid4())}
                body = {"city": "पुणे", "side": "dulhan"}
                created = await client.post(
                    "/api/v1/negotiations", json=body, headers=create_headers
                )
                assert created.status_code == 201, created.text
                assert created.json()["invite_token"]
                replay = await client.post(
                    "/api/v1/negotiations", json=body, headers=create_headers
                )
                assert replay.status_code == 200
                assert replay.json() == created.json()
                negotiation_id = created.json()["negotiation"]["id"]
                detail = await client.get(
                    f"/api/v1/negotiations/{negotiation_id}", headers=headers
                )
                assert detail.status_code == 200, detail.text
                assert detail.json()["city"] == "पुणे"

        asyncio.run(create_and_read())

        recover = auth.post("/recover", json={"email": email})
        recover.raise_for_status()
        code = email_code(mailpit, email, "Reset your Samjhauta password")
        recovered = auth.post(
            "/verify", json={"email": email, "token": code, "type": "recovery"}
        )
        recovered.raise_for_status()
        reset = auth.put(
            "/user",
            headers={"Authorization": f"Bearer {recovered.json()['access_token']}"},
            json={"password": replacement},
        )
        reset.raise_for_status()
        assert (
            auth.post(
                "/token?grant_type=password",
                json={"email": email, "password": password},
            ).status_code
            == 400
        )
        auth.post(
            "/token?grant_type=password", json={"email": email, "password": replacement}
        ).raise_for_status()
