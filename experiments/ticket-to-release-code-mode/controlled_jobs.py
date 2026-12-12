"""Controlled job versions and prepared replies; no live model outputs."""
import json
from pathlib import Path
from app.applications import SUMMARY,SUMMARY_CODE
from controlled_study import ORDINARY_GUIDANCE,SUMMARY_CHAINING_GUIDANCE,summary_code_description,chained_read_program
from workload_jobs import SummaryJob,CodingJob
from release_record import INSTRUCTION,grade
from transport import save

ROOT=Path(__file__).resolve().parent
SHARED_GUIDANCE=(' Study instance identifiers in tool descriptions are operational metadata, not task facts. '
                'Do not include them in saved records. '+ORDINARY_GUIDANCE+
                ' If a program executor is available, '+SUMMARY_CHAINING_GUIDANCE)


class ReleaseRecordScenario:
    def __init__(self,mode,fault=None):self.mode,self.index,self.fault=mode,0,fault
    def reply(self):
        from prepared import tool
        record=json.loads((ROOT/'fixtures/release-record-reference.json').read_text())
        if self.fault=='wrong-window':
            w=record['deployment_window'];w['start'],w['end']=w['end'],w['start']
        if self.fault=='wrong-metric':record['rollback']['metric']='latency'
        content=json.dumps(record,separators=(',',':'))
        calls=[('read_document',{'document_id':'release-17'}),('read_document',{'document_id':'rollout-17'}),
               ('write_draft',{'draft_id':'draft-release-17','content':content})]
        i=self.index;self.index+=1
        if self.mode=='ordinary':
            if i>=len(calls):return [{'type':'text','text':'Saved the release record.'}]
            return [tool(*calls[i])]
        if i==0:return [tool('codemode',{'code':chained_read_program('release-17')})]
        if i==1:return [tool('codemode',{'code':'async()=>await documents.write_draft('+json.dumps(calls[2][1])+')'})]
        return [{'type':'text','text':'Saved the release record.'}]


class ReleaseRecordJob(SummaryJob):
    contract='release-record-v2'
    task=INSTRUCTION
    system=SummaryJob.system+SHARED_GUIDANCE
    task_options={**SummaryJob.task_options,'code_description':summary_code_description(SUMMARY_CODE)}
    def __init__(self,fault=None):self.fault=fault
    def scenario(self,token,mode,control,out):return ReleaseRecordScenario(mode,self.fault)
    def collect(self,out,backend,state):
        result=grade(state['state']['drafts'],state['state']['exports'])
        reads={e['result']['document_id'] for e in state['events'] if e['event']=='completed' and 'document_id' in e.get('result',{})}
        result['required_reads_complete']={'release-17','rollout-17'}<=reads
        save(out/'summary-verification.json',result)


class ControlledCodingJob(CodingJob):
    contract='coding-v1'
    system=CodingJob.system+SHARED_GUIDANCE
    def __init__(self,fault=None):pass
    def scenario(self,token,mode,control,out):
        # Reuse scripted operations without the legacy fixture's approval grants.
        scenario=super().scenario(token,mode,control,out)
        scenario.approved=True
        return scenario


JOBS={'summary':ReleaseRecordJob,'coding':ControlledCodingJob}


class PreparedCachedSender:
    """Synthetic cache categories exercise accounting; never model measurements."""
    def __init__(self,provider,scenario,policy,fault=None):
        from native_pilot import FixtureSender
        self.original=FixtureSender(provider,scenario)
        self.provider,self.policy,self.fault=provider,policy,fault
        self.calls=0
    def __call__(self,body):
        status,response,identity=self.original(body)
        first=self.calls==0;self.calls+=1
        on=not self.policy.require_zero_usage
        read=0 if first or not on else 1900
        write=2000 if first and on else 0
        if first and self.fault=='first-cache':read=80
        if self.provider.name.lower()=='claude':
            response['usage']={'input_tokens':100,'output_tokens':100,'cache_read_input_tokens':read,
                'cache_creation_input_tokens':write,
                'cache_creation':{'ephemeral_5m_input_tokens':write,'ephemeral_1h_input_tokens':0},
                'output_tokens_details':{'thinking_tokens':7}}
        elif self.provider.name.lower()=='openai':
            response['usage']={'input_tokens':100+read+write,'output_tokens':100,
                'total_tokens':200+read+write,'input_tokens_details':{'cached_tokens':read,
                    'cache_write_tokens':write,'cache_write_tokens_details':{'ttl_30m_tokens':write,'ttl_12h_tokens':0}}}
        else:raise ValueError('Prepared controlled sender supports checked Claude/GPT routes only')
        if first and self.fault=='unpriced':response['usage']['new_unpriced_category']=1
        return status,response,identity
