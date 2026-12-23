# Samjhauta negotiation contract

This contract describes the FastAPI and Supabase negotiation flow. `GET /health` returns `200 {"status":"ok"}`.

## Collaborative wedding proposals (version 3)

New attempts keep a starting city and accept separate city, venue, guest limits, requested and required functions, and contribution limits from each household. The initial submissions stay private under the existing member access rules until both submit. Each family can also enter venue rent per function, catering per guest per meal, and separate full-plan amounts for taxes, décor, photography, and transport.

The worker uses the two families’ current terms and stored tariffs to produce a proposal and each family agent’s assessment. It keeps required functions and requires both guest ranges, known seating limits, and both contribution caps to fit before offering confirmation. City and venue are preferences each family decides on. The mediator proposes proportional shares using integer paise. A counterproposal can change the city, venue, guests, optional functions, scope, or price assumptions. Prior proposals and responses stay in the record.

The result shows the six cost categories and the balance after all of them. A published tariff, family entry, or estimated allowance is labeled per line. For incomplete costs the current editable planning assumptions are ₹2,50,000 per unpriced venue booking, ₹1,000 per guest meal per function, ₹50,000 per function for décor, ₹75,000 for photography, ₹30,000 for transport, and an 18% reserve for taxes when a family has not provided a figure. These amounts are planning assumptions for comparison. Vendors determine their actual taxes, availability and charges.

- `GET /api/v1/negotiations/{id}/snapshot` includes ordered `wedding_rounds` with the proposals, changes, family assessments and saved responses. `decision_version` on the detail identifies collaborative attempts. The UI refreshes the member-authorized snapshot while awaiting responses and proposals.
- `POST /api/v1/negotiations/{id}/proposal-response` takes `round_number`, `action` of `confirm` or `revise`, and an optional `revision` in the submission format. Confirmation requires `acknowledge_costs: true`. The server atomically records one response per member per proposal. A duplicate response replays. A stale round or an attempt to edit an already saved response returns 409.
- Two confirmations on the same affordable proposal lock the result and enable the plan-summary PDF. If either family requests changes, both families respond before another proposal is generated. At four rounds, any remaining disagreement closes the attempt without an agreement.
- Version 3 accepted responses expose the complete `wedding_plan`. Older clients retain the legacy outcome shape for compatibility. Version 1 and 2 attempts retain their previous documents and history. A historical venue estimate is labeled separately from a confirmed full plan.

## Production decisions

The second submission freezes both inputs and enqueues one durable run. The worker reads current stored offers and checks both guest ranges, required functions and contribution caps against an equal split. New results use zero model calls. They do not create rounds. Older completed records and persisted rounds remain readable.

- `GET /api/v1/negotiations/{id}` includes the execution status and whether the other side submitted. The other side’s submission stays private until both are frozen.
- `GET /api/v1/negotiations/{id}/snapshot` returns progress, rounds, and outcome for a member. SSE uses the same status. The values are `waiting`, `queued`, `running`, `stuck`, and `done`. A deterministic run allows three automatic claims and one member-initiated resume with at most three more claims. The five-per-account creation and ten-per-IP submission and start limits continue to apply.
- `GET /api/v1/negotiations/{id}/outcome` adds `result_facts` with `fit`, `conflict`, or `unpriced`, both guest bounds, required functions, coverage, and selected quote evidence. The outer state is compatible with existing `ACCEPTED` and `FLAGGED_GAP` clients. A fit describes the submitted limits.
- `POST /api/v1/negotiations/{id}/feedback` records one member rating after a result, with a boolean `helpful` and optional single-line `comment` up to 240 characters. Feedback is excluded from shared results and result downloads.
- `POST /api/v1/negotiations/{id}/export?view=summary` keeps the existing export confirmation and requires `Accept: application/pdf`. It returns only a verified-fit plan with published price references. The summary excludes names, private notes, contribution caps and transcript history. The full member export remains available.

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

Each round supports up to 12 outbound requests across all configured providers. The queue records the lifetime count for diagnostics and preserves completed rounds and the price snapshot across restarts. When every provider is unavailable or the round reaches its infrastructure cap, a member can resume the same round. The round counter advances only after saving a proposal.

Before round one, the worker snapshots cached ranges in the negotiation city. A proposal that switches venue types uses the new type's ranges from the same snapshot. For a plan with `cost_basis: "venue_rental"`, allocations, contributions, and `total_paise` cover hall rent. Plans saved before cost basis was introduced use the prior function estimate convention.

If the cache lacks prices for the requested functions, the priced run ends before round one. The shared view can still derive a provisional proposal from the two visible submissions, including the guest-range overlap, function choices, and combined contribution ceiling. Any published per-plate reference covers one meal at the suggested guest count. Both families can revise their submissions through a linked fresh attempt.

Each round uses a CrewAI Flow to generate a proposal, collect both side agents' reactions, and finalize the result. The worker owns retries and stores completed rounds in Supabase. CrewAI telemetry and tracing are disabled.

The city stays fixed for each attempt. Each side submits a maximum contribution across all functions, a guest range, and required functions. The backend checks the total against the sum of both contributions and each family’s share against its own cap. It splits shared costs evenly and validates prices at the proposed venue type. The CrewAI flow ends early when a plan fits both submissions, or reports the remaining constraints after four rounds. Existing attempts that saved their fourth round under the previous policy can keep their fifth round.

## Agent boundary

The Python agent contracts validate each side's reaction, vendor estimates, mediator proposals and notes, and gap reports. Output budgets and allocations are JSON integers in paise. Plan allocations and side contributions must each add up to the stated total. Checking a plan against both families' hard limits and committing a terminal outcome are responsibilities of the negotiation runner.

The router tries Groq, Gemini, OpenRouter Free, and NVIDIA in order when credentials are present. Each provider has a five-second deadline and a 2,048-token output cap per attempt. A timeout, rate limit, upstream failure, or invalid result gets up to two retries with exponential backoff before the next provider. Structured attempt logs record provider, model, latency, and outcome. They omit prompts, responses, and credentials.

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
| `POST /api/v1/negotiations/{id}/export` | A private, noncacheable wedding PDF attachment with `Accept: application/pdf`. The full PDF includes the caller’s submission and notes. Collaborative PDFs show the downloader’s side and name, the inviter’s side and name for invitees, completed proposals in chronological order, each response and the latest decision. The accepted-plan summary omits the submission and notes. Existing API clients receive JSON by default. |
| `POST /api/v1/negotiations/{id}/delete` | HTTP 204. Access ends for both sides, unused invites are revoked, and the worker lease is cleared in one transaction. |

Both endpoints return HTTP 404 for unavailable negotiations. Export uses the caller's row-level access and checks live membership again under the negotiation lock before sending the file. Successful actions record the actor's side, authorization, confirmation, and result without copying negotiation content into the audit log. Supabase Cron purges negotiations and their dependent records after 30 days. Linked attempts are independent negotiations.

The event stream sends a `state` snapshot on connection and whenever progress changes. Each committed `round` has its round number as the event ID. The browser reconnects with `Last-Event-ID` to receive later rounds. A terminal `outcome` follows the remaining rounds and closes the stream. The server reads status and rounds together under caller-scoped RLS every two seconds and sends a heartbeat during idle periods. Keep response buffering disabled for the event route.

A fresh attempt starts without confirmed submissions and leaves the previous transcript and outcome available to both members. Each family can review or edit its own previous answers before saving them to the fresh attempt. Its details follow the same privacy transition as any other negotiation.
