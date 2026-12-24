# Misura

Misura is an everyday copilot built as a modular monolith. Next.js owns UI and the Supabase Auth session; FastAPI owns business logic, authorization, and data access.

## Requirements

- Node.js 22+ and pnpm 10.17.1
- Python 3.14 and uv
- Docker (optional)
- Supabase CLI (for database migrations)

## Local development

```sh
cp apps/api/.env.example apps/api/.env.local
cp apps/web/.env.example apps/web/.env.local
corepack pnpm install --frozen-lockfile
uv sync --project apps/api --frozen --python 3.14
docker compose up --build
```

Environment files live next to each app: `apps/api/.env.local` is read by the
api and the worker (run from `apps/api`), and `apps/web/.env.local` by the web
app. There is no repository-root `.env`. `docker compose` falls back to the
defaults written in `docker-compose.yml` unless the variables are exported in
your shell.

Or run `pnpm dev:web` and `uv run --project apps/api uvicorn misura.api.main:app --reload --port 8000` separately. See `docs/architecture` for the approved system design.

## Database roles and migrations

`misura_runtime` is a `NOLOGIN` privilege role. The application connects as
`misura_runtime_user`, a constrained `LOGIN` role that inherits
`misura_runtime`. The migration intentionally never stores a password; provision
one through the deployment secret channel:

```sql
alter role misura_runtime_user password 'value-from-your-secret-store';
```

Set that value only in `MISURA_DATABASE_URL`. To apply the foundation migration
twice on a clean PostgreSQL 17 container, verify role inheritance, and test a
password-authenticated runtime connection:

```sh
bash scripts/verify_migration.sh
```

Supabase CLI users can additionally run `supabase db reset` and
`supabase test db` for the pgTAP suite. CI always runs the pinned PostgreSQL
equivalent above, so role and migration checks do not depend on a locally
installed Supabase CLI.
