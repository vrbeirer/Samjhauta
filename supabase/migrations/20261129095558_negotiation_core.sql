alter table public.negotiations add column run_retryable boolean not null default false;
grant select (run_retryable) on public.negotiations to authenticated;

create function private.audit_negotiation_transition() returns trigger
language plpgsql security invoker set search_path = ''
as $$
begin
    insert into public.audit_log (negotiation_id, event_type, payload)
    values (new.id, 'state_transition', jsonb_build_object('from', old.state, 'to', new.state));
    return null;
end;
$$;
revoke all on function private.audit_negotiation_transition() from public, anon, authenticated;
grant execute on function private.audit_negotiation_transition() to service_role;
create trigger audit_negotiation_transition after update of state on public.negotiations
    for each row when (old.state is distinct from new.state)
    execute function private.audit_negotiation_transition();

create table public.negotiation_runs (
    id uuid primary key default gen_random_uuid(),
    negotiation_id uuid not null unique references public.negotiations (id) on delete cascade,
    grounding jsonb check (jsonb_typeof(grounding) = 'array'),
    available_at timestamptz default now(),
    lease_token uuid,
    failures integer not null default 0 check (failures between 0 and 3),
    check (lease_token is null or available_at is not null)
);

create index negotiation_runs_available_idx on public.negotiation_runs (available_at, id)
    where available_at is not null;

create table public.submission_replays (
    user_id uuid not null references auth.users (id) on delete cascade,
    idempotency_key uuid not null,
    negotiation_id uuid not null references public.negotiations (id) on delete cascade,
    request_hash text not null check (request_hash ~ '^[0-9a-f]{64}$'),
    response jsonb not null,
    primary key (user_id, idempotency_key)
);

create index submission_replays_negotiation_idx on public.submission_replays (negotiation_id);

alter table public.negotiation_runs enable row level security;
alter table public.submission_replays enable row level security;
revoke all on public.negotiation_runs, public.submission_replays
    from public, anon, authenticated, service_role;
grant select, insert, update on public.negotiation_runs to service_role;
grant select, insert on public.submission_replays to service_role;
grant usage on schema private to service_role;

-- Both write paths use this helper while holding the negotiation row lock.
create function private.ensure_negotiation_run(p_negotiation_id uuid) returns uuid
language plpgsql security invoker set search_path = ''
as $$
declare
    run_id uuid;
begin
    select id into run_id from public.negotiation_runs where negotiation_id = p_negotiation_id;
    if found then
        return run_id;
    end if;
    if (select count(*) from public.side_submissions where negotiation_id = p_negotiation_id) <> 2 then
        raise sqlstate 'PT409' using message = 'Both sides must submit first.';
    end if;
    update public.negotiations set state = 'BOTH_SIDES_SUBMITTED', updated_at = now()
    where id = p_negotiation_id and state = 'CREATED';
    update public.negotiations set state = 'VENDOR_GROUNDING', updated_at = now()
    where id = p_negotiation_id and state = 'BOTH_SIDES_SUBMITTED';
    if not exists (select 1 from public.negotiations where id = p_negotiation_id and state = 'VENDOR_GROUNDING') then
        raise sqlstate 'PT409' using message = 'Negotiation cannot be started.';
    end if;
    insert into public.negotiation_runs (negotiation_id) values (p_negotiation_id)
    returning id into run_id;
    return run_id;
end;
$$;
revoke all on function private.ensure_negotiation_run(uuid) from public, anon, authenticated;
grant execute on function private.ensure_negotiation_run(uuid) to service_role;

create function public.submit_negotiation_side(
    p_negotiation_id uuid, p_user_id uuid, p_key uuid,
    p_request_hash text, p_submission jsonb, p_blocked_field text
) returns jsonb
language plpgsql security invoker set search_path = ''
as $$
declare
    negotiation public.negotiations;
    caller_side public.negotiation_side;
    replay public.submission_replays;
    submitted public.side_submissions;
    result jsonb;
begin
    select n.* into negotiation from public.negotiations n
    join public.negotiation_members m on m.negotiation_id = n.id and m.user_id = p_user_id
    where n.id = p_negotiation_id and n.deleted_at is null for update of n;
    if not found then
        raise sqlstate 'PT404' using message = 'Negotiation unavailable.';
    end if;
    select side into strict caller_side from public.negotiation_members
    where negotiation_id = p_negotiation_id and user_id = p_user_id;

    if p_blocked_field is not null then
        insert into public.audit_log (negotiation_id, event_type, payload)
        values (p_negotiation_id, 'scope_guard', jsonb_build_object('boundary', 'input', 'field', p_blocked_field));
        return null;
    end if;

    -- The key belongs to the caller even across distinct negotiation rows.
    perform pg_advisory_xact_lock(hashtextextended(p_user_id::text || ':' || p_key::text, 0));
    select * into replay from public.submission_replays
    where user_id = p_user_id and idempotency_key = p_key;
    if found then
        if replay.negotiation_id <> p_negotiation_id or replay.request_hash <> p_request_hash then
            raise sqlstate 'PT409' using message = 'Idempotency key is already in use.';
        end if;
        return replay.response;
    end if;
    if negotiation.state <> 'CREATED' then
        raise sqlstate 'PT409' using message = 'Submissions are closed.';
    end if;

    submitted := jsonb_populate_record(null::public.side_submissions, p_submission);
    insert into public.side_submissions (
        negotiation_id, side, budget_paise, functions, required_functions,
        guest_count, minimum_guest_count, venue_preference, flexibility_notes
    ) values (
        p_negotiation_id, caller_side, submitted.budget_paise, submitted.functions,
        submitted.required_functions, submitted.guest_count, submitted.minimum_guest_count,
        submitted.venue_preference, submitted.flexibility_notes
    ) on conflict (negotiation_id, side) do update set
        budget_paise = excluded.budget_paise, functions = excluded.functions,
        required_functions = excluded.required_functions, guest_count = excluded.guest_count,
        minimum_guest_count = excluded.minimum_guest_count, venue_preference = excluded.venue_preference,
        flexibility_notes = excluded.flexibility_notes, submitted_at = statement_timestamp()
    returning * into submitted;

    if (select count(*) from public.side_submissions where negotiation_id = p_negotiation_id) = 2 then
        perform private.ensure_negotiation_run(p_negotiation_id);
    end if;

    result := to_jsonb(submitted) - 'negotiation_id';
    insert into public.submission_replays (user_id, idempotency_key, negotiation_id, request_hash, response)
    values (p_user_id, p_key, p_negotiation_id, p_request_hash, result);
    return result;
end;
$$;

create function public.start_negotiation(p_negotiation_id uuid, p_user_id uuid) returns jsonb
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
    update public.negotiation_runs set available_at = now(), failures = 0
    where id = run_id and available_at is null and failures = 3;
    if found then
        update public.negotiations set run_retryable = false, updated_at = now()
        where id = p_negotiation_id;
    end if;
    return (select jsonb_build_object('run_id', run_id, 'state', state)
            from public.negotiations where id = p_negotiation_id);
end;
$$;

create function public.claim_negotiation_run() returns jsonb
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
        'lease_token', claimed.lease_token, 'grounding', claimed.grounding,
        'city', (select city from public.negotiations where id = claimed.negotiation_id),
        'submissions', (select jsonb_agg(to_jsonb(s) - 'negotiation_id') from public.side_submissions s
                        where s.negotiation_id = claimed.negotiation_id),
        'rounds', (select coalesce(jsonb_agg(to_jsonb(r) - 'negotiation_id' order by round_number), '[]')
                   from public.negotiation_rounds r where r.negotiation_id = claimed.negotiation_id)
    );
end;
$$;

create function public.checkpoint_negotiation_run(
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

    if p_step = 'retry' then
        update public.negotiation_runs set failures = run.failures + 1, lease_token = null,
            available_at = case when run.failures < 2 then now() + interval '30 seconds' * (run.failures + 1) end
        where id = run.id;
        update public.negotiations set run_retryable = true, updated_at = now() where id = p_negotiation_id;
        return true;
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
        if (p_data ->> 'round_number')::integer is distinct from next_round or next_round > 5
           or (terminal_state is null and next_round = 5)
           or (terminal_state = 'FLAGGED_GAP' and next_round <> 5)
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

    update public.negotiation_runs set failures = 0,
        lease_token = case when terminal_state is null then p_lease_token end,
        available_at = case when terminal_state is null then now() + interval '3 minutes' end
    where id = run.id;
    return true;
end;
$$;

revoke all on function public.submit_negotiation_side(uuid, uuid, uuid, text, jsonb, text),
    public.start_negotiation(uuid, uuid), public.claim_negotiation_run(),
    public.checkpoint_negotiation_run(uuid, uuid, text, jsonb) from public, anon, authenticated, service_role;
grant execute on function public.submit_negotiation_side(uuid, uuid, uuid, text, jsonb, text),
    public.start_negotiation(uuid, uuid), public.claim_negotiation_run(),
    public.checkpoint_negotiation_run(uuid, uuid, text, jsonb) to service_role;
