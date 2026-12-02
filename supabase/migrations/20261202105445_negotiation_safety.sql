create table private.negotiation_request_limits (
    key text primary key check (key ~ '^[0-9a-f]{64}$'),
    recent_requests timestamptz[] not null check (cardinality(recent_requests) between 1 and 10)
);
alter table private.negotiation_request_limits enable row level security;
grant select, insert, update on private.negotiation_request_limits to service_role;

create function public.limit_negotiation_request(p_key text) returns void
language plpgsql security invoker set search_path = ''
as $$
declare
    requested_at timestamptz;
    recent timestamptz[];
begin
    perform pg_advisory_xact_lock(hashtextextended(p_key, 6));
    requested_at := clock_timestamp();
    select array(
        select request_time from private.negotiation_request_limits l,
            unnest(l.recent_requests) as requests(request_time)
        where l.key = p_key and request_time > requested_at - interval '1 hour'
    ) into recent;
    if cardinality(recent) >= 10 then
        raise sqlstate 'PT429' using message = 'Negotiation request limit reached.';
    end if;
    insert into private.negotiation_request_limits (key, recent_requests)
    values (p_key, array_append(recent, requested_at))
    on conflict (key) do update set recent_requests = excluded.recent_requests;
end;
$$;

create function public.audit_submission_filters(
    p_negotiation_id uuid, p_user_id uuid, p_hits jsonb, p_version text
) returns void
language plpgsql security invoker set search_path = ''
as $$
begin
    perform 1 from public.negotiations n
    join public.negotiation_members m on m.negotiation_id = n.id and m.user_id = p_user_id
    where n.id = p_negotiation_id and n.deleted_at is null for update of n;
    if not found then
        raise sqlstate 'PT404' using message = 'Negotiation unavailable.';
    end if;
    insert into public.audit_log (negotiation_id, event_type, payload)
    select p_negotiation_id, hit.filter_name,
        jsonb_build_object('boundary', 'input', 'field', hit.field, 'filter_version', p_version)
    from jsonb_to_recordset(p_hits) as hit(filter_name text, field text)
    where hit.filter_name in ('scope_guard', 'abuse_filter')
        and hit.field in ('venue_preference', 'flexibility_notes');
end;
$$;

alter table public.negotiation_runs add column model_attempts integer not null default 0
    check (model_attempts between 0 and 64);
alter table public.negotiations add column run_budget_exhausted boolean not null default false;
grant select (run_budget_exhausted) on public.negotiations to authenticated;

create function public.reserve_negotiation_model_attempt(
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
    if run.model_attempts = 64 then
        update public.negotiation_runs set available_at = null, lease_token = null, failures = 0
        where id = run.id;
        update public.negotiations set run_retryable = false, run_budget_exhausted = true, updated_at = now()
        where id = p_negotiation_id;
        insert into public.audit_log (negotiation_id, event_type, payload)
        values (p_negotiation_id, 'model_budget_exhausted', jsonb_build_object('model_attempts', run.model_attempts));
        return false;
    end if;
    update public.negotiation_runs set model_attempts = run.model_attempts + 1 where id = run.id;
    return true;
end;
$$;

revoke all on function public.limit_negotiation_request(text),
    public.audit_submission_filters(uuid, uuid, jsonb, text),
    public.reserve_negotiation_model_attempt(uuid, uuid) from public, anon, authenticated, service_role;
grant execute on function public.limit_negotiation_request(text),
    public.audit_submission_filters(uuid, uuid, jsonb, text),
    public.reserve_negotiation_model_attempt(uuid, uuid) to service_role;
