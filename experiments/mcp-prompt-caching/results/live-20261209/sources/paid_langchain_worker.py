"""Run assigned tasks through released LangChain; no response substitution here."""
import argparse
import asyncio
from copy import deepcopy
import json
import os
from pathlib import Path
import time

from langchain.mcp import MCPAdapter
from langchain_anthropic import ChatAnthropic
from langchain_anthropic.chat_models import convert_to_anthropic_tool
from langchain_core.messages import HumanMessage, SystemMessage

from common import CASES, ROOT, SYSTEM, expected, read, save
from langchain_driver import config, control, require_complete


async def main(args):
    assignment = read(args.jobs)
    endpoint = assignment['endpoint']
    model_id = assignment['model']
    model = ChatAnthropic(model=model_id, api_key='offline-not-a-real-key', base_url=endpoint,
        max_tokens=2048, thinking={'type': 'adaptive', 'display': 'omitted'}, reasoning_effort='low',
        max_retries=0, streaming=False, output_config={'format': {'type': 'json_schema',
        'schema': read(ROOT / 'demo/fixtures/answer-schema.json')}},
        model_kwargs={'service_tier': 'standard_only'})
    async with MCPAdapter(config(endpoint)) as adapter:
        for job in assignment['jobs']:
            case = next(c for c in CASES if c['id'] == job['case_id'])
            directory = Path(assignment['directory']) / job['task_id']
            directory.mkdir(parents=True, exist_ok=False)
            context = {**job, 'framework': 'langchain', 'model': model_id, 'phase': 'paid-task',
                       'namespace': assignment['namespace'], 'delays': {}, 'unavailable': {}}
            control(endpoint, **context)
            started, epoch = time.perf_counter(), time.time()
            result_record = {**context, 'passed': False, 'pid': os.getpid(), 'started': epoch}
            try:
                discovery_started = time.perf_counter()
                discovered = await adapter.list_tools()
                definitions = [convert_to_anthropic_tool(t) for t in discovered]
                require_complete(definitions)
                result_record['discovery_ms'] = (time.perf_counter() - discovery_started) * 1000
                if job['arm'] == 'on':
                    definitions = deepcopy(definitions)
                    definitions[-1]['cache_control'] = {'type': 'ephemeral'}
                save(directory / 'discovery.json', {'tools': definitions})
                bound = model.bind_tools(definitions, tool_choice='auto')
                messages = [SystemMessage(SYSTEM), HumanMessage(case['prompt'])]
                first = await bound.ainvoke(messages)
                if len(first.tool_calls) != 1:
                    raise RuntimeError('Expected one tool selection')
                call = first.tool_calls[0]
                normalized = {'record_id': '', 'detail': '', **call['args']}
                if (not call['name'].endswith(assignment['namespace'] + case['tool'])
                        or normalized != case['arguments']
                        or not set(call['args']) <= {'project', 'record_id', 'detail'}):
                    raise RuntimeError('Incorrect selected operation or arguments')
                tools = {t.name: t for t in discovered}
                tool_result = await tools[call['name']].ainvoke(call)
                save(directory / 'tool-message.json', tool_result.model_dump(mode='json'))
                last = await bound.ainvoke(messages + [first, tool_result])
                if last.tool_calls:
                    raise RuntimeError('Unexpected further tool selection')
                text = last.content if isinstance(last.content, str) else ''.join(
                    b.get('text', '') for b in last.content)
                actual = json.loads(text)
                if actual != expected(case):
                    raise RuntimeError('Incorrect final answer')
                result_record.update(passed=True, answer=actual)
            except Exception as error:
                result_record.update(error_type=type(error).__name__, error=str(error)[:1000])
            finally:
                result_record.update(ended=time.time(), elapsed_ms=(time.perf_counter() - started) * 1000)
                save(directory / 'task.json', result_record)
                print(json.dumps({'task': job['task_id'], 'passed': result_record['passed']}), flush=True)
            if not result_record['passed']:
                raise RuntimeError('Task failed; stopping this worker')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--jobs', type=Path, required=True)
    asyncio.run(main(parser.parse_args()))
