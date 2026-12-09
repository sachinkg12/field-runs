"""Fictional server with a per-batch name prefix, using unchanged native schemas."""
import argparse
from pathlib import Path
import uuid

from mcp_server import FastMCP, DelayLists, execute, definitions, event


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--domain', required=True)
    parser.add_argument('--namespace', required=True)
    parser.add_argument('--port', type=int, required=True)
    parser.add_argument('--control', type=Path, required=True)
    parser.add_argument('--events', type=Path, required=True)
    args = parser.parse_args()
    server = FastMCP(args.domain, middleware=[DelayLists(args.domain, args.control)])

    def handler(name):
        async def operation(project: str, record_id: str = '', detail: str = '') -> dict:
            value = execute(name, project, record_id, detail) | {'execution_id': uuid.uuid4().hex}
            event(args.events, {'domain': args.domain, 'tool': name,
                'arguments': {'project': project, 'record_id': record_id, 'detail': detail}, 'result': value})
            return value
        return operation

    for item in definitions(args.domain):
        server.tool(handler(item.name), name=args.namespace + item.name, description=item.description)
    server.run(transport='http', host='127.0.0.1', port=args.port, path='/mcp',
               json_response=True, stateless_http=True, show_banner=False, log_level='ERROR')


if __name__ == '__main__':
    main()
