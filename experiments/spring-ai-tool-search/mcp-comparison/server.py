"""One loopback MCP server wrapping the original read-only maintenance tools."""
import argparse
import asyncio
from contextvars import ContextVar
import json
from pathlib import Path
import socket
import sys

from mcp.server.lowlevel import Server
from mcp_types import CallToolResult, ListToolsResult, TextContent, Tool
import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "langchain-comparison"))
from pump import Catalog

ACCOUNT = ContextVar("account")


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def application(catalog, events):
    tools = {r["name"]: Tool(name=r["name"], description=r["description"], inputSchema=json.loads(r["schema"]))
             for r in catalog.definitions["tools"]}

    def record(event, **payload):
        with events.open("a", encoding="utf-8") as stream:
            stream.write(compact({"event": event, **ACCOUNT.get(), **payload}) + "\n")

    async def list_tools(_context, _params):
        record("tools/list", count=len(tools))
        return ListToolsResult(tools=list(tools.values()))

    async def call_tool(_context, params):
        result = catalog.request({"name": params.name, "arguments": params.arguments or {}})
        record("tools/call", name=params.name, arguments=params.arguments or {}, result=result)
        return CallToolResult(content=[TextContent(type="text", text=compact(result))])

    server = Server("pump-catalog", version="1.0", on_list_tools=list_tools, on_call_tool=call_tool)
    app = server.streamable_http_app(stateless_http=True, json_response=True)

    async def tagged(scope, receive, send):
        headers = dict(scope.get("headers", ()))
        tag = ACCOUNT.set({key: headers.get(name, b"").decode()
                           for key, name in (("client", b"x-pump-client"), ("run", b"x-pump-run"),
                                             ("protocol", b"mcp-protocol-version"))})
        try:
            await app(scope, receive, send)
        finally:
            ACCOUNT.reset(tag)

    return tagged


async def serve(port_file, events):
    with Catalog() as catalog, socket.socket() as socket_:
        socket_.bind(("127.0.0.1", 0))
        socket_.listen()
        port_file.write_text(str(socket_.getsockname()[1]))
        server = uvicorn.Server(uvicorn.Config(application(catalog, events), log_level="warning", access_log=False))
        await server.serve(sockets=[socket_])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("port_file", type=Path)
    parser.add_argument("events", type=Path)
    args = parser.parse_args()
    asyncio.run(serve(args.port_file, args.events))
