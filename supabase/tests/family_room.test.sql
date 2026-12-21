begin;
create extension if not exists pgtap with schema extensions;
set local search_path = public, extensions;
select plan(20);
insert into auth.users (id,email,email_confirmed_at)
select ('10000000-0000-0000-0000-00000000000'||i)::uuid,'poll'||i||'@example.test',now()
from generate_series(1,4) i;
insert into public.negotiations(id,created_by,city,state,creation_key,decision_version,wedding_rounds)
values ('20000000-0000-0000-0000-000000000001','10000000-0000-0000-0000-000000000001','Mumbai','NEGOTIATING',gen_random_uuid(),3,
'[{"number":1,"proposal":{"guests":100,"city":"Mumbai","functions":["wedding"],"total_paise":34500},"responses":{}}]');
insert into public.negotiation_members(negotiation_id,side,user_id) values
('20000000-0000-0000-0000-000000000001','dulhan','10000000-0000-0000-0000-000000000001'),
('20000000-0000-0000-0000-000000000001','dulha','10000000-0000-0000-0000-000000000002');
set local role authenticated;
set local request.jwt.claim.sub='10000000-0000-0000-0000-000000000001';
select ok(not has_table_privilege('authenticated','private.family_votes','select'),'no raw vote reads');
select ok(not has_function_privilege('anon','public.family_ballot(uuid,text)','execute'),'sign-in required');
select throws_ok($$select family_room('20000000-0000-0000-0000-000000000001',2)$$,'P0001','Room unavailable','stale round blocked');
do $$ begin
 perform set_config('test.poll',family_room('20000000-0000-0000-0000-000000000001',1,'open')->>'link',true);
end $$;
select throws_ok($$select family_ballot(current_setting('test.poll')::uuid,'support')$$,'P0001','Poll unavailable','member cannot vote');
set local request.jwt.claim.sub='10000000-0000-0000-0000-000000000002';
select is(family_room('20000000-0000-0000-0000-000000000001',1)->>'present','true','recent visit visible');
select is(family_room('20000000-0000-0000-0000-000000000001',1)->>'link',null,'other family cannot read poll link');
set local request.jwt.claim.sub='10000000-0000-0000-0000-000000000003';
select throws_ok($$select family_room('20000000-0000-0000-0000-000000000001',1)$$,'P0001','Room unavailable','relative cannot access room');
select is(family_ballot(current_setting('test.poll')::uuid,'support'),
  '{"number":1,"family":"dulhan","city":"Mumbai","guests":100,"functions":["wedding"],"choice":"support"}'::jsonb,'only approved fields returned');
select is(family_ballot(current_setting('test.poll')::uuid,'change')->>'choice','change','can update own vote');
set local request.jwt.claim.sub='10000000-0000-0000-0000-000000000001';
select is(family_room('20000000-0000-0000-0000-000000000001',1)->>'support','0','vote replaced');
select is(family_room('20000000-0000-0000-0000-000000000001',1)->>'change','1','one account one vote');
do $$ begin perform family_room('20000000-0000-0000-0000-000000000001',1,'close'); end $$;
set local request.jwt.claim.sub='10000000-0000-0000-0000-000000000003';
select throws_ok($$select family_ballot(current_setting('test.poll')::uuid)$$,'P0001','Poll unavailable','revocation enforced');
set local request.jwt.claim.sub='10000000-0000-0000-0000-000000000001';
select is(family_room('20000000-0000-0000-0000-000000000001',1,'invite','Kavya','Poll3@example.test') #>> '{guests,0,voted}', 'false', 'guest is pending before opening');
do $$ begin
 perform set_config('test.poll',family_room('20000000-0000-0000-0000-000000000001',1,'open')->>'link',true);
end $$;
set local request.jwt.claim.sub='10000000-0000-0000-0000-000000000004';
select throws_ok($$select family_ballot(current_setting('test.poll')::uuid,'support')$$,'P0001','Use the invited account','forwarded links do not grant voting access');
set local request.jwt.claim.sub='10000000-0000-0000-0000-000000000003';
select is(family_ballot(current_setting('test.poll')::uuid,'support')->>'choice','support','invited verified account can vote');
set local request.jwt.claim.sub='10000000-0000-0000-0000-000000000001';
select is(family_room('20000000-0000-0000-0000-000000000001',1)->'guests',
    '[{"name":"Kavya","email":"poll3@example.test","voted":true}]'::jsonb,'inviter sees status without individual vote');
set local request.jwt.claim.sub='10000000-0000-0000-0000-000000000002';
select is(family_room('20000000-0000-0000-0000-000000000001',1)->'guests','[]'::jsonb,'other side cannot read guest list');
set local request.jwt.claim.sub='10000000-0000-0000-0000-000000000003';
reset role;
update private.family_polls set expires_at=now()-interval '1 minute' where link=current_setting('test.poll')::uuid;
set local role authenticated;
set local request.jwt.claim.sub='10000000-0000-0000-0000-000000000003';
select throws_ok($$select family_ballot(current_setting('test.poll')::uuid,'support')$$,'P0001','Poll unavailable','expired link refused');
reset role;
update private.family_polls set expires_at=now()+interval '1 hour' where link=current_setting('test.poll')::uuid;
update public.negotiations set wedding_rounds=jsonb_set(wedding_rounds,'{0,responses,dulhan}','{"action":"confirm"}')
    where id='20000000-0000-0000-0000-000000000001';
set local role authenticated;
select throws_ok($$select family_ballot(current_setting('test.poll')::uuid,'support')$$,'P0001','Poll unavailable','no votes after decision');
set local request.jwt.claim.sub='10000000-0000-0000-0000-000000000001';
select throws_ok($$select family_room('20000000-0000-0000-0000-000000000001',1,'open')$$,'P0001','Decision already saved','cannot reopen after decision');
select * from finish();
rollback;
