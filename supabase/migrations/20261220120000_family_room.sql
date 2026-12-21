-- Only the two members may open polls or read their own family’s tally.
create table private.room_presence (
    plan_id uuid not null,
    family public.negotiation_side not null,
    seen_at timestamptz not null,
    primary key (plan_id, family),
    foreign key (plan_id, family) references public.negotiation_members on delete cascade
);
create table private.family_polls (
    plan_id uuid not null,
    family public.negotiation_side not null,
    round_no integer not null check (round_no between 1 and 4),
    link uuid not null unique default gen_random_uuid(),
    expires_at timestamptz not null default now() + interval '24 hours',
    primary key (plan_id, family, round_no),
    foreign key (plan_id, family) references public.negotiation_members on delete cascade
);
create table private.family_votes (
    link uuid not null references private.family_polls(link) on delete cascade,
    voter uuid not null references auth.users on delete cascade,
    choice text not null check (choice in ('support','change')),
    primary key (link, voter)
);
revoke all on private.room_presence, private.family_polls, private.family_votes from public, anon, authenticated;
alter table private.room_presence enable row level security;
alter table private.family_polls enable row level security;
alter table private.family_votes enable row level security;

create function public.family_room(plan uuid, round_no integer, operation text default 'visit')
returns jsonb language plpgsql security definer set search_path = '' as $$
declare
    mine public.negotiation_side;
    current_plan public.negotiations;
    poll_link uuid;
    deadline timestamptz;
    other_here boolean;
begin
    select n.* into current_plan from public.negotiations n
    join public.negotiation_members m on m.negotiation_id=n.id
    where n.id=plan and m.user_id=auth.uid() and n.deleted_at is null
        and n.decision_version=3 and n.state='NEGOTIATING'
        and jsonb_array_length(n.wedding_rounds)=round_no and round_no between 1 and 4
    for share of n;
    if not found then raise exception 'Room unavailable'; end if;
    select side into strict mine from public.negotiation_members
        where negotiation_id=plan and user_id=auth.uid();
    if operation='open' then
        if (current_plan.wedding_rounds -> -1 -> 'responses') ? mine::text then
            raise exception 'Decision already saved';
        end if;
        delete from private.family_polls p where p.plan_id=plan and p.family=mine
            and p.round_no=family_room.round_no and p.expires_at<=now();
        insert into private.family_polls(plan_id,family,round_no) values(plan,mine,round_no)
            on conflict do nothing;
    elsif operation='close' then
        delete from private.family_polls p where p.plan_id=plan and p.family=mine
            and p.round_no=family_room.round_no;
    elsif operation is distinct from 'visit' then raise exception 'Unknown action';
    end if;
    insert into private.room_presence values(plan,mine,now())
        on conflict(plan_id,family) do update set seen_at=excluded.seen_at;
    select exists(select 1 from private.room_presence where plan_id=plan and family<>mine
        and seen_at>now()-interval '22 seconds') into other_here;
    select p.link,p.expires_at into poll_link,deadline from private.family_polls p
        where p.plan_id=plan and p.family=mine and p.round_no=family_room.round_no
        and p.expires_at>now();
    return (select jsonb_build_object('present',other_here,'link',poll_link,'expires',deadline,
        'support',count(*) filter(where choice='support'),
        'change',count(*) filter(where choice='change'))
        from private.family_votes where link=poll_link);
end $$;

create function public.family_ballot(invitation uuid, answer text default null)
returns jsonb language plpgsql security definer set search_path = '' as $$
declare
    ballot private.family_polls;
    proposal jsonb;
    picked text;
begin
    if auth.uid() is null then raise exception 'Sign in required'; end if;
    select p.* into ballot from private.family_polls p join public.negotiations n on n.id=p.plan_id
        where p.link=invitation and p.expires_at>now() and n.deleted_at is null
        and n.state='NEGOTIATING' and jsonb_array_length(n.wedding_rounds)=p.round_no
        and not ((n.wedding_rounds -> -1 -> 'responses') ? p.family::text)
        and not exists(select 1 from public.negotiation_members m
            where m.negotiation_id=n.id and m.user_id=auth.uid())
        for share of n,p;
    if not found then raise exception 'Poll unavailable'; end if;
    if answer is not null then
        if answer not in ('support','change') then raise exception 'Invalid vote'; end if;
        insert into private.family_votes values(invitation,auth.uid(),answer)
            on conflict(link,voter) do update set choice=excluded.choice;
    end if;
    select choice into picked from private.family_votes where link=invitation and voter=auth.uid();
    select wedding_rounds -> -1 -> 'proposal' into proposal from public.negotiations where id=ballot.plan_id;
    return jsonb_build_object('family',ballot.family,'number',ballot.round_no,
        'city',proposal->'city','guests',proposal->'guests','functions',proposal->'functions','choice',picked);
end $$;
revoke all on function public.family_room(uuid,integer,text), public.family_ballot(uuid,text) from public, anon;
grant execute on function public.family_room(uuid,integer,text), public.family_ballot(uuid,text) to authenticated;
