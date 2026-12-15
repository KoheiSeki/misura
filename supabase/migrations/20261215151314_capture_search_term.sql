create table app.capture_term_sets (
    capture_id uuid primary key references app.captures (id) on delete cascade,
    user_id uuid not null references app.profiles (user_id) on delete cascade,
    content_hash text not null,
    tokenizer_version text not null,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (capture_id, user_id),

    constraint ck_capture_term_sets__content_hash
        check (content_hash ~ '^[0-9a-f]{64}$'),
    constraint ck_capture_term_sets__tokenizer_version
        check (char_length(tokenizer_version) >= 1)
);
create index ix_capture_term_sets__user_id on app.capture_term_sets (user_id);

create table app.capture_terms (
    capture_id uuid not null,
    user_id uuid not null,
    term text not null,
    term_count integer not null,
    primary key (capture_id, term),
    foreign key (capture_id, user_id)
        references app.capture_term_sets (capture_id, user_id) on delete cascade,

    constraint ck_capture_terms__term
        check (char_length(term) >= 1),
    constraint ck_capture_terms__term_count
        check (term_count >= 1)
);
create index ix_capture_terms__user_id_term
    on app.capture_terms (user_id, term) include (capture_id, term_count);

revoke all on app.capture_term_sets from public, anon, authenticated;
grant select, insert, update, delete on app.capture_term_sets to misura_runtime;

revoke all on app.capture_terms from public, anon, authenticated;
grant select, insert, update, delete on app.capture_terms to misura_runtime;