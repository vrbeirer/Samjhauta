# Samjhauta frontend

The React app serves the public homepage at `/`, account entry at `/signin` and `/signup`, and the private wedding workspace at `/app`. Home and workspace code load separately.

## Run locally

1. From the repository root, start the local Supabase stack using `npx supabase@3.4.0 start`.
2. Use `npx supabase@3.4.0 status -o json` to find `API_URL`, `PUBLISHABLE_KEY`, and `SECRET_KEY`. Set the backend environment variables listed in the root `.env.example`, including a stable invite secret of at least 32 characters. Start FastAPI with `python -m uvicorn backend.main:app --reload`.
3. In this directory, set `VITE_SUPABASE_URL` to the local API URL and `VITE_SUPABASE_PUBLISHABLE_KEY` to the publishable key. Use environment variables or an ignored `.env.local`.
4. Run `npm ci` and `npm run dev`. Open `http://127.0.0.1:5173`. The Vite server proxies `/api` to FastAPI.
5. Open local Mailpit at `http://127.0.0.1:54324` for verification and reset codes. To test an invite with a second account, open it in a separate browser profile.

Google sign in uses the Supabase PKCE callback at `/auth/callback`. The local stack has Google disabled by default. Hosted Google credentials, SMTP, and the production frontend API route are part of release setup.

To run negotiations locally, start `python -m backend.worker` with the backend settings. New attempts complete without a model credential. The browser reads a snapshot and receives progress and the outcome over an authenticated event stream.

Run `npm run build` to type-check and compile. For the two-browser regression, keep the local services running, set `SUPABASE_SERVICE_ROLE_KEY` to the local secret key in the test process, run `npx playwright install chromium` once, then run `npm run test:e2e`. Use an isolated local stack and leave the regular worker stopped so the test can check the queued state before it launches one real claim. Install the backend development dependencies first. Set `SAMJHAUTA_TEST_PYTHON` if the test needs a different Python executable. Keep the Supabase secret key out of `VITE_` variables.

---

[Pranav Patil’s portfolio](https://pranav4.me/)
