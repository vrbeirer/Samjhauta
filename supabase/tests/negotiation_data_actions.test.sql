begin;
create extension if not exists pgtap with schema extensions;
set local search_path = public, extensions;
select plan(21);

insert into auth.users (id, email) values
    ('81000000-0000-0000-0000-000000000001', 'data-owner@example.test'),
    ('81000000-0000-0000-0000-000000000002', 'data-peer@example.test'),
    ('81000000-0000-0000-0000-000000000003', 'data-outsider@example.test');
insert into negotiations (id, created_by, city, state, creation_key) values
    ('82000000-0000-0000-0000-000000000001', '81000000-0000-0000-0000-000000000001',
     'Mumbai', 'NEGOTIATING', gen_random_uuid()),
    ('82000000-0000-0000-0000-000000000002', '81000000-0000-0000-0000-000000000001',
     'Pune', 'CREATED', gen_random_uuid());
insert into negotiation_members (negotiation_id, side, user_id) values
    ('82000000-0000-0000-0000-000000000001', 'dulhan', '81000000-0000-0000-0000-000000000001'),
    ('82000000-0000-0000-0000-000000000001', 'dulha', '81000000-0000-0000-0000-000000000002'),
    ('82000000-0000-0000-0000-000000000002', 'dulhan', '81000000-0000-0000-0000-000000000001');
insert into negotiation_invites (negotiation_id, token_digest) values
    ('82000000-0000-0000-0000-000000000001', repeat('a', 64)),
    ('82000000-0000-0000-0000-000000000002', repeat('b', 64));
update negotiation_invites set redeemed_at = now() where token_digest = repeat('a', 64);
insert into side_submissions
    (negotiation_id, side, budget_paise, functions, required_functions, guest_count,
     minimum_guest_count, venue_preference)
values ('82000000-0000-0000-0000-000000000001', 'dulhan', 100000,
    array['wedding']::wedding_function[], array['wedding']::wedding_function[], 90, 70, 'Hall');
insert into negotiation_rounds
    (negotiation_id, round_number, proposal, side_reactions, mediator_note)
values ('82000000-0000-0000-0000-000000000001', 1, '{}', '{}', 'Fixture round');
insert into negotiation_runs (negotiation_id, lease_token, available_at)
values ('82000000-0000-0000-0000-000000000001', '83000000-0000-0000-0000-000000000001',
    now() + interval '3 minutes');

set local role authenticated;
select set_config('request.jwt.claim.sub', '81000000-0000-0000-0000-000000000001', true);
select is((select count(*) from negotiations), 2::bigint, 'owner can see active rows');
select ok(not has_function_privilege('authenticated',
    'public.confirm_negotiation_data_action(uuid,uuid,text)', 'EXECUTE'), 'confirmation RPC is server only');
select ok(not has_function_privilege('authenticated',
    'public.purge_deleted_negotiations()', 'EXECUTE'), 'purge is server only');

set local role service_role;
select throws_ok($sql$
    select confirm_negotiation_data_action('82000000-0000-0000-0000-000000000001',
        '81000000-0000-0000-0000-000000000003', 'delete')
$sql$, 'PT404', 'Negotiation unavailable.', 'outsider cannot delete');
select lives_ok($sql$
    select confirm_negotiation_data_action('82000000-0000-0000-0000-000000000001',
        '81000000-0000-0000-0000-000000000002', 'delete')
$sql$, 'either member can delete');
select is((select payload from audit_log where event_type = 'negotiation_delete'),
    '{"actor_side":"dulha","authorization":"allowed","confirmed":true,"result":"soft_deleted"}'::jsonb,
    'deletion audit contains metadata only');
select lives_ok($sql$
    select confirm_negotiation_data_action('82000000-0000-0000-0000-000000000002',
        '81000000-0000-0000-0000-000000000001', 'delete')
$sql$, 'creator can delete before the second family joins');
select ok((select revoked_at is not null from negotiation_invites where token_digest = repeat('b', 64)),
    'unused invite is revoked');
select throws_ok($sql$
    select redeem_negotiation_invite(repeat('b', 64), '81000000-0000-0000-0000-000000000003')
$sql$, 'PT404', 'Invite unavailable.', 'deleted invite cannot be redeemed');
select ok((select available_at is null and lease_token is null from negotiation_runs
    where negotiation_id = '82000000-0000-0000-0000-000000000001'), 'active lease cleared');
select is(reserve_negotiation_model_attempt('82000000-0000-0000-0000-000000000001',
    '83000000-0000-0000-0000-000000000001'), false, 'worker cannot reserve a model request');
select is(checkpoint_negotiation_run('82000000-0000-0000-0000-000000000001',
    '83000000-0000-0000-0000-000000000001', 'retry', null), false, 'stale worker cannot checkpoint');
select is(audit_negotiation_agent_filters('82000000-0000-0000-0000-000000000001',
    '83000000-0000-0000-0000-000000000001', array['scope_guard'], '1', 'output'),
    false, 'stale worker cannot write an audit after deletion');

set local role authenticated;
select is((select count(*) from negotiations), 0::bigint, 'owner cannot read deleted negotiations');
select set_config('request.jwt.claim.sub', '81000000-0000-0000-0000-000000000002', true);
select is((select count(*) from negotiations), 0::bigint, 'second member cannot read deleted negotiations');
select is((select count(*) from side_submissions), 0::bigint, 'deleted submissions hidden');
select is((select count(*) from negotiation_rounds), 0::bigint, 'deleted rounds hidden');

set local role service_role;
update negotiations set deleted_at = now() - interval '719 hours' where id = '82000000-0000-0000-0000-000000000002';
update negotiations set deleted_at = now() - interval '720 hours' where id = '82000000-0000-0000-0000-000000000001';
select is(purge_deleted_negotiations(), 1, 'purge selects only records at least 30 days old');
select is((select city from negotiations where id = '82000000-0000-0000-0000-000000000002'), 'Pune', 'recently deleted record is retained');
select is((
    select (select count(*) from side_submissions where negotiation_id = '82000000-0000-0000-0000-000000000001') + (select count(*) from negotiation_rounds where negotiation_id = '82000000-0000-0000-0000-000000000001')
        + (select count(*) from negotiation_runs where negotiation_id = '82000000-0000-0000-0000-000000000001') + (select count(*) from negotiation_invites where negotiation_id = '82000000-0000-0000-0000-000000000001' and redeemed_at is not null)
        + (select count(*) from negotiation_members where negotiation_id = '82000000-0000-0000-0000-000000000001' and side = 'dulha')
        + (select count(*) from audit_log where negotiation_id = '82000000-0000-0000-0000-000000000001')
), 0::bigint, 'purge cascades to stored data and audits');
reset role;
select ok(exists (select 1 from cron.job where jobname = 'samjhauta-purge-negotiations' and active),
    'hourly purge is scheduled');

select * from finish();
rollback;
