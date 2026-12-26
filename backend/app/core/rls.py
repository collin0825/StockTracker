"""The database's own check of which ledgers a session may touch (docs/permissions-and-sharing.md §10).

The application signs in as `wos_app`, a role that row level security applies to. The owner of the
tables (migrations, backups, psql) is not affected. Every policy below asks for the spaces listed in
the setting `app.spaces`, which lasts for one transaction and is filled with what the program has
already checked: a query that forgot its WHERE finds nothing of anybody else, and a session that
checked nothing finds nothing at all.

    allow(db,space)            this person may use the space too (core/spaces.py calls it after checking)
    with only(db,space):       nothing but this space, for a while
    with everything(db):       all of them: counts and upkeep across ledgers, never on behalf of a person

It only knows *which space*. Roles and hidden accounts stay in the program.

`install` runs on every start (bootstrap.py) and is not a migration: a restored backup and a new host
get the role and the policies of the release that runs. DB_RLS=off signs in as the owner instead.
`unprotected` is asked with every reading of the metrics; a table without its rules is a system alert.
"""
from contextlib import contextmanager
from sqlalchemy import event,text
from sqlalchemy.exc import SQLAlchemyError

ROLE='wos_app'
SCHEMAS=('public','core','ledger','wealth')
EVERY='*'

# ---------- what a session may touch ----------

SET=text("SELECT set_config('app.spaces',:spaces,true)")  # true: until the end of the transaction


def _value(db):spaces=db.info.get('spaces',());return {'spaces':EVERY if EVERY in spaces else ','.join(sorted(spaces))}


def _apply(db):db.execute(SET,_value(db))


def allow(db,*spaces):
    """Only call this with what was checked, or with the person's own id. Always tells the database again:
    undoing a savepoint also undoes what was allowed inside it."""
    spaces={s for s in spaces if s}
    if any(s==EVERY or ',' in s for s in spaces):raise ValueError('不是有效的空間')
    db.info['spaces']=frozenset(db.info.get('spaces',()))|spaces;_apply(db)


@contextmanager
def _during(db,spaces):
    db.flush();before=db.info.get('spaces',frozenset());db.info['spaces']=frozenset(spaces);_apply(db)
    try:
        yield db
        db.flush()
    finally:
        db.info['spaces']=before
        try:_apply(db)
        except SQLAlchemyError:pass   # the transaction is already lost; the next one starts from db.info


def only(db,*spaces):return _during(db,[s for s in spaces if s and s!=EVERY])


def everything(db):return _during(db,[EVERY])


def attach(session):
    """The setting ends with the transaction, so each new one of the same session needs it again."""
    @event.listens_for(session,'after_begin')
    def begun(db,transaction,connection):
        if db.info.get('spaces'):connection.execute(SET,_value(db))


# ---------- the policies ----------

# (SELECT …) makes PostgreSQL work it out once per query instead of once per row.
LISTED="(SELECT string_to_array(current_setting('app.spaces',true),','))::text[]"
ALL="(SELECT current_setting('app.spaces',true)='*')"
SHOWN='(SELECT ledger.shown_accounts())::text[]'


def mine(column):return f'({column}=ANY({LISTED}) OR {ALL})'


OWN_ACCOUNT='EXISTS (SELECT 1 FROM ledger.accounts a WHERE a.id={0}.account_id AND '+mine('a.user_id')+')'

# Tables whose rows name their space.
SPACE_COLUMN={
    'ledger.accounts':'user_id','ledger.reminders':'user_id','ledger.categories':'user_id','ledger.transactions':'user_id','ledger.merchant_memory':'user_id',
    'ledger.statement_imports':'user_id','ledger.invoice_sellers':'user_id','ledger.statement_passwords':'user_id','ledger.settlements':'space_id','wealth.holdings':'user_id','wealth.net_worth_snapshots':'user_id',
    'wealth.advisor_questions':'user_id',  # who asked, whichever ledger it was about
    'core.space_events':'space_id',        # the activity list quotes merchants and amounts
}
# {table: [(name, command, USING, WITH CHECK)]}. Several policies for one command: any of them is enough.
POLICIES={table:[('own_space','ALL',mine(column),mine(column))] for table,column in SPACE_COLUMN.items()}
# An account shown to a household, or one a person owns a part of, can be read from there but not changed.
POLICIES['ledger.accounts'].append(('shown','SELECT',f'id=ANY({SHOWN})',None))
POLICIES['ledger.transactions'].append(('shown','SELECT',f'account_id=ANY({SHOWN}) OR counter_account_id=ANY({SHOWN})',None))
_grants,_owners=(OWN_ACCOUNT.format(t) for t in ('account_grants','account_owners'))
POLICIES|={
    'ledger.account_grants':[('own_account','ALL',_grants,_grants),('given_to_me','SELECT',mine('grantee_id'),None),
        ('give_back','DELETE',"grantee_kind='space' AND "+mine('grantee_id'),None)],   # when a member leaves
    'ledger.account_owners':[('own_account','ALL',_owners,_owners),('my_part','SELECT',mine('user_id'),None)],
    'ledger.transaction_shares':[(('own_transaction','ALL')+2*('EXISTS (SELECT 1 FROM ledger.transactions t WHERE t.id=transaction_shares.transaction_id AND '+mine('t.user_id')+')',))],
    'ledger.reminder_events':[(('own_reminder','ALL')+2*('EXISTS (SELECT 1 FROM ledger.reminders r WHERE r.id=reminder_events.reminder_id AND '+mine('r.user_id')+')',))],
    'ledger.statement_lines':[(('own_import','ALL')+2*('EXISTS (SELECT 1 FROM ledger.statement_imports i WHERE i.id=statement_lines.import_id AND '+mine('i.user_id')+')',))],
    # Seen from both sides; made only by somebody who may use both.
    'ledger.transaction_links':[(name,command,using,check) for either in [mine('origin_space_id')+' OR '+mine('space_id')] for name,command,using,check in (
        ('read','SELECT',either,None),('change','UPDATE',either,either),('remove','DELETE',either,None),('make','INSERT',None,mine('origin_space_id')+' AND '+mine('space_id')))],
}
# Tables of these schemas without a policy, each for a reason. A new table must be in one of the two lists (tests/test_rls.py).
WITHOUT={
    'ledger.webhook_keys':'looked up by key before anybody is known; holds no ledger data',
    'wealth.fx_rates':'public exchange rates',
}

# Runs as the owner of the tables, so that the policies of accounts and grants do not wait for each other.
SHOWN_ACCOUNTS=f"""CREATE OR REPLACE FUNCTION ledger.shown_accounts() RETURNS text[] LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
SELECT coalesce(array_agg(x.account_id),'{{}}') FROM (
  SELECT account_id::text FROM ledger.account_grants WHERE grantee_kind='space' AND level<>'none' AND grantee_id=ANY({LISTED})
  UNION SELECT account_id::text FROM ledger.account_owners WHERE percent>0 AND user_id=ANY({LISTED})) x $$"""

REMOVE="""DO $$ DECLARE p record; BEGIN
FOR p IN SELECT schemaname,tablename,policyname FROM pg_policies WHERE schemaname IN ('core','ledger','wealth') LOOP
  EXECUTE format('DROP POLICY %I ON %I.%I',p.policyname,p.schemaname,p.tablename); END LOOP;
FOR p IN SELECT n.nspname,c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE c.relrowsecurity AND n.nspname IN ('core','ledger','wealth') LOOP
  EXECUTE format('ALTER TABLE %I.%I DISABLE ROW LEVEL SECURITY',p.nspname,p.relname); END LOOP; END $$"""


def _run(connection,*statements):connection.connection.cursor().execute(';\n'.join(statements))


def remove(connection):
    """Before migrations: a column that a policy uses cannot be changed. The program's own checks remain."""
    _run(connection,REMOVE)


def install(connection):
    """Rights and policies, on tables that exist. One transaction: nobody ever sees half of it."""
    schemas=','.join(SCHEMAS)
    _run(connection,REMOVE,SHOWN_ACCOUNTS,'REVOKE ALL ON FUNCTION ledger.shown_accounts() FROM PUBLIC',f'GRANT EXECUTE ON FUNCTION ledger.shown_accounts() TO {ROLE}',
        f'GRANT USAGE ON SCHEMA {schemas} TO {ROLE}',f'GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA {schemas} TO {ROLE}',f'GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA {schemas} TO {ROLE}',
        *[x for table,policies in POLICIES.items() for x in (f'ALTER TABLE {table} ENABLE ROW LEVEL SECURITY',
            *[f'CREATE POLICY {name} ON {table} FOR {command}'+(f' USING ({using})' if using else '')+(f' WITH CHECK ({check})' if check else '') for name,command,using,check in policies])])


def unprotected(connection):
    """Tables that exist and lack their rules. Any role may ask. Nothing here puts them back: the program has no right to,
    and must not have it; the next start of `migrate` does."""
    on={f'{s}.{t}':enabled for s,t,enabled in connection.execute(text("SELECT n.nspname,c.relname,c.relrowsecurity FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE c.relkind='r' AND n.nspname=ANY(:s)"),{'s':list(SCHEMAS)})}
    have={(f'{s}.{t}',name) for s,t,name in connection.execute(text('SELECT schemaname,tablename,policyname FROM pg_policies'))}
    return sorted(table for table,policies in POLICIES.items() if table in on and not (on[table] and all((table,p[0]) in have for p in policies)))


def create_role(connection,password):
    """The role belongs to the whole server, not to one database, and is therefore in no backup."""
    connection.execute(text("SELECT pg_advisory_xact_lock(hashtext('wos_app'))"))   # parts of the test suite start together
    if not connection.scalar(text('SELECT 1 FROM pg_roles WHERE rolname=:r'),{'r':ROLE}):_run(connection,f'CREATE ROLE {ROLE}')
    secret=connection.connection.dbapi_connection.pgconn.encrypt_password((password or '').encode(),ROLE.encode(),b'scram-sha-256').decode()   # never the password itself: the server may log statements
    _run(connection,f"ALTER ROLE {ROLE} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD '{secret}'")
