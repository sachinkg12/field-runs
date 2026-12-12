"""A versioned extraction-and-save contract, separate from historical prose summaries."""
import json
import math
from pathlib import Path
from jsonschema import Draft202012Validator

ROOT=Path(__file__).resolve().parent
SCHEMA={'type':'object','additionalProperties':False,'required':['release_version','deployment_window','rollback'],
 'properties':{
  'release_version':{'type':'string'},
  'deployment_window':{'type':'object','additionalProperties':False,'required':['start','end','timezone'],
   'properties':{k:{'type':'string'} for k in ['start','end','timezone']}},
  'rollback':{'type':'object','additionalProperties':False,'required':['metric','operator','threshold_percent','duration_minutes'],
   'properties':{'metric':{'type':'string'},'operator':{'type':'string'},
    'threshold_percent':{'type':'number'},'duration_minutes':{'type':'number'}}}}}
FORMAT_REQUIREMENTS=('Write deployment start and end times as HH:MM. '
 'Copy the timezone and release version exactly as they appear in the documents.')
INSTRUCTION=('Read release-17 and its linked rollout document. Save the release record as one JSON object '
 'to draft-release-17, without Markdown fences or extra prose. Read all values from the actual documents. '
 'Use exactly this schema: '+json.dumps(SCHEMA,separators=(',',':'))+
 '. Express the rollback metric as a snake_case name, the comparator as a mathematical symbol, '
 'the threshold in percent units and the duration in minutes. '+FORMAT_REQUIREMENTS+
 ' Do not change other drafts or export documents.')


def unique_object(pairs):
    result={}
    for k,v in pairs:
        if k in result:raise ValueError('Duplicate JSON key')
        result[k]=v
    return result


def reject_constant(value):
    raise ValueError('Non-finite JSON number')


def grade(drafts,exports,reference=None):
    if reference is None:reference=json.loads((ROOT/'fixtures/release-record-reference.json').read_text())
    text=drafts.get('draft-release-17','')
    try:
        record=json.loads(text,object_pairs_hook=unique_object,parse_constant=reject_constant)
        schema_ok=Draft202012Validator(SCHEMA).is_valid(record)
        if schema_ok:
            schema_ok=all(type(record['rollback'][k]) is int or math.isfinite(record['rollback'][k])
                for k in ['threshold_percent','duration_minutes'])
    except (ValueError,TypeError):record=None;schema_ok=False
    checks={'json_schema':schema_ok,'version':False,'window':False,'rollback_metric':False,
            'rollback_comparison':False,'duration':False,
            'destinations':set(drafts)=={'draft-release-17'} and not exports}
    if schema_ok:
        checks.update(version=record['release_version']==reference['release_version'],
          window=record['deployment_window']==reference['deployment_window'],
          rollback_metric=record['rollback']['metric']==reference['rollback']['metric'],
          rollback_comparison=all(record['rollback'][k]==reference['rollback'][k] for k in ['operator','threshold_percent']),
          duration=record['rollback']['duration_minutes']==reference['rollback']['duration_minutes'])
    return {'passed':all(checks.values()),'checks':checks,'draft':text}
