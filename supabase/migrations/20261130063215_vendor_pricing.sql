alter table public.vendor_price_cache
    add column cost_basis text not null default 'function_estimate'
    check (cost_basis in ('function_estimate', 'venue_rental'));

create table public.vendor_price_refresh (
    source text primary key,
    failures integer not null check (failures >= 0),
    next_attempt_at timestamptz not null,
    suspended boolean not null
);

alter table public.vendor_price_refresh enable row level security;
revoke all on public.vendor_price_refresh from public, anon, authenticated;
grant select, insert, update, delete on public.vendor_price_refresh to service_role;

create function public.claim_vendor_refresh(p_source text)
returns integer
language sql
set search_path = ''
as $$
    insert into public.vendor_price_refresh as refresh
        (source, failures, next_attempt_at, suspended)
    values (p_source, 0, now() + interval '5 minutes', false)
    on conflict (source) do update
        set next_attempt_at = excluded.next_attempt_at
        where not refresh.suspended and refresh.next_attempt_at <= now()
    returning refresh.failures;
$$;

revoke all on function public.claim_vendor_refresh(text) from public, anon, authenticated;
grant execute on function public.claim_vendor_refresh(text) to service_role;
