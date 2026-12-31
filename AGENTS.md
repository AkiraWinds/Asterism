# Asterism

A local-first personal knowledge base built around a knowledge graph. `backend/` (Python, FastAPI, LangGraph) owns all storage and logic. `frontend/` (Next.js) is a thin client over its REST/SSE API. `CLAUDE.md` is a symlink to this file.

## Check your work

- Backend: `cd backend && uv sync --dev && uv run pytest` (one file: `uv run pytest tests/test_chat_api.py`)
- Frontend: `cd frontend && npm ci && npm run lint && npx next typegen && npx tsc --noEmit && npm test`

## What the code does not show

- **Status is inferred from files.** A source directory with only `meta.json` reads as "processing" forever, so any code that writes several source files must leave `error.txt` if it fails midway.
- **Let the model read messy input.** For HTML, PDFs and email, ask the model instead of adding per-site rules or brittle parsing.
- **Never switch `embeddings_model` on a library that already has concepts.** Vectors from different models are not comparable, and nothing re-embeds the old ones.
- **Keep provider protocol details inside `backend/app/providers/`.** All providers must support every method of the shared interface.
- **`src/`, `src-tauri/` and `extension/` are a frozen legacy app**, present only on some machines. Never edit them; port the fix into `backend/` or `frontend/`.
- **Check a dependency's installed version before using it.** Read its types or docs in `node_modules` (Next.js: `node_modules/next/dist/docs/`), because names and units change between majors.
- **Prefer less code.** Look for something to delete or unify before adding.

## Working agreements

- Update `README.md` in the same change when a feature, setup step or config key changes.
- `FUTURE_PLANS.md` is Kepler's backlog: add to it only when asked, and don't start its items unasked.
- Untracked notes on Kepler's machine: record compromises in `todo.md`, write a summary of finished work to `docs/updates/sessions/M-D-<topic>.md`, and list new docs in `docs/INDEX.md`. `docs/ROADMAP.md` has the phase status. Keep `.superpowers/sdd/` files.
- When the same mistake happens twice, add a test or lint for it (`backend/tests/test_repo_contracts.py`, `frontend/eslint.config.mjs`), not a paragraph here.
