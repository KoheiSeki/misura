-- 行レベルセキュリティ(RLS)の検証。CI の database job が、全 migration のあとに流す。
-- migration を足す前は、失敗する(RED)。

-- 1. app スキーマの全部の表が、RLS つきで、misura_runtime への policy を持つ。
--    新しい表を足して RLS を忘れると、ここで落ちる
do $verify$
declare
  missing text;
begin
  select string_agg(c.relname, ', ' order by c.relname)
    into missing
    from pg_class c
   where c.relnamespace = 'app'::regnamespace
     and c.relkind = 'r'
     and not c.relrowsecurity;
  if missing is not null then
    raise exception 'RLS が無効の表がある: %', missing;
  end if;

  select string_agg(c.relname, ', ' order by c.relname)
    into missing
    from pg_class c
   where c.relnamespace = 'app'::regnamespace
     and c.relkind = 'r'
     and not exists (
       select 1 from pg_policies p
        where p.schemaname = 'app'
          and p.tablename = c.relname
          and 'misura_runtime' = any (p.roles)
     );
  if missing is not null then
    raise exception 'misura_runtime への policy が無い表がある: %', missing;
  end if;
end
$verify$;

-- 2. 現在の利用者は、Supabase の auth.uid() で読む。api は、transaction の中で、
--    request.jwt.claims に、JWT の sub を入れて渡す。設定が空でも、例外にせず NULL を返す
do $verify$
begin
  if to_regprocedure('auth.uid()') is null then
    raise exception 'auth.uid() が無い';
  end if;
  perform set_config('request.jwt.claims', '', true);
  if auth.uid() is not null then
    raise exception '空文字のとき、auth.uid() は NULL を返す';
  end if;
  perform set_config('request.jwt.claims', '{"sub": "11111111-1111-4111-8111-111111111111"}', true);
  if auth.uid() <> '11111111-1111-4111-8111-111111111111'::uuid then
    raise exception 'auth.uid() が、claims の sub を返さない';
  end if;
end
$verify$;

-- 3. worker のロールがある。RLS を迂回する方法(BYPASSRLS か、全行を許す policy)は問わず、
--    振る舞いで確かめる(4 を参照)
do $verify$
begin
  if not exists (select 1 from pg_roles where rolname = 'misura_worker') then
    raise exception 'misura_worker が無い';
  end if;
  if not exists (select 1 from pg_roles where rolname = 'misura_worker_user' and rolcanlogin) then
    raise exception 'misura_worker_user(ログイン可)が無い';
  end if;
  if exists (select 1 from pg_roles
              where rolname in ('misura_runtime', 'misura_runtime_user') and rolbypassrls) then
    raise exception 'api のロールが RLS を迂回できてはいけない';
  end if;
end
$verify$;

-- 4. 振る舞い。利用者 A と B の行を作り、ロールごとに見える行を確かめる。最後に、すべて戻す
begin;

insert into auth.users (id) values
  ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'),
  ('bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb');

insert into app.captures (id, user_id, raw_text, idempotency_key, request_hash) values
  ('0198f0c2-7c1a-7000-8000-00000000000a', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', 'A の本文', 'key-for-a-0001', repeat('a', 64)),
  ('0198f0c2-7c1a-7000-8000-00000000000b', 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb', 'B の本文', 'key-for-b-0001', repeat('b', 64));

insert into app.outbox_events (id, user_id, aggregate_type, aggregate_id, event_type, processing_generation) values
  ('0198f0c2-7c1a-7000-8000-0000000000a1', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', 'capture', '0198f0c2-7c1a-7000-8000-00000000000a', 'capture.processing_requested', 1),
  ('0198f0c2-7c1a-7000-8000-0000000000b1', 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb', 'capture', '0198f0c2-7c1a-7000-8000-00000000000b', 'capture.processing_requested', 1);

insert into app.digest_reports (id, user_id, kind, period_start, timezone, status, content_version) values
  ('0198f0c2-7c1a-7000-8000-0000000000d1', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', 'daily', date '2026-12-24', 'UTC', 'pending', 'daily-digest-v1'),
  ('0198f0c2-7c1a-7000-8000-0000000000d2', 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb', 'daily', date '2026-12-24', 'UTC', 'pending', 'daily-digest-v1');

-- 4-1. 利用者 A として。自分の行だけが見える(profiles、captures、outbox_events、digest_reports)
set local role misura_runtime;
select set_config('request.jwt.claims', '{"sub": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"}', true);
do $verify$
declare
  n bigint;
begin
  select count(*) into n from app.captures;
  if n <> 1 then raise exception 'A の captures: 1 件のはずが % 件', n; end if;
  select count(*) into n from app.captures where user_id = 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb';
  if n <> 0 then raise exception 'A から、B の captures が見える'; end if;
  select count(*) into n from app.profiles;
  if n <> 1 then raise exception 'A の profiles: 1 件のはずが % 件', n; end if;
  select count(*) into n from app.outbox_events;
  if n <> 1 then raise exception 'A の outbox_events: 1 件のはずが % 件', n; end if;
  select count(*) into n from app.digest_reports;
  if n <> 1 then raise exception 'A の digest_reports: 1 件のはずが % 件', n; end if;
end
$verify$;

-- 4-2. 他人の行は、更新も削除もできない(0 行。エラーにならない)
do $verify$
declare
  n bigint;
begin
  update app.captures set status = 'failed' where id = '0198f0c2-7c1a-7000-8000-00000000000b';
  get diagnostics n = row_count;
  if n <> 0 then raise exception 'A が、B の capture を更新できた'; end if;
  delete from app.captures where id = '0198f0c2-7c1a-7000-8000-00000000000b';
  get diagnostics n = row_count;
  if n <> 0 then raise exception 'A が、B の capture を削除できた'; end if;
end
$verify$;

-- 4-3. 他人の user_id で、行を足せない(policy の with check)
do $verify$
begin
  begin
    insert into app.captures (id, user_id, raw_text, idempotency_key, request_hash)
    values ('0198f0c2-7c1a-7000-8000-00000000000c', 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb', '混ぜる', 'key-for-a-0002', repeat('c', 64));
    raise exception 'A が、B の user_id で capture を足せた';
  exception
    when insufficient_privilege then
      null; -- 期待どおり。new row violates row-level security policy
  end;
end
$verify$;

-- 4-4. 設定が無ければ、1 行も見えない(エラーにもならない)。別の transaction を模して、空文字にする
select set_config('request.jwt.claims', '', true);
do $verify$
declare
  n bigint;
begin
  select count(*) into n from app.captures;
  if n <> 0 then raise exception '設定が空のとき、captures が % 件見える', n; end if;
  select count(*) into n from app.profiles;
  if n <> 0 then raise exception '設定が空のとき、profiles が % 件見える', n; end if;
end
$verify$;

-- 4-5. worker のログインのロールは、設定なしで、全員の行が見え、更新できる。
--      BYPASSRLS は、ロールの所属では継承されない属性なので、グループのロール(misura_worker)でなく、
--      アプリが接続する misura_worker_user で確かめる
reset role;
set local role misura_worker_user;
do $verify$
declare
  n bigint;
begin
  select count(*) into n from app.captures where id in (
    '0198f0c2-7c1a-7000-8000-00000000000a', '0198f0c2-7c1a-7000-8000-00000000000b');
  if n <> 2 then raise exception 'worker が、2 人分の captures を見られない(% 件)', n; end if;
  select count(*) into n from app.outbox_events where aggregate_id in (
    '0198f0c2-7c1a-7000-8000-00000000000a', '0198f0c2-7c1a-7000-8000-00000000000b');
  if n <> 2 then raise exception 'worker が、2 人分の outbox_events を見られない(% 件)', n; end if;
  update app.captures set status = 'processing' where id = '0198f0c2-7c1a-7000-8000-00000000000b';
  get diagnostics n = row_count;
  if n <> 1 then raise exception 'worker が、他の利用者の capture を更新できない'; end if;
end
$verify$;

reset role;
rollback;
