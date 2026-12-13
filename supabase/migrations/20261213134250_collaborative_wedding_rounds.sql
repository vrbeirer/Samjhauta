alter table public.negotiations drop constraint negotiations_decision_version_check;
alter table public.negotiations add constraint negotiations_decision_version_check
    check (decision_version in (1, 2, 3));
alter table public.negotiations alter column decision_version set default 3;
alter table public.negotiations add column wedding_rounds jsonb not null default '[]'
    check (jsonb_typeof(wedding_rounds) = 'array' and jsonb_array_length(wedding_rounds) <= 4);
alter table public.side_submissions add column wedding_preferences jsonb
    check (jsonb_typeof(wedding_preferences) = 'object');
grant select (decision_version, wedding_rounds) on public.negotiations to authenticated;

create function public.save_wedding_round(p_negotiation_id uuid, p_lease_token uuid, p_round jsonb)
returns boolean language plpgsql security invoker set search_path = '' as $$
declare
    attempt public.negotiations;
    run public.negotiation_runs;
begin
    select * into attempt from public.negotiations where id = p_negotiation_id and deleted_at is null
        and decision_version = 3 and state in ('VENDOR_GROUNDING', 'NEGOTIATING') for update;
    if not found then
        return false;
    end if;
    select * into run from public.negotiation_runs where negotiation_id = attempt.id
        and lease_token = p_lease_token and available_at > clock_timestamp() for update;
    if not found then
        return false;
    end if;
    if jsonb_array_length(attempt.wedding_rounds) >= 4
        or (p_round ->> 'number')::integer is distinct from jsonb_array_length(attempt.wedding_rounds) + 1
        or (p_round -> 'responses') is distinct from '{}'::jsonb then
        raise sqlstate 'PT409' using message = 'Invalid next proposal.';
    end if;
    update public.negotiations set wedding_rounds = wedding_rounds || jsonb_build_array(p_round),
        state = 'NEGOTIATING', run_retryable = false, updated_at = now() where id = attempt.id;
    update public.negotiation_runs set lease_token = null, available_at = null,
        failures = 0, execution_attempts = 0 where id = run.id;
    return true;
end;
$$;

create function public.respond_to_wedding_round(
    p_negotiation_id uuid, p_user_id uuid, p_number integer, p_response jsonb
) returns jsonb language plpgsql security invoker set search_path = '' as $$
declare
    attempt public.negotiations;
    caller_side text;
    round_index integer;
    current_round jsonb;
    responses jsonb;
    proposal jsonb;
    decided public.negotiation_state;
    legacy_outcome jsonb;
    result_kind text;
    total bigint;
    function_count integer;
begin
    select n.* into attempt from public.negotiations n
    join public.negotiation_members m on m.negotiation_id = n.id
    where n.id = p_negotiation_id and m.user_id = p_user_id and n.deleted_at is null for update of n;
    if not found then
        raise sqlstate 'PT404' using message = 'Negotiation unavailable.';
    end if;
    select side::text into strict caller_side from public.negotiation_members
        where negotiation_id = attempt.id and user_id = p_user_id;
    round_index := jsonb_array_length(attempt.wedding_rounds) - 1;
    if p_number <> round_index + 1 or round_index < 0 or attempt.decision_version <> 3 then
        raise sqlstate 'PT409' using message = 'This proposal has changed. Refresh to see the current round.';
    end if;
    current_round := attempt.wedding_rounds -> round_index;
    responses := current_round -> 'responses';
    if responses ? caller_side then
        if responses -> caller_side = p_response then
            return jsonb_build_object('state', attempt.state);
        end if;
        raise sqlstate 'PT409' using message = 'Your response for this proposal is already saved.';
    end if;
    if attempt.state <> 'NEGOTIATING'
        or p_response ->> 'action' not in ('confirm', 'revise')
        or p_response ->> 'action' is null then
        raise sqlstate 'PT409' using message = 'This proposal is closed.';
    end if;
    proposal := current_round -> 'proposal';
    if p_response ->> 'action' = 'confirm' and
        (proposal ->> 'can_confirm')::boolean is distinct from true then
        raise sqlstate 'PT409' using message = 'Revise the limits before confirming this proposal.';
    end if;
    responses := responses || jsonb_build_object(caller_side, p_response);
    current_round := jsonb_set(current_round, '{responses}', responses);
    update public.negotiations set wedding_rounds = jsonb_set(wedding_rounds, array[round_index::text], current_round),
        updated_at = now() where id = attempt.id;

    if not (responses ? 'dulhan' and responses ? 'dulha') then
        return jsonb_build_object('state', attempt.state);
    end if;

    if responses -> 'dulhan' ->> 'action' = 'confirm' and responses -> 'dulha' ->> 'action' = 'confirm' then
        decided := 'ACCEPTED';
        result_kind := 'fit';
        total := (proposal ->> 'total_paise')::bigint;
        function_count := jsonb_array_length(proposal -> 'functions');
        -- The old API requires function allocations. Distribute shared costs consistently for legacy clients.
        legacy_outcome := jsonb_build_object(
            'allocations_paise', (select jsonb_object_agg(f, total / function_count +
                case when i <= total % function_count then 1 else 0 end)
                from jsonb_array_elements_text(proposal -> 'functions') with ordinality as functions(f, i)),
            'total_paise', total, 'dulha_contribution_paise', proposal -> 'contributions_paise' -> 'dulha',
            'dulhan_contribution_paise', proposal -> 'contributions_paise' -> 'dulhan',
            'guest_count', proposal -> 'guests', 'venue_type', left(proposal ->> 'venue', 120),
            'cost_basis', 'function_estimate'
        );
    elsif p_number = 4 then
        decided := 'FLAGGED_GAP';
        result_kind := 'conflict';
        legacy_outcome := '{"conflicting_constraints":["venue"],"explanation":"Both families did not confirm the same proposal within four rounds."}'::jsonb;
    else
        update public.negotiation_runs set available_at = now(), queued_at = now(), failures = 0,
            execution_attempts = 0, lease_token = null where negotiation_id = attempt.id;
        return jsonb_build_object('state', attempt.state);
    end if;

    update public.negotiations set state = decided, outcome = legacy_outcome, updated_at = now()
        where id = attempt.id;
    insert into public.audit_log (negotiation_id, event_type, payload)
    values (attempt.id, 'result_reached', jsonb_build_object('kind', result_kind));
    return jsonb_build_object('state', decided);
end;
$$;

revoke all on function public.save_wedding_round(uuid, uuid, jsonb),
    public.respond_to_wedding_round(uuid, uuid, integer, jsonb) from public, anon, authenticated;
grant execute on function public.save_wedding_round(uuid, uuid, jsonb),
    public.respond_to_wedding_round(uuid, uuid, integer, jsonb) to service_role;

create or replace function public.submit_negotiation_side(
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
        guest_count, minimum_guest_count, venue_preference, flexibility_notes, wedding_preferences
    ) values (
        p_negotiation_id, caller_side, submitted.budget_paise, submitted.functions,
        submitted.required_functions, submitted.guest_count, submitted.minimum_guest_count,
        submitted.venue_preference, submitted.flexibility_notes, submitted.wedding_preferences
    ) on conflict (negotiation_id, side) do update set
        budget_paise = excluded.budget_paise, functions = excluded.functions,
        required_functions = excluded.required_functions, guest_count = excluded.guest_count,
        minimum_guest_count = excluded.minimum_guest_count, venue_preference = excluded.venue_preference,
        flexibility_notes = excluded.flexibility_notes, wedding_preferences = excluded.wedding_preferences, submitted_at = statement_timestamp()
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

create or replace function public.claim_negotiation_run() returns jsonb
language plpgsql security invoker set search_path = '' as $$
declare
    claimed public.negotiation_runs;
begin
    update public.negotiation_runs r set lease_token = gen_random_uuid(),
        available_at = now() + interval '3 minutes', claimed_at = now(),
        execution_attempts = case when candidate.decision_version in (2, 3)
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
        'wedding_rounds', (select wedding_rounds from public.negotiations where id = claimed.negotiation_id),
        'city', (select city from public.negotiations where id = claimed.negotiation_id),
        'submissions', (select jsonb_agg(to_jsonb(s) - 'negotiation_id') from public.side_submissions s
                        where s.negotiation_id = claimed.negotiation_id),
        'rounds', (select coalesce(jsonb_agg(to_jsonb(r) - 'negotiation_id' order by round_number), '[]')
                   from public.negotiation_rounds r where r.negotiation_id = claimed.negotiation_id)
    );
end;
$$;

create or replace function public.retry_negotiation_decision(p_negotiation_id uuid, p_lease_token uuid)
returns boolean
language plpgsql security invoker set search_path = '' as $$
declare
    run public.negotiation_runs;
begin
    perform 1 from public.negotiations where id = p_negotiation_id and deleted_at is null
        and decision_version in (2, 3) and state in ('VENDOR_GROUNDING', 'NEGOTIATING') for update;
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
