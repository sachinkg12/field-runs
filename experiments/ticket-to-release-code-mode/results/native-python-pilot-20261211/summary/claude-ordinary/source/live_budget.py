"""Durable, serialized spending reservations. This module never contacts a provider."""
from contextlib import contextmanager
from decimal import Decimal
import json
import os
from pathlib import Path
import sqlite3
import time
import uuid

CAP = Decimal('3.88')
MODEL = 'claude-sonnet-5-5'
INPUT_RATE = Decimal('2')
OUTPUT_RATE = Decimal('10')
MAX_INPUT = 1_000_000
MAX_OUTPUT = 8192
# Reserve the complete documented context, not an estimated tokenizer ratio.
RESERVATION = (MAX_INPUT * INPUT_RATE + MAX_OUTPUT * OUTPUT_RATE) / 1_000_000
LIVE_OPTIONS = {'model': MODEL, 'max_tokens': MAX_OUTPUT,
                'thinking': {'type': 'adaptive', 'display': 'omitted'},
                'output_config': {'effort': 'low'}, 'service_tier': 'standard_only'}
PRICE_SOURCE = 'https://platform.claude.com/docs/en/about-claude/pricing'
LIMIT_SOURCE = 'https://platform.claude.com/docs/en/models/sonnet-5-5/overview'
COUNT_SOURCE = 'https://platform.claude.com/docs/en/build-with-claude/token-counting'


def preflight_reservation(tokens,output_limit):
    if type(tokens) is not int or not 0<tokens<=MAX_INPUT or type(output_limit) is not int or not 0<output_limit<=MAX_OUTPUT:
        raise BudgetStop('Invalid token preflight or output limit')
    # The provider documents a small estimation difference, not an exact bound.
    # Double the estimate and add 8,192 input tokens; never exceed context maximum.
    input_allowance=min(MAX_INPUT,tokens*2+8192)
    return (Decimal(input_allowance)*INPUT_RATE+Decimal(output_limit)*OUTPUT_RATE)/1_000_000


class BudgetStop(RuntimeError): pass


def amount(usage):
    allowed = {'input_tokens','output_tokens','cache_creation_input_tokens','cache_read_input_tokens',
               'cache_creation','output_tokens_details','service_tier','inference_geo','speed','server_tool_use'}
    if not isinstance(usage, dict) or set(usage) - allowed:
        raise BudgetStop('Unknown usage fields; accounting must be reconciled')
    for key, maximum in [('input_tokens',MAX_INPUT),('output_tokens',MAX_OUTPUT)]:
        if type(usage.get(key)) is not int or not 0 <= usage[key] <= maximum:
            raise BudgetStop('Missing, invalid or out-of-bound token usage')
    for key in ['cache_creation_input_tokens','cache_read_input_tokens']:
        if type(usage.get(key,0)) is not int or usage.get(key,0) != 0:
            raise BudgetStop('Unexpected caching usage')
    cache = usage.get('cache_creation') or {}
    if not isinstance(cache, dict) or any(type(x) is not int or x != 0 for x in cache.values()):
        raise BudgetStop('Unexpected cache-creation usage')
    server = usage.get('server_tool_use') or {}
    if not isinstance(server, dict) or any(type(x) is not int or x != 0 for x in server.values()):
        raise BudgetStop('Unpriced server-tool usage')
    details = usage.get('output_tokens_details') or {}
    if (not isinstance(details,dict) or set(details)-{'thinking_tokens'} or
            any(type(x) is not int or not 0 <= x <= usage['output_tokens'] for x in details.values())):
        raise BudgetStop('Unknown output-token accounting')
    for key, expected in [('service_tier','standard'),('inference_geo','global'),('speed','standard')]:
        if key in usage and usage[key] != expected:
            raise BudgetStop('Unapproved pricing modifier')
    return (Decimal(usage['input_tokens'])*INPUT_RATE + Decimal(usage['output_tokens'])*OUTPUT_RATE)/1_000_000


class BudgetJournal:
    def __init__(self, path, *, kind, tasks, ceiling=CAP):
        if kind not in {'actual-provider','fixture-provider'} or not tasks or any(not isinstance(t,str) or not t for t in tasks) or len(set(tasks))!=len(tasks):
            raise ValueError('A known provenance and distinct task slots are required')
        self.path=Path(path);self.kind=kind;self.ceiling=Decimal(str(ceiling))
        if not self.ceiling.is_finite() or not 0 < self.ceiling <= CAP:
            raise ValueError('The authorized ceiling is at most USD 3.88')
        self.authorization={'kind':kind,'ceiling_usd':str(self.ceiling),'model_options':LIVE_OPTIONS,
            'max_input_tokens':MAX_INPUT,'input_per_million_usd':str(INPUT_RATE),
            'output_per_million_usd':str(OUTPUT_RATE),'reservation_usd':str(RESERVATION),
            'tasks':sorted(tasks),'prices_checked_on':'2026-12-10','price_source':PRICE_SOURCE,'limit_source':LIMIT_SOURCE}
        self.path.parent.mkdir(parents=True,exist_ok=True)
        self.path.parent.chmod(0o700)
        if self.path.is_symlink():raise ValueError('Budget journal cannot be a symlink')
        fd=os.open(self.path,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600);os.close(fd)
        self.path.chmod(0o600)
        with self.transaction() as db:
            statements='''CREATE TABLE IF NOT EXISTS authorization (id INTEGER PRIMARY KEY CHECK(id=1), body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, source_hash TEXT NOT NULL, opened REAL NOT NULL, closed REAL, outcome TEXT);
CREATE TABLE IF NOT EXISTS requests (id TEXT PRIMARY KEY, task TEXT NOT NULL REFERENCES tasks(id), request_hash TEXT NOT NULL,
 reserved_usd TEXT NOT NULL, settled_usd TEXT, usage TEXT, opened REAL NOT NULL, closed REAL);
CREATE TABLE IF NOT EXISTS task_authorizations (task TEXT PRIMARY KEY, baseline_usd TEXT NOT NULL,
 additional_ceiling_usd TEXT NOT NULL, reason TEXT NOT NULL, created REAL NOT NULL);'''
            for statement in statements.split(';'):
                if statement.strip():db.execute(statement)
            if 'reservation_context' not in {r['name'] for r in db.execute('PRAGMA table_info(requests)')}:
                db.execute('ALTER TABLE requests ADD COLUMN reservation_context TEXT')
            previous=db.execute('SELECT body FROM authorization WHERE id=1').fetchone()
            encoded=json.dumps(self.authorization,sort_keys=True)
            if previous and previous[0] != encoded:
                raise BudgetStop('Existing spending authorization differs; it cannot be reset or increased')
            if not previous:db.execute('INSERT INTO authorization VALUES (1,?)',(encoded,))

    @contextmanager
    def transaction(self):
        db=sqlite3.connect(self.path,timeout=10,isolation_level=None)
        db.row_factory=sqlite3.Row
        try:
            db.execute('PRAGMA foreign_keys=ON');db.execute('PRAGMA synchronous=FULL')
            db.execute('BEGIN IMMEDIATE')
            yield db
            db.commit()
        except BaseException:
            db.rollback();raise
        finally:db.close()

    def totals(self, db):
        rows=list(db.execute('SELECT * FROM requests'))
        spent=sum((Decimal(r['settled_usd']) for r in rows if r['settled_usd'] is not None),Decimal(0))
        pending=[r for r in rows if r['settled_usd'] is None]
        return spent,pending

    def open_task(self, identity, source_hash):
        with self.transaction() as db:
            if identity not in self.authorization['tasks'] and not db.execute('SELECT 1 FROM task_authorizations WHERE task=?',(identity,)).fetchone():
                raise BudgetStop('Task is outside the authorization')
            if self.totals(db)[1]:raise BudgetStop('Unresolved provider usage blocks new tasks')
            if db.execute('SELECT 1 FROM tasks WHERE closed IS NULL').fetchone():raise BudgetStop('Another task is unfinished')
            if db.execute('SELECT 1 FROM tasks WHERE id=?',(identity,)).fetchone():raise BudgetStop('This authorized task attempt was already used')
            db.execute('INSERT INTO tasks(id,source_hash,opened) VALUES(?,?,?)',(identity,source_hash,time.time()))

    def authorize_task(self, identity, additional_ceiling, reason):
        """Record an explicit new task instruction without changing the original cap or history."""
        return self.authorize_tasks([identity],additional_ceiling,reason)

    def authorize_tasks(self, identities, additional_ceiling, reason):
        """Grant a group atomically against one shared spending baseline."""
        identities=list(identities)
        allowance=Decimal(str(additional_ceiling))
        if (not identities or len(set(identities))!=len(identities) or
                any(not isinstance(identity,str) or not identity or identity in self.authorization['tasks'] for identity in identities) or
                not isinstance(reason,str) or not reason.strip() or not allowance.is_finite() or allowance<=0):
            raise ValueError('A new task, explicit instruction and positive additional ceiling are required')
        with self.transaction() as db:
            spent,pending=self.totals(db)
            if pending or db.execute('SELECT 1 FROM tasks WHERE closed IS NULL').fetchone():
                raise BudgetStop('Unfinished usage or work blocks another authorization')
            previous=[db.execute('SELECT * FROM task_authorizations WHERE task=?',(identity,)).fetchone() for identity in identities]
            if any(previous):
                if (not all(previous) or len({row['baseline_usd'] for row in previous})!=1 or
                    any(row['additional_ceiling_usd']!=str(allowance) or row['reason']!=reason for row in previous)):
                    raise BudgetStop('An existing task authorization cannot be changed')
                return
            if any(db.execute('SELECT 1 FROM tasks WHERE id=?',(identity,)).fetchone() for identity in identities) or spent+allowance>self.ceiling:
                raise BudgetStop('The new task cannot reset history or exceed the original ceiling')
            for identity in identities:
                db.execute('INSERT INTO task_authorizations VALUES(?,?,?,?,?)',
                           (identity,str(spent),str(allowance),reason,time.time()))

    def reserve(self, task, request_hash, *, token_estimate=None, output_limit=MAX_OUTPUT):
        reservation=RESERVATION if token_estimate is None else preflight_reservation(token_estimate,output_limit)
        with self.transaction() as db:
            row=db.execute('SELECT * FROM tasks WHERE id=?',(task,)).fetchone()
            if row is None or row['closed'] is not None:raise BudgetStop('Task is not open')
            spent,pending=self.totals(db)
            if pending:raise BudgetStop('Unresolved provider usage blocks another request')
            grant=db.execute('SELECT * FROM task_authorizations WHERE task=?',(task,)).fetchone()
            limit=self.ceiling if grant is None else min(self.ceiling,Decimal(grant['baseline_usd'])+Decimal(grant['additional_ceiling_usd']))
            if spent+reservation > limit:raise BudgetStop('Remaining allowance cannot cover the conservative request reservation')
            if db.execute('SELECT COUNT(*) FROM requests WHERE task=?',(task,)).fetchone()[0] >= 32:
                raise BudgetStop('Task model-request limit reached')
            identity=uuid.uuid4().hex
            db.execute('INSERT INTO requests(id,task,request_hash,reserved_usd,opened) VALUES(?,?,?,?,?)',
                       (identity,task,request_hash,str(reservation),time.time()))
            if token_estimate is not None:
                db.execute('UPDATE requests SET reservation_context=? WHERE id=?',
                    (json.dumps({'token_estimate':token_estimate,'output_limit':output_limit},sort_keys=True),identity))
            return identity

    def settle(self, identity, usage):
        charge=amount(usage)
        with self.transaction() as db:
            row=db.execute('SELECT * FROM requests WHERE id=?',(identity,)).fetchone()
            if row is None or row['settled_usd'] is not None:raise BudgetStop('Unknown or already settled request')
            if charge>Decimal(row['reserved_usd']):raise BudgetStop('Usage exceeds reserved amount; reconciliation required')
            if row['reservation_context']:
                context=json.loads(row['reservation_context'])
                if usage['input_tokens']>min(MAX_INPUT,context['token_estimate']*2+8192) or usage['output_tokens']>context['output_limit']:
                    raise BudgetStop('Token preflight margin exceeded; reconciliation required')
            db.execute('UPDATE requests SET settled_usd=?,usage=?,closed=? WHERE id=?',
                       (str(charge),json.dumps(usage,sort_keys=True),time.time(),identity))
            return charge

    def close_task(self, identity, outcome):
        with self.transaction() as db:
            row=db.execute('SELECT * FROM tasks WHERE id=?',(identity,)).fetchone()
            if row is None or row['closed'] is not None:raise BudgetStop('Task is not open')
            db.execute('UPDATE tasks SET closed=?,outcome=? WHERE id=?',(time.time(),outcome,identity))

    def export(self):
        with self.transaction() as db:
            spent,pending=self.totals(db)
            return {'authorization':self.authorization,'tasks':[dict(x) for x in db.execute('SELECT * FROM tasks ORDER BY rowid')],
                'task_authorizations':[dict(x) for x in db.execute('SELECT * FROM task_authorizations ORDER BY rowid')],
                'requests':[dict(x) for x in db.execute('SELECT * FROM requests ORDER BY rowid')],
                'settled_usd':str(spent),'pending_reservations':len(pending),
                'maximum_unsettled_usd':str(sum((Decimal(x['reserved_usd']) for x in pending),Decimal(0)))}
