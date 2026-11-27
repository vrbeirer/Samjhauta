# Samjhauta

Read [00-START-HERE.md](00-START-HERE.md) first, then follow its reading order. Use [TASKS.md](TASKS.md) to identify the current milestone and record each day's decisions, verification, and open issues in [MEMORY.md](MEMORY.md) alongside the work.

- `backend/` contains the FastAPI service, its tests, and eventually the agents and vendor-pricing MCP server.
- `frontend/` is reserved for the React and TypeScript client.
- `supabase/` is reserved for migrations and database access tests.
- `docs/negotiation-contract.md` defines the planned schema and HTTP interfaces.

Follow [RULES.md](RULES.md) and [SECURITY.md](SECURITY.md). Keep money in integer paise and submissions private until the documented state transition. Reject prohibited topics in code at the input and output boundaries. Validate agent results and cap the round loop. Add tests for each new endpoint and agent behavior. Use descriptive daily commits with the project name, then push each completed day's work to `origin` ([Samjhauta on GitHub](https://github.com/vrbeirer/Samjhauta)).

From the repository root, run `python -m ruff check backend` and `python -m pytest`. Install the dependencies from `backend/requirements-dev.txt`.

Run the backend with `python -m uvicorn backend.main:app --reload`. Check `GET http://127.0.0.1:8000/health` for local startup.
