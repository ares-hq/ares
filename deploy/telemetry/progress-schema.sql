-- Add only allowlisted aggregate counts to the existing public status table.
begin;
alter table public.oracle_pipeline_status
  add column progress_phase text check (progress_phase in
    ('starting', 'solving', 'prior', 'verifying', 'publishing', 'completed', 'failed')),
  add column events_attempted integer check (events_attempted between 0 and 10000),
  add column events_total integer check (events_total between 0 and 10000),
  add column events_solved integer check (events_solved between 0 and 10000),
  add column events_skipped integer check (events_skipped between 0 and 10000),
  add constraint oracle_progress_consistency check (
    num_nonnulls(progress_phase, events_attempted, events_total, events_solved, events_skipped) = 0
    or (
      num_nonnulls(progress_phase, events_attempted, events_total, events_solved, events_skipped) = 5
      and events_attempted <= events_total
      and events_attempted = events_solved + events_skipped
    )
  );
notify pgrst, 'reload schema';
commit;
