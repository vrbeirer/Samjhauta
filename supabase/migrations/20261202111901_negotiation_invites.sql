alter table public.negotiation_invites add column redeemed_by uuid;

create function public.redeem_negotiation_invite(p_digest text, p_user_id uuid)
returns jsonb language plpgsql security invoker set search_path = ''
as $$
declare
    target_id uuid;
    negotiation public.negotiations;
    invite public.negotiation_invites;
    assigned_side public.negotiation_side;
    redeemed_time timestamptz;
begin
    select negotiation_id into target_id from public.negotiation_invites
    where token_digest = p_digest;
    select * into negotiation from public.negotiations
    where id = target_id and deleted_at is null for update;
    if not found or negotiation.created_by = p_user_id then
        raise sqlstate 'PT404' using message = 'Invite unavailable.';
    end if;
    select * into strict invite from public.negotiation_invites
    where negotiation_id = target_id and token_digest = p_digest for update;
    select case side when 'dulha' then 'dulhan'::public.negotiation_side
                    else 'dulha'::public.negotiation_side end into strict assigned_side
    from public.negotiation_members where negotiation_id = target_id and user_id = negotiation.created_by;

    if invite.redeemed_by = p_user_id and exists (
        select 1 from public.negotiation_members where negotiation_id = target_id
        and user_id = p_user_id and side = assigned_side
    ) then
        return jsonb_build_object('negotiation_id', target_id, 'side', assigned_side);
    end if;
    redeemed_time := clock_timestamp();
    if invite.revoked_at is not null or invite.redeemed_at is not null
        or invite.expires_at <= redeemed_time or negotiation.state <> 'CREATED'
        or exists (select 1 from public.negotiation_members where negotiation_id = target_id
                   and (side = assigned_side or user_id = p_user_id)) then
        raise sqlstate 'PT404' using message = 'Invite unavailable.';
    end if;
    insert into public.negotiation_members (negotiation_id, side, user_id)
    values (target_id, assigned_side, p_user_id);
    update public.negotiation_invites set redeemed_by = p_user_id, redeemed_at = redeemed_time
    where id = invite.id;
    insert into public.audit_log (negotiation_id, event_type, payload)
    values (target_id, 'invite_redeemed', jsonb_build_object('side', assigned_side));
    return jsonb_build_object('negotiation_id', target_id, 'side', assigned_side);
end;
$$;

create function public.read_creator_invite(p_negotiation_id uuid, p_user_id uuid)
returns jsonb language sql security invoker set search_path = ''
as $$
    select jsonb_build_object(
        'creation_key', n.creation_key,
        'expires_at', i.expires_at,
        'status', case when i.id is null then 'unavailable'
                       when i.redeemed_at is not null then 'redeemed'
                       when i.revoked_at is not null then 'revoked'
                       when i.expires_at <= clock_timestamp() then 'expired'
                       else 'active' end
    )
    from public.negotiations n left join lateral (
        select * from public.negotiation_invites where negotiation_id = n.id
        order by created_at desc, id desc limit 1
    ) i on true
    where n.id = p_negotiation_id and n.created_by = p_user_id and n.deleted_at is null;
$$;

create function public.revoke_creator_invite(p_negotiation_id uuid, p_user_id uuid)
returns void language plpgsql security invoker set search_path = ''
as $$
begin
    perform 1 from public.negotiations where id = p_negotiation_id
        and created_by = p_user_id and deleted_at is null for update;
    if not found then
        raise sqlstate 'PT404' using message = 'Invite unavailable.';
    end if;
    update public.negotiation_invites set revoked_at = clock_timestamp()
    where negotiation_id = p_negotiation_id and revoked_at is null and redeemed_at is null;
    if found then
        insert into public.audit_log (negotiation_id, event_type, payload)
        values (p_negotiation_id, 'invite_revoked', '{"confirmed":true}');
    elsif not exists (select 1 from public.negotiation_invites
                      where negotiation_id = p_negotiation_id and revoked_at is not null) then
        raise sqlstate 'PT409' using message = 'Invite cannot be revoked.';
    end if;
end;
$$;

revoke all on function public.redeem_negotiation_invite(text, uuid),
    public.read_creator_invite(uuid, uuid), public.revoke_creator_invite(uuid, uuid)
    from public, anon, authenticated, service_role;
grant execute on function public.redeem_negotiation_invite(text, uuid),
    public.read_creator_invite(uuid, uuid), public.revoke_creator_invite(uuid, uuid)
    to service_role;
