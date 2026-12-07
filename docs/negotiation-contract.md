# Samjhauta negotiation contract

This contract describes the FastAPI and Supabase negotiation flow. `GET /health` returns `200 {"status":"ok"}`.

## Data model

Use UUIDs for negotiations and user references, `timestamptz` for timestamps, and `bigint` for paise. The API accepts only JSON integers for currency and caps values at the JavaScript safe integer limit so the React client can round-trip them exactly. A negotiation uses one of six states and has two side slots, `dulha` and `dulhan`. Functions are `engagement`, `sangeet`, `wedding`, and `reception`.

| Table | Fields and constraints |
| --- | --- |
| `negotiations` | `id`, `created_by` referencing `auth.users`, normalized `city`, `state`, optional unique `previous_attempt_id` referencing a terminal negotiation, `outcome` as validated JSON for terminal states, and timestamps. |
| `negotiation_members` | `negotiation_id`, `side`, `user_id` referencing `auth.users`, `joined_at`. Primary key on negotiation and side, unique on negotiation and user. Index by user and negotiation for dashboard reads. |
| `negotiation_invites` | `negotiation_id`, unique digest of a cryptographically random token, `created_at`, `expires_at`, and `redeemed_at`. Token and redemption checks are server-only. Allow at most one outstanding invite per negotiation. |
| `side_submissions` | `negotiation_id`, `side`, `budget_paise`, `functions`, `required_functions`, `guest_count`, `minimum_guest_count`, `venue_preference`, optional `flexibility_notes`, and `submitted_at`. Primary key and foreign key to the corresponding member slot. Counts and budget must be positive, minimum guests cannot exceed the requested count, and required functions must be a subset of selected functions. |
| `submission_replays` | Server-only original response and request hash for each caller's submission idempotency key. Deleted with its negotiation. |
| `negotiation_runs` | One server-only claim per negotiation, with a renewable lease, retry schedule, and persisted grounding snapshot. |
| `negotiation_rounds` | `negotiation_id`, positive `round_number`, validated proposal and side reactions as JSON, `mediator_note`, and `created_at`. Primary key on negotiation and round number. |
| `vendor_price_cache` | `city`, `function`, `venue_type`, source URL, `price_low_paise`, `price_high_paise`, `cost_basis`, `fetched_at`, and `expires_at`. Key on city, function, venue type, and source. Require ordered nonnegative bounds and expiry after fetch. |
| `vendor_price_refresh` | Server-only schedule and suspension state per source. |
| `audit_log` | `id`, `negotiation_id`, `event_type`, redacted `payload`, and `created_at`. Index on negotiation and timestamp. Reserve access for internal operations. |

An invite becomes membership only when a different signed-in user redeems a live token. Lock the invite and negotiation during redemption and write the membership and redemption in one transaction. Store only a token digest. Keep any browser invite token out of query strings and send it in the join request body.

Use verified Supabase Auth user IDs for membership and enable RLS wherever table access is granted. Until the session enters `VENDOR_GROUNDING`, members can read only their own submission. That transition freezes both submissions and makes them visible to both members. Rounds and outcomes are readable by members. Invite digests, audit records, and vendor cache writes are internal. Keep state transitions, membership changes, and outcome writes behind server operations. [Supabase row-level security](https://supabase.com/docs/guides/database/postgres/row-level-security)

## State transitions

`CREATED → BOTH_SIDES_SUBMITTED → VENDOR_GROUNDING → NEGOTIATING → ACCEPTED | FLAGGED_GAP`

The second submission locks the negotiation row, advances through `BOTH_SIDES_SUBMITTED` and `VENDOR_GROUNDING`, and creates the run in one transaction. Each transition is recorded in the audit log. The worker claims work only after commit. A worker that restarts resumes from persisted grounding and the last completed round after its lease expires. An expired lease cannot write checkpoints. Commit the terminal round and outcome together.

Provider and cache failures can be retried. The worker pauses after three consecutive failed attempts at a step. Both members can see `run_retryable` on the negotiation detail and can resume a paused run with `POST /start`, which keeps the same run ID.

Each negotiation has a budget of 64 outbound model requests. The worker reserves a slot before each request, including provider fallbacks, validation retries, and interrupted requests. The budget survives worker restarts and manual resumes. If a request would exceed the cap, the worker stops and sets `run_budget_exhausted` on the member-only detail. The existing round history stays available.

Before round one, the worker snapshots cached ranges in the negotiation city. A proposal that switches venue types uses the new type's ranges from the same snapshot. For a plan with `cost_basis: "venue_rental"`, allocations, contributions, and `total_paise` cover hall rent. Plans saved before cost basis was introduced use the prior function estimate convention.

If the cache lacks prices for the requested functions, the priced run ends before round one. The shared view can still derive a provisional proposal from the two visible submissions, including the guest-range overlap, function choices, and combined contribution ceiling. Any published per-plate reference covers one meal at the suggested guest count. Both families can revise their submissions through a linked fresh attempt.

Each round uses a CrewAI Flow to generate a proposal, collect both side agents' reactions, and finalize the result. The worker owns retries and stores completed rounds in Supabase. CrewAI telemetry and tracing are disabled.

For v1, the city is agreed at session creation and stays fixed for that attempt. Each side provides a maximum contribution, a guest range, and required functions. Venue preference and flexibility notes can guide selection within those bounds. An accepted plan needs both side agents to accept the same proposal. The backend verifies both sides' hard limits and the cached price range for each function at the proposed venue type. The fifth committed round ends with a gap report if no valid plan is accepted.

## Agent boundary

The Python agent contracts validate each side's reaction, vendor estimates, mediator proposals and notes, and gap reports. Output budgets and allocations are JSON integers in paise. Plan allocations and side contributions must each add up to the stated total. Checking a plan against both families' hard limits and committing a terminal outcome are responsibilities of the negotiation runner.

The router takes a shared async HTTP client. Create one router per negotiation run so the same circuit state applies across its calls. It tries configured providers in order, with a five-second deadline per attempt and a 2,048-token output cap. After two consecutive request failures at one provider, the router skips it for the rest of the run. An invalid model result gets one validation retry. Provider exhaustion and repeated invalid output are retryable round errors.

Provider credentials are optional backend environment settings. The current defaults are GPT-OSS 20B on Groq, Gemini 3.1 Flash-Lite, OpenRouter Free Models Router, and NVIDIA Nemotron 3.5 Lightning. [Groq model](https://console.groq.com/docs/model/openai/gpt-oss-20b) · [Gemini pricing and model ID](https://ai.google.dev/gemini-api/docs/pricing?hl=en) · [OpenRouter Free Models Router](https://openrouter.ai/openrouter/free) · [NVIDIA free endpoint](https://build.nvidia.com/nvidia/nemotron-3.5-lightning-30b-a3b/build)

Use synthetic prompts when verifying these routes. Before sending family submissions to providers, review data use and retention for the configured accounts and routes. Google's Gemini pricing page lists free-tier prompts as eligible for product improvement. [Gemini pricing and data use](https://ai.google.dev/gemini-api/docs/pricing?hl=en)

## HTTP API sketch

All `/api/v1` routes use the signed-in user's Supabase access token as a bearer token. Use UUIDs in resource paths. Request bodies reject unknown fields. Validate and limit text fields server-side and run the scope guard before using them in agent calls. Return stable error codes without echoing private input.

| Method and path | Behavior |
| --- | --- |
| `POST /api/v1/negotiations` | Accept `city`, `side`, and an optional `host_name` for older clients. The web form requires the host name. Create the negotiation, creator membership, and invite atomically. Return `201` with the negotiation and invite token. |
| `POST /api/v1/invites/preview` | Accept `token`. For a live, unused invitation, return only the host display name and the side assigned to the recipient. The caller can preview before signing in. |
| `POST /api/v1/invites/redeem` | Accept `token`, join the vacant side, and return `200` with the negotiation ID and assigned side. The successful caller can safely retry. |
| `GET /api/v1/negotiations` | List member-visible negotiations with side and state. Accept a UUID `cursor` and a `limit` from 1 to 50. Return `items` and `next_cursor`. |
| `GET /api/v1/negotiations/{id}/invite` | Return the creator's invite status and expiry. Include the token only while the invite is active. |
| `POST /api/v1/negotiations/{id}/invite/revoke` | Require the creator and `{"confirmed": true}` to revoke the unused invitation. Return `204` on success or replay. |
| `GET /api/v1/negotiations/{id}` | Return state, retry status, the caller's side, and submissions permitted by the current state. Include the terminal outcome when present. |
| `PUT /api/v1/negotiations/{id}/submission` | Require a UUID `Idempotency-Key`. Write or replace the caller's submission, inferring side from membership. Return `200` with the original saved submission on replay. Edits stop at `VENDOR_GROUNDING`. |
| `POST /api/v1/negotiations/{id}/start` | Return `202` with the existing run ID and current state, or `409` before both sides submit. Once both submissions exist, start and retry use the same durable claim. |
| `GET /api/v1/negotiations/{id}/events` | Stream authenticated SSE events for state, committed rounds, and terminal outcomes. Use authenticated fetch in the client. Replay persisted rounds on connection and use the last event ID to catch up after disconnects. |
| `GET /api/v1/negotiations/{id}/outcome` | Return a member-only outcome for the read-only sharing view. Accepted plans include allocation by function, contributions per side, guest count, and venue. Gap reports identify the conflicting constraints. |
| `POST /api/v1/negotiations/{id}/attempts` | Create one fresh negotiation after a flagged gap, keeping both memberships and the city. Return `201` for creation or `200` with the existing successor. The initiating account’s regular creation quota applies. |

Use `401` for invalid authentication, `404` for unavailable resources or invalid invite tokens, `409` for conflicting state, `422` for invalid input, and `429` for rate-limited operations. Test that unauthorized callers receive the same response for existing and absent negotiation IDs.

An account can create five negotiations per rolling 24 hours. Creation replays use the original slot. Verified requests to start or submit share ten requests per IP per rolling hour, including replays and state conflicts. The API uses the ASGI client address. When deploying behind a proxy, configure Uvicorn to accept forwarded client addresses only from the trusted ingress and verify this with requests from separate clients.

The versioned scope and abuse filters check submitted free text and model inputs and outputs. Rejections return a generic rephrasing or retry response. Audit records contain the filter name, version, boundary, and negotiation ID when one exists. Application OpenTelemetry spans go to console with round number, agent, provider, duration, and reported token count when available.

The browser carries the invite in `/join#token=…` and keeps it in tab storage during authentication. The API receives the token in the join request body and derives the digest before calling the database. Keep the server invite secret stable for the lifetime of issued links. Revocation and redemption lock the negotiation before changing the invite. Both actions emit metadata-only audit records.

## Export and deletion

Both actions require a verified member and a JSON body with `action`, `negotiation_id` matching the URL, and `confirmed: true`. The browser shows the target and scope before it sends the confirmation.

| Request | Successful result |
| --- | --- |
| `POST /api/v1/negotiations/{id}/export` | A private, noncacheable wedding PDF attachment with `Accept: application/pdf`. The file contains the caller's own submission, visible rounds, and the terminal outcome when available. Round reactions contain decisions and reasons. Existing API clients receive JSON by default. |
| `POST /api/v1/negotiations/{id}/delete` | HTTP 204. Access ends for both sides, unused invites are revoked, and the worker lease is cleared in one transaction. |

Both endpoints return HTTP 404 for unavailable negotiations. Export uses the caller's row-level access and checks live membership again under the negotiation lock before sending the file. Successful actions record the actor's side, authorization, confirmation, and result without copying negotiation content into the audit log. Supabase Cron purges negotiations and their dependent records after 30 days. Linked attempts are independent negotiations.

The event stream sends a `state` snapshot on connection and whenever progress changes. Each committed `round` has its round number as the event ID. The browser reconnects with `Last-Event-ID` to receive later rounds. A terminal `outcome` follows the remaining rounds and closes the stream. The server reads status and rounds together under caller-scoped RLS every two seconds and sends a heartbeat during idle periods. Keep response buffering disabled for the event route.

A fresh attempt starts without confirmed submissions and leaves the previous transcript and outcome available to both members. Each family can review or edit its own previous answers before saving them to the fresh attempt. Its details follow the same privacy transition as any other negotiation.
