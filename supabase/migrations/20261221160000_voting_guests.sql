-- Keep previously shared open polls usable. Named polls are limited to the
-- verified addresses on the inviting family's private list.
create table private.poll_guests (
    link uuid not null references private.family_polls(link) on delete cascade,
    email text not null check (length(email) between 3 and 254 and email ~ '^[^@[:space:]]+@[^@[:space:]]+[.][^@[:space:]]+$'),
    label text not null check (length(label) between 1 and 64 and label !~ '[[:cntrl:]]'),
    voter uuid references auth.users(id) on delete set null,
    primary key (link,email),
    unique (link,voter)
);
alter table private.poll_guests enable row level security;
revoke all on private.poll_guests from public, anon, authenticated;

alter function public.family_room(uuid,integer,text) set schema private;
alter function public.family_ballot(uuid,text) set schema private;
revoke all on function private.family_room(uuid,integer,text), private.family_ballot(uuid,text)
    from public, anon, authenticated;

create function public.family_room(plan uuid, round_no integer, operation text default 'visit',
    guest_name text default null, guest_email text default null)
returns jsonb language plpgsql security definer set search_path = '' as $$
declare
    room jsonb;
    poll uuid;
    address text := lower(btrim(guest_email));
begin
    room := private.family_room(plan, round_no, case when operation='invite' then 'open' else operation end);
    poll := (room->>'link')::uuid;
    if operation='invite' then
        perform 1 from private.family_polls p where p.link=poll for update;
        if exists(select 1 from public.negotiation_members m join auth.users u on u.id=m.user_id
                  where m.negotiation_id=plan and lower(u.email)=address) then
            raise exception 'Choose a relative outside this negotiation';
        end if;
        if (select count(*) from private.poll_guests g where g.link=poll)>=50 then
            raise exception 'Guest limit reached';
        end if;
        insert into private.poll_guests(link,email,label,voter)
            values(poll,address,btrim(guest_name),
                (select v.voter from private.family_votes v join auth.users u on u.id=v.voter
                 where v.link=poll and lower(u.email)=address))
            on conflict(link,email) do update set label=excluded.label;
    end if;
    return room || jsonb_build_object('guests',coalesce((
        select jsonb_agg(jsonb_build_object('name',g.label,'email',g.email,'voted',g.voter is not null)
            order by g.label,g.email) from private.poll_guests g where g.link=poll
    ),'[]'::jsonb));
end $$;

create function public.family_ballot(invitation uuid, answer text default null)
returns jsonb language plpgsql security definer set search_path = '' as $$
declare
    result jsonb;
    sender text;
    address text;
begin
    if exists(select 1 from private.poll_guests where link=invitation) then
        select lower(email) into address from auth.users where id=auth.uid() and email_confirmed_at is not null;
        perform 1 from private.poll_guests g where g.link=invitation and g.email=address
            and (g.voter is null or g.voter=auth.uid()) for update;
        if not found then raise exception 'Use the invited account'; end if;
    end if;
    result := private.family_ballot(invitation,answer);
    if answer is not null and address is not null then
        update private.poll_guests set voter=auth.uid() where link=invitation and email=address;
    end if;
    select m.display_name into sender from private.family_polls p
        join public.negotiation_members m on m.negotiation_id=p.plan_id and m.side=p.family
        where p.link=invitation;
    return result || jsonb_strip_nulls(jsonb_build_object('inviter',sender));
end $$;
revoke all on function public.family_room(uuid,integer,text,text,text), public.family_ballot(uuid,text) from public, anon;
grant execute on function public.family_room(uuid,integer,text,text,text), public.family_ballot(uuid,text) to authenticated;
