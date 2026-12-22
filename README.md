<div align="center">

<img src="frontend/public/samjhauta.svg" alt="Samjhauta logo" width="76" />

# Samjhauta

**Two families. One wedding. Two yeses.**

A wedding planning workspace where both families set their own priorities, compare a complete wedding estimate, and work toward a plan they can both confirm.

[![Live app](https://img.shields.io/badge/Live%20app-Samjhauta-1b4d3e?style=flat-square&logo=vercel&logoColor=white)](https://samjhauta.vercel.app/)
[![CI](https://github.com/vrbeirer/Samjhauta/actions/workflows/ci.yml/badge.svg)](https://github.com/vrbeirer/Samjhauta/actions/workflows/ci.yml)
![React](https://img.shields.io/badge/React-TypeScript-1b4d3e?style=flat-square&logo=react&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Python-1b4d3e?style=flat-square&logo=fastapi&logoColor=white)
![Supabase](https://img.shields.io/badge/Supabase-Postgres-1b4d3e?style=flat-square&logo=supabase&logoColor=white)

</div>

![Wedding silks and marigolds from the Samjhauta homepage](frontend/public/wedding-table.webp)

---

## Why Samjhauta exists

One family may want a larger reception in Mumbai. The other may prefer a smaller wedding in Bengaluru. Each has a contribution limit, guest range, venue preference and traditions they want to keep.

Samjhauta gives them a shared place to work through those differences. Each side submits independently, reviews the same itemized proposal, and can request a revision. A plan is confirmed only when both sides accept the same proposal.

---

## Watch the 30-second product tour

[![Watch the Samjhauta product tour](frontend/public/tour-poster.jpg)](https://github.com/vrbeirer/Samjhauta/blob/main/frontend/public/samjhauta-tour.mp4)

*Select the poster to open the video in GitHub. The app also includes a captioned tour on its homepage.*

---

## What you can do

| Feature | In the workspace |
|---|---|
| **Independent family inputs** | Enter city, venue, contribution limit, guest range and required wedding functions. Each side can edit its submission until both have submitted. |
| **Full wedding estimate** | Review venue, tax, catering, décor, photography and transport. Costs are labeled as quoted, entered by a family, or estimated. |
| **Collaborative rounds** | Confirm a proposal or revise your preferences to request another one. The current wedding flow supports up to four rounds. |
| **Family voting** | Invite relatives to give an advisory vote on a round and see participation and totals. The two negotiating families make the final decision. |
| **Plan and history** | Review the proposals and responses, then download the plan and round history together as a PDF. |
| **Wedding-themed interface** | Explore the illustrated homepage, interactive sample estimate, responsive workspace and captioned product tour. |

---

## How a negotiation works

1. **Open a plan.** One side creates a wedding workspace and shares its invitation with the other family.
2. **Submit separately.** Both sides enter their preferences. Their submissions become visible to each other after both have saved.
3. **Compare the proposal.** Samjhauta calculates a city, venue, guest count, functions and contributions. The budget shows where each cost came from.
4. **Respond.** Each family can confirm or request changes. A revision produces a new proposal for both to review.
5. **Review the outcome.** Mutual confirmation settles the plan. If the families reach the round limit without agreement, the remaining differences are recorded.

```mermaid
flowchart TD
    A[Create wedding plan] --> B[Invite the other family]
    B --> C[Independent submissions]
    C --> D[Calculate proposal and itemized costs]
    D --> E[Both families review]
    E -->|Both confirm| F[Confirmed plan and PDF]
    E -->|Revision requested| G{Rounds remaining?}
    G -->|Yes| D
    G -->|No| H[Record unresolved differences]
```

### Where the numbers come from

The current proposal engine uses deterministic calculations. Published venue rates are used where available, and families can enter their own quotes. Planning allowances cover missing figures and are labeled as estimates. Amounts are stored in integer paise and displayed in rupees.

Venue availability and final vendor charges still need confirmation with the venue. Samjhauta does not book vendors or process payments.

---

## Under the hood

| Layer | Technology |
|---|---|
| Web client | React, TypeScript, Vite, Lucide icons |
| API | FastAPI, Pydantic, Python |
| Data and accounts | Supabase Postgres and Auth |
| Pricing | Scheduled vendor-price refreshes and cached rates |
| Documents | ReportLab PDF generation |
| Delivery | Vercel frontend, Render backend, GitHub Actions |

```text
backend/          API, proposal engine, pricing and PDF generation
frontend/src/     Homepage, family workspace, voting and results
frontend/public/  Logo, wedding artwork and product tour
supabase/         Database migrations and integration tests
docs/             Negotiation contract and deployment guide
```

The repository also contains agent schemas and provider-routing code for earlier model-driven flows. The current collaborative wedding proposal flow runs without a model credential.

---

## Run locally

Install Python, Node.js and the Supabase CLI, then follow the [frontend setup guide](frontend/README.md) for local services and configuration.

```bash
git clone https://github.com/vrbeirer/Samjhauta.git
cd Samjhauta
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r backend/requirements-dev.txt
```

With the local services configured, start the API and worker in separate terminals.

```bash
python -m uvicorn backend.main:app --reload
python -m backend.worker
```

Then start the client in another terminal.

```bash
cd frontend
npm ci
npm run dev
```

Open `http://127.0.0.1:5173`. The API health endpoint is `http://127.0.0.1:8000/health`.

### Verification

```bash
python -m ruff check backend
python -m pytest
```

From `frontend/`, run `npm run build` for the TypeScript and production build checks. The [frontend guide](frontend/README.md) covers the two-browser regression test.

---

<div align="center">

<img src="frontend/public/samjhauta.svg" alt="" width="32" />

**Samjhauta**

<sub>Wedding logistics, planned together.</sub>

</div>
