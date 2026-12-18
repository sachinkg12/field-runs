package dev.fieldruns.toolsearch;

import static dev.fieldruns.toolsearch.Experiment.*;
import java.math.BigDecimal;
import java.net.URI;
import java.nio.file.Path;
import java.time.Duration;
import java.util.*;
import java.util.stream.Collectors;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.JsonNode;
import io.modelcontextprotocol.modern.McpSchema.Implementation;
import io.modelcontextprotocol.modern.client.McpClient;
import io.modelcontextprotocol.modern.client.transport.HttpClientMcpTransport;
import io.modelcontextprotocol.modern.client.transport.McpHttpRequestCustomizer;
import org.springframework.ai.mcp.modern.client.McpModernConnectionInfo;
import org.springframework.ai.mcp.modern.client.McpModernToolNamePrefixGenerator;
import org.springframework.ai.mcp.modern.client.SyncModernMcpConnection;
import org.springframework.ai.mcp.modern.client.SyncModernMcpToolCallbackProvider;
import org.springframework.ai.tool.ToolCallback;

/** Spring AI discovers tools and runs them through its own MCP client. */
public final class SpringMcpPump {
    private static List<Catalog.Entry> discover(URI endpoint, String run) {
        var transport = HttpClientMcpTransport.builder(endpoint)
                .connectTimeout(Duration.ofSeconds(5))
                .requestCustomizer(McpHttpRequestCustomizer.fromSync((request, headers, context) -> {
                    headers.set("x-pump-client", "spring-ai");
                    headers.set("x-pump-run", run);
                }))
                .build();
        var client = McpClient.sync(transport).build();
        var info = new McpModernConnectionInfo("pump-catalog", Implementation.builder("spring-ai", "2.1.0").build());
        var callbacks = SyncModernMcpToolCallbackProvider.builder()
                .connections(List.of(SyncModernMcpConnection.shared(info, client)))
                .toolNamePrefixGenerator(McpModernToolNamePrefixGenerator.noPrefix()).build().getToolCallbacks();
        Map<String, ToolCallback> remote = Arrays.stream(callbacks)
                .collect(Collectors.toMap(callback -> callback.getToolDefinition().name(), callback -> callback));
        var entries = Catalog.create(100).entries();
        if (remote.size() != entries.size()) throw new IllegalStateException("Wrong MCP catalog size: " + remote.size());
        return entries.stream().map(expected -> {
            var callback = Objects.requireNonNull(remote.get(expected.name()), "Missing MCP tool " + expected.name());
            var definition = callback.getToolDefinition();
            if (!expected.description().equals(definition.description())
                    || !parse(expected.inputSchema()).equals(parse(definition.inputSchema()))) {
                throw new IllegalStateException("MCP tool definition differs: " + expected.name());
            }
            return new Catalog.Entry(definition.name(), definition.description(), expected.kind(), definition.inputSchema(),
                    args -> unwrap(callback.call(format(args))));
        }).toList();
    }

    private static Map<String, Object> unwrap(String value) {
        JsonNode node = parse(value);
        if (node.isArray() && node.size() == 1 && node.get(0).path("text").isTextual()) {
            node = parse(node.get(0).required("text").textValue());
        }
        if (!node.isObject() || !node.path("ok").isBoolean())
            throw new IllegalStateException("Unexpected MCP tool result");
        return JSON.convertValue(node, new TypeReference<>() {});
    }

    public static void main(String[] args) throws Exception {
        if (args.length != 2 && args.length != 6)
            throw new IllegalArgumentException("Use <endpoint> offline or <endpoint> live <journal> <allowance> <model> <trial JSON>");
        URI endpoint = URI.create(args[0]);
        if (!"http".equals(endpoint.getScheme()) || !"127.0.0.1".equals(endpoint.getHost())
                || !"/mcp".equals(endpoint.getPath()) || endpoint.getPort() < 1)
            throw new IllegalArgumentException("A local MCP endpoint is required");
        if ("offline".equals(args[1])) {
            var entries = discover(endpoint, "offline");
            var sample = new LinkedHashMap<String, Object>();
            for (String name : List.of("find_centrifugal_pump_inventory", "get_centrifugal_pump_inspection",
                    "get_centrifugal_pump_archived_inspection")) {
                var entry = entries.stream().filter(t -> t.name().equals(name)).findFirst().orElseThrow();
                sample.put(name, entry.execute(name.startsWith("find") ? Map.of("location", "Building A") : Map.of("revision", "R4")));
            }
            var task = Catalog.tasks().stream().filter(t -> t.id().equals("chained-pump")).findFirst().orElseThrow();
            for (var model : List.of(MODEL, OPUS_MODEL)) {
                for (var mode : List.of(Mode.ALL, Mode.SEARCH)) {
                    var script = new PreparedModel(task, false);
                    var wire = new Provider(request -> ((com.fasterxml.jackson.databind.node.ObjectNode) script.apply(request))
                            .put("model", model), null, "offline-" + mode.id(), false, false, model);
                    var result = run(entries, task, mode, null, "prepared", wire);
                    if (!result.grade().correct()) throw new IllegalStateException("Spring offline pump lookup failed");
                    if (OPUS_MODEL.equals(model) && Provider.allowance(model, false).compareTo(new BigDecimal("5.01536")) != 0)
                        throw new IllegalStateException("Incorrect Opus request reservation");
                }
            }
            System.out.println(format(sample));
            return;
        }
        if (!"live".equals(args[1])) throw new IllegalArgumentException("Explicit live mode is required");
        var trial = JSON.readValue(args[5], Schedule.Trial.class);
        var model = args[4];
        if (!List.of(MODEL, OPUS_MODEL, OpenAiProvider.MODEL_ID).contains(model) || trial.cache() || trial.size() != 100
                || !"chained-pump".equals(trial.task()) || !List.of("all", "search").contains(trial.method()))
            throw new IllegalArgumentException("Unexpected pump configuration");
        var entries = discover(endpoint, trial.id());
        var task = Catalog.tasks().stream().filter(t -> t.id().equals(trial.task())).findFirst().orElseThrow();
        var mode = "all".equals(trial.method()) ? Mode.ALL : Mode.SEARCH;
        try (var log = new RunLog(Path.of(args[2]), new BigDecimal(args[3]))) {
            boolean claude = !OpenAiProvider.MODEL_ID.equals(model);
            log.start(trial.id(), trial, claude ? Provider.allowance(model, false) : OpenAiProvider.RESERVE);
            try {
                var result = claude
                        ? run(entries, task, mode, null, key("ANTHROPIC_API_KEY"), new Provider(null, log, trial.id(), false, false, model))
                        : new OpenAiProvider(log, trial.id()).run(entries, task, mode, key("OPENAI_API_KEY"), null);
                log.complete(trial.id(), result);
                System.out.println(format(Map.of("run", trial.id(), "result", result, "settledUsd", log.spend())));
            }
            catch (Exception failure) {
                log.interrupted(trial.id(), failure);
                throw failure;
            }
        }
    }

    private static String key(String name) {
        var key = System.getenv(name);
        if (key == null || key.isBlank()) throw new IllegalStateException("Missing configured API credential");
        return key;
    }
}
