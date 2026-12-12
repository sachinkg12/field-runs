"""Actual Python MCP client and Anthropic SDK tool loop."""
import argparse
import asyncio
import json
from pathlib import Path
import time

from anthropic import AsyncAnthropic
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

from common import CODE_DESCRIPTION, CODE_SCHEMA, FIXTURES, SYSTEM, request_json, save


async def run(job):
    started = time.perf_counter()
    messages = [{'role': 'user', 'content': FIXTURES['task']}]
    client = AsyncAnthropic(api_key='local-capture-boundary', base_url=job['provider_url'], max_retries=0, timeout=120)
    async with Client(StreamableHttpTransport(job['backend_url'] + '/mcp', headers={'x-run-id': job['run_id']})) as mcp:
        catalog = await mcp.list_tools()
        tools = [{'name': t.name, 'description': t.description, 'input_schema': t.inputSchema} for t in catalog]
        if job['mode'] == 'code':
            tools = [{'name': 'codemode', 'description': CODE_DESCRIPTION, 'input_schema': CODE_SCHEMA}]
        save(Path(job['out']) / 'tools.json', tools)
        for turn in range(10):
            response = await client.messages.create(model=job['model'], max_tokens=2048,
                thinking={'type': 'adaptive', 'display': 'omitted'}, output_config={'effort': 'low'},
                service_tier='standard_only', system=SYSTEM, messages=messages, tools=tools)
            blocks = [b.model_dump(exclude_none=True) for b in response.content]
            messages.append({'role': 'assistant', 'content': blocks})
            calls = [b for b in response.content if b.type == 'tool_use']
            if not calls:
                save(Path(job['out']) / 'client.json', {'client': 'python', 'mode': job['mode'],
                    'final': ''.join(b.text for b in response.content if b.type == 'text'),
                    'messages': messages, 'elapsed_ms': (time.perf_counter() - started) * 1000})
                await client.close()
                return
            async def dispatch(call):
                if job['mode'] == 'code':
                    if call.name != 'codemode' or set(call.input) != {'code'}: raise ValueError('Invalid code tool call')
                    value = await asyncio.to_thread(request_json, job['runtime_url'] + '/execute', {'run_id': job['run_id'], 'code': call.input['code']})
                else:
                    if call.name not in {t.name for t in catalog}: raise ValueError('Unknown tool')
                    value = (await mcp.call_tool(call.name, call.input)).data
                return {'type': 'tool_result', 'tool_use_id': call.id, 'content': json.dumps(value)}
            results = await asyncio.gather(*(dispatch(call) for call in calls))
            messages.append({'role': 'user', 'content': results})
    raise RuntimeError('Model turn limit reached')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('job', type=Path)
    args = parser.parse_args()
    asyncio.run(run(json.loads(args.job.read_text())))
