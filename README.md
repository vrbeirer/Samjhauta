<div align="center">

<img src="frontend/public/samjhauta.svg" width="68" alt="" />

# Samjhauta

**Two families. One wedding. A plan both can say yes to.**

Samjhauta helps Indian families agree on a guest list size, venue, functions and budget. Each household starts privately, sees what the wedding would cost and gets an equal say in the final plan.

[![CI](https://github.com/vrbeirer/Samjhauta/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/vrbeirer/Samjhauta/actions/workflows/ci.yml)
![React and TypeScript](https://img.shields.io/badge/React-TypeScript-1b4d3e?style=flat-square&logo=react&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Python-1b4d3e?style=flat-square&logo=fastapi&logoColor=white)
![Supabase](https://img.shields.io/badge/Supabase-Postgres-1b4d3e?style=flat-square&logo=supabase&logoColor=white)

[Walkthrough](#a-wedding-in-two-rounds) · [Architecture](#architecture) · [Decision engine](#inside-the-decision-engine) · [Local setup](#run-locally) · [Testing](#verification)

</div>

![Samjhauta homepage with a wedding photograph and options to start a plan or try a sample](docs/home.jpg)

## A wedding in two rounds

One family wants to invite 300 guests. The other wants to keep the sangeet and the wedding within a fixed budget. What would they save by trimming the list by 50 people?

At the built-in estimate of ₹1,000 per meal, with one meal per guest at each function, the difference is **₹1,00,000 in catering alone**.

| Illustrative proposal | Guests | Functions | Meals | Catering |
| :--- | ---: | ---: | ---: | ---: |
| Round 1 · Original list | 300 | 2 | 600 | ₹6,00,000 |
| Round 2 · Smaller list | 250 | 2 | 500 | ₹5,00,000 |

That saving only helps if 250 guests works for both households and the venue. Samjhauta checks those limits alongside the full cost before allowing confirmation.

1. **Submit privately.** One household creates the plan and invites the other. Neither sees the other's submission while the second response is pending.
2. **Compare the trade-offs.** Each side sees the proposed plan, its own concerns and what changed since the previous round.
3. **Ask the family.** Invited relatives can vote in a private poll. Their votes are advisory and give them no access to the full plan.
4. **Confirm or revise.** Both households must confirm the same proposal. After four rounds, the process can end without agreement. Families can export a PDF of the plan.

## Architecture

```mermaid
flowchart TB
    A[Family A] --> UI[React + TypeScript]
    B[Family B] --> UI
    UI -->|Sign in| Auth[Supabase Auth]
    UI -->|Authenticated requests| API[FastAPI]
    API -->|Snapshot + server-sent events| UI
    API <-->|Membership and decisions| DB[(Postgres)]
    DB -->|Queued work| W[Python worker]
    V[Venue tariff cache] --> W
    W -->|v1 · Agent mediation| C[CrewAI · Agentic orchestrator]
    C --> P[Mediator proposes a plan]
    P --> F[Collect family reactions]
    F --> D[Validate and finalize]
    D -->|Round checkpoint| DB
    W -->|v2| E[Decision engine]
    E --> DB
    W -->|v3 · Collaborative planning| R[Wedding round engine]
    R -->|Proposal for both families| DB
```

The browser loads a snapshot before subscribing to updates. Postgres stores queued work and retry checkpoints, so the worker can resume after a restart. In production, Vercel serves the client and Render runs FastAPI with background processing enabled. Locally, the worker runs in a separate terminal.

### CrewAI orchestration

[CrewAI Flow](backend/agents/mediator.py) orchestrates each agent-led negotiation round. The mediator proposes a plan, the flow collects each family's response, and the final step checks the proposal against both submissions and venue prices. The [worker](backend/worker.py) saves completed rounds and manages retries.

## Inside the decision engine

The worker selects the negotiation flow by the version stored with each run. New collaborative plans use the [v3 round engine](backend/wedding_rounds.py), which builds proposals from both submissions and available venue data without requiring model credentials.

| Decision | How it works |
| :--- | :--- |
| What does the wedding cost? | Add venue, tax, catering, décor, photography and transport in integer paise. Each line records whether the amount was quoted, entered by a family or estimated. |
| Can both sides confirm? | Block confirmation if the total exceeds combined contributions, either household's guest limits are violated or the venue's published seating range excludes the guest count. |
| Which proposal comes first? | Prefer unseen options, then confirmable plans, then fewer blockers. The first round rewards functions both sides requested. Later rounds prioritize lower cost at that step. |
| What if a family disagrees? | Rank alternatives against that household's concerns and show what changed. A revision requires fresh agreement on the new proposal. |

### Where the guarantees live

- **Privacy** · The API reads submissions using the caller's access token. [Postgres row-level security](supabase/migrations/) enforces visibility even when the client requests data directly.
- **Pricing** · [Venue lookups](backend/vendor_pricing.py) check function coverage and seating capacity. The [refresh pipeline](backend/vendor_refresh.py) maintains cached tariffs. A published rate is a planning input, not a booking guarantee.
- **Scope** · [Code-level filters](backend/scope.py) check incoming and generated content. [Typed schemas](backend/agents/schemas.py) validate model responses in the agent flow.
- **Recovery** · The [worker](backend/worker.py) processes durable jobs. The [API](backend/negotiations.py) exposes progress and results to authenticated participants.

## Run locally

Use Python 3.11, Node.js 24 and a running Docker engine. Run commands from the repository root.

### 1. Install dependencies and start Supabase

```sh
git clone https://github.com/vrbeirer/Samjhauta.git
cd Samjhauta
python -m venv .venv
# PowerShell
.venv\Scripts\Activate.ps1
# On macOS or Linux use source .venv/bin/activate instead
python -m pip install -r backend/requirements-dev.txt
npm ci --prefix frontend
npx supabase@3.4.0 start
npx supabase@3.4.0 status -o json
```

### 2. Configure local credentials

Use [.env.example](.env.example) as a reference. Set the backend variables in the environment of **both** Python processes. Put the browser variables in `frontend/.env.local`.

| Local Supabase value | Backend environment | Browser environment |
| :--- | :--- | :--- |
| `API_URL` | `SUPABASE_URL` | `VITE_SUPABASE_URL` |
| `PUBLISHABLE_KEY` | `SUPABASE_PUBLISHABLE_KEY` | `VITE_SUPABASE_PUBLISHABLE_KEY` |
| `SECRET_KEY` | `SUPABASE_SERVICE_ROLE_KEY` | **Server only** |

Generate a stable `NEGOTIATION_INVITE_SECRET` once with `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Use the same value in both backend terminals. Keep secrets out of Git and all `VITE_` variables.

### 3. Start the services

Use a separate terminal for each command and activate the virtual environment in both Python terminals.

| Service | Command |
| :--- | :--- |
| API | `python -m uvicorn backend.main:app --reload` |
| Worker | `python -m backend.worker` |
| Web | `npm run dev --prefix frontend -- --host 127.0.0.1` |

Check [API health](http://127.0.0.1:8000/health), then open [Samjhauta](http://127.0.0.1:5173) and choose **Try a sample**. To test both households, use two browser profiles and retrieve local verification codes from [Mailpit](http://127.0.0.1:54324).

## Verification

```sh
python -m ruff check backend
python -m pytest
npm run build --prefix frontend
```

The [round tests](backend/tests/test_wedding_rounds.py) exercise proposal logic. The [collaboration tests](supabase/tests/test_collaborative_rounds.py) exercise decisions across accounts. Database and browser tests need an isolated local Supabase stack. Stop the regular worker before the two-browser test so it can inspect the queue.

**Further reading** · [Browser tests](frontend/README.md) · [Database setup](supabase/README.md) · [Security review](docs/security-review.md) · [Deployment](docs/deployment.md) · [CI workflow](.github/workflows/ci.yml)

---

<p align="center"><strong>Designed and developed by <a href="https://pranav4.me/">Pranav Patil</a> 2027</strong></p>
