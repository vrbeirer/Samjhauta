begin;
create extension if not exists pgtap with schema extensions;
set local search_path = public, extensions;
select plan(4);

insert into auth.users (id, email) values
    ('70000000-0000-0000-0000-000000000001', 'attempt-owner@example.test'),
    ('70000000-0000-0000-0000-000000000002', 'attempt-peer@example.test');
insert into negotiations (id, created_by, city, state, creation_key, outcome)
values ('71000000-0000-0000-0000-000000000001', '70000000-0000-0000-0000-000000000001',
        'Mumbai', 'FLAGGED_GAP', gen_random_uuid(), '{"conflicting_constraints":["guest_count"],"explanation":"The guest ranges do not overlap."}');
insert into negotiation_members (negotiation_id, side, user_id) values
    ('71000000-0000-0000-0000-000000000001', 'dulhan', '70000000-0000-0000-0000-000000000001'),
    ('71000000-0000-0000-0000-000000000001', 'dulha', '70000000-0000-0000-0000-000000000002');
insert into negotiations (created_by, city, creation_key)
select '70000000-0000-0000-0000-000000000001', 'Mumbai', gen_random_uuid() from generate_series(1, 4);

set local role service_role;
select throws_ok($test$
    select public.create_negotiation_attempt('71000000-0000-0000-0000-000000000001', '70000000-0000-0000-0000-000000000001')
$test$, 'PT429', 'Negotiation creation limit reached.', 'a fresh attempt counts against regular creation quota');
select is(
    public.create_negotiation_attempt('71000000-0000-0000-0000-000000000001', '70000000-0000-0000-0000-000000000002') ->> 'replayed',
    'false', 'the other family can open the fresh attempt using its own quota');
select is(
    public.create_negotiation_attempt('71000000-0000-0000-0000-000000000001', '70000000-0000-0000-0000-000000000001') ->> 'replayed',
    'true', 'an existing successor replays even when the caller is at quota');
select is(
    (select count(*) from side_submissions where negotiation_id in (
        select id from negotiations where previous_attempt_id = '71000000-0000-0000-0000-000000000001'
    )),
    0::bigint, 'fresh attempts begin without a confirmed submission');

select * from finish();
rollback;
