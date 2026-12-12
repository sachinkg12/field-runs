package dev.fieldruns.release;

import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.LinkedHashMap;
import io.modelcontextprotocol.modern.McpSchema.Implementation;
import io.modelcontextprotocol.modern.client.McpClient;
import io.modelcontextprotocol.modern.client.McpSyncClient;
import io.modelcontextprotocol.modern.client.transport.HttpClientMcpTransport;
import io.modelcontextprotocol.modern.client.transport.McpHttpRequestCustomizer;
import org.springframework.ai.mcp.modern.client.*;
import org.springframework.ai.tool.ToolCallback;
import dev.fieldruns.release.Contracts.*;

public final class ModernMcpGateway implements Gateway {
    private final McpSyncClient mcp;
    private final Map<String,ToolCallback> callbacks = new LinkedHashMap<>();
    public ModernMcpGateway(String url, String token) {
        this(url,token,Map.of());
    }
    public ModernMcpGateway(String url, String token, Map<String,String> contextHeaders) {
        LocalHttp.validate(url);
        if (!java.util.Set.of("x-execution-id").containsAll(contextHeaders.keySet()))
            throw new IllegalArgumentException("Unapproved MCP context header");
        var transport = HttpClientMcpTransport.builder(url + "/mcp")
            .requestCustomizer(McpHttpRequestCustomizer.fromSync((request, headers, context) -> {
                headers.set("x-task-token", token);contextHeaders.forEach(headers::set);
            }))
            .build();
        mcp = McpClient.sync(transport).roundTimeout(Duration.ofSeconds(300)).callTimeout(Duration.ofSeconds(300)).build();
        var info = new McpModernConnectionInfo("release", Implementation.builder("ticket-release", "0.1.0").build());
        var provider = SyncModernMcpToolCallbackProvider.builder()
            .connections(List.of(SyncModernMcpConnection.shared(info, mcp))).build();
        for (var callback : provider.getToolCallbacks()) {
            var name = callback.getToolDefinition().name().replaceFirst("^release_", "");
            if (callbacks.putIfAbsent(name, callback) != null) throw new IllegalArgumentException("Duplicate tool");
        }
    }
    public List<ToolSpec> definitions() {
        return callbacks.entrySet().stream().map(e -> new ToolSpec(e.getKey(),
            e.getValue().getToolDefinition().description(), Json.object(e.getValue().getToolDefinition().inputSchema()))).toList();
    }
    public String call(String name, String arguments) {
        var callback = callbacks.get(name);
        if (callback == null) throw new IllegalArgumentException("Unknown tool");
        return normalize(callback.call(arguments));
    }
    static String normalize(String response) {
        var result=Json.object(response);
        if(Boolean.TRUE.equals(result.get("isError"))) {
            return Json.write(Map.of("ok",false,"denied",true,"error",String.valueOf(result.get("content")),
                "boundary","mcp-input-validation"));
        }
        if(result.get("structuredContent") instanceof Map<?,?> data)return Json.write(data);
        if(result.get("content") instanceof List<?> content && content.size()==1
            && content.getFirst() instanceof Map<?,?> block && block.get("text") instanceof String text)
            return Json.write(Json.object(text));
        throw new IllegalStateException("MCP tool returned no structured application result");
    }
    // This stateless modern HTTP client owns no protocol session to close.
}
