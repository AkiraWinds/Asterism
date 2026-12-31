# Asterism

A local-first personal knowledge base built around a knowledge graph. `backend/` (Python, FastAPI, LangGraph) owns all storage and logic. `frontend/` (Next.js) is a thin client over its REST/SSE API. `CLAUDE.md` is a symlink to this file.

## Check your work

- Backend: `cd backend && uv sync --dev && uv run ruff check && uv run pytest` (one file: `uv run pytest tests/test_chat_api.py`)
- Frontend: `cd frontend && npm ci && npm run lint && npx next typegen && npx tsc --noEmit && npm test`

## Working agreements

- Update `README.md` in the same change when a feature, setup step or config key changes.
- `FUTURE_PLANS.md` is Kepler's backlog: add to it only when asked, and don't start its items unasked.
- Untracked notes on Kepler's machine: record compromises in `todo.md`, write a summary of finished work to `docs/updates/sessions/M-D-<topic>.md`, and list new docs in `docs/INDEX.md`. `docs/ROADMAP.md` has the phase status. Keep `.superpowers/sdd/` files.
- When the same mistake happens twice, add a test or lint for it (`backend/tests/test_repo_contracts.py`, `frontend/eslint.config.mjs`), not a paragraph here.
