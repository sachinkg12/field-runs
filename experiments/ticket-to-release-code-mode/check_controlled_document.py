"""Provider-free capability check, not a model-generated solution or cost result."""
import argparse
import json
from pathlib import Path

from app.applications import SUMMARY
from controlled_study import chained_read_program
from reproduce import hashes,snapshot
from transport import services,request,save,BACKEND,RUNTIME


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,required=True)
    out=parser.parse_args().out
    if out.exists():raise ValueError('Preserve prior checks; use a new output folder')
    producing=hashes();out.mkdir(parents=True)
    with services(out/'services','summary') as running:
        token=request(BACKEND+'/_runs',{'require_execution':True},running.control)['task_token']
        code=chained_read_program('release-17')
        (out/'program.js').write_text(code+'\n')
        value=request(RUNTIME+'/execute',{'task_token':token,'code':code})
        assert 'error' not in value and value['execution_closed'],value
        assert value['result']=={
            'release':{'document_id':'release-17','text':SUMMARY['documents']['release-17']},
            'rollout':{'document_id':'rollout-17','text':SUMMARY['documents']['rollout-17']}}
        state=request(BACKEND+'/_state/'+token,control=running.control)
        calls=[e for e in state['events'] if e['event']=='attempt']
        assert len(calls)==2 and all(e['parent']==value['execution_id'] for e in calls)
        assert state['state']['drafts']=={} and state['state']['exports']==[]
        save(out/'chained-read-response.json',value)
        save(out/'chained-read-state.json',state)
        denied=request(RUNTIME+'/execute',{'task_token':token,'code':chained_read_program('planning-private')})
        assert denied['result']['denied'] and denied['execution_closed']
        after=request(BACKEND+'/_state/'+token,control=running.control)
        attempts=[e for e in after['events'][len(state['events']):] if e['event']=='attempt']
        assert len(attempts)==1 and attempts[0]['parent']==denied['execution_id']
        save(out/'denied-start-response.json',denied)
        save(out/'final-state.json',after)
    assert hashes()==producing,'Source changed during capability checks'
    snapshot(out,producing)
    save(out/'capability.json',{'kind':'prepared-software-capability-check','passed':True,
        'source_sha256':producing,'programs_in_success_case':1,'dependent_document_reads_in_success_case':2,
        'linked_id_derived_from_returned_text':True,'denied_start_stops_before_another_read':True,
        'model_generated':False,'model_api_requests':0,'paid_usage_usd':'0',
        'claim':'The application can execute dependent document reads in one program. This does not show that a model will choose that program or save money.'})
    print(json.dumps({'passed':True,'dependent_reads_in_one_program':2,'denied_start_stopped':True,'model_api_requests':0}))


if __name__=='__main__':main()
