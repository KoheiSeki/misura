-- app.capture_messages(聞き返しと返信の thread)の検証。CI の database job が、全 migration の
-- あとに流す。migration を足す前は、失敗する(RED)。RLS の有無は、rls.verify.sql が、
-- app の全部の表について確かめる。

-- 1. 表と列がある。型と NULL の可否が、設計どおり
do $verify$
declare
  expected text[] := array[
    'capture_id:uuid:NO', 'user_id:uuid:NO', 'position:integer:NO',
    'role:text:NO', 'body:text:NO', 'created_at:timestamp with time zone:NO'
  ];
  actual text[];
begin
  select array_agg(column_name || ':' || data_type || ':' || is_nullable order by column_name)
    into actual
    from information_schema.columns
   where table_schema = 'app' and table_name = 'capture_messages';
  if actual is null then
    raise exception 'app.capture_messages が無い';
  end if;
  if actual <> (select array_agg(e order by e) from unnest(expected) e) then
    raise exception 'capture_messages の列が違う: %', actual;
  end if;
end
$verify$;

-- 2. 主キーは (capture_id, position)。同じ記録に、同じ位置のメッセージを 2 つ置けない
do $verify$
declare
  cols text;
begin
  select string_agg(a.attname, ',' order by array_position(i.indkey::int2[], a.attnum))
    into cols
    from pg_index i
    join pg_attribute a on a.attrelid = i.indrelid and a.attnum = any (i.indkey)
   where i.indrelid = 'app.capture_messages'::regclass and i.indisprimary;
  if cols is distinct from 'capture_id,position' then
    raise exception '主キーが (capture_id, position) でない: %', cols;
  end if;
end
$verify$;

-- 3. 外部キー: capture_id は captures(記録を消すと連鎖して消える)、user_id は profiles
do $verify$
begin
  if not exists (
    select 1 from pg_constraint
     where conrelid = 'app.capture_messages'::regclass and contype = 'f'
       and confrelid = 'app.captures'::regclass and confdeltype = 'c'
  ) then
    raise exception 'capture_id → captures の ON DELETE CASCADE が無い';
  end if;
  if not exists (
    select 1 from pg_constraint
     where conrelid = 'app.capture_messages'::regclass and contype = 'f'
       and confrelid = 'app.profiles'::regclass
  ) then
    raise exception 'user_id → profiles の外部キーが無い';
  end if;
end
$verify$;

-- 4. 検査の制約が、名前つきである
do $verify$
declare
  name text;
begin
  foreach name in array array[
    'ck_capture_messages__role', 'ck_capture_messages__body', 'ck_capture_messages__position'
  ] loop
    if not exists (
      select 1 from pg_constraint
       where conrelid = 'app.capture_messages'::regclass and conname = name and contype = 'c'
    ) then
      raise exception '制約 % が無い', name;
    end if;
  end loop;
end
$verify$;

-- 5. 制約が効く: 役割、本文の長さ(1〜500)、位置(1 以上)
do $verify$
declare
  uid uuid := gen_random_uuid();
  cid uuid := gen_random_uuid();
  bad record;
begin
  insert into auth.users (id) values (uid);
  insert into app.captures (id, user_id, raw_text, idempotency_key, request_hash)
    values (cid, uid, '牛乳', 'verify-key-' || uid::text, repeat('a', 64));

  for bad in
    select * from (values
      ('system', 'x', 1), ('user', '', 1), ('user', repeat('あ', 501), 1), ('user', 'x', 0)
    ) as t(role, body, position)
  loop
    begin
      insert into app.capture_messages (capture_id, user_id, position, role, body)
        values (cid, uid, bad.position, bad.role, bad.body);
      raise exception '不正な行が入った: %', bad;
    exception when check_violation then
      null;
    end;
  end loop;

  insert into app.capture_messages (capture_id, user_id, position, role, body)
    values (cid, uid, 1, 'assistant', repeat('あ', 500));
  begin
    insert into app.capture_messages (capture_id, user_id, position, role, body)
      values (cid, uid, 1, 'user', '同じ位置');
    raise exception '同じ位置のメッセージが入った';
  exception when unique_violation then
    null;
  end;

  delete from app.captures where id = cid;
  if exists (select 1 from app.capture_messages where capture_id = cid) then
    raise exception '記録を消しても、メッセージが残った';
  end if;
  delete from auth.users where id = uid;
end
$verify$;

-- 6. 権限: api(misura_runtime)と worker は、読み書きできる。anon と authenticated は、触れない
do $verify$
declare
  r text;
  p text;
begin
  foreach r in array array['misura_runtime', 'misura_worker'] loop
    foreach p in array array['select', 'insert'] loop
      if not has_table_privilege(r, 'app.capture_messages', p) then
        raise exception '% が capture_messages の % を持たない', r, p;
      end if;
    end loop;
  end loop;
  foreach r in array array['anon', 'authenticated'] loop
    if has_table_privilege(r, 'app.capture_messages', 'select') then
      raise exception '% が capture_messages を読めてはいけない', r;
    end if;
  end loop;
end
$verify$;
