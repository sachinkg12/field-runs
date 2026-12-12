package dev.fieldruns;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Arrays;
import java.util.List;
import java.util.Map;

import com.anthropic.models.messages.Model;
import com.anthropic.models.messages.OutputConfig;
import com.anthropic.models.messages.ThinkingConfigAdaptive;
import io.modelcontextprotocol.modern.McpSchema.Implementation;
import io.modelcontextprotocol.modern.client.McpClient;
import io.modelcontextprotocol.modern.client.transport.HttpClientMcpTransport;
import io.modelcontextprotocol.modern.client.transport.McpHttpRequestCustomizer;
import org.springframework.ai.anthropic.*;
import org.springframework.ai.chat.client.ChatClient;
import org.springframework.ai.chat.client.advisor.ToolCallingAdvisor;
import org.springframework.ai.mcp.modern.client.*;
import org.springframework.ai.tool.ToolCallback;
import org.springframework.ai.tool.definition.ToolDefinition;
import tools.jackson.databind.json.JsonMapper;

public final class DocumentClient {
    static final JsonMapper JSON = JsonMapper.builder().build();
    static final HttpClient HTTP = HttpClient.newHttpClient();

    static String post(String url, Object data) {
        try {
            if (!url.startsWith("http://127.0.0.1:")) throw new IllegalArgumentException("Loopback required");
            var request = HttpRequest.newBuilder(URI.create(url)).header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(JSON.writeValueAsString(data))).build();
            var result = HTTP.send(request, HttpResponse.BodyHandlers.ofString());
            if (result.statusCode() != 200) throw new IllegalStateException("Local request failed");
            return result.body();
        } catch (Exception error) { throw new IllegalStateException(error); }
    }

    static ToolCallback callback(String name, String description, String schema, java.util.function.Function<String,String> function) {
        return new ToolCallback() {
            public ToolDefinition getToolDefinition() {
                return ToolDefinition.builder().name(name).description(description).inputSchema(schema).build();
            }
            public String call(String input) { return function.apply(input); }
        };
    }

    @SuppressWarnings("unchecked")
    public static void main(String[] args) throws Exception {
        Map<String,Object> job = JSON.readValue(Files.readString(Path.of(args[0])), Map.class);
        var transport = HttpClientMcpTransport.builder(job.get("backend_url") + "/mcp")
            .requestCustomizer(McpHttpRequestCustomizer.fromSync((request, headers, context) -> headers.set("x-run-id", (String)job.get("run_id"))))
            .build();
        var mcp = McpClient.sync(transport).build();
        var info = new McpModernConnectionInfo("documents", Implementation.builder("document-experiment", "0.1.0").build());
        var provider = SyncModernMcpToolCallbackProvider.builder()
            .connections(List.of(SyncModernMcpConnection.shared(info, mcp))).build();
        ToolCallback[] callbacks;
        if (job.get("mode").equals("code")) {
            callbacks = new ToolCallback[]{callback("codemode", (String)job.get("code_description"),
                JSON.writeValueAsString(job.get("code_schema")), input -> {
                    Map<String,Object> parsed = JSON.readValue(input, Map.class);
                    if (!parsed.keySet().equals(java.util.Set.of("code"))) throw new IllegalArgumentException("Invalid code input");
                    return post(job.get("runtime_url") + "/execute", Map.of("run_id", job.get("run_id"), "code", parsed.get("code")));
                })};
        } else {
            callbacks = Arrays.stream(provider.getToolCallbacks()).map(original -> {
                var d = original.getToolDefinition();
                String name = d.name().replaceFirst("^documents_", "");
                return callback(name, d.description(), d.inputSchema(), original::call);
            }).toArray(ToolCallback[]::new);
            if (callbacks.length != 3) throw new IllegalStateException("Incomplete tool catalog");
        }
        var definitions = Arrays.stream(callbacks).map(c -> Map.of("name", c.getToolDefinition().name(),
            "description", c.getToolDefinition().description(), "input_schema", JSON.readValue(c.getToolDefinition().inputSchema(), Map.class))).toList();
        Path out = Path.of((String)job.get("out"));
        Files.writeString(out.resolve("tools.json"), JSON.writeValueAsString(definitions));
        var options = AnthropicChatOptions.builder().baseUrl((String)job.get("provider_url"))
            .apiKey("local-capture-boundary").maxRetries(0).model(Model.of((String)job.get("model"))).maxTokens(2048)
            .thinkingAdaptive(ThinkingConfigAdaptive.Display.OMITTED).effort(OutputConfig.Effort.LOW)
            .serviceTier(AnthropicServiceTier.STANDARD_ONLY)
            .cacheOptions(AnthropicCacheOptions.builder().strategy(AnthropicCacheStrategy.NONE).build()).build();
        var chat = ChatClient.builder(AnthropicChatModel.builder().options(options).build())
            .defaultAdvisors(ToolCallingAdvisor.builder().build()).defaultSystem((String)job.get("system")).build();
        long started = System.nanoTime();
        String answer = chat.prompt().user((String)job.get("task")).options(options.mutate().toolCallbacks(callbacks)).call().content();
        Files.writeString(out.resolve("client.json"), JSON.writeValueAsString(Map.of("client", "spring-ai",
            "mode", job.get("mode"), "final", answer, "elapsed_ms", (System.nanoTime() - started) / 1e6)));
    }
}
