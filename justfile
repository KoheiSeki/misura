set shell := ["bash", "-cu"]

install:
    corepack pnpm install --frozen-lockfile
    uv sync --project apps/api --frozen --python 3.14

# api は RLS が効くロール、worker は RLS を迂回するロールで接続する(docs/architecture/43)。
# .env.local の MISURA_API_DATABASE_URL と MISURA_WORKER_DATABASE_URL を、MISURA_DATABASE_URL に当てる。
dev-api:
    cd apps/api && set -a && . ./.env.local && set +a && \
    MISURA_DATABASE_URL="$MISURA_API_DATABASE_URL" \
    uv run uvicorn misura.api.main:app --reload --port 8000 --no-access-log

dev-worker:
    cd apps/api && set -a && . ./.env.local && set +a && \
    MISURA_DATABASE_URL="$MISURA_WORKER_DATABASE_URL" \
    uv run arq misura.jobs.main.WorkerSettings

test-api:
    cd apps/api && uv run pytest

dev-web:
    corepack pnpm dev:web

openapi:
    uv run --project apps/api python scripts/export_openapi.py
    corepack pnpm openapi:client

check:
    corepack pnpm format:check
    corepack pnpm lint
    corepack pnpm typecheck
    corepack pnpm test
    corepack pnpm build
    uv run --project apps/api ruff format --check apps/api/src apps/api/tests scripts
    uv run --project apps/api ruff check apps/api/src apps/api/tests scripts
    uv run --project apps/api ty check --project apps/api apps/api/src
    uv run --project apps/api pytest apps/api/tests

eval-classification *args:
    cd apps/api && uv run python -m misura.evals classification {{args}}

eval-search *args:
    cd apps/api && uv run python -m misura.evals search {{args}}
