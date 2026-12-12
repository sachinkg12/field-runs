import asyncio
import json


class NullRecorder:
    def append(self,event):pass


class AgentRunner:
    """The loop has no provider, task-tool or execution-mode branches."""
    def __init__(self, model, strategy, max_turns=64, recorder=None):
        self.model, self.strategy, self.max_turns = model, strategy, max_turns
        self.recorder=recorder or NullRecorder()

    async def run(self, task):
        messages = [{'role': 'user', 'content': task}]
        tools = await self.strategy.definitions()
        total_calls = 0
        for _ in range(self.max_turns):
            blocks = await self.model.next(messages, tools)
            self.recorder.append({'event':'model-response','content':blocks})
            messages.append({'role': 'assistant', 'content': blocks})
            calls = [b for b in blocks if b['type'] == 'tool_use']
            if not calls:
                return {'final': ''.join(b['text'] for b in blocks if b['type'] == 'text'), 'messages': messages}
            total_calls += len(calls)
            if len(calls) > 32 or total_calls > 256:
                raise RuntimeError('Task tool-call limit exceeded')
            concurrency = asyncio.Semaphore(8)
            async def call(block):
                async with concurrency:
                    self.recorder.append({'event':'dispatch','call':block})
                    try:value = await self.strategy.dispatch(block['name'], block['input'])
                    except BaseException as error:
                        self.recorder.append({'event':'tool-error','tool_use_id':block['id'],'name':block['name'],
                                              'error_type':type(error).__name__})
                        raise
                    self.recorder.append({'event':'tool-result','tool_use_id':block['id'],'name':block['name'],'result':value})
                return {'type': 'tool_result', 'tool_use_id': block['id'], 'content': json.dumps(value)}
            results = await asyncio.gather(*(call(b) for b in calls), return_exceptions=True)
            failures = [r for r in results if isinstance(r, BaseException)]
            if failures:
                raise RuntimeError('Tool batch failed after settlement') from failures[0]
            messages.append({'role': 'user', 'content': results})
        raise RuntimeError('Task model-turn limit reached')
