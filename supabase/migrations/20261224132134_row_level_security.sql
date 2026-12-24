grant usage on schema app to misura_worker;

alter table app.capture_embeddings enable row level security;
grant select, insert, update, delete on app.capture_embeddings to misura_worker;
create policy capture_embeddings_owner on app.capture_embeddings for all to misura_runtime
  using (user_id = (select auth.uid()))
  with check (user_id = (select auth.uid()));

alter table app.capture_scenarios enable row level security;
grant select, insert, update, delete on app.capture_scenarios to misura_worker;
create policy capture_scenarios_owner on app.capture_scenarios for all to misura_runtime
  using (user_id = (select auth.uid()))
  with check (user_id = (select auth.uid()));

alter table app.capture_term_sets enable row level security;
grant select, insert, update, delete on app.capture_term_sets to misura_worker;
create policy capture_term_sets_owner on app.capture_term_sets for all to misura_runtime
  using (user_id = (select auth.uid()))
  with check (user_id = (select auth.uid()));

alter table app.capture_terms enable row level security;
grant select, insert, update, delete on app.capture_terms to misura_worker;
create policy capture_terms_owner on app.capture_terms for all to misura_runtime
  using (user_id = (select auth.uid()))
  with check (user_id = (select auth.uid()));

alter table app.captures enable row level security;
grant select, insert, update, delete on app.captures to misura_worker;
create policy captures_owner on app.captures for all to misura_runtime
  using (user_id = (select auth.uid()))
  with check (user_id = (select auth.uid()));


alter table app.digest_reports enable row level security;
grant select, insert, update, delete on app.digest_reports to misura_worker;
create policy digest_reports_owner on app.digest_reports for all to misura_runtime
  using (user_id = (select auth.uid()))
  with check (user_id = (select auth.uid()));

alter table app.outbox_events enable row level security;
grant select, insert, update, delete on app.outbox_events to misura_worker;
create policy outbox_events_owner on app.outbox_events for all to misura_runtime
  using (user_id = (select auth.uid()))
  with check (user_id = (select auth.uid()));

alter table app.profiles enable row level security;
grant select, insert, update, delete on app.profiles to misura_worker;
create policy profiles_owner on app.profiles for all to misura_runtime
  using (user_id = (select auth.uid()))
  with check (user_id = (select auth.uid()));
