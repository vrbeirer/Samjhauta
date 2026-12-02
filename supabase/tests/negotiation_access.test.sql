begin;
create extension if not exists pgtap with schema extensions;
set local search_path = public, extensions;
select plan(44);

insert into auth.users (id, email, email_confirmed_at) values
    ('10000000-0000-0000-0000-000000000001', 'creator@example.test', now()),
    ('10000000-0000-0000-0000-000000000002', 'member@example.test', now()),
    ('10000000-0000-0000-0000-000000000003', 'outsider@example.test', now());

set local role service_role;
select is(public.claim_vendor_refresh('test-source'), 0, 'server can claim the first price refresh');
select is(public.claim_vendor_refresh('test-source'), null::integer, 'a price refresh can hold only one claim');
update public.vendor_price_refresh
set suspended = true, next_attempt_at = now() - interval '1 hour'
where source = 'test-source';
select is(public.claim_vendor_refresh('test-source'), null::integer, 'a suspended source stays suspended after backoff');
select lives_ok($test$
    select public.create_negotiation(
        '10000000-0000-0000-0000-000000000001', 'Pune', 'dulhan',
        '20000000-0000-0000-0000-000000000001', repeat('a', 64), 604800
    )
$test$, 'server can create the negotiation, membership and invite');
select is(
    (public.create_negotiation(
        '10000000-0000-0000-0000-000000000001', 'Pune', 'dulhan',
        '20000000-0000-0000-0000-000000000001', repeat('a', 64), 604800
    ) ->> 'replayed')::boolean, true, 'same creation key replays'
);
select is(
    (select count(*) from negotiation_invites where token_digest = repeat('a', 64)),
    1::bigint, 'one valid invite was stored'
);
select throws_ok($test$
    select public.create_negotiation(
        '10000000-0000-0000-0000-000000000001', 'Mumbai', 'dulhan',
        '20000000-0000-0000-0000-000000000001', repeat('a', 64), 604800
    )
$test$, 'PT409', 'Idempotency key is already in use.', 'creation key rejects changed request');
reset role;

do $$
begin
    perform set_config('test.negotiation_id', id::text, true)
    from negotiations
    where creation_key = '20000000-0000-0000-0000-000000000001';
end;
$$;

insert into negotiation_members (negotiation_id, side, user_id)
    select id, 'dulha', '10000000-0000-0000-0000-000000000002' from negotiations
    where creation_key = '20000000-0000-0000-0000-000000000001';
insert into side_submissions (
    negotiation_id, side, budget_paise, functions, guest_count, minimum_guest_count, venue_preference
)
    select negotiation_id, side, 1000000, '{wedding}', 100, 80, 'Hotel'
    from negotiation_members
    where user_id in ('10000000-0000-0000-0000-000000000001', '10000000-0000-0000-0000-000000000002');
insert into negotiation_rounds (negotiation_id, round_number, proposal, side_reactions, mediator_note)
    select id, 1, '{}', '{}', 'Draft' from negotiations
    where creation_key = '20000000-0000-0000-0000-000000000001';

set local role anon;
select throws_ok('select id from negotiations', '42501', null, 'anonymous users cannot read');
reset role;

set local role authenticated;
set local request.jwt.claims = '{"sub":"10000000-0000-0000-0000-000000000001","role":"authenticated"}';
select is((select count(id) from negotiations), 1::bigint, 'creator can read their negotiation');
select is((select side::text from negotiation_members), 'dulhan', 'creator reads their membership');
select is((select side::text from side_submissions), 'dulhan', 'creator reads only their submission');
select is((select count(*) from negotiation_rounds), 0::bigint, 'early rounds are hidden');
select throws_ok('select creation_key from negotiations', '42501', null, 'creation keys are private');
select throws_ok('select * from negotiation_invites', '42501', null, 'invite digests are private');
select throws_ok('select * from vendor_price_cache', '42501', null, 'vendor cache is internal');
select throws_ok('select * from vendor_price_refresh', '42501', null, 'refresh state is internal');
select throws_ok('select public.claim_vendor_refresh(''test-source'')', '42501', null, 'members cannot claim refresh jobs');
select throws_ok('select * from audit_log', '42501', null, 'audit log is internal');
select throws_ok('select * from negotiation_runs', '42501', null, 'the run lease and grounding are internal');
select throws_ok('select * from submission_replays', '42501', null, 'historical submissions are internal');
select throws_ok('select public.start_negotiation(null, null)', '42501', null, 'clients cannot claim runs directly');
select throws_ok('select public.create_negotiation_attempt(null, null)', '42501', null, 'clients cannot create a linked attempt directly');
select throws_ok('select public.redeem_negotiation_invite(null, null)', '42501', null, 'clients cannot bypass invite authentication');
select throws_ok('select public.read_creator_invite(null, null)', '42501', null, 'clients cannot read invite metadata directly');
select throws_ok('select public.revoke_creator_invite(null, null)', '42501', null, 'clients cannot bypass revocation authorization');
select throws_ok('select public.submit_negotiation_side(null, null, null, null, null, null)',
    '42501', null, 'clients cannot submit through the server RPC');
select throws_ok('select public.checkpoint_negotiation_run(null, null, null, null)',
    '42501', null, 'clients cannot write checkpoints');
select throws_ok('update side_submissions set budget_paise = 1', '42501', null, 'writes require server');
select throws_ok($test$
    select public.create_negotiation(
        '10000000-0000-0000-0000-000000000001', 'Pune', 'dulhan',
        '20000000-0000-0000-0000-000000000001', repeat('a', 64), 604800
    )
$test$, '42501', null, 'signed-in users cannot call creation RPC directly');
set local request.jwt.claims = '{"sub":"10000000-0000-0000-0000-000000000002","role":"authenticated"}';
select is((select side::text from side_submissions), 'dulha', 'second member reads only their submission');
set local request.jwt.claims = '{"sub":"10000000-0000-0000-0000-000000000003","role":"authenticated"}';
select is((select count(id) from negotiations), 0::bigint, 'outsider cannot read the negotiation');
select is((select count(*) from side_submissions), 0::bigint, 'outsider cannot read submissions');
select is(
    (select count(id) from negotiations where id = current_setting('test.negotiation_id')::uuid),
    0::bigint, 'knowing the negotiation ID does not grant access'
);
reset role;

update negotiations set state = 'VENDOR_GROUNDING'
where creation_key = '20000000-0000-0000-0000-000000000001';
set local role authenticated;
set local request.jwt.claims = '{"sub":"10000000-0000-0000-0000-000000000002","role":"authenticated"}';
select is((select count(*) from side_submissions), 2::bigint, 'vendor grounding reveals both submissions');
set local request.jwt.claims = '{"sub":"10000000-0000-0000-0000-000000000003","role":"authenticated"}';
select is((select count(*) from side_submissions), 0::bigint, 'outsiders remain blocked after grounding');
select is(
    (select count(*) from side_submissions
     where negotiation_id = current_setting('test.negotiation_id')::uuid),
    0::bigint, 'knowing the negotiation ID does not reveal shared submissions'
);
reset role;
update negotiations set state = 'NEGOTIATING'
where creation_key = '20000000-0000-0000-0000-000000000001';
set local role authenticated;
set local request.jwt.claims = '{"sub":"10000000-0000-0000-0000-000000000002","role":"authenticated"}';
select is((select count(*) from negotiation_rounds), 1::bigint, 'a member can read committed rounds');
reset role;
update negotiations set deleted_at = now()
where creation_key = '20000000-0000-0000-0000-000000000001';
set local role authenticated;
select is((select count(id) from negotiations), 0::bigint, 'deleted negotiation is hidden');
select is((select count(*) from side_submissions), 0::bigint, 'deleted submissions are hidden');
select is((select count(*) from negotiation_rounds), 0::bigint, 'deleted rounds are hidden');
reset role;

select ok(
    has_function_privilege('supabase_auth_admin', 'private.reject_disposable_email(jsonb)', 'execute')
    and not has_function_privilege('authenticated', 'private.reject_disposable_email(jsonb)', 'execute'),
    'only the Auth server can execute the signup hook'
);

set local role service_role;
select lives_ok($test$
    select public.create_negotiation(
        '10000000-0000-0000-0000-000000000001', 'Pune', 'dulhan', gen_random_uuid(),
        repeat(chr(98 + number), 64), 604800
    ) from generate_series(1, 4) as number
$test$, 'four more creations reach the daily quota');
select throws_ok($test$
    select public.create_negotiation(
        '10000000-0000-0000-0000-000000000001', 'Pune', 'dulhan', gen_random_uuid(), repeat('0', 64), 604800
    )
$test$, 'PT429', 'Negotiation creation limit reached.', 'sixth creation is blocked even after soft deletion');
select is(
    (
        select count(*) from negotiation_rounds as round
        join negotiations as negotiation on negotiation.id = round.negotiation_id
        where negotiation.created_by = '10000000-0000-0000-0000-000000000001'
    ), 1::bigint,
    'creation and quota checks leave rounds unchanged'
);
reset role;

select * from finish();
rollback;
