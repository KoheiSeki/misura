#!/usr/bin/env bash
set -euo pipefail

# Supabase ships pgvector in the extensions schema; the plain postgres image has neither.
POSTGRES_IMAGE="${POSTGRES_IMAGE:-pgvector/pgvector:pg17@sha256:5b07d56d9dff59b4dcfa6bb385f1870c9c4a2f30389bab4444e8d361e0739061}"
container="misura-migration-test-$$"

cleanup() {
  docker rm -f "${container}" >/dev/null 2>&1 || true
}
trap cleanup EXIT

docker run --detach --name "${container}" \
  --env POSTGRES_PASSWORD=postgres \
  "${POSTGRES_IMAGE}" >/dev/null

for _attempt in {1..30}; do
  if docker exec "${container}" pg_isready --username postgres >/dev/null 2>&1; then
    break
  fi
  sleep 1
done
docker exec "${container}" pg_isready --username postgres >/dev/null

docker exec --interactive "${container}" psql --set ON_ERROR_STOP=1 --username postgres <<'SQL'
create role anon;
create role authenticated;
create schema auth;
create table auth.users (id uuid primary key);
-- Supabase が提供する auth.uid() の写し(2026-12-24 に、ローカルの Supabase 2.x から写した)。
-- 素の Postgres には無いので、RLS の検証のために、同じ定義を置く
create function auth.uid() returns uuid language sql stable as $fn$
  select
  coalesce(
    nullif(current_setting('request.jwt.claim.sub', true), ''),
    (nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'sub')
  )::uuid
$fn$;
create schema extensions;
SQL

docker cp supabase/roles.sql \
  "${container}:/roles.sql" >/dev/null

# Apply roles twice to verify idempotency.
docker exec "${container}" psql \
  --set ON_ERROR_STOP=1 \
  --username postgres \
  --file /roles.sql
docker exec "${container}" psql \
  --set ON_ERROR_STOP=1 \
  --username postgres \
  --file /roles.sql

# Apply each migration once, in order, as Supabase does. A migration is not
# required to be re-runnable; the migration history is what keeps it from
# running twice.
for migration in supabase/migrations/*.sql; do
  docker cp "${migration}" "${container}:/migration.sql" >/dev/null
  docker exec "${container}" psql \
    --set ON_ERROR_STOP=1 \
    --username postgres \
    --file /migration.sql
done

for verify in supabase/tests/*.verify.sql; do
  docker cp "${verify}" "${container}:/verify.sql" >/dev/null
  docker exec "${container}" psql \
    --set ON_ERROR_STOP=1 \
    --username postgres \
    --file /verify.sql
done

# The password is intentionally provisioned outside the migration.
docker exec "${container}" psql --set ON_ERROR_STOP=1 --username postgres \
  --command "alter role misura_runtime_user password 'local-runtime-password';"
docker exec --env PGPASSWORD=local-runtime-password "${container}" \
  psql --set ON_ERROR_STOP=1 --host 127.0.0.1 --username misura_runtime_user \
  --dbname postgres \
  --command "select count(*) from app.profiles; select count(*) from app.captures;" >/dev/null

echo "Migrations applied in order; runtime login and inherited privileges verified."
