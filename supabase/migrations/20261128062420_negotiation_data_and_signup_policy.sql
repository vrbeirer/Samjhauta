create schema private;
revoke all on schema private from public, anon, authenticated;
grant usage on schema private to authenticated, supabase_auth_admin;

create type public.negotiation_side as enum ('dulha', 'dulhan');
create type public.negotiation_state as enum (
    'CREATED', 'BOTH_SIDES_SUBMITTED', 'VENDOR_GROUNDING', 'NEGOTIATING', 'ACCEPTED', 'FLAGGED_GAP'
);
create type public.wedding_function as enum ('engagement', 'sangeet', 'wedding', 'reception');

create table public.negotiations (
    id uuid primary key default gen_random_uuid(),
    created_by uuid not null references auth.users (id),
    city text not null check (char_length(city) between 1 and 120 and city = btrim(city)),
    state public.negotiation_state not null default 'CREATED',
    previous_attempt_id uuid unique references public.negotiations (id) on delete set null,
    outcome jsonb,
    creation_key uuid not null,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    deleted_at timestamptz,
    unique (created_by, creation_key),
    check (previous_attempt_id <> id),
    check (
        (state in ('ACCEPTED', 'FLAGGED_GAP') and outcome is not null and jsonb_typeof(outcome) = 'object')
        or (state not in ('ACCEPTED', 'FLAGGED_GAP') and outcome is null)
    )
);
create index negotiations_creator_created_idx on public.negotiations (created_by, created_at desc);

create table public.negotiation_members (
    negotiation_id uuid not null references public.negotiations (id) on delete cascade,
    side public.negotiation_side not null,
    user_id uuid not null references auth.users (id),
    joined_at timestamptz not null default now(),
    primary key (negotiation_id, side),
    unique (user_id, negotiation_id)
);

create table public.negotiation_invites (
    id uuid primary key default gen_random_uuid(),
    negotiation_id uuid not null references public.negotiations (id) on delete cascade,
    token_digest text not null unique check (token_digest ~ '^[0-9a-f]{64}$'),
    created_at timestamptz not null default now(),
    expires_at timestamptz not null default (now() + interval '7 days'),
    redeemed_at timestamptz,
    revoked_at timestamptz,
    check (expires_at > created_at),
    check (redeemed_at is null or redeemed_at >= created_at and redeemed_at < expires_at),
    check (revoked_at is null or revoked_at >= created_at),
    check (redeemed_at is null or revoked_at is null)
);
create index negotiation_invites_negotiation_idx on public.negotiation_invites (negotiation_id);
-- A replacement must explicitly revoke an expired, unconsumed invite before inserting.
create unique index negotiation_invites_outstanding_idx on public.negotiation_invites (negotiation_id)
    where redeemed_at is null and revoked_at is null;

create table public.side_submissions (
    negotiation_id uuid not null references public.negotiations (id) on delete cascade,
    side public.negotiation_side not null,
    budget_paise bigint not null check (budget_paise between 1 and 9007199254740991),
    functions public.wedding_function[] not null,
    required_functions public.wedding_function[] not null default '{}',
    guest_count integer not null check (guest_count > 0),
    minimum_guest_count integer not null check (minimum_guest_count between 1 and guest_count),
    venue_preference text not null check (char_length(venue_preference) between 1 and 250),
    flexibility_notes text check (char_length(flexibility_notes) <= 2000),
    submitted_at timestamptz not null default now(),
    primary key (negotiation_id, side),
    foreign key (negotiation_id, side)
        references public.negotiation_members (negotiation_id, side) on delete cascade,
    check (
        cardinality(functions) between 1 and 4
        and array_position(functions, null) is null
        and array_position(required_functions, null) is null
        and required_functions <@ functions
    )
);

create table public.negotiation_rounds (
    negotiation_id uuid not null references public.negotiations (id) on delete cascade,
    round_number integer not null check (round_number between 1 and 5),
    proposal jsonb not null check (jsonb_typeof(proposal) = 'object'),
    side_reactions jsonb not null check (jsonb_typeof(side_reactions) = 'object'),
    mediator_note text not null,
    created_at timestamptz not null default now(),
    primary key (negotiation_id, round_number)
);

create table public.vendor_price_cache (
    city text not null,
    function public.wedding_function not null,
    venue_type text not null,
    source text not null,
    price_low_paise bigint not null,
    price_high_paise bigint not null,
    fetched_at timestamptz not null default now(),
    expires_at timestamptz not null,
    primary key (city, function, venue_type, source),
    check (price_low_paise between 0 and price_high_paise and price_high_paise <= 9007199254740991),
    check (expires_at > fetched_at)
);

create table public.audit_log (
    id uuid primary key default gen_random_uuid(),
    negotiation_id uuid references public.negotiations (id) on delete cascade,
    event_type text not null check (event_type <> ''),
    payload jsonb not null default '{}' check (jsonb_typeof(payload) = 'object'),
    created_at timestamptz not null default now()
);
create index audit_log_negotiation_created_idx on public.audit_log (negotiation_id, created_at desc);

alter table public.negotiations enable row level security;
alter table public.negotiation_members enable row level security;
alter table public.negotiation_invites enable row level security;
alter table public.side_submissions enable row level security;
alter table public.negotiation_rounds enable row level security;
alter table public.vendor_price_cache enable row level security;
alter table public.audit_log enable row level security;

revoke all on public.negotiations, public.negotiation_members, public.negotiation_invites,
    public.side_submissions, public.negotiation_rounds, public.vendor_price_cache, public.audit_log
    from public, anon, authenticated, service_role;
grant select (id, created_by, city, state, previous_attempt_id, outcome, created_at, updated_at)
    on public.negotiations to authenticated;
grant select on public.negotiation_members, public.side_submissions, public.negotiation_rounds
    to authenticated;
grant select, insert, update, delete on public.negotiations, public.negotiation_members,
    public.negotiation_invites, public.side_submissions, public.negotiation_rounds,
    public.vendor_price_cache, public.audit_log to service_role;

-- Keep this helper outside the Data API. The caller's identity comes from Auth, not an argument.
create function private.member_side(target_id uuid) returns public.negotiation_side
language sql stable security definer set search_path = ''
as $$
    select member.side
    from public.negotiation_members as member
    join public.negotiations as negotiation on negotiation.id = member.negotiation_id
    where member.negotiation_id = target_id and member.user_id = (select auth.uid())
      and negotiation.deleted_at is null
      and coalesce((select auth.jwt()) ->> 'is_anonymous', 'false') = 'false';
$$;
revoke all on function private.member_side(uuid) from public, anon, authenticated, service_role;
grant execute on function private.member_side(uuid) to authenticated;

create policy negotiation_members_read_negotiations on public.negotiations
    for select to authenticated using (private.member_side(id) is not null);
create policy members_read_own_membership on public.negotiation_members
    for select to authenticated using (
        user_id = (select auth.uid()) and private.member_side(negotiation_id) is not null
    );
create policy members_read_visible_submissions on public.side_submissions
    for select to authenticated using (
        side = private.member_side(negotiation_id)
        or exists (
            select 1 from public.negotiations as negotiation
            where negotiation.id = side_submissions.negotiation_id
              and negotiation.state in ('VENDOR_GROUNDING', 'NEGOTIATING', 'ACCEPTED', 'FLAGGED_GAP')
        )
    );
create policy members_read_rounds on public.negotiation_rounds
    for select to authenticated using (
        exists (
            select 1 from public.negotiations as negotiation
            where negotiation.id = negotiation_rounds.negotiation_id
              and negotiation.state in ('NEGOTIATING', 'ACCEPTED', 'FLAGGED_GAP')
        )
    );

create table private.disposable_email_domains (
    domain text primary key check (domain = lower(btrim(domain)) and domain <> '')
);
alter table private.disposable_email_domains enable row level security;
revoke all on private.disposable_email_domains from public, anon, authenticated, service_role;
grant select on private.disposable_email_domains to supabase_auth_admin;
create policy auth_reads_disposable_domains on private.disposable_email_domains
    for select to supabase_auth_admin using (true);

insert into private.disposable_email_domains (domain) values
    ('10minutemail.com'), ('dispostable.com'), ('emailondeck.com'), ('fakeinbox.com'),
    ('getnada.com'), ('guerrillamail.com'), ('guerrillamail.net'), ('maildrop.cc'),
    ('mailinator.com'), ('mintemail.com'), ('sharklasers.com'), ('temp-mail.org'),
    ('tempmail.com'), ('throwawaymail.com'), ('trashmail.com'), ('yopmail.com');

create function private.reject_disposable_email(event jsonb) returns jsonb
language plpgsql stable security invoker set search_path = ''
as $$
declare
    email_domain text := lower(rtrim(split_part(btrim(event -> 'user' ->> 'email'), '@', 2), '.'));
begin
    -- Match the registered blocklist entry or a subdomain, never a mere text suffix.
    if email_domain is null or email_domain = '' then
        return jsonb_build_object('error', jsonb_build_object(
            'http_code', 422, 'message', 'Use an account with a permanent email address.'
        ));
    end if;
    if exists (
        select 1 from private.disposable_email_domains as blocked
        where email_domain = blocked.domain or right(email_domain, length(blocked.domain) + 1) = '.' || blocked.domain
    ) then
        return jsonb_build_object('error', jsonb_build_object(
            'http_code', 422, 'message', 'Disposable email addresses are blocked. Use a permanent email address.'
        ));
    end if;
    return '{}'::jsonb;
end;
$$;
revoke all on function private.reject_disposable_email(jsonb) from public, anon, authenticated, service_role;
grant execute on function private.reject_disposable_email(jsonb) to supabase_auth_admin;

-- FastAPI verifies the caller with Supabase Auth before using this server-only transaction.
create function public.create_negotiation(
    p_user_id uuid, p_city text, p_side public.negotiation_side, p_key uuid,
    p_invite_digest text, p_invite_ttl_seconds integer
) returns jsonb
language plpgsql security invoker set search_path = ''
as $$
declare
    negotiation public.negotiations;
    invite public.negotiation_invites;
    replayed boolean := false;
begin
    -- Serialize concurrent creation and quota checks for the same account.
    perform pg_advisory_xact_lock(hashtextextended(p_user_id::text, 0));
    select * into negotiation from public.negotiations
    where created_by = p_user_id and creation_key = p_key;

    if found then
        if negotiation.city <> p_city or negotiation.deleted_at is not null or not exists (
            select 1 from public.negotiation_members
            where negotiation_id = negotiation.id and user_id = p_user_id and side = p_side
        ) then
            raise sqlstate 'PT409' using message = 'Idempotency key is already in use.';
        end if;
        replayed := true;
    else
        if (
            select count(*) from public.negotiations
            where created_by = p_user_id and created_at > now() - interval '24 hours'
        ) >= 5 then
            raise sqlstate 'PT429' using message = 'Negotiation creation limit reached.';
        end if;
        insert into public.negotiations (created_by, city, creation_key)
        values (p_user_id, p_city, p_key) returning * into negotiation;
        insert into public.negotiation_members (negotiation_id, side, user_id)
        values (negotiation.id, p_side, p_user_id);
        insert into public.negotiation_invites (negotiation_id, token_digest, expires_at)
        values (negotiation.id, p_invite_digest, now() + make_interval(secs => p_invite_ttl_seconds));
    end if;

    select * into invite from public.negotiation_invites
    where negotiation_id = negotiation.id and token_digest = p_invite_digest
      and redeemed_at is null and revoked_at is null and expires_at > now();

    return jsonb_build_object(
        'negotiation', jsonb_build_object(
            'id', negotiation.id, 'city', negotiation.city, 'state', negotiation.state,
            'previous_attempt_id', negotiation.previous_attempt_id, 'outcome', negotiation.outcome,
            'created_at', negotiation.created_at, 'updated_at', negotiation.updated_at
        ),
        'side', p_side, 'replayed', replayed, 'invite_expires_at', invite.expires_at
    );
end;
$$;
revoke all on function public.create_negotiation(uuid, text, public.negotiation_side, uuid, text, integer)
    from public, anon, authenticated, service_role;
grant execute on function public.create_negotiation(uuid, text, public.negotiation_side, uuid, text, integer)
    to service_role;
