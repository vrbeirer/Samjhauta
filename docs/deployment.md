# Samjhauta deployment

Deploy from the protected `main` branch after GitHub Actions passes. Keep preview generation disabled on Vercel and Render. Production browser settings belong in the Vercel production environment, and backend credentials belong in Render. Keep secrets out of build output, browser bundles, and this repository.

## Supabase

Apply the SQL migrations to the Samjhauta project. Configure the site URL and exact `/auth/callback` redirect for the production frontend. Enable the disposable signup hook, confirm and recovery templates, Google OAuth, and Brevo SMTP using the [database setup guide](../supabase/README.md). In Supabase Cron, verify a successful run of `samjhauta-purge-negotiations` after deployment.

## Render

The [Blueprint](../render.yaml) creates one free web service. With `SAMJHAUTA_RUN_JOBS=1`, the API also processes the database queue and checks for due venue refreshes on startup and hourly while awake. Render can spin down after inactivity. Queued runs and retry checkpoints survive in Supabase and resume when the app wakes. The purge job runs separately in Supabase. [Render free instances](https://render.com/docs/free)

Build and check the image locally before deploying it. Use a free local port and point the host-side check at that port.

```sh
docker build --platform linux/amd64 -t samjhauta:release .
docker run --rm -p 127.0.0.1:18000:8000 samjhauta:release
curl --fail http://127.0.0.1:18000/health
```

Use `/health` for the Render HTTP probe. Set `FRONTEND_ORIGIN` to the canonical HTTPS Vercel origin. Set `TRUSTED_INGRESS_NETWORKS` only to verified socket peers on the public ingress path. The Docker entrypoint disables Uvicorn's generic forwarded-header handling. The API uses `CF-Connecting-IP` only from configured peers, and otherwise uses the socket peer. Render private-network requests can bypass Cloudflare. Verify the peer allowlist and quotas with two real clients before accepting public submissions. [Render ingress guidance](https://render.com/articles/host-pocketbase-on-render)

Use the Supabase server key on Render only. Use a free-tier Groq key. The optional backend settings GEMINI_API_KEY, OPENROUTER_API_KEY, and NVIDIA_API_KEY enable the corresponding fallback routes when approved for free use and appropriate for family data. Existing app limits are five new negotiations per account per 24 hours, ten combined start and submission requests per IP per hour, four rounds per new negotiation, and 12 provider attempts per round. Keep the Render workspace without a payment method so exhausted usage allowances pause service instead of incurring charges. [Render billing behavior](https://render.com/docs/faq#all-of-my-services-run-on-free-instances-can-i-still-be-billed)

## Vercel

Import the GitHub repository with `frontend` as the root, `main` as the production branch, and Vite as the framework. The project configuration serves deep links and enables Git deployments only from `main`. Set `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY`, and `VITE_API_ORIGIN` in Production. Use the HTTPS Render API origin for the last value.

## Release verification

Use synthetic accounts and separate browser sessions. Check HTTPS, health, allowed and denied CORS preflights, Google login, email signup and verification, password recovery, and separate client rate limits. Confirm one family can invite the other, submit privately, watch live rounds, and view the outcome. Verify the vendor refresh and purge job run histories. Check the response and log metadata for secret redaction.

GitHub Actions records lint, database policy checks, full Python tests, negotiation outcomes, dependency audits, and the frontend build. [Samjhauta CI history](https://github.com/vrbeirer/Samjhauta/actions/workflows/ci.yml)
