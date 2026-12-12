"""A durable fixture-only ledger. It grants no permission to call a provider."""
from contextlib import contextmanager
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import uuid
from credential_smoke import PilotBudget,clone,now
from native_budget import MAX_BODY,MAX_INPUT,MAX_REQUESTS,reservation_input_rate


class PreparedBudget(PilotBudget):
    def __init__(self,path,control,ceiling='5'):
        self.path=Path(path)
        if self.path.exists() or self.path.is_symlink():raise ValueError('Fixture ledger already exists')
        self.path.parent.mkdir(parents=True,exist_ok=True)
        self.cap=Decimal(ceiling)
        if not self.cap.is_finite() or self.cap<=0:raise ValueError('Invalid fixture ceiling')
        self.control=clone(control)
        self.authorization={'kind':'fixture-provider','protocol':'controlled-python-v2',
            'ceiling_usd':str(self.cap),'plan_sha256':control['plan_sha256'],'attempt':control['row']['attempt']}
        with self.transaction() as d:d.update(authorization=self.authorization,requests=[],native_tasks=[])

    @contextmanager
    def transaction(self):
        with super().transaction() as data:
            if data and data.get('authorization')!=self.authorization:
                raise ValueError('Fixture authorization changed')
            yield data

    def open_task(self,identity,provider,source_hash,kind,evidence_kind):
        row=self.control['row']
        if (evidence_kind!='fixture-provider' or kind!='workflow' or identity!='controlled:'+row['attempt']
            or provider.model!=row['model'] or provider.name.lower()!=row['provider']):
            raise ValueError('Outside prepared task scope')
        with self.transaction() as d:
            if d['native_tasks']:raise ValueError('Attempt already consumed')
            d['native_tasks'].append({'id':identity,'model':provider.model,'kind':'workflow',
                'evidence_kind':'fixture-provider','source_sha256':source_hash,'status':'open',
                'opened_at':now(),'control':self.control})

    def reserve_native(self,task,provider,body,limit):
        raw=json.dumps(body,separators=(',',':')).encode()
        if len(raw)>MAX_BODY or type(limit) is not int or not 0<limit<=8192:raise ValueError('Request outside bounds')
        reserve=(Decimal(MAX_INPUT)*reservation_input_rate(provider)+Decimal(limit)*provider.output_rate)/1000000
        with self.transaction() as d:
            if len(d['native_tasks'])!=1 or d['native_tasks'][0]['id']!=task or d['native_tasks'][0]['status']!='open':
                raise ValueError('Prepared task is not open')
            if d['native_tasks'][0]['model']!=provider.model:raise ValueError('Provider/model changed')
            if any(r['settled_usd'] is None for r in d['requests']):raise ValueError('Unresolved usage')
            if len(d['requests'])>=MAX_REQUESTS:raise ValueError('Request limit')
            spent=sum((Decimal(r['settled_usd']) for r in d['requests']),Decimal(0))
            if spent+reserve>self.cap:raise ValueError('Fixture reservation refused')
            identity=task+':'+uuid.uuid4().hex
            d['requests'].append({'id':identity,'task_id':task,'kind':'workflow','model':provider.model,
                'reserved_usd':str(reserve),'settled_usd':None,'request_sha256':hashlib.sha256(raw).hexdigest(),
                'opened_at':now(),'max_input_tokens':MAX_INPUT,'max_output_tokens':limit,'body_bytes':len(raw)})
            return identity,raw

    def close_task(self,task,status):
        if status not in {'failed','finished'}:raise ValueError('Invalid task state')
        with self.transaction() as d:
            current=d['native_tasks'][0]
            if current['id']!=task or current['status']!='open':raise ValueError('Task not open')
            current.update(status=status,closed_at=now())

    def export(self):
        with self.transaction() as d:return clone(d)
