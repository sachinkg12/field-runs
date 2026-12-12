import asyncio
import json
from pathlib import Path
import sys
import time

from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

from clients.adapters import LocalExecutor, LocalModel, McpGateway
from clients.runner import AgentRunner
from clients.strategies import CodeStrategy, DirectStrategy, StrategyRegistry


async def run(job):
    started = time.perf_counter()
    model = LocalModel(job['provider_url'])
    try:
        async with Client(StreamableHttpTransport(job['backend_url'] + '/mcp',
                headers={'x-task-token': job['task_token']}), timeout=300) as mcp:
            gateway = McpGateway(mcp)
            registry = StrategyRegistry([DirectStrategy(gateway), CodeStrategy(gateway,
                LocalExecutor(job['runtime_url'], job['task_token']))])
            strategy = registry.select(job['mode'])
            tools = await strategy.definitions()
            out = Path(job['out'])
            (out / 'tools.json').write_text(json.dumps([d.__dict__ for d in tools], indent=2) + '\n')
            result = await AgentRunner(model, strategy).run(job['task'])
            result.update(client='python', mode=strategy.name, elapsed_ms=(time.perf_counter() - started) * 1000)
            (out / 'client.json').write_text(json.dumps(result, indent=2) + '\n')
    finally:
        await model.close()


if __name__ == '__main__':
    asyncio.run(run(json.loads(Path(sys.argv[1]).read_text())))
