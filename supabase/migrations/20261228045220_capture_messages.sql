create table app.capture_messages (
    capture_id uuid not null references app.captures (id) on delete cascade,
    user_id uuid not null references app.profiles (user_id) on delete cascade,
    position integer not null,
    role text not null,
    body text not null,
    created_at timestamptz not null default now(),
    primary key (capture_id, position),
    constraint ck_capture_messages__role check (role in ('assistant', 'user')),
    constraint ck_capture_messages__body check (char_length(body) >= 1 and char_length(body) <= 500),
    constraint ck_capture_messages__position check (position >= 1)
);

revoke all on app.capture_messages from public, anon, authenticated;
grant select, insert on app.capture_messages to misura_runtime;
grant select, insert on app.capture_messages to misura_worker;

alter table app.capture_messages enable row level security;
create policy capture_messages_owner on app.capture_messages for all to misura_runtime
    using (user_id = (select auth.uid()))
    with check (user_id = (select auth.uid()));

insert into app.capture_messages (capture_id, user_id, position, role, body, created_at)
select id, user_id, 1, 'assistant', clarification_text, coalesce(processed_at, updated_at)
    from app.captures
where clarification_text is not null;

