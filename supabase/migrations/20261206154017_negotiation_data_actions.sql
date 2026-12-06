create index negotiations_deleted_at_idx on public.negotiations (deleted_at, id)
    where deleted_at is not null;

create function public.confirm_negotiation_data_action(
    p_negotiation_id uuid, p_user_id uuid, p_action text
) returns void
language plpgsql security invoker set search_path = ''
as $$
declare
    actor_side public.negotiation_side;
    deletion_time timestamptz;
begin
    if p_action is null or p_action not in ('export', 'delete') then
        raise sqlstate 'PT422' using message = 'Unknown data action.';
    end if;
    select m.side into actor_side
    from public.negotiations n
    join public.negotiation_members m on m.negotiation_id = n.id and m.user_id = p_user_id
    where n.id = p_negotiation_id and n.deleted_at is null
    for update of n;
    if not found then
        raise sqlstate 'PT404' using message = 'Negotiation unavailable.';
    end if;

    if p_action = 'delete' then
        deletion_time := clock_timestamp();
        update public.negotiations n set deleted_at = deletion_time,
            updated_at = deletion_time, run_retryable = false
        where n.id = p_negotiation_id;
        update public.negotiation_invites set revoked_at = deletion_time
        where negotiation_id = p_negotiation_id and redeemed_at is null and revoked_at is null;
        update public.negotiation_runs set available_at = null, lease_token = null
        where negotiation_id = p_negotiation_id;
    end if;

    insert into public.audit_log (negotiation_id, event_type, payload)
    values (p_negotiation_id, 'negotiation_' || p_action, jsonb_build_object(
        'actor_side', actor_side, 'authorization', 'allowed', 'confirmed', true,
        'result', case when p_action = 'delete' then 'soft_deleted' else 'prepared' end
    ));
end;
$$;

create function public.audit_negotiation_agent_filters(
    p_negotiation_id uuid, p_lease_token uuid, p_filters text[], p_version text, p_boundary text
) returns boolean
language plpgsql security invoker set search_path = ''
as $$
begin
    perform 1 from public.negotiations
    where id = p_negotiation_id and deleted_at is null and state = 'NEGOTIATING' for update;
    if not found then
        return false;
    end if;
    perform 1 from public.negotiation_runs
    where negotiation_id = p_negotiation_id and lease_token = p_lease_token
        and available_at > clock_timestamp() for update;
    if not found then
        return false;
    end if;
    insert into public.audit_log (negotiation_id, event_type, payload)
    select p_negotiation_id, filter_name,
        jsonb_build_object('boundary', p_boundary, 'filter_version', p_version)
    from unnest(p_filters) as filter_name
    where filter_name in ('scope_guard', 'abuse_filter') and p_boundary in ('input', 'output');
    return true;
end;
$$;

create function public.purge_deleted_negotiations() returns integer
language sql security invoker set search_path = ''
as $$
    with expired as (
        select id from public.negotiations
        where deleted_at <= now() - interval '720 hours'
        order by deleted_at, id limit 1000 for update skip locked
    ), purged as (
        delete from public.negotiations n using expired
        where n.id = expired.id returning n.id
    )
    select count(*)::integer from purged;
$$;

revoke all on function public.confirm_negotiation_data_action(uuid, uuid, text),
    public.audit_negotiation_agent_filters(uuid, uuid, text[], text, text),
    public.purge_deleted_negotiations() from public, anon, authenticated, service_role;
grant execute on function public.confirm_negotiation_data_action(uuid, uuid, text),
    public.audit_negotiation_agent_filters(uuid, uuid, text[], text, text),
    public.purge_deleted_negotiations() to service_role;

create extension if not exists pg_cron with schema pg_catalog;
select cron.schedule('samjhauta-purge-negotiations', '17 * * * *',
    'select public.purge_deleted_negotiations()');
