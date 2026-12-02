create function public.create_negotiation_attempt(p_previous_id uuid, p_user_id uuid)
returns jsonb language plpgsql security invoker set search_path = ''
as $$
declare
    previous public.negotiations;
    successor public.negotiations;
    replayed boolean;
begin
    -- Serialize creation with the regular create RPC for this account.
    perform pg_advisory_xact_lock(hashtextextended(p_user_id::text, 0));
    select n.* into previous from public.negotiations n
    join public.negotiation_members m on m.negotiation_id = n.id and m.user_id = p_user_id
    where n.id = p_previous_id and n.deleted_at is null for update of n;
    if not found then
        raise sqlstate 'PT404' using message = 'Negotiation unavailable.';
    end if;
    if previous.state <> 'FLAGGED_GAP' then
        raise sqlstate 'PT409' using message = 'Only a flagged gap can start a fresh attempt.';
    end if;

    select * into successor from public.negotiations where previous_attempt_id = previous.id;
    replayed := found;
    if replayed then
        if successor.deleted_at is not null or not exists (
            select 1 from public.negotiation_members
            where negotiation_id = successor.id and user_id = p_user_id
        ) then
            raise sqlstate 'PT404' using message = 'Negotiation unavailable.';
        end if;
    else
        if (select count(*) from public.negotiations
            where created_by = p_user_id and created_at > now() - interval '24 hours') >= 5 then
            raise sqlstate 'PT429' using message = 'Negotiation creation limit reached.';
        end if;
        insert into public.negotiations (city, created_by, creation_key, previous_attempt_id)
        values (previous.city, p_user_id, gen_random_uuid(), previous.id)
        returning * into successor;
        insert into public.negotiation_members (negotiation_id, side, user_id)
        select successor.id, side, user_id from public.negotiation_members
        where negotiation_id = previous.id;
        if (select count(*) from public.negotiation_members where negotiation_id = successor.id) <> 2 then
            raise sqlstate 'PT409' using message = 'Both sides must be present to start a fresh attempt.';
        end if;
        insert into public.audit_log (negotiation_id, event_type, payload)
        values (successor.id, 'attempt_created', jsonb_build_object('previous_attempt_id', previous.id));
    end if;
    return jsonb_build_object('negotiation_id', successor.id, 'replayed', replayed);
end;
$$;

revoke all on function public.create_negotiation_attempt(uuid, uuid)
    from public, anon, authenticated, service_role;
grant execute on function public.create_negotiation_attempt(uuid, uuid) to service_role;
