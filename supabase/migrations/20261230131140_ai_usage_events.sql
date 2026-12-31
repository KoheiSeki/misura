create table app.ai_usage_events (
    id uuid primary key,
    user_id uuid not null references app.profiles (user_id) on delete cascade,
    capture_id uuid references app.captures (id) on delete set null,
    processing_generation integer,
    operation text not null,
    model text not null,
    outcome text not null,
    input_tokens integer,
    output_tokens integer,
    request_id text,
    trace_id text not null,
    created_at timestamptz not null default now(),
    
    constraint ck_ai_usage_events__operation check (
        operation in ('classify', 'clarify', 'extract_details', 'review_summary', 'embed_document', 'embed_query')
    ),
    constraint ck_ai_usage_events__outcome check (outcome in ('succeeded', 'failed')),
    constraint ck_ai_usage_events__input_tokens check (input_tokens >= 0),
    constraint ck_ai_usage_events__output_tokens check (output_tokens >= 0),
    constraint ck_ai_usage_events__request_id check (request_id ~ '^[A-Za-z0-9._-]{1,64}$'),
    constraint ck_ai_usage_events__trace_id check (trace_id ~ '^[a-f0-9]{32}$')
);

create index ix_ai_usage_events__user_id_created_at
    on app.ai_usage_events (user_id, created_at);

-- capture を消すときに、参照している行を探すため
create index ix_ai_usage_events__capture_id
    on app.ai_usage_events (capture_id);

revoke all on app.ai_usage_events from public, anon, authenticated;
grant select, insert on app.ai_usage_events to misura_runtime;
grant select, insert on app.ai_usage_events to misura_worker;

alter table app.ai_usage_events enable row level security;
create policy ai_usage_events_owner on app.ai_usage_events for all to misura_runtime
    using (user_id = (select auth.uid()))
    with check (user_id = (select auth.uid()));