alter table public.negotiation_members add column display_name text
    check (display_name is null or char_length(btrim(display_name)) between 1 and 80);

update public.negotiation_members m set display_name = n.host_name
from public.negotiations n
where n.id = m.negotiation_id and n.host_name is not null and m.user_id = n.created_by
    and n.previous_attempt_id is null;

create function public.redeem_named_negotiation_invite(p_digest text, p_user_id uuid, p_display_name text)
returns jsonb language plpgsql security invoker set search_path = ''
as $$
declare
    membership jsonb;
begin
    membership := public.redeem_negotiation_invite(p_digest, p_user_id);
    update public.negotiation_members
    set display_name = p_display_name
    where negotiation_id = (membership->>'negotiation_id')::uuid
        and user_id = p_user_id and display_name is null;
    return membership;
end;
$$;

create function public.negotiation_member_names(p_user_id uuid, p_ids uuid[])
returns jsonb language sql stable security invoker set search_path = ''
as $$
    select coalesce(jsonb_object_agg(negotiation_id, names), '{}'::jsonb)
    from (
        select n.id as negotiation_id, jsonb_object_agg(m.side, m.display_name) as names
        from public.negotiations n
        join public.negotiation_members caller on caller.negotiation_id = n.id and caller.user_id = p_user_id
        join public.negotiation_members m on m.negotiation_id = n.id and m.display_name is not null
        where n.id = any(p_ids) and n.deleted_at is null
        group by n.id
    ) member_names;
$$;

revoke all on function public.redeem_named_negotiation_invite(text, uuid, text),
    public.negotiation_member_names(uuid, uuid[]) from public, anon, authenticated, service_role;
grant execute on function public.redeem_named_negotiation_invite(text, uuid, text),
    public.negotiation_member_names(uuid, uuid[]) to service_role;

create or replace function public.create_named_negotiation(
    p_user_id uuid, p_city text, p_side public.negotiation_side, p_key uuid,
    p_invite_digest text, p_invite_ttl_seconds integer, p_host_name text
) returns jsonb language plpgsql security invoker set search_path = ''
as $$
declare
    result jsonb;
    target uuid;
begin
    result := public.create_negotiation(p_user_id, p_city, p_side, p_key,
        p_invite_digest, p_invite_ttl_seconds);
    target := (result #>> '{negotiation,id}')::uuid;
    if (result->>'replayed')::boolean then
        if exists (select 1 from public.negotiations where id = target and host_name is distinct from p_host_name) then
            raise sqlstate 'PT409' using message = 'Idempotency key is already in use.';
        end if;
    else
        update public.negotiations set host_name = p_host_name where id = target;
        update public.negotiation_members set display_name = p_host_name
        where negotiation_id = target and user_id = p_user_id;
    end if;
    return jsonb_set(result, '{negotiation,host_name}', coalesce(to_jsonb(p_host_name), 'null'::jsonb));
end;
$$;

create or replace function public.create_negotiation_attempt(p_previous_id uuid, p_user_id uuid)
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
        insert into public.negotiations (city, created_by, creation_key, previous_attempt_id, host_name)
        values (previous.city, p_user_id, gen_random_uuid(), previous.id, previous.host_name)
        returning * into successor;
        insert into public.negotiation_members (negotiation_id, side, user_id, display_name)
        select successor.id, side, user_id, display_name from public.negotiation_members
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
