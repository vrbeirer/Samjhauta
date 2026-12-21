# Samjhauta deployment

Deploy from the protected `main` branch after GitHub Actions passes. Keep preview generation disabled on Vercel and Render. Production browser settings belong in the Vercel production environment, and backend credentials belong in Render. Keep secrets out of build output, browser bundles, and this repository.

## Supabase

Apply the SQL migrations to the Samjhauta project. Configure the site URL and exact `/auth/callback` redirect for the production frontend. Enable the disposable signup hook, confirm and recovery templates, Google OAuth, and Brevo SMTP using the [database setup guide](../supabase/README.md). In Supabase Cron, verify a successful run of `samjhauta-purge-negotiations` after deployment.

Apply `20261220120000_family_room.sql` and `20261221160000_voting_guests.sql` before releasing the collaborative room. The browser calls `family_room` and `family_ballot` with the signed-in user's Supabase session. Keep poll tables in the private schema. Verify a relative can open `/vote#poll=…` after signing in, replace their own vote, and lose access after the inviting side responds. For new polls, add each relative by name and verified email and share the link yourself. Only listed accounts can vote. The inviter sees each person’s status and the aggregate results. Earlier unlisted polls remain accessible by link until restricted, closed or expired. The link expires in 24 hours or when the inviting side responds. Revoking it clears all its votes. The private tables follow the plan's deletion lifecycle.

Room presence indicates a visit within the last 22 seconds. The visible room refreshes presence and advisory counts every eight seconds. Round decisions still use the existing negotiation API. A poll never authorizes plan access or changes the outcome.


## Render

The [Blueprint](../render.yaml) creates one free web service. With `SAMJHAUTA_RUN_JOBS=1`, the API also processes the database queue and checks for due venue refreshes on startup and hourly while awake. Render can spin down after inactivity. Queued runs and retry checkpoints survive in Supabase and resume when the app wakes. The purge job runs separately in Supabase. [Render free instances](https://render.com/docs/free)

Build and check the image locally before deploying it. Use a free local port and point the host-side check at that port.

```sh
docker build --platform linux/amd64 -t samjhauta:release .
docker run --rm -p 127.0.0.1:18000:8000 samjhauta:release
curl --fail http://127.0.0.1:18000/health
```

Use `/health` for the Render HTTP probe. Set `FRONTEND_ORIGIN` to the canonical HTTPS Vercel origin. Set `TRUSTED_INGRESS_NETWORKS` only to verified socket peers on the public ingress path. The Docker entrypoint disables Uvicorn's generic forwarded-header handling. The API uses `CF-Connecting-IP` only from configured peers, and otherwise uses the socket peer. Render private-network requests can bypass Cloudflare. Verify the peer allowlist and quotas with two real clients before accepting public submissions. [Render ingress guidance](https://render.com/articles/host-pocketbase-on-render)

Use the Supabase server key on Render only. The deterministic worker requires no model credentials. A legacy rollback may use the existing free Groq configuration. App limits are five new negotiations per account per 24 hours and ten combined start and submission requests per IP per hour. Keep the Render workspace without a payment method so exhausted usage allowances pause service instead of incurring charges. [Render billing behavior](https://render.com/docs/faq#all-of-my-services-run-on-free-instances-can-i-still-be-billed)

## Vercel

Import the GitHub repository with `frontend` as the root, `main` as the production branch, and Vite as the framework. The project configuration serves deep links and enables Git deployments only from `main`. Set `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY`, and `VITE_API_ORIGIN` in Production. Use the HTTPS Render API origin for the last value.

## Release verification

Use synthetic accounts and separate browser sessions. Check HTTPS, health, allowed and denied CORS preflights, Google login, email signup and verification, password recovery, and separate client rate limits. Confirm one family can invite the other, submit privately, follow real execution status, and view the same outcome as the other family. Verify the vendor refresh and purge job run histories. Check the response and log metadata for secret redaction.

GitHub Actions records lint, database policy checks, full Python tests, negotiation outcomes, dependency audits, and the frontend build. [Samjhauta CI history](https://github.com/vrbeirer/Samjhauta/actions/workflows/ci.yml)

## Production upgrade operations

For collaborative rounds, apply the version 3 Supabase migration in coordination with the backend rollout. Verify the new snapshot and response routes before opening the new flow to families. Existing version 1 and 2 attempts retain their execution versions. Run two independent browser sessions with different cities, venues, budgets, guest ranges and required functions. Confirm one revision, discard the prior confirmation after a counterproposal, and confirm the final full budget from both sessions.

Apply the additive Supabase migration before deploying the API and frontend. Jobs wait for the Free web service to wake. Leave automatic keep-alive checks off. Render documents roughly one minute to wake and a shared allowance of 750 Free instance hours per workspace per month. Check `/health` manually for liveness. [Render Free limits](https://render.com/docs/free)

- Set a unique `SAMJHAUTA_OPERATOR_TOKEN` of at least 32 random characters in Render. Send it as an Authorization Bearer header to `GET /internal/status`. The route returns queue depth, the last claim, retry count and up to ten redacted error events. Keep the token in the operator’s secret manager.
- Read the 30-day funnel via `select * from public.negotiation_funnel;` in the Supabase SQL editor. It counts creation, first submission, frozen submissions and each result type. Feedback is private to service operators and expires with the containing negotiation when it is purged.
- Review source refresh separately from negotiations. The background task uses approved published sources and can use the included Scrapy Cloud unit for Bengaluru when the optional server-side `ZYTE_SCRAPY_CLOUD_KEY` is configured. Negotiations only read the cache. Quotes without known seating are insufficient for a verified venue rental.
- Before inviting families beyond maintainer testing, provision a separate free Supabase project and isolated staging app settings. Keep previews disabled until both app surfaces have separate Auth, database, invitations and secrets. Verify staging cannot use production credentials before enabling any preview.

### Backup and rollback

Supabase Free does not include downloadable automatic backups. Before applying a migration, take an encrypted manual logical export of the necessary schemas and data using the Supabase CLI. Rehearse restoration to an isolated database, including the applicable Auth steps. Keep dumps and passwords outside the repository. [Supabase backups](https://supabase.com/docs/guides/platform/backups) · [Supabase CLI backup and restore](https://supabase.com/docs/guides/platform/migrating-within-supabase/backup-restore)

Record the deployment IDs and migration version before release. If authorization, results or recovery regress, pause new invitations. Redeploy the previous healthy Render and Vercel revisions as a coordinated pair. The older API can read new outcomes through the legacy outcome shape. Leave the additive columns and tables in place so the new result facts and feedback survive. If a schema change needs to be reversed, write and test a compensating migration on staging and restore unaffected data from the verified pre-release export as needed. Never reset the live database or drop result and feedback data as part of a routine rollback.

If the previous backend must process new work, first stop its worker by disabling `SAMJHAUTA_RUN_JOBS`. Rehearse a compensating migration that sets the default `decision_version` to `1` and changes only unfinished attempts to `1`. Preserve existing outcomes, audit counts and active leases. Confirm membership, old and new result reads, and the old model configuration before re-enabling jobs. Keep an already exhausted lifetime model budget in effect.
