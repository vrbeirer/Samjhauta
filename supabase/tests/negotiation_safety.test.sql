begin;
create extension if not exists pgtap with schema extensions;
set local search_path = public, extensions;
select plan(28);

set local role authenticated;
select throws_ok('select public.limit_negotiation_request(null)', '42501', null, 'clients cannot consume quota directly');
select throws_ok('select public.audit_submission_filters(null, null, null, null)', '42501', null, 'clients cannot write audit events');
select throws_ok('select public.reserve_negotiation_model_attempt(null, null)', '42501', null, 'clients cannot reserve model calls');
reset role;

insert into auth.users (id, email) values ('10000000-0000-0000-0000-000000000001', 'owner@example.test');
insert into public.negotiations (id, created_by, city, state, creation_key, run_retryable, decision_version)
values ('20000000-0000-0000-0000-000000000001', '10000000-0000-0000-0000-000000000001',
        'Pune', 'NEGOTIATING', '30000000-0000-0000-0000-000000000001', true, 1);
insert into public.negotiation_members (negotiation_id, side, user_id)
values ('20000000-0000-0000-0000-000000000001', 'dulhan', '10000000-0000-0000-0000-000000000001');
insert into public.negotiation_runs (negotiation_id, available_at, lease_token, model_attempts, round_model_attempts)
values ('20000000-0000-0000-0000-000000000001', now() + interval '3 minutes',
        '40000000-0000-0000-0000-000000000001', 63, 11);

set local role service_role;
select lives_ok($test$
    select public.limit_negotiation_request(repeat('a', 64)) from generate_series(1, 10)
$test$, 'ten requests fit in one rolling window');
select throws_ok($test$
    select public.limit_negotiation_request(repeat('a', 64))
$test$, 'PT429', 'Negotiation request limit reached.', 'the eleventh request is rejected');
select lives_ok($test$
    select public.limit_negotiation_request(repeat('b', 64))
$test$, 'another client address has its own allowance');
update private.negotiation_request_limits set recent_requests = array[now() - interval '1 hour']
where key = repeat('a', 64);
select lives_ok($test$
    select public.limit_negotiation_request(repeat('a', 64))
$test$, 'an expired slot is available again');
select is((select cardinality(recent_requests) from private.negotiation_request_limits where key = repeat('a', 64)),
          1, 'expired timestamps are dropped');

select is(public.reserve_negotiation_model_attempt('20000000-0000-0000-0000-000000000001',
          '40000000-0000-0000-0000-000000000002'), false, 'stale workers cannot spend budget');
select is(public.reserve_negotiation_model_attempt('20000000-0000-0000-0000-000000000001',
          '40000000-0000-0000-0000-000000000001'), true, 'the cap permits the final attempt');
select is(public.reserve_negotiation_model_attempt('20000000-0000-0000-0000-000000000001',
          '40000000-0000-0000-0000-000000000001'), false, 'the next attempt exhausts the budget');
select is((select run_budget_exhausted and run_retryable from public.negotiations
           where id = '20000000-0000-0000-0000-000000000001'), true,
          'members can resume after provider infrastructure exhaustion');
select lives_ok($test$
    select public.start_negotiation('20000000-0000-0000-0000-000000000001',
                                    '10000000-0000-0000-0000-000000000001')
$test$, 'a member can resume the paused negotiation');
select is((select round_model_attempts from public.negotiation_runs
           where negotiation_id = '20000000-0000-0000-0000-000000000001'),
          0, 'resume resets the per-round cap');
select is((select model_attempts from public.negotiation_runs
           where negotiation_id = '20000000-0000-0000-0000-000000000001'),
          64, 'resume preserves the lifetime audit count');
update public.negotiation_runs set lease_token = '40000000-0000-0000-0000-000000000001',
    available_at = now() + interval '3 minutes'
    where negotiation_id = '20000000-0000-0000-0000-000000000001';
select is(public.reserve_negotiation_model_attempt('20000000-0000-0000-0000-000000000001',
          '40000000-0000-0000-0000-000000000001'), false,
          'the Mumbai-style lifetime cap cannot be reset by resume');

reset role;
insert into public.negotiations (id, created_by, city, state, creation_key, run_retryable)
values ('20000000-0000-0000-0000-000000000002', '10000000-0000-0000-0000-000000000001',
        'Test City', 'VENDOR_GROUNDING', '30000000-0000-0000-0000-000000000002', true);
insert into public.negotiation_runs (negotiation_id, available_at, lease_token)
values ('20000000-0000-0000-0000-000000000002', now() + interval '3 minutes',
        '40000000-0000-0000-0000-000000000002');
set local role service_role;
select is(public.checkpoint_negotiation_run('20000000-0000-0000-0000-000000000002',
          '40000000-0000-0000-0000-000000000001', 'unpriced', null), false, 'stale workers cannot finalize missing prices');
select is(public.checkpoint_negotiation_run('20000000-0000-0000-0000-000000000002',
          '40000000-0000-0000-0000-000000000002', 'unpriced', null), true, 'missing verified prices can end the run');
select ok((select state = 'FLAGGED_GAP' and not run_retryable and outcome->'conflicting_constraints' = '["venue"]'::jsonb
           from public.negotiations where id = '20000000-0000-0000-0000-000000000002'), 'the outcome identifies missing venue prices');
select ok((select available_at is null and lease_token is null from public.negotiation_runs
           where negotiation_id = '20000000-0000-0000-0000-000000000002'), 'the queue stops retrying an unpriced negotiation');

reset role;
insert into public.negotiations (id, created_by, city, state, creation_key)
values ('20000000-0000-0000-0000-000000000003', '10000000-0000-0000-0000-000000000001',
        'Test City', 'VENDOR_GROUNDING', '30000000-0000-0000-0000-000000000003');
insert into public.negotiation_members (negotiation_id, side, user_id)
values ('20000000-0000-0000-0000-000000000003', 'dulhan', '10000000-0000-0000-0000-000000000001');
insert into public.negotiation_runs (negotiation_id, execution_attempts, available_at)
values ('20000000-0000-0000-0000-000000000003', 2, now() - interval '1 second');
set local role service_role;
select is(public.claim_negotiation_run() ->> 'negotiation_id',
          '20000000-0000-0000-0000-000000000003', 'worker can claim the third execution');
select is(public.finish_negotiation_decision('20000000-0000-0000-0000-000000000003',
          gen_random_uuid(), 'unpriced', '{}'::jsonb, '{"kind":"unpriced"}'::jsonb),
          false, 'a stale worker cannot save a decision');
select is(public.retry_negotiation_decision('20000000-0000-0000-0000-000000000003',
          (select lease_token from public.negotiation_runs where negotiation_id = '20000000-0000-0000-0000-000000000003')),
          true, 'the third failure can be checkpointed');
select is(public.claim_negotiation_run(), null, 'a fourth automatic claim is blocked');
select lives_ok($test$
    select public.start_negotiation('20000000-0000-0000-0000-000000000003',
                                    '10000000-0000-0000-0000-000000000001')
$test$, 'the member has one resume');
select is((select resume_count::integer from public.negotiation_runs
          where negotiation_id = '20000000-0000-0000-0000-000000000003'), 1,
          'the resume is counted durably');
update public.negotiation_runs set claimed_at = now() - interval '10 minutes'
where negotiation_id = '20000000-0000-0000-0000-000000000003';
select lives_ok($test$
    select public.start_negotiation('20000000-0000-0000-0000-000000000003',
                                    '10000000-0000-0000-0000-000000000001')
$test$, 'the previous claim does not make a freshly resumed queue stale');
update public.negotiation_runs set execution_attempts = 3, failures = 3, available_at = null
where negotiation_id = '20000000-0000-0000-0000-000000000003';
select throws_ok($test$
    select public.start_negotiation('20000000-0000-0000-0000-000000000003',
                                    '10000000-0000-0000-0000-000000000001')
$test$, 'PT409', 'The resume limit has been reached.', 'repeat manual resume cannot extend the limit');
select * from finish();
rollback;
