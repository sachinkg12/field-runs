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
        LocalHttp.validate(url);
        var transport = HttpClientMcpTransport.builder(url + "/mcp")
            .requestCustomizer(McpHttpRequestCustomizer.fromSync((request, headers, context) -> headers.set("x-task-token", token)))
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
        return callback.call(arguments);
    }
    // This stateless modern HTTP client owns no protocol session to close.
}
