# ERISA Recovery Mini Claims CRM

A local claims workspace for analysts to prioritize appeals, record work, import recurring hospital files, and track recoveries. The application uses React, FastAPI, and SQLite; sample data is fictional but is handled as PHI-like information.

## Quick Start

Requirements: Python 3.9+ and Node.js 20.19+ or 22.12+ (Node 24 works). Run the backend commands from the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e './backend[dev]'
cp .env.example .env
python -c "import secrets; open('.env', 'a').write('\\nAUTH_SECRET=' + secrets.token_urlsafe(32) + '\\n')"
cd backend
alembic upgrade head
python -m app.bootstrap_sample
python -m app.seed
uvicorn app.main:app --reload
```

The seed command creates `analyst@example.test` and prompts for a password of at least 12 characters. It does not reset an existing analyst's password. The backend runs at `http://localhost:8000`.

In a second terminal, from the repository root:

```bash
cd frontend
npm ci
cp .env.example .env
npm run dev -- --host localhost --port 5173
```

Open `http://localhost:5173` and sign in with the seeded email and password. The default database is `backend/erisa.db`; set `DATABASE_URL` in the root `.env` to choose another SQLite database.

## What's Included

- Work Today priority queue
- Claims, history, and payments
- Activity logging and immutable corrections
- Audited workflow transitions
- Recurring CSV imports
- Recovery dashboard
- Configurable AI summaries and narratives

## Testing

From the repository root, with the virtual environment activated:

```bash
cd backend
pytest -q
ruff check .
ruff format --check .
cd ../frontend
npm run typecheck
npm run lint
npm test
npm run build
npm audit
```

## Important Design Notes

- Appeal deadline = a usable denial receipt date plus 180 calendar days; a missing or unreliable receipt date has no calculated deadline.
- Accepted, resolved payment records determine recovery. Source status, workflow status, and financial state are separate.
- Imports use conservative identity matching and are idempotent for sequential replay.
- AI output is read-only and non-authoritative.

See [DECISIONS.md](DECISIONS.md) for the data-quality findings, assumptions, and tradeoffs.

## AI Configuration

Set these values in the root `.env` for any OpenAI Chat Completions-compatible server:

```dotenv
LLM_BASE_URL=http://localhost:11434/v1
LLM_MODEL=llama3.1
LLM_API_KEY=not-needed-for-local
```

AI is optional: the rest of the application works when no model server is running. Use an appropriately approved endpoint for PHI-like data.

## Known Limitations

- Imports are synchronous and should run sequentially. A malformed file can retain rows accepted before the error; account files have no version timestamp.
- Possible claim aliases and unresolved payments require manual investigation; the application does not yet provide a merge or reconciliation workflow.
- Local bearer-token storage and heuristic note redaction are take-home choices, not a production PHI security architecture.
- Dashboard totals include accepted payments through the current business date. For the sample, the total is $103,882.69 on or after 2026-12-14.
