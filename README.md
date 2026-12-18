# findmeajob

[![CI](https://github.com/Vectormike/findmeajob/actions/workflows/ci.yml/badge.svg)](https://github.com/Vectormike/findmeajob/actions/workflows/ci.yml)

**findmeajob** is a multi-agent job search workflow I built to explore applied LLM systems end to end: Scout sweeps boards (including LinkedIn and optional Hirify), deduplicates roles, and classifies each **apply route**. A LangGraph case graph runs Judge → Tailor → your **apply gate** → **Mailer** (email) or **Clerk** (browser / LinkedIn Easy Apply / Google Forms). After a successful apply, the case **waits** for Gmail (Courier), interview notes, and Chaser drafts you approve before send. A SvelteKit dashboard (served by FastAPI) is the control plane—filters, inbox, approvals, captcha handoff, and per-agent retries. Grok (xAI) powers structured agent calls; Playwright drives Clerk’s browser work.

<!-- Demo video: paste a link here when you record a walkthrough -->

## Architecture

Scout lives **outside** the LangGraph graph: it searches job sources, deduplicates listings, and calls `Workflow.start()` for each new case. The graph then owns one **case** from first read through debrief.

| Agent | Role |
| --- | --- |
| **Scout** | Sweeps boards for region, skill, and arrangement; opens a case per new vacancy |
| **Judge** | Fit note: apply, stretch, or skip (ends early on skip) |
| **Tailor** | Job-specific CV from your master CV and profile |
| **Clerk** | Fills browser, LinkedIn Easy Apply, and Google Form applications in Chrome (may pause for captcha/login) |
| **Mailer** | Sends email applications with the tailored CV PDF via Gmail (after the apply gate) |
| **Courier** | Polls Gmail, files mail on the right case, routes follow-ups |
| **Brief** | Interview prep from research on the company and role |
| **Critic** | Debrief from Read AI meeting notes or feedback |
| **Chaser** | Drafts replies and thank-yous |
| **Archivist** | Proposes profile lessons after a debrief |

### End-to-end workflow

Scout runs **outside** the graph; everything after `Workflow.start()` is LangGraph. **`wait`** and **`apply_gate`** use LangGraph **`interrupt`**—the dashboard (or API) resumes the case with submit/decline/close, mail, notes, or draft approve/discard.

```mermaid
flowchart TD
    S[Scout: find, dedupe & classify route] --> J[Judge: vet_posting + fit score]
    J -->|Hard knockout / skip| X[Closed / Skipped]
    J -->|Pass| T[Tailor: custom CV + skill gaps]
    T --> G{Apply Gate: you review}
    G -->|Decline| D[Declined]
    G -->|Submit, email route| M[Mailer: Gmail + CV PDF]
    G -->|Submit, web route| C[Clerk: ATS / LinkedIn / Forms]
    C -->|Salary, essay, ID, auth, captcha| Q[Pending approvals / handoff]
    Q -->|You answer / resume| C
    M --> W[Wait + Courier: watch Gmail]
    C --> W
    W --> F[Chaser drafts / Brief / Archivist]
```

| Stage | What happens (matches `graph.py` + agents) |
| --- | --- |
| **Scout** | Fetches from configured sources (arbeitnow, remotive, remoteok, jobicy, myjobmag, LinkedIn guest search, optional The Muse / Hirify). Merges duplicates across the sweep, prefers direct ATS apply URLs, enriches each posting with `apply_route` (`browser`, `email`, `linkedin_easy_apply`, `google_forms`). Opens one case per new role. |
| **Judge** | Deterministic **`vet_posting`** (stale listing, knockout language, dead apply links) can hard-skip before the LLM runs. Fit note: **apply**, **stretch**, or **skip**; **skip** ends the graph. |
| **Tailor** | Job-specific CV (HTML + PDF) and **`gaps`** surfaced at the gate. |
| **Apply gate** | Interrupt after Tailor: you **submit**, **decline**, or **close** the case (decline and close both end before Mailer/Clerk). Only **submit** continues. Routing uses `posting.apply_route`: **email** → Mailer; otherwise → Clerk. |
| **Mailer** | Drafts a grounded application email, sends via Gmail with the tailored CV PDF, records confirmation (and an outbound idempotency record so retries do not double-send). On success → **wait**. |
| **Clerk** | Playwright on `CHROME_PROFILE_DIR`: Greenhouse/Lever/Ashby/Workday/generic ATS, LinkedIn Easy Apply, Google Forms. **`pending_approvals`** for salary, essays, sensitive fields, and ungrounded answers; live handoff for captcha / Google sign-in / LinkedIn auth. **`blocked_reason`** codes when stuck. Retry Clerk (or save profile facts) from the inbox. Success → **wait**; blocked stays **blocked** until retry—not **wait**. |
| **Wait + Courier** | Interrupt until mail, meeting notes, or a decision on a Chaser draft. **Courier** (Gmail poll) classifies inbound mail onto the case and routes to **Brief** (interview prep), **Critic** (+ **Archivist** after notes), or **Chaser** (reply/thank-you drafts). Approved Chaser drafts go through **outbox** (Gmail send). |

**Human-in-the-loop** (dashboard): apply-gate submit/decline; Clerk captcha/login handoff and approval-queue answers; Chaser draft approve/discard; assign unmatched mail; retry agents; Archivist lesson accept/dismiss.

Persistence: **PostgreSQL** stores LangGraph checkpoint and store data in `dev` / `prod` (`APP_ENV=test` uses in-memory storage for tests).

## Prerequisites

- **[uv](https://docs.astral.sh/uv/)** — Python deps and `uv run …`
- **Python 3.12** — see `.python-version`
- **Node.js 24** — see `frontend/.nvmrc`
- **Docker** — Postgres via `docker compose` (local dev and production-like runs)
- **Google Chrome** — Clerk and browser tests use Playwright’s Chrome channel (`channel="chrome"`). After install: `uv run playwright install-deps chromium` on Linux if system libraries are missing
- Optional: Gmail OAuth client files, Read AI webhook, xAI API key, The Muse API key, Hirify Agent API key (Scout only)

## Environment variables

Copy `.env.example` to `.env` (git-ignored):

| Variable | Purpose |
| --- | --- |
| `APP_ENV` | `dev`, `test`, or `prod`. Non-`test` uses Postgres from `DATABASE_URL` |
| `DATABASE_URL` | Postgres connection string (default matches `docker-compose.yml`) |
| `XAI_API_KEY` | xAI API key for Grok; without it agents cannot call the model |
| `XAI_MODEL` | Grok model id (default `grok-4.7`) |
| `GMAIL_CREDENTIALS_FILE` | OAuth client JSON for `findmeajob gmail-auth` |
| `GMAIL_TOKEN_FILE` | Saved user token; Courier and outbox need this |
| `COURIER_POLL_SECONDS` | How often Courier polls Gmail when the server runs |
| `READAI_WEBHOOK_SECRET` | Secret segment in `/webhooks/readai/<secret>` for meeting notes |
| `CHROME_PROFILE_DIR` | Persistent Chrome user data for Clerk |
| `CHROME_HEADLESS` | Run Clerk’s browser headless when `true` |
| `DATA_DIR` | On-disk case artifacts (e.g. tailored CV PDFs) |
| `SCOUT_MAX_CASES` | Cap on new cases per Scout sweep from the UI/CLI |

`THE_MUSE_API_KEY` and `HIRIFY_API_KEY` (optional) enable The Muse and Hirify Scout sources when set. LinkedIn guest search is always available; Easy Apply needs a signed-in Chrome profile at `CHROME_PROFILE_DIR`. Scout deduplicates the same role across sources and prefers direct employer ATS links when both an aggregator and a Greenhouse/Lever/Ashby URL are known.

## Quickstart

```bash
docker compose up -d
cp .env.example .env
# Add XAI_API_KEY to .env before running agents that call the model

cd frontend && npm install && npm run build && cd ..
uv sync
uv run findmeajob serve
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). Upload a CV on **Profile**, set filters on **Cases**, and run a sweep. Use **Inbox** for thread detail, captcha handoff, and draft approval.

CLI one-shot sweep (same Postgres-backed workflow as the server):

```bash
uv run findmeajob scout <region> "<skill>" --arrangement remote
```

Connect Gmail (optional):

```bash
uv run findmeajob gmail-auth
```

## Running tests

```bash
uv sync --group dev
uv run pytest -q
```

```bash
cd frontend && npm ci && npm run check && npm run build
```

The pytest suite uses **fakes** (`tests/fakes.py`) for the LLM, Gmail, Chrome, and HTTP fetches—no live API keys. Storage is **in-memory** (`APP_ENV=test`); **Postgres is not required in CI**. `tests/test_browser.py` exercises Playwright form automation against inline HTML with the **Chrome** channel; CI installs Chrome and Playwright’s system deps.

## Dashboard

### Cases

Pick region, career, and arrangement, then sweep. Scout lists jobs with Judge’s verdict, location, and posting age.

![Cases board with Judge verdicts](docs/screenshots/cases.png)

### Inbox

Per-case thread: Scout → Judge → Tailor → gate → Mailer or Clerk, then mail and debrief as the case progresses.

![Inbox for an applied case](docs/screenshots/inbox.png)

### Agents

![Nine agents and roles](docs/screenshots/agents.png)

### Profile

CV upload seeds the profile every agent reads.

![Profile with CV upload](docs/screenshots/profile.png)

### Integrations

Gmail, Read AI, Chrome, and Grok connection status.

![Integrations](docs/screenshots/integrations.png)

## Security

The local API has **no authentication**. It is intended for **localhost** use (`findmeajob serve` defaults to `127.0.0.1`). Do not expose it to the public internet without adding your own auth and TLS. Keep `.env`, Gmail secrets, and webhook secrets out of version control.

## Responsible use

Scout reads **public job APIs and HTML** from listed sources (see `src/findmeajob/tools/jobs/`). Respect each site’s terms, rate limits, and robots rules; this project is for **personal** job search, not bulk scraping or resale of listings. **Clerk** can submit applications in a real browser—use only on roles you intend to pursue, review Tailor’s CV before apply when possible, and comply with employer and board policies on automation and truthful applications.

## License

[MIT](LICENSE)
