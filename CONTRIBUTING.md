# Contributing

## Workflow

- Branch from `main` as `<type>/<short-kebab-case>` (`feat/`, `fix/`, `refactor/`, `docs/`, `test/`, `chore/`, `security/`). One branch is one pull request is one change that can be reverted on its own. Do not push to `main` directly. Feature pull requests are squash-merged. Details: `docs/architecture/05-git-workflow.md`.
- Use conventional commits, for example `feat(captures): add capture creation endpoint`. Do not add `Co-Authored-By:` lines to commit messages or generated-tool signatures to pull request descriptions.
- Never commit secrets. `.env.local` files are git-ignored; keep them that way.

## Before committing

Run `just check` (or the equivalent commands in the root `justfile`). It runs the web checks (format, lint, typecheck, test, build) and the api checks (ruff format, ruff check, ty, pytest). The api checks can also be run alone from the repository root:

```sh
uv run --project apps/api ruff check apps/api/src apps/api/tests scripts
uv run --project apps/api ruff format --check apps/api/src apps/api/tests scripts
uv run --project apps/api ty check --project apps/api apps/api/src
cd apps/api && uv run pytest
```

Integration tests are skipped by default. They need the local Supabase and a local Redis, and read `apps/api/.env.local`:

```sh
cd apps/api && set -a; source .env.local; set +a
uv run pytest tests/integration -m integration -rs
```

Avoid `supabase db reset` and `supabase db push` on a database you care about.

## API changes

- API behavior changes must update `contracts/openapi.json` and the generated TypeScript client. Run `just openapi`. Do not edit `packages/api-client/src/generated/` by hand; change the docstring or the code in the api and regenerate.
- Every route that needs a signed-in user must carry a rate limit: `dependencies=[Depends(RateLimited(rule=...))]` with a rule from `misura/api/rate_limits.py`, and `429` in its `problem_responses`. A new class of limit is a new constant in that file. Details: `docs/architecture/47-guide-rate-limit.md`.
- Failures are returned as `application/problem+json`. Raise an `ApplicationError` subclass from `misura/core/errors.py`; do not build error responses by hand. Details: `docs/architecture/04-error-handling.md`.

## Database

Schema changes belong only in `supabase/migrations`; Alembic is not used. The api connects with a role that is subject to row level security, and the worker with a role that is not (`docs/architecture/43-guide-row-level-security.md`).

## Code style

- Python and TypeScript need docstrings and JSDoc written in Japanese. The rules (Google style, no types in `Args:` and `Returns:`, no full-width parentheses, router docstrings become the OpenAPI description) are in `CLAUDE.md`.
- Features come first and tests are only a tool. Do not add code to the application only to make a test easier to write. Use fixtures and `monkeypatch` first.
- Logs are structured JSON. Every log line carries `requestId` and `traceId`; jobs inherit them through the outbox (`docs/architecture/45-guide-structured-logs.md`, `46-guide-correlation-id.md`).
