import { DynamicWorkerExecutor } from '@cloudflare/codemode';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StreamableHTTPClientTransport } from '@modelcontextprotocol/sdk/client/streamableHttp.js';
import { CfWorkerJsonSchemaValidator } from '@modelcontextprotocol/sdk/validation/cfworker';

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === '/health') return Response.json({ready: true, executor: '@cloudflare/codemode 0.5.7', instance: env.INSTANCE_ID});
    if (url.pathname !== '/execute' || request.method !== 'POST') return new Response('Not found', {status: 404});
    if (request.headers.get('x-supervisor-token') !== env.SUPERVISOR_TOKEN)
      return Response.json({error: 'Execution supervisor required'}, {status: 403});
    const {code, task_token, execution_id} = await request.json();
    if (typeof code !== 'string' || code.length > 64000 || !/^[a-f0-9]{48}$/.test(task_token))
      return Response.json({error: 'Invalid execution request'}, {status: 400});
    const client = new Client({name: 'ticket-release-connector', version: '0.1.0'}, {
      jsonSchemaValidator: new CfWorkerJsonSchemaValidator()
    });
    try {
      const executionId = execution_id;
      if (typeof executionId !== 'string' || !/^[a-f0-9-]{36}$/.test(executionId)) throw new Error('Invalid execution identifier');
      await client.connect(new StreamableHTTPClientTransport(new URL(env.BACKEND_URL + '/mcp'), {
        requestInit: {headers: {'x-task-token': task_token, 'x-execution-id': executionId}}
      }));
      const {tools} = await client.listTools();
      const pending = new Set();
      let operations = 0;
      const fns = Object.fromEntries(tools.map(tool => [tool.name, async args => {
        if (++operations > 256) throw new Error('Execution tool-operation limit exceeded');
        const work = (async () => {
          const result = await client.callTool({name: tool.name, arguments: args}, undefined, {timeout: 180000});
          if (result.isError) return {ok:false,denied:true,error:result.content.map(c=>c.text??'').join(' ').slice(0,4000),boundary:'mcp-input-validation'};
          return result.structuredContent ?? JSON.parse(result.content.find(c => c.type === 'text').text);
        })();
        pending.add(work);
        try { return await work; } finally { pending.delete(work); }
      }]));
      const executor = new DynamicWorkerExecutor({loader: env.LOADER, timeout: 180000, globalOutbound: null});
      const result = await executor.execute(code, [{name: env.TOOL_NAMESPACE ?? 'release', fns}]);
      const outstanding = pending.size;
      await Promise.allSettled([...pending]);
      return Response.json({...result, execution_id: executionId,
        ...(outstanding ? {error: 'Program returned before its tool operations completed', unawaited_operations: outstanding} : {})});
    } catch (error) {
      return Response.json({error: String(error.message)});
    } finally {
      await client.close();
    }
  }
};
