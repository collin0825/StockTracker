-- Makes a copy of the real database harmless, before anything is started on it (scripts/local.sh dev load).
-- In one transaction: either all of it, or the copy is thrown away.
begin;
-- Bot tokens and API keys. They are sealed with a key this copy does not have, but nothing needs them here.
delete from app_settings where key like 'credential:%' or key like 'telegram%' or key like 'tg_setup:%';
update core.mcp_servers set encrypted_secret='',enabled=false;
delete from ledger.statement_passwords;
-- What lets somebody in without a password: a cookie, link or token of the real one must not work here.
delete from core.sessions;
delete from core.api_tokens;
delete from core.signup_links;
delete from core.space_invites;
delete from ledger.webhook_keys;
-- Nothing starts by itself, and nothing that was waiting on the real one is done a second time.
insert into app_settings(key,value) values ('scheduler','{"enabled":false}') on conflict (key) do update set value=app_settings.value::jsonb||'{"enabled":false}'::jsonb;
insert into app_settings(key,value) values ('backup','{"often":"off"}') on conflict (key) do update set value=app_settings.value::jsonb||'{"often":"off"}'::jsonb;
delete from app_settings where key in ('backup_state','system_alerts_state');
update jobs set status='cancelled' where status in ('pending','running');
-- A place for secrets that was added later and is missing above ends up here. Sealed values all begin like this.
do $$
declare r record; n bigint; begin
  for r in select c.table_schema s,c.table_name t,c.column_name k from information_schema.columns c join information_schema.tables x using(table_schema,table_name)
    where x.table_type='BASE TABLE' and c.table_schema not in ('pg_catalog','information_schema') and c.data_type in ('text','character varying','json','jsonb')
  loop
    execute format('select count(*) from %I.%I where %I::text like %L',r.s,r.t,r.k,'%gAAAAA%') into n;
    if n>0 then raise exception 'a sealed secret is left in %.%.%: add it to scripts/local/clean.sql',r.s,r.t,r.k; end if;
  end loop;
end $$;
commit;
