"""The same fictional FastMCP service for both unmodified released clients."""
import argparse
import asyncio
from pathlib import Path
import sys
import uuid

from fastmcp import FastMCP
from fastmcp.server.middleware import Middleware

from common import event, read
sys.path.insert(0, str(Path(__file__).resolve().parent / 'demo'))
from backend import execute
from catalog import definitions


class DelayLists(Middleware):
    def __init__(self, domain, control):
        self.domain, self.control = domain, control

    async def on_list_tools(self, context, call_next):
        await asyncio.sleep(read(self.control).get('delays', {}).get(self.domain, 0))
        return await call_next(context)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--domain', required=True)
    parser.add_argument('--port', type=int, required=True)
    parser.add_argument('--control', type=Path, required=True)
    parser.add_argument('--events', type=Path, required=True)
    args = parser.parse_args()
    server = FastMCP(args.domain, middleware=[DelayLists(args.domain, args.control)])

    def handler(name):
        async def operation(project: str, record_id: str = '', detail: str = '') -> dict:
            value = execute(name, project, record_id, detail) | {'execution_id': uuid.uuid4().hex}
            event(args.events, {'domain': args.domain, 'tool': name,
                               'arguments': {'project': project, 'record_id': record_id, 'detail': detail},
                               'result': value})
            return value
        return operation

    for item in definitions(args.domain):
        server.tool(handler(item.name), name=item.name, description=item.description)
    # Cache hints are left at the released server defaults and recorded on the wire.
    server.run(transport='http', host='127.0.0.1', port=args.port, path='/mcp',
               json_response=True, stateless_http=True, show_banner=False, log_level='ERROR')


if __name__ == '__main__':
    main()
