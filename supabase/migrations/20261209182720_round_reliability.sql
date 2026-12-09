alter table public.negotiation_runs
    drop constraint negotiation_runs_model_attempts_check,
    add constraint negotiation_runs_nonnegative_attempts check (model_attempts >= 0),
    add column round_model_attempts integer not null default 0 check (round_model_attempts between 0 and 12),
    add column round_limit integer not null default 4 check (round_limit in (4, 5));

-- Preserve the previous cap for old runs that already committed a fourth round.
update public.negotiation_runs r
set round_limit = 5
where exists (
    select 1 from public.negotiation_rounds x
    where x.negotiation_id = r.negotiation_id and x.round_number = 4
);

-- Reopen the resume action for runs paused by the previously shared lifetime cap.
update public.negotiation_runs r set failures = 3, lease_token = null, available_at = null
from public.negotiations n
where n.id = r.negotiation_id and n.state = 'NEGOTIATING'
  and n.deleted_at is null and n.run_budget_exhausted;
update public.negotiations set run_retryable = true
where run_budget_exhausted and state = 'NEGOTIATING' and deleted_at is null;

create or replace function public.start_negotiation(p_negotiation_id uuid, p_user_id uuid) returns jsonb
language plpgsql security invoker set search_path = ''
as $$
declare
    run_id uuid;
begin
    perform 1 from public.negotiations n
    join public.negotiation_members m on m.negotiation_id = n.id and m.user_id = p_user_id
    where n.id = p_negotiation_id and n.deleted_at is null for update of n;
    if not found then
        raise sqlstate 'PT404' using message = 'Negotiation unavailable.';
    end if;
    run_id := private.ensure_negotiation_run(p_negotiation_id);
    -- A member can resume a paused run. Active work and backoff keep their schedule.
    update public.negotiation_runs set available_at = now(), failures = 0, round_model_attempts = 0
    where id = run_id and available_at is null and failures = 3;
    if found then
        update public.negotiations set run_retryable = false, run_budget_exhausted = false, updated_at = now()
        where id = p_negotiation_id;
    end if;
    return (select jsonb_build_object('run_id', run_id, 'state', state)
            from public.negotiations where id = p_negotiation_id);
end;
$$;

create or replace function public.claim_negotiation_run() returns jsonb
language plpgsql security invoker set search_path = ''
as $$
declare
    claimed public.negotiation_runs;
begin
    update public.negotiation_runs set lease_token = gen_random_uuid(),
        available_at = now() + interval '3 minutes'
    where id = (
        select r.id from public.negotiation_runs r
        join public.negotiations n on n.id = r.negotiation_id
        where r.available_at <= now() and n.deleted_at is null
          and n.state in ('VENDOR_GROUNDING', 'NEGOTIATING')
        order by r.available_at, r.id limit 1 for update of r skip locked
    ) returning * into claimed;
    if not found then
        return null;
    end if;
    return jsonb_build_object(
        'negotiation_id', claimed.negotiation_id, 'run_id', claimed.id,
        'lease_token', claimed.lease_token, 'grounding', claimed.grounding, 'round_limit', claimed.round_limit,
        'city', (select city from public.negotiations where id = claimed.negotiation_id),
        'submissions', (select jsonb_agg(to_jsonb(s) - 'negotiation_id') from public.side_submissions s
                        where s.negotiation_id = claimed.negotiation_id),
        'rounds', (select coalesce(jsonb_agg(to_jsonb(r) - 'negotiation_id' order by round_number), '[]')
                   from public.negotiation_rounds r where r.negotiation_id = claimed.negotiation_id)
    );
end;
$$;

create or replace function public.checkpoint_negotiation_run(
    p_negotiation_id uuid, p_lease_token uuid, p_step text, p_data jsonb
) returns boolean
language plpgsql security invoker set search_path = ''
as $$
declare
    negotiation public.negotiations;
    run public.negotiation_runs;
    next_round integer;
    terminal_state public.negotiation_state;
begin
    select * into negotiation from public.negotiations where id = p_negotiation_id
        and deleted_at is null and state in ('VENDOR_GROUNDING', 'NEGOTIATING') for update;
    if not found then
        return false;
    end if;
    select * into run from public.negotiation_runs where negotiation_id = p_negotiation_id
        and lease_token = p_lease_token and available_at > clock_timestamp() for update;
    if not found then
        return false;
    end if;

    if p_step = 'provider_unavailable' then
        update public.negotiation_runs set failures = 3, lease_token = null, available_at = null
        where id = run.id;
        update public.negotiations set run_retryable = true, run_budget_exhausted = true, updated_at = now()
        where id = p_negotiation_id;
        return true;
    elsif p_step = 'retry' then
        update public.negotiation_runs set failures = run.failures + 1, lease_token = null,
            available_at = case when run.failures < 2 then now() + interval '30 seconds' * (run.failures + 1) end
        where id = run.id;
        update public.negotiations set run_retryable = (run.failures >= 2), updated_at = now() where id = p_negotiation_id;
        return true;
    elsif p_step = 'unpriced' and negotiation.state = 'VENDOR_GROUNDING' and run.grounding is null then
        terminal_state := 'FLAGGED_GAP';
        update public.negotiations
        set state = terminal_state, run_retryable = false, updated_at = now(),
            outcome = jsonb_build_object(
                'conflicting_constraints', jsonb_build_array('venue'),
                'explanation', 'Verified venue prices are unavailable in this city for the requested functions. Samjhauta could not price a wedding plan from the available quotes.'
            )
        where id = p_negotiation_id;
    elsif p_step = 'grounding' and negotiation.state = 'VENDOR_GROUNDING' and run.grounding is null then
        if jsonb_typeof(p_data) is distinct from 'array' or jsonb_array_length(p_data) = 0 then
            raise sqlstate 'PT409' using message = 'Invalid grounding checkpoint.';
        end if;
        update public.negotiation_runs set grounding = p_data where id = run.id;
        update public.negotiations set state = 'NEGOTIATING', run_retryable = false, updated_at = now()
        where id = p_negotiation_id;
    elsif p_step = 'round' and negotiation.state = 'NEGOTIATING' then
        select coalesce(max(round_number), 0) + 1 into next_round from public.negotiation_rounds
        where negotiation_id = p_negotiation_id;
        terminal_state := (p_data ->> 'terminal_state')::public.negotiation_state;
        if (p_data ->> 'round_number')::integer is distinct from next_round or next_round > run.round_limit
           or (terminal_state is null and next_round = run.round_limit)
           or (terminal_state = 'FLAGGED_GAP' and next_round <> run.round_limit)
           or terminal_state not in ('ACCEPTED', 'FLAGGED_GAP') then
            raise sqlstate 'PT409' using message = 'Invalid round checkpoint.';
        end if;
        insert into public.negotiation_rounds (negotiation_id, round_number, proposal, side_reactions, mediator_note)
        values (p_negotiation_id, next_round, p_data -> 'proposal', p_data -> 'side_reactions', p_data ->> 'mediator_note');
        update public.negotiations set state = coalesce(terminal_state, state), run_retryable = false, updated_at = now(),
            outcome = nullif(p_data -> 'outcome', 'null'::jsonb) where id = p_negotiation_id;
    else
        raise sqlstate 'PT409' using message = 'Invalid negotiation checkpoint.';
    end if;

    update public.negotiation_runs set failures = 0, round_model_attempts = 0,
        lease_token = case when terminal_state is null then p_lease_token end,
        available_at = case when terminal_state is null then now() + interval '3 minutes' end
    where id = run.id;
    return true;
end;
$$;

create or replace function public.reserve_negotiation_model_attempt(
    p_negotiation_id uuid, p_lease_token uuid
) returns boolean
language plpgsql security invoker set search_path = ''
as $$
declare
    run public.negotiation_runs;
begin
    perform 1 from public.negotiations where id = p_negotiation_id
        and deleted_at is null and state = 'NEGOTIATING' for update;
    if not found then
        return false;
    end if;
    select * into run from public.negotiation_runs where negotiation_id = p_negotiation_id
        and lease_token = p_lease_token and available_at > clock_timestamp() for update;
    if not found then
        return false;
    end if;
    if run.round_model_attempts >= 12 then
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
