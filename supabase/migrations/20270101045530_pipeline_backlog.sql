-- 全利用者の処理の滞りを、集計した値だけで返す。
--
-- api のロールは RLS で自分の行しか見えないので、所有者の権限で動かす(security definer)。
-- 返すのは秒数と件数だけで、利用者や記録の内容は返さない。
create function app.pipeline_backlog(stalled_after interval)
returns table (oldest_pending_seconds double precision, stalled_captures bigint)
language sql
stable
security definer
set search_path = ''
as $$
    select
        coalesce(
            (
                select extract(epoch from now() - min(available_at))
                from app.outbox_events
                where status = 'pending' and available_at <= now()
            ),
            0
        )::double precision,
        (
            select count(*)
            from app.captures
            where status in ('pending', 'processing') and updated_at < now() - stalled_after
        );
$$;

revoke all on function app.pipeline_backlog(interval) from public, anon, authenticated;
grant execute on function app.pipeline_backlog(interval) to misura_runtime;
