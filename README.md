<div align="center">

<img src="docs/assets/Asterism.png" width="72" alt="Asterism" />

# Asterism

### Every note is a star. Understanding begins when we connect them.

**An asterism is a pattern people draw between stars — the stars themselves aren't
connected, we make the connection. Every note, article, and conversation you capture
is a star on its own. Asterism's job is the connections you and your agent draw
between them.**

[Vision](#vision) · [What ships today](#what-ships-today) · [Get started](#get-started) · [Architecture](#architecture) · [Why local-first](#your-data-stays-yours)

</div>

---

## Vision

Asterism is a local-first personal knowledge base with an agent inside — but the destination isn't another note-taking app or a search box over your PDFs. It's a **personal knowledge OS built around a knowledge graph**:

> Knowledge is not valuable because it is stored. It becomes valuable because meaningful relationships are discovered.

```text
              Capture (URL or text)
                        │
                        ▼
                Fetch + extract
                        │
                        ▼
   Triage · Digest · Critique · Claims ──── Streaming chat over the source
                        │
                        ▼
             Source-to-source connections
                        │
                        ▼
                Highlights you save
                        │
                        ▼
   Concept extraction → embedding → dedup
                        │
                        ▼
             Knowledge graph (SQLite)
                        │
                        ▼
        Wiki (browsable markdown pages)
```

Everything in [What ships today](#what-ships-today) is what actually exists right now, built on the current backend/frontend stack. Ahead: copilot retrieval across the whole library and a Dashboard/Feed.

## What ships today

### Capture, triage, and cross-check

- **Capture** — paste a URL or raw text and Asterism fetches, extracts, and stores it (`trafilatura`, with an AI fallback for thin extractions). Long pages go to the AI fallback in ordered chunks rather than being truncated, so nothing past the first ~120K characters gets dropped. A saved page then gets one AI tidy pass: the model picks page-chrome lines near the start and end to drop (event labels, "Loading…", button text, the repeated title) and folds the byline into one line. It only deletes lines, never rewrites the article.
- **Triage Card** — every source gets a read-time estimate, a density/novelty read, and a deep-read/skim/skip recommendation before you commit to reading it.
- **Digest, Critique, Claims** — a LangGraph fan-out/fan-in pipeline pulls a summary, hidden assumptions, and atomic, source-quote-anchored claims out of the content, each field independently retryable.
- **Source-to-source connections** — claims are checked against your existing library for what they support, repeat, or contradict.

Every verdict is advisory and every analysis field is editable — the reader stays human.

### Four pages, one top nav

The frontend is organized as **Library · Radar · Graph · Wiki**, with search and a global font-size control (A−/A+) in the nav bar:

- **Library** (`/`) — the workspace: your sources on the left, the reader in the middle (one centered reading column with a link back to the original page, a compact triage strip and analysis tabs), chat on the right (resizable panels). New sources (pasted, or added from Radar) start analyzing in the background the moment they are added, so the article is readable right away and the analysis tabs fill in when it finishes.
- **Radar** (`/radar`) — recommended reading, feed sources, and boost topics (see below).
- **Graph** (`/graph`) — the concept graph as a constellation canvas or an A–Z list, with search, a review card for queued merges, and a detail panel for the selected concept.
- **Wiki** (`/wiki`, `/wiki/{slug}`) — the compiled wiki as a reader: A–Z index, article, and a right rail of sources and related concepts.

### Chat over what you've read

Per-source streaming chat (SSE), with multiple named conversations per source and text-selection auto-attach as context, so you can ask a source a question instead of re-reading it.

### The knowledge graph

- **Highlights become graph nodes** — anything you highlight is run through concept extraction → embedding → nearest-neighbor dedup. High-confidence merges auto-apply; ambiguous ones (and anything flagged `contradicts`) queue for your review.
- **Every analyzed source is a node too** — an automatic, cheaper Tier-1 pass feeds each source's digest concepts through the same pipeline, no highlight required.
- **Per-point feedback** — thumbs up/down individual Digest concepts, Claims, or Critique points; a thumbs-up can be promoted straight into the graph.
- **Wiki compile** — renders the graph into browsable markdown: one synthesized page per qualifying concept, a regenerated index, and an append-only change log. Read it in the Wiki page ("Compile now" there runs a compile when nothing is compiled yet), or as plain files under `wiki/`. The graph stays the source of truth; wiki pages are a regenerable projection of it.

### Radar — proactive content discovery

A daily-refreshable feed of RSS-sourced recommendations, ranked by relevance (concept-graph embedding similarity + LLM judgment against your saved boost topics) and quality (judged from full article text, not a hardcoded per-source trust score) — kept as two separate scores, never averaged. One click adds an item straight into your library (if the site refuses the fetch, e.g. it blocks automated requests or needs a login, the feed's excerpt is saved instead, marked as excerpt-only with a link to the original; a timeout or server error leaves the item to retry); dismiss drops it. Items are grouped by the day they arrived on Radar: the newest day is open, older days fold to one row (your open/closed choices are remembered), and every time shown is when an item arrived on Radar rather than when the article was published. Items still unadded after 5 days get a `5d+` tag, and a "Clear N older than 5 days" button dismisses exactly those after a confirm, with an 8-second Undo; nothing is cleared automatically. Feed sources and boost topics are fully user-editable (add/delete), seeded with a couple of defaults on first run.

Refresh manually from the Radar page: the refresh runs in the background and shows live progress — the current phase (fetching, filtering, judging, saving) and a time estimate based on your recent runs — so you can leave the page and come back. Or schedule it via launchd (macOS):

```bash
cp backend/scripts/com.asterism.radar-refresh.plist.template ~/Library/LaunchAgents/com.asterism.radar-refresh.plist
# Edit the copy: replace __PYTHON_BIN__ (e.g. `which python3` inside your uv venv),
# __REPO_ROOT__, __ASTERISM_DATA_ROOT__, __HOME__, and __PATH__ with your actual
# values. __PATH__ must include `dirname $(which claude)` (or `codex`) on a CLI
# provider: launchd doesn't source your shell profile, so without it every run fails.
launchctl load ~/Library/LaunchAgents/com.asterism.radar-refresh.plist

# Verify it's registered, then check the log after the next 08:00:
launchctl list com.asterism.radar-refresh
tail ~/Library/Logs/asterism-radar-refresh.log
```

launchd calls it at the top of every hour, plus once on wake for any hours the machine slept through, and `--catch-up 8` makes it refresh once a day after 08:00 (change the `8` in the plist to move it) and exit straight away otherwise. If a run fails, say a laptop's network drops while it's asleep, the next hour retries just the sources that haven't succeeded that day. A dropped Gmail connection is also retried a couple of times within the run. Output/errors land in `~/Library/Logs/asterism-radar-refresh.log`. The same template pattern can be copied for `backend/scripts/wiki_compile.py`.

#### Email newsletters as a Radar source

Radar can also read the newsletters you subscribe to. Each email is read by your configured provider, which lists the stories it links to (skipping sponsors, social and account links); every story becomes a Radar candidate with the newsletter's own blurb as its summary, ranked exactly like RSS items.

1. In Gmail, create a label (e.g. `Newsletters`) and a filter that applies it to your newsletters. Searching for `unsubscribe` matches nearly all of them (tick "Also apply filter to matching conversations" to label existing mail); match by sender instead if that pulls in shop or job-alert mail.
2. Turn on 2-Step Verification and create an App Password (https://myaccount.google.com/apppasswords): a 16-letter code, not your Gmail password. IMAP is on by default in current Gmail.
3. Add the credentials to `config.json`:
   ```json
   "gmail": { "address": "you@gmail.com", "app_password": "abcd efgh ijkl mnop" }
   ```
4. In the Radar page's feed sources, add one with the URL `gmail:Newsletters` (the part after `gmail:` is the label name; non-English names like `gmail:订阅` work too).

Radar opens the label read-only and never marks mail as read. The first refresh looks back 1 day; later refreshes pick up from the last successful one, so a failed refresh (bad password, bad embeddings key) doesn't skip any mail. Each newsletter costs one provider call; they run several at a time, but a label that also catches shop or job-alert mail still spends a call on each of those.

**Paywalls**: when an article can't be fetched, or the page extracts to less text than the excerpt (a subscriber teaser), Radar judges the item from its excerpt instead — the newsletter blurb or RSS summary — and says so in the item's reasoning. To read one of those, set `site_cookies` (see Setup) or open it in your browser where you're logged in and save it with the browser extension below.

### Browser extension

Captures the current tab's rendered page into your library — useful for content behind a login wall (e.g. a paid Medium article) that server-side fetching can't reach. Load it as an unpacked extension from the `browser-extension/` directory. Its popup also has an "Analyze first" button that runs triage against the page without saving it, so you can preview a score/reason before deciding whether "Save this page" is worth it.

### Persistent local services (optional)

Run backend and frontend as always-on background services instead of starting them by hand each session. Both restart automatically if they crash and start again at login. This is still entirely local — both services are configured to bind `127.0.0.1` only (the backend via `--host`, the frontend via the `-H` flag below, since `next start` otherwise defaults to `0.0.0.0`), so this setup stays exactly as locked-down as running them by hand.

If you've been running the backend/frontend by hand (`uv run uvicorn ... --reload` / `npm run dev`), stop those processes first — they hold ports 8000/3000, and loading these services while those ports are occupied means launchd fails to bind and crash-loops instead.

```bash
# One-time: build the frontend for production (next start serves this build,
# it doesn't build on the fly — rerun this after any frontend code change).
cd frontend && npm run build && cd ..

cp backend/scripts/com.asterism.backend.plist.template ~/Library/LaunchAgents/com.asterism.backend.plist
cp backend/scripts/com.asterism.frontend.plist.template ~/Library/LaunchAgents/com.asterism.frontend.plist
# Edit both copies: replace __UV_BIN__ (`which uv`), __NPM_BIN__ (`which npm`),
# __REPO_ROOT__, __ASTERISM_DATA_ROOT__, __HOME__, and __PATH__ with your actual
# paths. launchd does not source your shell profile, so each service only gets
# the minimal default PATH (/usr/bin:/bin:/usr/sbin:/sbin) unless you set one
# explicitly — figure out a working value with `echo $PATH` in your normal
# terminal, or at minimum include the directories from `dirname $(which node)`,
# `dirname $(which npm)`, and, if you're on a CLI provider (`cli_claude`/
# `cli_codex`), `dirname $(which claude)` (or `codex`) so the backend can find
# it via shutil.which().

launchctl load ~/Library/LaunchAgents/com.asterism.backend.plist
launchctl load ~/Library/LaunchAgents/com.asterism.frontend.plist

# Verify both actually started (not just that launchd accepted the plist):
launchctl list com.asterism.backend
launchctl list com.asterism.frontend
# A non-zero/non-dash exit status in either output means it's crash-looping —
# check the logs below. Then confirm the backend answers:
curl -sf http://localhost:8000/sources
```

Backend is then at `http://localhost:8000`, frontend at `http://localhost:3000`, same as running them manually. Logs land in `~/Library/Logs/asterism-backend.log` and `~/Library/Logs/asterism-frontend.log`.

To stop: `launchctl unload ~/Library/LaunchAgents/com.asterism.backend.plist` (same for frontend). To pick up a code change: `launchctl unload` then `launchctl load` again (frontend also needs `npm run build` rerun first).

If your `config.json` uses a CLI provider (`cli_claude`/`cli_codex`), sign in to that CLI at least once in a regular terminal first — its session is stored on disk, and the backend service running under launchd reads the same session, but can't create one interactively.

## Get started

You need **Python 3.11+** with [uv](https://docs.astral.sh/uv/), **Node 20+**, and one agent CLI you already use, signed in: [Claude Code](https://docs.claude.com/en/docs/claude-code/setup) (`claude`) or [OpenAI Codex](https://github.com/openai/codex) (`codex`) — or an Anthropic/OpenAI API key instead.

```bash
git clone https://github.com/AkiraWinds/Asterism.git
cd Asterism
```

**Backend** (FastAPI, port 8000):

```bash
cd backend
uv sync
uv run uvicorn app.main:app --reload --port 8000
```

Data is stored under `$ASTERISM_DATA_ROOT` (defaults to `~/AsterismData`). Create `config.json` there to pick your agent:

```json
{ "strategy": "cli", "provider": "claude" }
```

or, for a direct API key instead of a CLI session:

```json
{ "strategy": "api-key", "provider": "anthropic", "api_key": "sk-ant-..." }
```

The knowledge graph's embedding step always calls OpenAI directly (Anthropic has no embeddings endpoint, and CLI providers can't embed at all) — set `"embeddings_api_key"` in the same `config.json` for that feature to work. `"embeddings_model"` is optional (defaults to `text-embedding-3-small`) — only change it before the graph has any concepts, since mixing embedding models mid-graph breaks similarity matching.

**Paywalled sites you subscribe to** (optional): add your own login cookie per site, and every fetch (adding a link, Radar) sends it to that site and its subdomains, over HTTPS only and never across a redirect to another site:

```json
{ "site_cookies": { "medium.com": "sid=...; uid=..." } }
```

For Medium, copy the `sid` and `uid` cookie values from your browser while logged in to a member account (DevTools > Application > Cookies > `https://medium.com`). The cookie is your login session, as sensitive as a password; when it expires, copy it again. Publications on their own domain need their own entry. A Medium article saved as only the free preview is marked "Preview only" in the library; once the cookie is set, add the same link again to fetch the full article, then delete the preview copy. A page fetched with your cookie is the page as Medium renders it for your account, and it is kept as the source's original HTML and sent to your AI provider during extraction, so it may include your account details (e.g. your username).

**Frontend** (Next.js, port 3000):

```bash
cd frontend
npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000).

**Browser extension (optional)**

Captures the current tab's rendered page into your library — useful for content behind a login wall (e.g. a paid Medium article) that server-side fetching can't reach.

1. Start the backend (`http://localhost:8000` by default).
2. In Chrome, go to `chrome://extensions`, enable Developer Mode.
3. Click "Load unpacked" and select the `browser-extension/` directory.
4. Click the extension icon on any page and hit "Save this page". If your backend runs somewhere other than `http://localhost:8000`, set it in the extension's Options page first.

Captured pages go through the same content-extraction pipeline as any other source, which means the page's raw HTML can be sent to your configured AI provider (Claude/OpenAI/etc.) if trafilatura's local extraction comes up short — worth knowing since this extension is most useful on exactly the pages (JS-heavy, logged-in) where that fallback is most likely to trigger.

## Architecture

- **`backend/`** — Python/FastAPI owns everything: local-first file storage, AI provider abstraction (CLI-subprocess or API key), content ingestion/analysis, the knowledge graph, and chat. Analysis pipelines are built as LangGraph graphs so individual fields checkpoint and retry independently.
- **`frontend/`** — Next.js is a thin client over the backend's REST/SSE API. No business logic lives here.
- **`docs/`** — mainly `docs/assets/` for this README. Onboarding notes, architecture specs, phase plans, and session summaries are local-only working notes, not tracked in git.

## Your data stays yours

- **You choose where it lives** — `$ASTERISM_DATA_ROOT`, any folder you control.
- **Captures are preserved as evidence** — `meta.json` and the original fetched content are written once and never modified; analysis, chat, and derived files are editable and regenerable.
- **No Asterism cloud** — analysis runs through your own authenticated agent session or your own API key, never a hosted backend.

Inspect your data folder, back it up, sync it, or delete it with normal file tools.
