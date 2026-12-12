import { DynamicWorkerExecutor } from '@cloudflare/codemode';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StreamableHTTPClientTransport } from '@modelcontextprotocol/sdk/client/streamableHttp.js';
import { CfWorkerJsonSchemaValidator } from '@modelcontextprotocol/sdk/validation/cfworker';

// The generated program receives only these functions. It receives no backend
// address, authentication header, task context, file access or outbound network.
export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === '/health') return Response.json({runtime: '@cloudflare/codemode', version: '0.5.7'});
    if (url.pathname !== '/execute' || request.method !== 'POST') return new Response('Not found', {status: 404});
    const {code, run_id} = await request.json();
    if (typeof code !== 'string' || code.length > 24000 || !/^[a-f0-9]{32}$/.test(run_id)) {
      return Response.json({error: 'Invalid execution request'}, {status: 400});
    }
    const client = new Client({name: 'local-code-mode-connector', version: '0.1.0'}, {
      jsonSchemaValidator: new CfWorkerJsonSchemaValidator()
    });
    try {
      const executionId = crypto.randomUUID();
      await client.connect(new StreamableHTTPClientTransport(new URL(env.BACKEND_URL + '/mcp'), {
        requestInit: {headers: {'x-run-id': run_id, 'x-execution-id': executionId}}
      }));
      const {tools} = await client.listTools();
      const fns = Object.fromEntries(tools.map(tool => [tool.name, async args => {
        const result = await client.callTool({name: tool.name, arguments: args});
        return result.structuredContent ?? JSON.parse(result.content.find(c => c.type === 'text').text);
      }]));
      const executor = new DynamicWorkerExecutor({loader: env.LOADER, timeout: 15000, globalOutbound: null});
      const result = await executor.execute(code, [{name: 'documents', fns}]);
      return Response.json({...result, execution_id: executionId});
    } catch (error) {
      return Response.json({error: String(error.message)});
    } finally {
      await client.close();
    }
  }
};
