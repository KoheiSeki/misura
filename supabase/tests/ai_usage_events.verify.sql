-- app.ai_usage_events(AI の使用量の記録)の検証。CI の database job が、全 migration の
-- あとに流す。migration を足す前は、失敗する(RED)。RLS の有無は、rls.verify.sql が、
-- app の全部の表について確かめる。

-- 1. 表と列がある。型と NULL の可否が、設計どおり。capture_id は、記録に結び付かない処理
--    (検索、振り返り)と、記録を消したあとに、空になる
do $verify$
declare
  expected text[] := array[
    'id:uuid:NO', 'user_id:uuid:NO', 'capture_id:uuid:YES', 'processing_generation:integer:YES',
    'operation:text:NO', 'model:text:NO', 'outcome:text:NO',
    'input_tokens:integer:YES', 'output_tokens:integer:YES',
    'request_id:text:YES', 'trace_id:text:NO', 'created_at:timestamp with time zone:NO'
  ];
  actual text[];
begin
  select array_agg(column_name || ':' || data_type || ':' || is_nullable order by column_name)
    into actual
    from information_schema.columns
   where table_schema = 'app' and table_name = 'ai_usage_events';
  if actual is null then
    raise exception 'app.ai_usage_events が無い';
  end if;
  if actual <> (select array_agg(e order by e) from unnest(expected) e) then
    raise exception 'ai_usage_events の列が違う: %', actual;
  end if;
end
$verify$;

-- 2. 振る舞い。6 種類の処理が入り、不正な行は入らない。記録を消しても使用量は残り、
--    利用者を消すと消える
do $verify$
declare
  uid uuid := gen_random_uuid();
  cid uuid := gen_random_uuid();
  trace text := repeat('a', 32);
  op text;
  bad record;
  n bigint;
begin
  insert into auth.users (id) values (uid);
  insert into app.captures (id, user_id, raw_text, idempotency_key, request_hash)
    values (cid, uid, '牛乳', 'verify-key-' || uid::text, repeat('a', 64));

  foreach op in array array[
    'classify', 'clarify', 'extract_details', 'review_summary', 'embed_document', 'embed_query'
  ] loop
    insert into app.ai_usage_events (id, user_id, capture_id, operation, model, outcome, trace_id)
      values (gen_random_uuid(), uid, cid, op, 'm', 'succeeded', trace);
  end loop;

  for bad in
    select * from (values
      ('chat', 'succeeded', 1, 1, trace), ('classify', 'unknown', 1, 1, trace),
      ('classify', 'failed', -1, 1, trace), ('classify', 'failed', 1, -1, trace),
      ('classify', 'failed', 1, 1, 'x')
    ) as t(operation, outcome, input_tokens, output_tokens, trace_id)
  loop
    begin
      insert into app.ai_usage_events
          (id, user_id, operation, model, outcome, input_tokens, output_tokens, trace_id)
        values (gen_random_uuid(), uid, bad.operation, 'm', bad.outcome,
                bad.input_tokens, bad.output_tokens, bad.trace_id);
      raise exception '不正な行が入った: %', bad;
    exception when check_violation then
      null;
    end;
  end loop;

  delete from app.captures where id = cid;
  select count(*) into n from app.ai_usage_events where user_id = uid and capture_id is null;
  if n <> 6 then
    raise exception '記録を消したあと、使用量が 6 件残るはずが % 件', n;
  end if;

  delete from auth.users where id = uid;
  if exists (select 1 from app.ai_usage_events where user_id = uid) then
    raise exception '利用者を消しても、使用量が残った';
  end if;
end
$verify$;

-- 3. 権限: api(misura_runtime)と worker は、読むことと足すことだけができる。
--    anon と authenticated は、触れない
do $verify$
declare
  r text;
  p text;
begin
  foreach r in array array['misura_runtime', 'misura_worker'] loop
    foreach p in array array['select', 'insert'] loop
      if not has_table_privilege(r, 'app.ai_usage_events', p) then
        raise exception '% が ai_usage_events の % を持たない', r, p;
      end if;
    end loop;
    foreach p in array array['update', 'delete', 'truncate'] loop
      if has_table_privilege(r, 'app.ai_usage_events', p) then
        raise exception '% が ai_usage_events の % を持ってはいけない', r, p;
      end if;
    end loop;
  end loop;
  foreach r in array array['anon', 'authenticated'] loop
    if has_table_privilege(r, 'app.ai_usage_events', 'select') then
      raise exception '% が ai_usage_events を読めてはいけない', r;
    end if;
  end loop;
end
$verify$;
