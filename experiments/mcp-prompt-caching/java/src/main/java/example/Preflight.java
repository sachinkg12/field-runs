package example;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import com.anthropic.models.messages.Model;
import com.anthropic.models.messages.OutputConfig;
import com.anthropic.models.messages.ThinkingConfigAdaptive;
import com.anthropic.models.messages.ToolChoice;
import com.anthropic.models.messages.ToolChoiceAuto;
import io.modelcontextprotocol.modern.McpSchema.Implementation;
import io.modelcontextprotocol.modern.client.McpClient;
import io.modelcontextprotocol.modern.client.transport.HttpClientMcpTransport;
import org.springframework.ai.anthropic.AnthropicCacheOptions;
import org.springframework.ai.anthropic.AnthropicCacheStrategy;
import org.springframework.ai.anthropic.AnthropicChatModel;
import org.springframework.ai.anthropic.AnthropicChatOptions;
import org.springframework.ai.anthropic.AnthropicServiceTier;
import org.springframework.ai.chat.client.ChatClient;
import org.springframework.ai.chat.client.advisor.ToolCallingAdvisor;
import org.springframework.ai.mcp.modern.client.McpModernConnectionInfo;
import org.springframework.ai.mcp.modern.client.SyncModernMcpConnection;
import org.springframework.ai.mcp.modern.client.SyncModernMcpToolCallbackProvider;
import org.springframework.ai.tool.ToolCallback;
import tools.jackson.databind.json.JsonMapper;

public class Preflight {
    static final JsonMapper JSON = JsonMapper.builder().build();
    static final List<String> ORDER = List.of("release", "build", "docs");
    static String endpoint;

    static void control(Map<String, Object> values) throws Exception {
        HttpRequest request = HttpRequest.newBuilder(URI.create(endpoint + "/_control"))
            .header("Content-Type", "application/json")
            .POST(HttpRequest.BodyPublishers.ofString(JSON.writeValueAsString(values))).build();
        if (HttpClient.newHttpClient().send(request, HttpResponse.BodyHandlers.ofString()).statusCode() != 200)
            throw new IllegalStateException("Local control failed");
    }

    static SyncModernMcpToolCallbackProvider provider() {
        var connections = new ArrayList<SyncModernMcpConnection>();
        for (String name : ORDER) {
            var transport = HttpClientMcpTransport.builder(endpoint + "/mcp/" + name).build();
            var client = McpClient.sync(transport).build();
            var info = new McpModernConnectionInfo(name, Implementation.builder("preflight-client", "1.0").build());
            connections.add(SyncModernMcpConnection.shared(info, client));
        }
        return SyncModernMcpToolCallbackProvider.builder().connections(connections).build();
    }

    static List<Map<String, Object>> definitions(ToolCallback[] callbacks) throws Exception {
        var list = new ArrayList<Map<String, Object>>();
        for (var callback : callbacks) {
            var def = callback.getToolDefinition();
            list.add(Map.of("name", def.name(), "description", def.description(),
                "input_schema", JSON.readValue(def.inputSchema(), Map.class)));
        }
        return list;
    }

    static void requireComplete(ToolCallback[] callbacks) {
        if (callbacks.length != 18) throw new IllegalStateException("Incomplete catalog before model request");
    }

    @SuppressWarnings("unchecked")
    public static void main(String[] args) throws Exception {
        endpoint = args[0];
        if (!endpoint.startsWith("http://127.0.0.1:")) throw new IllegalArgumentException("Local endpoint only");
        String mode = args[1];
        Path root = Path.of(args[2]);
        Path output = Path.of(args[3]);
        var records = new ArrayList<Map<String, Object>>();
        var provider = provider();
        if (mode.equals("discovery")) {
            var phases = List.of("slow-release", "slow-build", "repeat-default");
            var delays = List.of(Map.of("build", 0., "docs", .2, "release", .4),
                                 Map.of("release", 0., "docs", .2, "build", .4),
                                 Map.of("release", 0., "build", 0., "docs", 0.));
            for (int i = 0; i < phases.size(); i++) {
                control(Map.of("framework", "spring-ai", "phase", phases.get(i), "delays", delays.get(i), "unavailable", Map.of()));
                var tools = definitions(provider.getToolCallbacks());
                if (tools.size() != 18) throw new IllegalStateException("Incomplete discovered catalog");
                records.add(Map.of("phase", phases.get(i), "tools", tools));
            }
        } else if (mode.equals("failure")) {
            control(Map.of("framework", "spring-ai", "phase", "unavailable-first", "delays", Map.of(), "unavailable", Map.of("release", 503)));
            var callbacks = provider.getToolCallbacks();
            boolean blocked = false;
            try { requireComplete(callbacks); } catch (IllegalStateException expected) { blocked = true; }
            if (!blocked) throw new IllegalStateException("Unavailable-server case was accepted");
            records.add(Map.of("phase", "unavailable-first", "count", callbacks.length, "blocked_before_model", true));
            control(Map.of("framework", "spring-ai", "phase", "unavailable-cooldown", "delays", Map.of(), "unavailable", Map.of()));
            callbacks = provider.getToolCallbacks();
            if (callbacks.length != 12) throw new IllegalStateException("Expected default cool-down omission");
            records.add(Map.of("phase", "unavailable-cooldown", "count", callbacks.length));
            Thread.sleep(30_500);
            control(Map.of("framework", "spring-ai", "phase", "unavailable-restored", "delays", Map.of(), "unavailable", Map.of()));
            callbacks = provider.getToolCallbacks();
            requireComplete(callbacks);
            records.add(Map.of("phase", "unavailable-restored", "count", callbacks.length));
        } else if (mode.equals("requests")) {
            List<Map<String, Object>> cases = JSON.readValue(Files.readString(root.resolve("demo/fixtures/acceptance-cases.json")), List.class);
            for (String arm : List.of("off", "on")) {
                var options = AnthropicChatOptions.builder()
                    .baseUrl(endpoint).apiKey("offline-not-a-real-key").maxRetries(0)
                    .model(Model.of("claude-sonnet-5-5")).maxTokens(2048)
                    .thinkingAdaptive(ThinkingConfigAdaptive.Display.OMITTED)
                    .effort(OutputConfig.Effort.LOW).serviceTier(AnthropicServiceTier.STANDARD_ONLY)
                    .outputSchema(Files.readString(root.resolve("demo/fixtures/answer-schema.json")))
                    .toolChoice(ToolChoice.ofAuto(ToolChoiceAuto.builder().build()))
                    .cacheOptions(AnthropicCacheOptions.builder().strategy(arm.equals("on") ? AnthropicCacheStrategy.TOOLS_ONLY : AnthropicCacheStrategy.NONE).build())
                    .build();
                var model = AnthropicChatModel.builder().options(options).build();
                var chat = ChatClient.builder(model).defaultAdvisors(ToolCallingAdvisor.builder().build())
                    .defaultSystem("Read the requested project record using a tool. Return only JSON with project, record_id and data from the actual tool result.").build();
                for (var item : cases) {
                    control(Map.of("framework", "spring-ai", "phase", "request", "arm", arm,
                                   "case_id", item.get("id"), "delays", Map.of(), "unavailable", Map.of()));
                    var callbacks = provider.getToolCallbacks();
                    requireComplete(callbacks);
                    String answer = chat.prompt().user((String)item.get("prompt"))
                        .options(options.mutate().toolCallbacks(callbacks)).call().content();
                    Map<String, Object> actual = JSON.readValue(answer, Map.class);
                    var arguments = (Map<String, Object>)item.get("arguments");
                    var expected = Map.of("project", arguments.get("project"), "record_id", arguments.get("record_id"), "data", item.get("data"));
                    if (!actual.equals(expected)) throw new IllegalStateException("Wrong final answer");
                    records.add(Map.of("arm", arm, "case_id", item.get("id"), "passed", true, "answer", actual));
                }
            }
        } else {
            throw new IllegalArgumentException("Unknown mode");
        }
        Files.createDirectories(output.getParent());
        Files.writeString(output, JSON.writeValueAsString(Map.of("framework", "spring-ai", "mode", mode,
            "records", records, "provider_calls", 0, "model_replies_are_prepared", true)));
    }
}
