-- Public, read-only operational summary. Does not change any existing data/table.
begin;
create table public.oracle_pipeline_status (
  job text primary key check (job in ('recent', 'full')),
  state text not null check (state in ('idle', 'running', 'waiting', 'failed', 'unknown')),
  observed_at timestamptz not null,
  next_run_at timestamptz,
  started_at timestamptz,
  finished_at timestamptz,
  last_result text check (last_result in ('success', 'failed')),
  expected_seconds integer check (expected_seconds between 5 and 3600),
  release_tag text check (release_tag ~ '^build-[0-9]{1,12}$'),
  release_commit text check (release_commit ~ '^[a-f0-9]{40}$'),
  installed_at timestamptz
);
alter table public.oracle_pipeline_status enable row level security;
revoke all on public.oracle_pipeline_status from public, anon, authenticated, service_role;
grant select on public.oracle_pipeline_status to anon, authenticated;
grant select, insert, update on public.oracle_pipeline_status to service_role;
create policy oracle_pipeline_public_read on public.oracle_pipeline_status
  for select to anon, authenticated using (true);
notify pgrst, 'reload schema';
commit;
