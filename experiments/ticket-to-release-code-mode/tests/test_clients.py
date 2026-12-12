import asyncio
import unittest

from clients.contracts import Definition
from clients.runner import AgentRunner
from clients.strategies import DirectStrategy, CodeStrategy, StrategyRegistry
from clients.adapters import LocalModel, post


class Gateway:
    def __init__(self): self.calls = []
    async def definitions(self): return [Definition('added_tool', 'Added through registration', {'type': 'object'})]
    async def call(self, name, arguments):
        self.calls.append(name)
        return {'ok': True, 'name': name}


class Clients(unittest.IsolatedAsyncioTestCase):
    async def test_new_tool_needs_no_runner_or_direct_strategy_change(self):
        gateway = Gateway()
        class Model:
            async def next(self, messages, tools):
                if len(messages) == 1:
                    return [{'type': 'tool_use', 'id': 'one', 'name': tools[0].name, 'input': {}}]
                return [{'type': 'text', 'text': 'done'}]
        result = await AgentRunner(Model(), DirectStrategy(gateway)).run('task')
        self.assertEqual(result['final'], 'done')
        self.assertEqual(gateway.calls, ['added_tool'])

    async def test_code_catalog_includes_extension_without_code_strategy_edit(self):
        class Executor:
            async def execute(self, code): return {'result': code}
        strategy = CodeStrategy(Gateway(), Executor())
        self.assertIn('added_tool', (await strategy.definitions())[0].description)
        self.assertEqual((await strategy.dispatch('codemode', {'code': 'async()=>1'}))['result'], 'async()=>1')
        for name, arguments in [('unknown', {'code': ''}), ('codemode', {'code': 'x', 'permissions': True})]:
            with self.assertRaises(ValueError): await strategy.dispatch(name, arguments)

    async def test_independent_calls_can_run_concurrently(self):
        started = set()
        class Strategy:
            async def definitions(self): return []
            async def dispatch(self, name, args):
                started.add(name)
                for _ in range(20):
                    if len(started) == 2: return {'ok': True}
                    await asyncio.sleep(0)
                raise AssertionError('Independent calls were serialized')
        class Model:
            async def next(self, messages, tools):
                if len(messages) == 1:
                    return [{'type': 'tool_use', 'id': n, 'name': n, 'input': {}} for n in ['one','two']]
                return [{'type': 'text', 'text': 'done'}]
        self.assertEqual((await AgentRunner(Model(), Strategy()).run('task'))['final'], 'done')

    async def test_turn_limit(self):
        class Model:
            async def next(self, messages, tools):
                return [{'type': 'tool_use', 'id': 'repeat', 'name': 'added_tool', 'input': {}}]
        with self.assertRaises(RuntimeError): await AgentRunner(Model(), DirectStrategy(Gateway()), 2).run('task')

    async def test_parallelism_matches_the_eight_call_limit(self):
        active=peak=0
        class Strategy:
            async def definitions(self):return []
            async def dispatch(self,name,args):
                nonlocal active,peak
                active+=1;peak=max(peak,active)
                await asyncio.sleep(.001)
                active-=1;return {'ok':True}
        class Model:
            async def next(self,messages,tools):
                if len(messages)==1:return [{'type':'tool_use','id':str(i),'name':str(i),'input':{}} for i in range(16)]
                return [{'type':'text','text':'done'}]
        await AgentRunner(Model(),Strategy()).run('task')
        self.assertEqual(peak,8)

    def test_registry_extends_without_branching_and_rejects_duplicates(self):
        class AddedStrategy:
            name = 'extension'
        value = AddedStrategy()
        self.assertIs(StrategyRegistry([value]).select('extension'), value)
        with self.assertRaises(ValueError): StrategyRegistry([value, value])
        with self.assertRaises(ValueError): StrategyRegistry([value]).select('unknown')

    def test_external_model_and_execution_endpoints_rejected(self):
        for url in ['https://api.anthropic.com', 'http://127.0.0.1:80@evil.invalid', 'http://localhost:80']:
            with self.assertRaises(ValueError): LocalModel(url)
            with self.assertRaises(ValueError): post(url, {})


if __name__ == '__main__': unittest.main()
