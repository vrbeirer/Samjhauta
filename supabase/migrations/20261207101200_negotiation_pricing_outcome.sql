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

    if p_step = 'retry' then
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
