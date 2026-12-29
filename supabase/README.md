# Samjhauta database

The migration creates negotiation data, membership, invite digests, and the signup blocklist. The API reads negotiations and visible submissions with the caller's access token so Postgres applies row-level security. A server-only database function creates the negotiation, creator membership, and invite in one transaction. See the [negotiation contract](../docs/negotiation-contract.md).

## Local development

1. Start Docker and run `npx supabase@3.4.0 start` from the repository root. Mailpit captures local auth messages at `http://127.0.0.1:54324`.
2. Set `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, and the server-only `SUPABASE_SERVICE_ROLE_KEY` from `npx supabase@3.4.0 status`. Use a Supabase secret key for the last setting. Set `NEGOTIATION_INVITE_SECRET` to a stable, randomly generated secret of at least 32 bytes. Keep it server-side and consistent across instances. The optional `NEGOTIATION_INVITE_TTL_SECONDS` defaults to 604800 (7 days).
3. Run `python -m uvicorn backend.main:app --reload`. To create a negotiation, send `POST /api/v1/negotiations` with a user bearer token, a UUID in `Idempotency-Key`, and a body containing `city` and `side`. Retry with the same key. A successful creation returns the negotiation and its live invite token. Read the result as a member at `GET /api/v1/negotiations/{id}`.
4. Run `npx supabase@3.4.0 test db` for the access-policy tests. With the local keys exported, set `RUN_SUPABASE_INTEGRATION=1` and run `python -m pytest supabase/tests/test_auth_integration.py` to check signup, verification, password reset, and access through FastAPI. The integration test uses only the local stack and creates a disposable test account.

Apply pending migrations locally with `npx supabase@3.4.0 migration up`. Run `python -m pytest supabase/tests/test_negotiation_flow.py` with the same local test settings to exercise both outcomes using scripted model responses and temporary vendor-cache fixtures. The tests cover second-submission races, submission privacy, worker recovery, and the five-round cap.

Run `python -m pytest -v supabase/tests/outcome_eval.py` with the same local Supabase keys on a dedicated test stack. The eval creates synthetic families through the API, grounds prices from fixtures, runs the negotiation worker, and checks the saved results visible to both members. It uses scripted provider responses and has its own CI job. Keep the regular worker stopped so it cannot claim the eval runs.

For local testing with synthetic data and configured provider keys, `python -m backend.worker` runs the database-backed worker separately from Uvicorn. It reads the existing vendor cache. A second authenticated member and usable price records must exist for the run to proceed. Use the scripted integration tests for verification without provider credentials.

## Negotiation retention

The Day 11 migration schedules `samjhauta-purge-negotiations` with Supabase Cron at minute 17 of every hour. It permanently removes up to 1,000 negotiations per run after 30 full days of soft deletion. Foreign keys remove associated negotiation data. Check the named job and its run history in Supabase Cron after applying the migration to a hosted project.

## Vendor price refresh

With the local Supabase URL and backend secret key configured, run `python -m backend.vendor_refresh` from the repository root. The Mumbai pilot takes the lowest and highest standard full-day rents from Panjiwadi's published banquet packages. The same rental range applies to the four supported functions. It covers hall rent before GST and excludes catering, décor, deposits, availability, and other charges. [Panjiwadi tariffs](https://www.panjiwadi.com/tariff-packages.html) · [Panjiwadi's supported events](https://www.panjiwadi.com/about-panjiwadi.html) · [Panjiwadi robots.txt](https://www.panjiwadi.com/robots.txt)

The free API checks for due refreshes at startup and hourly while awake. A successful refresh makes the next fetch due in seven days. The database admits one job per source at a time. A network or parsing failure retains the previous cache rows and backs off for one to 24 hours, or longer if the source requests it. A robots denial, access block, or redirect suspends the source. After reviewing the source and confirming its rules and terms allow the job, remove its row from `public.vendor_price_refresh` to make the next attempt eligible. Keep the corresponding rows in `public.vendor_price_cache`.

The Kolhapur lookup can refresh an empty cache directly from a public venue listing. It requires a separate hall rent, coverage for all four functions, and a compatible shared guest count within the listing's supported seated range of 160–400. It uses the listed rent for each planned booking as an estimate. Actual dates, taxes, and catering are separate. [Kolhapur venue listing](https://kolhapur.wedding.net/venues/456707/)

Use `python -m backend.vendor_mcp` for an internal stdio MCP server with the same backend settings. Its read-only `lookup_vendor_prices` tool accepts `{"lookup":{"city":"Mumbai","functions":["wedding"],"venue_type":"Banquet hall"}}`. It returns coverage status, integer paise bands, source URLs, fetch times, and expiry dates. The tool and worker read the same cache. The worker saves the initial estimates on the run and uses the proposed venue's estimates from that snapshot in each round. A successful refresh never changes an in-progress run's quotes.

## Auth setup

- Supabase Auth issues and verifies signup and recovery codes. Clients call `signUp`, then `verifyOtp` with type `email`, and use `signInWithPassword` for later sign-ins. For recovery, call `resetPasswordForEmail`, verify the code with type `recovery`, and call `updateUser` with the new password. [Supabase password auth](https://supabase.com/docs/guides/auth/passwords) · [Supabase OTP verification](https://supabase.com/docs/reference/javascript/auth-verifyotp)
- For Google, enable the Google provider with a client ID and secret and register the Supabase callback URL with Google. Set the site URL and exact client callback in the Auth redirect allowlist. Clients initiate OAuth with `signInWithOAuth({ provider: 'google' })` and use the resulting Supabase access token. For local Google testing, set the two Google environment variables referenced by `config.jsonc`, enable the local Google provider, and register `http://127.0.0.1:54321/auth/v1/callback` for the local OAuth client. [Supabase Google setup](https://supabase.com/docs/guides/auth/social-sign-in/auth-google)
- In hosted Auth, enable email confirmations and configure Brevo as the custom SMTP provider with a verified sender. Copy the HTML in `templates/confirmation.html` and `templates/recovery.html` into the Confirm signup and Reset password templates. Supabase's SMTP configuration is the delivery interface, so credentials and provider changes belong there. Set OTP expiry to 600 seconds and password length to at least eight characters. [Supabase custom SMTP](https://supabase.com/docs/guides/auth/auth-smtp)
- In hosted Auth Hooks, enable **Before User Created** with the Postgres function `private.reject_disposable_email`. Keep anonymous sign-ins disabled. Maintain `private.disposable_email_domains` with reviewed migrations as domains change. The local config already enables the hook and verification templates. [Supabase signup hook](https://supabase.com/docs/guides/auth/auth-hooks/before-user-created-hook)

---

[Pranav Patil’s portfolio](https://pranav4.me/)
