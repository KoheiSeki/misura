alter table app.outbox_events
    add column request_id text,
    add column trace_id text not null default replace(gen_random_uuid()::text, '-', ''),
    add constraint ck_outbox_events__request_id
        check (request_id is null or request_id ~ '^[A-Za-z0-9._-]{1,64}$'),
    add constraint ck_outbox_events__trace_id
        check (trace_id ~ '^[a-f0-9]{32}$');