-- outbox_events の correlation ID(request_id、trace_id)の検証。CI の database job が、
-- 全 migration のあとに流す。migration を足す前は、失敗する(RED)。

-- 1. 列がある。text で、NULL を許す(古い行と、request id を持たない定期バッチ起因の行のため)
do $verify$
declare
  col record;
begin
  for col in
    select column_name, data_type, is_nullable
      from information_schema.columns
     where table_schema = 'app'
       and table_name = 'outbox_events'
       and column_name in ('request_id', 'trace_id')
  loop
    if col.data_type <> 'text' then
      raise exception '% の型が text でない: %', col.column_name, col.data_type;
    end if;
    if col.is_nullable <> 'YES' then
      raise exception '% が NULL を許さない', col.column_name;
    end if;
  end loop;

  if (select count(*) from information_schema.columns
       where table_schema = 'app' and table_name = 'outbox_events'
         and column_name in ('request_id', 'trace_id')) <> 2 then
    raise exception 'outbox_events に request_id と trace_id の列が無い';
  end if;
end
$verify$;

-- 2. RLS と権限は、変わっていない(列を足すだけ)
do $verify$
begin
  if not (select relrowsecurity from pg_class where oid = 'app.outbox_events'::regclass) then
    raise exception 'outbox_events の RLS が無効になっている';
  end if;
  if not exists (
    select 1 from pg_policies
     where schemaname = 'app' and tablename = 'outbox_events'
       and policyname = 'outbox_events_owner' and 'misura_runtime' = any (roles)
  ) then
    raise exception 'outbox_events_owner の policy が無い、または対象のロールが変わった';
  end if;
  if not has_table_privilege('misura_worker', 'app.outbox_events', 'insert') then
    raise exception 'misura_worker が outbox_events に書けない';
  end if;
  if has_table_privilege('anon', 'app.outbox_events', 'select')
     or has_table_privilege('authenticated', 'app.outbox_events', 'select') then
    raise exception 'anon か authenticated が outbox_events を読める';
  end if;
end
$verify$;

-- 3. 振る舞い。形の合う値は通り、合わない値は、制約が拒否する。最後に、すべて戻す
begin;

insert into auth.users (id) values ('cccccccc-cccc-4ccc-8ccc-cccccccccccc');

insert into app.captures (id, user_id, raw_text, idempotency_key, request_hash) values
  ('0198f0c2-7c1a-7000-8000-00000000000c', 'cccccccc-cccc-4ccc-8ccc-cccccccccccc', 'C の本文', 'key-for-c-0001', repeat('c', 64));

-- 通る: 両方あり、両方なし、trace_id だけ(定期バッチ起因)
insert into app.outbox_events
  (id, user_id, aggregate_type, aggregate_id, event_type, processing_generation, request_id, trace_id)
values
  ('0198f0c2-7c1a-7000-8000-0000000000c1', 'cccccccc-cccc-4ccc-8ccc-cccccccccccc', 'capture',
   '0198f0c2-7c1a-7000-8000-00000000000c', 'capture.processing_requested', 1,
   'request-abc.1_2', '4bf92f3577b34da6a3ce929d0e0e4736'),
  ('0198f0c2-7c1a-7000-8000-0000000000c2', 'cccccccc-cccc-4ccc-8ccc-cccccccccccc', 'capture',
   '0198f0c2-7c1a-7000-8000-00000000000c', 'capture.processing_requested', 2, null, null),
  ('0198f0c2-7c1a-7000-8000-0000000000c3', 'cccccccc-cccc-4ccc-8ccc-cccccccccccc', 'capture',
   '0198f0c2-7c1a-7000-8000-00000000000c', 'capture.processing_requested', 3,
   null, '0af7651916cd43dd8448eb211c80319c');

-- 通らない: request_id が 65 文字、空文字、trace_id が大文字、短い、16 進でない
do $verify$
declare
  bad record;
  generation integer := 10;
begin
  for bad in
    select * from (values
      (repeat('x', 65), null::text),
      ('', null),
      (null, '4BF92F3577B34DA6A3CE929D0E0E4736'),
      (null, 'abc'),
      (null, 'zzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz')
    ) as t (request_id, trace_id)
  loop
    generation := generation + 1;
    begin
      insert into app.outbox_events
        (id, user_id, aggregate_type, aggregate_id, event_type, processing_generation, request_id, trace_id)
      values
        (gen_random_uuid(), 'cccccccc-cccc-4ccc-8ccc-cccccccccccc', 'capture',
         '0198f0c2-7c1a-7000-8000-00000000000c', 'capture.processing_requested', generation,
         bad.request_id, bad.trace_id);
      raise exception '形の合わない値が通った: request_id=%, trace_id=%', bad.request_id, bad.trace_id;
    exception when check_violation then
      null;
    end;
  end loop;
end
$verify$;

rollback;
