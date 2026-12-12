-- Completed attempts retain their stored results and all attempts retain saved rounds.
alter table public.negotiations
    add column decision_version smallint not null default 1 check (decision_version in (1, 2)),
    add column result_facts jsonb check (jsonb_typeof(result_facts) = 'object'),
    add column submitted_sides smallint not null default 0 check (submitted_sides between 0 and 2);
alter table public.negotiations alter column decision_version set default 2;
grant select (submitted_sides, result_facts) on public.negotiations to authenticated;
update public.negotiations set decision_version = 2 where state not in ('ACCEPTED', 'FLAGGED_GAP');

update public.negotiations n set submitted_sides = s.total
from (select negotiation_id, count(*)::smallint as total from public.side_submissions group by negotiation_id) s
where n.id = s.negotiation_id;

alter table public.negotiation_runs
    add column queued_at timestamptz not null default now(),
    add column claimed_at timestamptz,
    add column active_lease boolean generated always as (lease_token is not null) stored,
    add column execution_attempts smallint not null default 0 check (execution_attempts between 0 and 3),
    add column resume_count smallint not null default 0 check (resume_count between 0 and 1);
grant select (negotiation_id, queued_at, claimed_at, active_lease, available_at, execution_attempts, resume_count)
    on public.negotiation_runs to authenticated;
create policy negotiation_member_progress on public.negotiation_runs for select to authenticated
    using (private.member_side(negotiation_id) is not null);

create function private.log_negotiation_created() returns trigger
language plpgsql security invoker set search_path = '' as $$
begin
    insert into public.audit_log (negotiation_id, event_type)
    values (new.id, 'attempt_created');
    return null;
end;
$$;

create function private.log_negotiation_submission() returns trigger
language plpgsql security invoker set search_path = '' as $$
begin
    update public.negotiations set submitted_sides = submitted_sides + 1
    where id = new.negotiation_id;
    insert into public.audit_log (negotiation_id, event_type)
    values (new.negotiation_id, 'submission_saved');
    return null;
end;
$$;

revoke all on function private.log_negotiation_created(), private.log_negotiation_submission()
    from public, anon, authenticated;
create trigger negotiation_created after insert on public.negotiations
    for each row execute function private.log_negotiation_created();
create trigger negotiation_submission_saved after insert on public.side_submissions
    for each row execute function private.log_negotiation_submission();

create or replace function public.claim_negotiation_run() returns jsonb
language plpgsql security invoker set search_path = '' as $$
declare
    claimed public.negotiation_runs;
begin
    update public.negotiation_runs r set lease_token = gen_random_uuid(),
        available_at = now() + interval '3 minutes', claimed_at = now(),
        execution_attempts = case when candidate.decision_version = 2
            then r.execution_attempts + 1 else r.execution_attempts end
    from (
        select r.id, n.decision_version from public.negotiation_runs r
        join public.negotiations n on n.id = r.negotiation_id
        where r.available_at <= now() and n.deleted_at is null
          and n.state in ('VENDOR_GROUNDING', 'NEGOTIATING')
          and (n.decision_version = 1 or r.execution_attempts < 3)
        order by r.available_at, r.id limit 1 for update of r skip locked
    ) candidate where r.id = candidate.id returning r.* into claimed;
    if not found then
        return null;
    end if;
    return jsonb_build_object(
        'negotiation_id', claimed.negotiation_id, 'run_id', claimed.id,
        'lease_token', claimed.lease_token, 'grounding', claimed.grounding,
        'round_limit', claimed.round_limit,
        'decision_version', (select decision_version from public.negotiations where id = claimed.negotiation_id),
        'city', (select city from public.negotiations where id = claimed.negotiation_id),
        'submissions', (select jsonb_agg(to_jsonb(s) - 'negotiation_id') from public.side_submissions s
                        where s.negotiation_id = claimed.negotiation_id),
        'rounds', (select coalesce(jsonb_agg(to_jsonb(r) - 'negotiation_id' order by round_number), '[]')
                   from public.negotiation_rounds r where r.negotiation_id = claimed.negotiation_id)
    );
end;
$$;

create or replace function public.start_negotiation(p_negotiation_id uuid, p_user_id uuid) returns jsonb
language plpgsql security invoker set search_path = '' as $$
declare
    negotiation public.negotiations;
    run public.negotiation_runs;
begin
    select n.* into negotiation from public.negotiations n
    join public.negotiation_members m on m.negotiation_id = n.id and m.user_id = p_user_id
    where n.id = p_negotiation_id and n.deleted_at is null for update of n;
    if not found then
        raise sqlstate 'PT404' using message = 'Negotiation unavailable.';
    end if;
    perform private.ensure_negotiation_run(p_negotiation_id);
    select * into strict run from public.negotiation_runs where negotiation_id = p_negotiation_id for update;
    if negotiation.state in ('VENDOR_GROUNDING', 'NEGOTIATING') and (
        (run.available_at is null and run.failures = 3) or
        (run.available_at <= now() and (
            run.execution_attempts = 3 or
            greatest(run.claimed_at, run.queued_at) < now() - interval '4 minutes'
        ))
    ) then
        if run.resume_count >= 1 then
            raise sqlstate 'PT409' using message = 'The resume limit has been reached.';
        end if;
        update public.negotiation_runs set available_at = now(), queued_at = now(),
            lease_token = null, failures = 0, round_model_attempts = 0,
            execution_attempts = 0, resume_count = run.resume_count + 1
        where id = run.id;
        update public.negotiations set run_retryable = false, run_budget_exhausted = false,
            updated_at = now() where id = p_negotiation_id;
    end if;
    return (select jsonb_build_object('run_id', run.id, 'state', state)
            from public.negotiations where id = p_negotiation_id);
end;
$$;

create function public.finish_negotiation_decision(
    p_negotiation_id uuid, p_lease_token uuid, p_kind text, p_outcome jsonb, p_facts jsonb
) returns boolean
language plpgsql security invoker set search_path = '' as $$
declare
    run public.negotiation_runs;
begin
    if p_kind is null or p_kind not in ('fit', 'conflict', 'unpriced') or
       jsonb_typeof(p_outcome) is distinct from 'object' or
       jsonb_typeof(p_facts) is distinct from 'object' or
       p_facts ->> 'kind' is distinct from p_kind then
        raise sqlstate 'PT409' using message = 'Invalid negotiation decision.';
    end if;
    perform 1 from public.negotiations where id = p_negotiation_id and deleted_at is null
        and decision_version = 2 and state in ('VENDOR_GROUNDING', 'NEGOTIATING') for update;
    if not found then
        return false;
    end if;
    select * into run from public.negotiation_runs where negotiation_id = p_negotiation_id
        and lease_token = p_lease_token and available_at > clock_timestamp() for update;
    if not found then
        return false;
    end if;
    update public.negotiations set
        state = case when p_kind = 'fit' then 'ACCEPTED'::public.negotiation_state
            else 'FLAGGED_GAP'::public.negotiation_state end,
        outcome = p_outcome, result_facts = p_facts,
        run_retryable = false, run_budget_exhausted = false, updated_at = now()
    where id = p_negotiation_id;
    update public.negotiation_runs set available_at = null, lease_token = null, failures = 0
    where id = run.id;
    insert into public.audit_log (negotiation_id, event_type, payload)
    values (p_negotiation_id, 'result_reached', jsonb_build_object('kind', p_kind));
    return true;
end;
$$;

create function public.retry_negotiation_decision(p_negotiation_id uuid, p_lease_token uuid)
returns boolean
language plpgsql security invoker set search_path = '' as $$
declare
    run public.negotiation_runs;
begin
    perform 1 from public.negotiations where id = p_negotiation_id and deleted_at is null
        and decision_version = 2 and state in ('VENDOR_GROUNDING', 'NEGOTIATING') for update;
    if not found then
        return false;
    end if;
    select * into run from public.negotiation_runs where negotiation_id = p_negotiation_id
        and lease_token = p_lease_token and available_at > clock_timestamp() for update;
    if not found then
        return false;
    end if;
    update public.negotiation_runs set failures = run.execution_attempts, lease_token = null,
        available_at = case when run.execution_attempts < 3 then now() + make_interval(secs => run.execution_attempts * 15) end
    where id = run.id;
    update public.negotiations set run_retryable = run.execution_attempts >= 3, updated_at = now()
    where id = p_negotiation_id;
    insert into public.audit_log (negotiation_id, event_type)
    values (p_negotiation_id, 'decision_retry');
    return true;
end;
$$;

create table public.negotiation_feedback (
    negotiation_id uuid not null references public.negotiations(id) on delete cascade,
    user_id uuid not null references auth.users(id) on delete cascade,
    helpful boolean not null,
    comment text check (char_length(comment) between 1 and 240 and comment !~ E'[\\r\\n]'),
    created_at timestamptz not null default now(),
    primary key (negotiation_id, user_id)
);
alter table public.negotiation_feedback enable row level security;
revoke all on public.negotiation_feedback from public, anon, authenticated, service_role;
grant select, insert on public.negotiation_feedback to service_role;

create function public.save_negotiation_feedback(
    p_negotiation_id uuid, p_user_id uuid, p_helpful boolean, p_comment text
) returns void
language plpgsql security invoker set search_path = '' as $$
begin
    perform 1 from public.negotiations n join public.negotiation_members m on m.negotiation_id = n.id
    where n.id = p_negotiation_id and m.user_id = p_user_id and n.deleted_at is null
        and n.state in ('ACCEPTED', 'FLAGGED_GAP') for update of n;
    if not found then
        raise sqlstate 'PT404' using message = 'Negotiation unavailable.';
    end if;
    insert into public.negotiation_feedback (negotiation_id, user_id, helpful, comment)
    values (p_negotiation_id, p_user_id, p_helpful, p_comment) on conflict do nothing;
end;
$$;

create view public.negotiation_funnel with (security_invoker = true) as
with recent_attempts as (
    select negotiation_id from public.audit_log
    where event_type = 'attempt_created' and created_at >= now() - interval '30 days'
)
select count(*) filter (where event_type = 'attempt_created') as created,
    count(distinct a.negotiation_id) filter (where event_type = 'submission_saved') as started,
    count(*) filter (where event_type = 'state_transition' and payload ->> 'to' = 'VENDOR_GROUNDING') as frozen,
    count(*) filter (where event_type = 'result_reached') as completed,
    count(*) filter (where event_type = 'result_reached' and payload ->> 'kind' = 'fit') as fit,
    count(*) filter (where event_type = 'result_reached' and payload ->> 'kind' = 'conflict') as conflict,
    count(*) filter (where event_type = 'result_reached' and payload ->> 'kind' = 'unpriced') as unpriced
from recent_attempts r join public.audit_log a using (negotiation_id);
revoke all on public.negotiation_funnel from public, anon, authenticated, service_role;
grant select on public.negotiation_funnel to service_role;

create index audit_log_negotiation_events_time_idx on public.audit_log (created_at desc)
    where event_type in ('attempt_created', 'submission_saved', 'state_transition',
        'result_reached', 'decision_retry', 'model_budget_exhausted');

create function public.negotiation_operator_status() returns jsonb
language sql stable security invoker set search_path = '' as $$
    select jsonb_build_object(
        'queue_depth', (select count(*) from public.negotiation_runs r join public.negotiations n
            on r.negotiation_id = n.id where n.deleted_at is null
            and n.state in ('VENDOR_GROUNDING', 'NEGOTIATING')
            and r.available_at is not null and r.execution_attempts < 3
            and (not r.active_lease or r.available_at <= now())),
        'last_worker_claim_at', (select max(claimed_at) from public.negotiation_runs),
        'retries_last_24h', (select count(*) from public.audit_log where event_type = 'decision_retry'
            and created_at > now() - interval '24 hours'),
        'last_errors', coalesce((select jsonb_agg(to_jsonb(e) order by e.created_at desc)
            from (select event_type as code, created_at from public.audit_log
                where event_type in ('decision_retry', 'model_budget_exhausted')
                order by created_at desc limit 10) e), '[]'::jsonb)
    );
$$;

revoke all on function public.finish_negotiation_decision(uuid, uuid, text, jsonb, jsonb),
    public.retry_negotiation_decision(uuid, uuid), public.save_negotiation_feedback(uuid, uuid, boolean, text),
    public.negotiation_operator_status() from public, anon, authenticated;
grant execute on function public.finish_negotiation_decision(uuid, uuid, text, jsonb, jsonb),
    public.retry_negotiation_decision(uuid, uuid), public.save_negotiation_feedback(uuid, uuid, boolean, text),
    public.negotiation_operator_status() to service_role;

create or replace function public.reserve_negotiation_model_attempt(
    p_negotiation_id uuid, p_lease_token uuid
) returns boolean
language plpgsql security invoker set search_path = ''
as $$
declare
    run public.negotiation_runs;
begin
    perform 1 from public.negotiations where id = p_negotiation_id
        and deleted_at is null and decision_version = 1 and state = 'NEGOTIATING' for update;
    if not found then
        return false;
    end if;
    select * into run from public.negotiation_runs where negotiation_id = p_negotiation_id
        and lease_token = p_lease_token and available_at > clock_timestamp() for update;
    if not found then
        return false;
    end if;
    if run.model_attempts >= 64 or run.round_model_attempts >= 12 then
        update public.negotiation_runs set available_at = null, lease_token = null, failures = 3
        where id = run.id;
        update public.negotiations set run_retryable = true, run_budget_exhausted = true, updated_at = now()
        where id = p_negotiation_id;
        insert into public.audit_log (negotiation_id, event_type, payload)
        values (p_negotiation_id, 'model_budget_exhausted', jsonb_build_object('model_attempts', run.model_attempts));
        return false;
    end if;
    update public.negotiation_runs set model_attempts = run.model_attempts + 1,
        round_model_attempts = run.round_model_attempts + 1 where id = run.id;
    return true;
end;
$$;
