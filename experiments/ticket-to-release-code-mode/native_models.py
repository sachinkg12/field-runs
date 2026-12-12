"""Native API codecs behind the existing Model protocol; no workflow branches."""
import asyncio
import json
from credential_smoke import clone


def calls(blocks):return [b for b in blocks if b['type']=='tool_use']


def validate_blocks(blocks):
    ids=[]
    for b in blocks:
        if b['type']=='tool_use':
            if not all(isinstance(b.get(k),str) and b[k] for k in ('id','name')) or not isinstance(b.get('input'),dict):
                raise ValueError('Invalid native function call')
            ids.append(b['id'])
    if len(ids)!=len(set(ids)):raise ValueError('Duplicate function call ID')
    return blocks


class ClaudeCodec:
    def user(self,task):return [{'role':'user','content':task}]
    def outputs(self,r):return r['content']
    def normalize(self,r):
        if r['stop_reason'] not in {'tool_use','end_turn'}:raise ValueError('Incomplete Claude response')
        return validate_blocks([clone(b) for b in r['content'] if b['type'] in {'text','tool_use'}])
    def assistant(self,r):return [{'role':'assistant','content':clone(r['content'])}]
    def results(self,blocks,names):return [{'role':'user','content':clone(blocks)}]
    def payload(self,model,system,history,tools,limit):
        return {'model':model,'system':system,'messages':clone(history),'max_tokens':limit,
            'tools':[{'name':d.name,'description':d.description,'input_schema':d.schema} for d in tools],
            'thinking':{'type':'adaptive','display':'omitted'},'output_config':{'effort':'low'},'service_tier':'standard_only'}


class OpenAICodec:
    def user(self,task):return [{'role':'user','content':task}]
    def outputs(self,r):return r['output']
    def normalize(self,r):
        if r['status']!='completed':raise ValueError('Incomplete OpenAI response')
        blocks=[]
        for item in r['output']:
            if item['type']=='function_call':
                blocks.append({'type':'tool_use','id':item['call_id'],'name':item['name'],'input':json.loads(item['arguments'])})
            elif item['type']=='message':
                for c in item['content']:
                    if c['type']=='output_text':blocks.append({'type':'text','text':c['text']})
                    elif c['type']=='refusal':raise ValueError('Model refused task')
            elif item['type']!='reasoning':raise ValueError('Unexpected hosted tool/output')
        return validate_blocks(blocks)
    def assistant(self,r):return clone(r['output']) # Includes encrypted reasoning unchanged.
    def results(self,blocks,names):
        return [{'type':'function_call_output','call_id':b['tool_use_id'],'output':b['content']} for b in blocks]
    def payload(self,model,system,history,tools,limit):
        return {'model':model,'instructions':system,'input':clone(history),'store':False,
            'max_output_tokens':limit,'reasoning':{'effort':'low'},'parallel_tool_calls':True,'service_tier':'default',
            'tools':[{'type':'function','name':d.name,'description':d.description,'parameters':d.schema,'strict':False} for d in tools]}


class GeminiCodec:
    def user(self,task):return [{'type':'user_input','content':[{'type':'text','text':task}]}]
    def outputs(self,r):return r['steps']
    def normalize(self,r):
        if r['status'] not in {'completed','requires_action'}:raise ValueError('Incomplete Gemini response')
        blocks=[]
        for s in r['steps']:
            if s['type']=='function_call':blocks.append({'type':'tool_use','id':s['id'],'name':s['name'],'input':s['arguments']})
            elif s['type']=='model_output':
                blocks.extend({'type':'text','text':c['text']} for c in s['content'] if c['type']=='text')
            elif s['type']!='thought':raise ValueError('Unexpected hosted tool/output')
        return validate_blocks(blocks)
    def assistant(self,r):return clone(r['steps']) # Includes every opaque thought signature in order.
    def results(self,blocks,names):
        return [{'type':'function_result','name':names[b['tool_use_id']],'call_id':b['tool_use_id'],
                 'result':[{'type':'text','text':b['content']}]} for b in blocks]
    def payload(self,model,system,history,tools,limit):
        return {'model':model,'system_instruction':system,'input':clone(history),'store':False,
            'generation_config':{'thinking_level':'low','max_output_tokens':limit},
            'tools':[{'type':'function','name':d.name,'description':d.description,'parameters':d.schema} for d in tools]}


CODECS={'claude':ClaudeCodec,'openai':OpenAICodec,'gemini':GeminiCodec}


class NativeModel:
    """Keep native reasoning private to the adapter, project only visible actions."""
    def __init__(self,provider,system,limit,transport):
        self.provider,self.system,self.limit,self.transport=provider,system,limit,transport
        self.codec=CODECS[provider.name.lower()]();self.history=[];self.expected=None;self.names={};self.tools=None
    async def next(self,messages,tools):
        if self.expected is None:
            if len(messages)!=1 or messages[0]['role']!='user' or not isinstance(messages[0]['content'],str):
                raise ValueError('Expected one initial task')
            self.history=self.codec.user(messages[0]['content']);self.tools=clone([d.__dict__ for d in tools])
        else:
            if messages[:-1]!=self.expected or messages[-1]['role']!='user':raise ValueError('Conversation was changed or duplicated')
            results=messages[-1]['content']
            if not isinstance(results,list) or any(b.get('type')!='tool_result' for b in results):raise ValueError('Expected tool results')
            if len(results)!=len(self.names) or {b['tool_use_id'] for b in results}!=set(self.names):raise ValueError('Missing/duplicate tool results')
            self.history.extend(self.codec.results(results,self.names))
            if clone([d.__dict__ for d in tools])!=self.tools:raise ValueError('Tool catalog changed')
        body=self.codec.payload(self.provider.model,self.system,self.history,tools,self.limit)
        response=await asyncio.to_thread(self.transport.send,body,self.limit)
        if response['model']!=self.provider.model:raise ValueError('Provider returned a different model')
        blocks=self.codec.normalize(response)
        if not blocks:raise ValueError('No visible answer or tool action')
        self.history.extend(self.codec.assistant(response))
        self.expected=clone(messages)+[{'role':'assistant','content':clone(blocks)}]
        self.names={b['id']:b['name'] for b in calls(blocks)}
        return blocks
