alter table public.negotiations add column host_name text
    check (host_name is null or char_length(btrim(host_name)) between 1 and 80);
grant select (host_name) on public.negotiations to authenticated;

create function public.create_named_negotiation(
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
    end if;
    return jsonb_set(result, '{negotiation,host_name}', coalesce(to_jsonb(p_host_name), 'null'::jsonb));
end;
$$;

create function public.preview_negotiation_invite(p_digest text)
returns jsonb language sql stable security invoker set search_path = ''
as $$
    select jsonb_build_object('host_name', n.host_name, 'side',
        case m.side when 'dulha' then 'dulhan' else 'dulha' end)
    from public.negotiation_invites i
    join public.negotiations n on n.id = i.negotiation_id
    join public.negotiation_members m on m.negotiation_id = n.id and m.user_id = n.created_by
    where i.token_digest = p_digest and i.revoked_at is null and i.redeemed_at is null
      and i.expires_at > now() and n.deleted_at is null and n.state = 'CREATED';
$$;

revoke all on function public.create_named_negotiation(uuid,text,public.negotiation_side,uuid,text,integer,text),
    public.preview_negotiation_invite(text) from public, anon, authenticated, service_role;
grant execute on function public.create_named_negotiation(uuid,text,public.negotiation_side,uuid,text,integer,text),
    public.preview_negotiation_invite(text) to service_role;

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
