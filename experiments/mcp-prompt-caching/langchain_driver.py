"""Released LangChain path against the shared local HTTP capture endpoint."""
import argparse
import asyncio
from copy import deepcopy
import json
from pathlib import Path
import urllib.request

from langchain.mcp import MCPAdapter
from langchain_anthropic import ChatAnthropic
from langchain_anthropic.chat_models import convert_to_anthropic_tool
from langchain_core.messages import HumanMessage, SystemMessage

from common import CASES, MODEL, ORDER, SYSTEM, catalog_summary, expected, read, save


def control(endpoint, **values):
    assert endpoint.startswith('http://127.0.0.1:')
    request = urllib.request.Request(endpoint + '/_control', json.dumps(values).encode(),
                                     {'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=10) as response:
        assert response.status == 200


def config(endpoint):
    return {'mcpServers': {name: {'url': endpoint + '/mcp/' + name,
                                 'transport': 'http'} for name in ORDER}}


def require_complete(definitions):
    if len(definitions) != 18:
        raise RuntimeError('Incomplete catalog before model request')


async def main(args):
    records = []
    async with MCPAdapter(config(args.endpoint)) as adapter:
        if args.mode == 'discovery':
            for label, delays in [('slow-release', {'build': 0, 'docs': .2, 'release': .4}),
                                  ('slow-build', {'release': 0, 'docs': .2, 'build': .4}),
                                  ('repeat-default', {'release': 0, 'build': 0, 'docs': 0})]:
                control(args.endpoint, framework='langchain', phase=label, delays=delays, unavailable={})
                tools = await adapter.list_tools()
                definitions = [convert_to_anthropic_tool(t) for t in tools]
                assert len(definitions) == 18
                records.append({'phase': label, **catalog_summary(definitions), 'tools': definitions})
        elif args.mode == 'failure':
            control(args.endpoint, framework='langchain', phase='unavailable-first', delays={},
                    unavailable={'release': 503})
            try:
                tools = await adapter.list_tools()
                require_complete([convert_to_anthropic_tool(t) for t in tools])
            except Exception as error:
                records.append({'phase': 'unavailable-first', 'blocked_before_model': True,
                                'error_type': type(error).__name__})
            else:
                raise AssertionError('Unavailable-server case was accepted')
            control(args.endpoint, framework='langchain', phase='unavailable-restored',
                    delays={}, unavailable={})
            tools = await adapter.list_tools()
            require_complete([convert_to_anthropic_tool(t) for t in tools])
            records.append({'phase': 'unavailable-restored', 'count': len(tools)})
        else:
            for arm in ('off', 'on'):
                model = ChatAnthropic(model=MODEL, api_key='offline-not-a-real-key',
                    base_url=args.endpoint, max_tokens=2048,
                    thinking={'type': 'adaptive', 'display': 'omitted'}, reasoning_effort='low',
                    max_retries=0, streaming=False,
                    output_config={'format': {'type': 'json_schema',
                        'schema': read(Path(__file__).parent / 'demo/fixtures/answer-schema.json')}},
                    model_kwargs={'service_tier': 'standard_only'})
                for case in CASES:
                    control(args.endpoint, framework='langchain', phase='request', arm=arm,
                            case_id=case['id'], delays={}, unavailable={})
                    discovered = await adapter.list_tools()
                    definitions = [convert_to_anthropic_tool(t) for t in discovered]
                    require_complete(definitions)
                    if arm == 'on':
                        definitions = deepcopy(definitions)
                        definitions[-1]['cache_control'] = {'type': 'ephemeral'}
                    bound = model.bind_tools(definitions, tool_choice='auto')
                    messages = [SystemMessage(SYSTEM), HumanMessage(case['prompt'])]
                    first = await bound.ainvoke(messages)
                    assert len(first.tool_calls) == 1
                    call = first.tool_calls[0]
                    assert call['name'].endswith(case['tool']) and call['args'] == case['arguments']
                    tools = {t.name: t for t in discovered}
                    result = await tools[call['name']].ainvoke(call)
                    last = await bound.ainvoke(messages + [first, result])
                    assert not last.tool_calls
                    text = last.content if isinstance(last.content, str) else ''.join(
                        p.get('text', '') for p in last.content)
                    actual = json.loads(text)
                    assert actual == expected(case)
                    records.append({'arm': arm, 'case_id': case['id'], 'passed': True, 'answer': actual})
    save(args.out, {'framework': 'langchain', 'mode': args.mode, 'records': records,
                    'provider_calls': 0, 'model_replies_are_prepared': True})


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--endpoint', required=True)
    parser.add_argument('--mode', choices=['discovery', 'requests', 'failure'], required=True)
    parser.add_argument('--out', type=Path, required=True)
    asyncio.run(main(parser.parse_args()))
