import json
from .contracts import Definition

CODE_SCHEMA = {'type': 'object', 'properties': {'code': {'type': 'string', 'maxLength': 64000}},
               'required': ['code'], 'additionalProperties': False}


def code_description(definitions):
    definitions = sorted(definitions, key=lambda x: x.name)
    return ('Run a JavaScript async arrow function in an isolated executor. The release namespace exposes '
            'the same tools as direct calling. Each returns a JSON object with ok, plus its result or error. '
            'Use loops, conditions and Promise.all for independent work. There is no filesystem or outbound '
            'network access. Tool permissions still apply. Return the information needed for the next decision. '
            'Read the actual ticket and tool results. Tool definitions: ' + json.dumps([
                {'name': t.name, 'description': t.description, 'input_schema': t.schema} for t in definitions],
                separators=(',', ':'), sort_keys=True))


class DirectStrategy:
    name = 'ordinary'
    def __init__(self, gateway):
        self.gateway = gateway

    async def definitions(self):
        return await self.gateway.definitions()

    async def dispatch(self, name, arguments):
        return await self.gateway.call(name, arguments)


class CodeStrategy:
    name = 'code'
    def __init__(self, gateway, executor, description=None,schema=None):
        self.gateway, self.executor = gateway, executor
        self.description,self.schema=description,schema or CODE_SCHEMA

    async def definitions(self):
        return [Definition('codemode', self.description or code_description(await self.gateway.definitions()), self.schema)]

    async def dispatch(self, name, arguments):
        if name != 'codemode' or set(arguments) != {'code'} or not isinstance(arguments['code'], str):
            raise ValueError('Invalid code tool call')
        if len(arguments['code']) > 64000:
            raise ValueError('Program is too long')
        return await self.executor.execute(arguments['code'])


class StrategyRegistry:
    def __init__(self, strategies):
        self.strategies = {}
        for strategy in strategies:
            if strategy.name in self.strategies:
                raise ValueError('Duplicate strategy')
            self.strategies[strategy.name] = strategy

    def select(self, name):
        if name not in self.strategies:
            raise ValueError('Unknown execution strategy')
        return self.strategies[name]
