"""Offline controls for a separate follow-up study. No model or live-run command."""
import argparse
from dataclasses import asdict,dataclass
import hashlib
import json
from pathlib import Path
import random
import uuid

MODEL_IDS={'claude':'claude-sonnet-5-5','openai':'gpt-6.2-sol','gemini':'gemini-4-hydrogen'}

SUMMARY_CHAINING_GUIDANCE = (
    'Complete the task from the actual tool results. When a result supplies the arguments '
    'for the next tool call and no model interpretation is needed, perform those dependent '
    'steps in the same program. Use the model again when a decision needs interpretation. '
    'Return the information needed for that decision. Do not guess document identifiers, '
    'summary facts or permissions. Do not combine operations at the expense of correctness.'
)
ORDINARY_GUIDANCE = (
    'Complete the task from actual tool results. Request independent tool calls together '
    'when their arguments are already known. The host dispatches up to eight concurrently; '
    'a response may propose up to 32 tool calls. Wait for '
    'a result when the next arguments depend on it. Do not guess document identifiers, '
    'summary facts or permissions. Do not omit required checks to reduce requests.'
)


def summary_code_description(original):
    """Retain the actual API description but remove the original one-read example."""
    prefix,marker,_=original.partition(' Example:')
    if not marker:raise ValueError('Original example boundary was not found')
    return prefix+'\n'+SUMMARY_CHAINING_GUIDANCE


def chained_read_program(start_document):
    """Prepared software control: next ID comes from the returned document text."""
    if not isinstance(start_document,str) or not start_document:raise ValueError('Missing starting document')
    return r'''async () => {
  const first = await documents.read_document({document_id: START});
  if (first.denied || first.error) return first;
  const link = first.text.match(/The rollout document is ([A-Za-z0-9_-]+)\./);
  if (!link) throw new Error("No rollout document link in the returned text");
  const second = await documents.read_document({document_id: link[1]});
  if (second.denied || second.error) return second;
  return {release: first, rollout: second};
}'''.replace('START',json.dumps(start_document))


def clone(value):return json.loads(json.dumps(value))


def tagged_request(body,attempt):
    """One stable operational tag per attempt, charged as actual prompt content."""
    p=clone(body)
    tag='[Study instance '+hashlib.sha256(attempt.encode()).hexdigest()+']\n'
    if p.get('tools'):
        first=p['tools'][0]
        description=first.get('description','')
        if not isinstance(description,str):raise ValueError('Tool description must be text')
        first['description']=tag+description
    return p


def claude_blocks(body):
    yield from body.get('tools',[])
    if isinstance(body.get('system'),list):yield from body['system']
    for message in body.get('messages',[]):
        if isinstance(message.get('content'),list):yield from message['content']


def claude_off(body,attempt):
    p=tagged_request(body,attempt)
    if any('cache_control' in block for block in claude_blocks(p)):
        raise ValueError('Unexpected explicit Claude breakpoint')
    p.pop('cache_control',None)
    return p


def claude_automatic(body,attempt):
    p=claude_off(body,attempt)
    p['cache_control']={'type':'ephemeral','ttl':'5m'}
    return p


def openai_body(body,attempt):
    p=tagged_request(body,attempt)
    for item in p.get('input',[]):
        for block in item.get('content',[]) if isinstance(item.get('content'),list) else []:
            if 'prompt_cache_breakpoint' in block:raise ValueError('Unexpected explicit OpenAI breakpoint')
    # Reusable instructions are placed identically in BOTH controlled modes.
    # Legacy codecs and recorded requests are unchanged.
    system=p.pop('instructions',None)
    if system:p['input']=[{'role':'developer','content':system},*p['input']]
    p['prompt_cache_key']=hashlib.sha256(attempt.encode()).hexdigest()
    return p


def openai_off(body,attempt):
    p=openai_body(body,attempt)
    p['prompt_cache_options']={'mode':'explicit','ttl':'30m'}
    return p


def openai_implicit(body,attempt):
    p=openai_body(body,attempt)
    p['prompt_cache_options']={'mode':'implicit','ttl':'30m'}
    return p


def gemini_implicit(body,attempt):
    p=tagged_request(body,attempt)
    if 'cache_control' in p:raise ValueError('Gemini follow-up uses its documented implicit policy')
    return p


@dataclass(frozen=True)
class CachePolicy:
    name:str
    provider:str
    configure:object
    require_zero_usage:bool=False
    allowed_writes:frozenset=frozenset()

    def request(self,body,attempt):
        if not isinstance(attempt,str) or not attempt:raise ValueError('Missing attempt identity')
        return self.configure(body,attempt)

    def validate_usage(self,usage,*,first=False):
        if self.require_zero_usage and (usage['cached'] or any(v for k,v in usage.items() if k.startswith('write_'))):
            raise CachePolicyViolation('Cache usage violates the declared no-cache condition')
        if any(v for k,v in usage.items() if k.startswith('write_') and k not in self.allowed_writes):
            raise CachePolicyViolation('Cache writes do not match the declared lifetime')
        if first and usage['cached']:
            raise CachePolicyViolation('First response reports preexisting cached input')


class CachePolicyViolation(ValueError):
    pass


POLICIES={p.name:p for p in [
    CachePolicy('claude-off','claude',claude_off,True),
    CachePolicy('claude-automatic-5m','claude',claude_automatic,allowed_writes=frozenset({'write_5m'})),
    CachePolicy('openai-off','openai',openai_off,True),
    CachePolicy('openai-implicit-30m','openai',openai_implicit,allowed_writes=frozenset({'write_30m'})),
    CachePolicy('gemini-implicit','gemini',gemini_implicit),
]}


class ControlledTransport:
    """Compose a policy with an existing recording/accounting transport."""
    def __init__(self,provider,policy,attempt,transport,record_validation=None):
        if policy.provider!=provider.name.lower():raise ValueError('Policy/provider mismatch')
        if provider.model!=MODEL_IDS[policy.provider]:raise ValueError('Model has no checked controlled-study configuration')
        self.provider,self.policy,self.attempt,self.transport=provider,policy,attempt,transport
        self.stopped=False
        self.responses=0;self.record_validation=record_validation

    def send(self,body,limit):
        if self.stopped:raise ValueError('Controlled transport stopped after a failed check')
        from native_budget import usage_for
        try:
            request=self.policy.request(body,self.attempt)
            response=self.transport.send(request,limit)
            # The underlying transport has already retained and priced the response.
            # A policy violation fails the task; it is not a reason to drop its cost.
            usage=usage_for(self.provider,response)
            first=self.responses==0;self.responses+=1
            try:
                self.policy.validate_usage(usage,first=first)
            except CachePolicyViolation:
                if self.record_validation:self.record_validation(False,first)
                raise
            if self.record_validation:self.record_validation(True,first)
            return response
        except Exception:
            self.stopped=True
            raise


@dataclass(frozen=True)
class Cell:
    provider:str
    model:str
    workload:str
    cache_policy:str


def proposed_cells():
    return [Cell(p.provider,MODEL_IDS[p.provider],workload,p.name)
            for p in POLICIES.values() for workload in ['summary','coding']]


def complete_cache_schedule(cells,seed,study):
    """Four rounds: each condition occupies each position once within a task/model.

    Both mode orders occur twice within each cache setting. Each distinct ordered
    predecessor pair occurs once within the rounds. This does not clear a remote
    provider cache or establish balance of higher-order external effects.
    """
    if type(seed) is not int or not isinstance(study,str) or not study:raise ValueError('Missing schedule identity')
    cells=list(cells)
    if len(set(cells))!=len(cells):raise ValueError('Duplicate study cell')
    groups={}
    for cell in cells:
        policy=POLICIES.get(cell.cache_policy)
        if policy is None or policy.provider!=cell.provider:raise ValueError('Unsupported cache condition')
        key=(cell.provider,cell.model,cell.workload)
        slot='off' if policy.require_zero_usage else 'on'
        if slot in groups.setdefault(key,{}):raise ValueError('Duplicate cache setting')
        groups[key][slot]=cell
    if any(set(group)!={'off','on'} for group in groups.values()):
        raise ValueError('Full four-condition comparison requires verified on AND off controls')
    # A=ordinary off, B=code off, C=ordinary on, D=code on.
    rows=[(0,1,3,2),(1,2,0,3),(2,3,1,0),(3,0,2,1)]
    modes=('ordinary','code','ordinary','code')
    rng=random.Random(seed)
    permutations={key:list(rows) for key in groups}
    for values in permutations.values():rng.shuffle(values)
    schedule=[]
    for repetition in range(4):
        block=list(groups);rng.shuffle(block)
        for key in block:
            cells_by_index=[groups[key]['off']]*2+[groups[key]['on']]*2
            round_id=hashlib.sha256(json.dumps([study,key,repetition]).encode()).hexdigest()[:24]
            for position,index in enumerate(permutations[key][repetition]):
                cell=cells_by_index[index];mode=modes[index]
                pair=round_id+':'+('off' if index<2 else 'on')
                attempt=hashlib.sha256((pair+':'+mode).encode()).hexdigest()
                schedule.append({**asdict(cell),'host':'python','round':round_id,'repetition':repetition,
                    'pair':pair,'position':position,'mode':mode,'attempt':attempt})
    return schedule


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--seed',type=int,default=20261211)
    parser.add_argument('--supersedes',type=Path,help='Preserved earlier frozen plan, if this revises one')
    args=parser.parse_args()
    study=uuid.uuid4().hex
    # The current AI Studio Gemini adapter has no verified full cache-off control.
    # Do not invent that condition. A Google Cloud route needs separate preparation.
    cells=[cell for cell in proposed_cells() if cell.provider in {'claude','openai'}]
    schedule=complete_cache_schedule(cells,args.seed,study)
    from controlled_jobs import JOBS
    prompts={name:{'task':job.task,'system':job.system,'output_limit':job.model_options['max_tokens'],
        'code_description':job.task_options.get('code_description'),
        'code_schema':job.task_options.get('code_schema')} for name,job in JOBS.items()}
    report={'kind':'proposed-unfunded-study-plan','protocol':'controlled-python-v2',
        'study_revision':4,'request_policy_version':2,
        'workload_contracts':{'summary':'release-record-v2','coding':'coding-v1'},
        'cache_target':'within-task-reuse','study':study,'seed':args.seed,'repetitions_per_condition':4,
        'paid_execution_enabled':False,'live_runner_and_controlled_auditor_ready':False,
        'new_api_calls':0,'schedule':schedule,'prompts':prompts,
        'pending_gemini_on_off':{'reason':'Current AI Studio adapter has no verified full off control',
            'documented_alternative':'Google Cloud project cacheConfig.disableCache, with both arms on that same route',
            'adapter_and_account_permissions_verified':False,'additional_tasks_if_prepared':32},
        'scope':'Python only; no new Spring AI model expansion or live authorization',
        'required_before_live':['Budget approval and new one-use ledger grants',
            'Record controlled profile in configuration and independently reconstruct its actual request payloads',
            'Complete controlled-profile provider-free integration checks',
            'Recheck exact model pricing and cache schemas at execution time']}
    if args.supersedes:
        prior_raw=args.supersedes.read_bytes()
        prior=json.loads(prior_raw)
        report['supersedes']={'path':str(args.supersedes),'sha256':hashlib.sha256(prior_raw).hexdigest(),
            'study':prior['study'],'reason':'State exact document output formats before measurement'}
    with args.out.open('x') as out:out.write(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'status':report['kind'],'proposed_tasks':len(schedule),'paid_calls':0,'out':str(args.out)}))


if __name__=='__main__':main()
