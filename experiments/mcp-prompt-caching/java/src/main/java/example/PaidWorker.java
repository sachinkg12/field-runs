package example;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import com.anthropic.models.messages.Model;
import com.anthropic.models.messages.OutputConfig;
import com.anthropic.models.messages.ThinkingConfigAdaptive;
import com.anthropic.models.messages.ToolChoice;
import com.anthropic.models.messages.ToolChoiceAuto;
import org.springframework.ai.anthropic.*;
import org.springframework.ai.chat.client.ChatClient;
import org.springframework.ai.chat.client.advisor.ToolCallingAdvisor;

public class PaidWorker {
    @SuppressWarnings("unchecked")
    public static void main(String[] args) throws Exception {
        Path jobFile = Path.of(args[0]);
        Map<String, Object> assignment = Preflight.JSON.readValue(Files.readString(jobFile), Map.class);
        Preflight.endpoint = (String)assignment.get("endpoint");
        if (!Preflight.endpoint.startsWith("http://127.0.0.1:")) throw new IllegalArgumentException("Loopback endpoint required");
        Path root = Path.of((String)assignment.get("root"));
        var provider = Preflight.provider();
        var clients = new HashMap<String, ChatClient>();
        var settings = new HashMap<String, AnthropicChatOptions>();
        for (String arm : List.of("off", "on")) {
            var options = AnthropicChatOptions.builder().baseUrl(Preflight.endpoint)
                .apiKey("offline-not-a-real-key").maxRetries(0)
                .model(Model.of((String)assignment.get("model"))).maxTokens(2048)
                .thinkingAdaptive(ThinkingConfigAdaptive.Display.OMITTED).effort(OutputConfig.Effort.LOW)
                .serviceTier(AnthropicServiceTier.STANDARD_ONLY)
                .outputSchema(Files.readString(root.resolve("demo/fixtures/answer-schema.json")))
                .toolChoice(ToolChoice.ofAuto(ToolChoiceAuto.builder().build()))
                .cacheOptions(AnthropicCacheOptions.builder().strategy(arm.equals("on") ? AnthropicCacheStrategy.TOOLS_ONLY : AnthropicCacheStrategy.NONE).build()).build();
            settings.put(arm, options);
            clients.put(arm, ChatClient.builder(AnthropicChatModel.builder().options(options).build())
                .defaultAdvisors(ToolCallingAdvisor.builder().build())
                .defaultSystem("Read the requested project record using a tool. Return only JSON with project, record_id and data from the actual tool result.").build());
        }
        List<Map<String, Object>> cases = Preflight.JSON.readValue(Files.readString(root.resolve("demo/fixtures/acceptance-cases.json")), List.class);
        for (Map<String, Object> job : (List<Map<String, Object>>)assignment.get("jobs")) {
            var item = cases.stream().filter(c -> c.get("id").equals(job.get("case_id"))).findFirst().orElseThrow();
            Path directory = Path.of((String)assignment.get("directory")).resolve((String)job.get("task_id"));
            Files.createDirectories(directory);
            var context = new HashMap<String, Object>(job);
            context.putAll(Map.of("framework", "spring-ai", "model", assignment.get("model"), "phase", "paid-task",
                "namespace", assignment.get("namespace"), "delays", Map.of(), "unavailable", Map.of()));
            Preflight.control(context);
            long start = System.nanoTime();
            var result = new HashMap<String, Object>(context);
            result.put("passed", false); result.put("pid", ProcessHandle.current().pid());
            result.put("started", System.currentTimeMillis() / 1000.0);
            try {
                long discoveryStart = System.nanoTime();
                var callbacks = provider.getToolCallbacks();
                Preflight.requireComplete(callbacks);
                result.put("discovery_ms", (System.nanoTime() - discoveryStart) / 1e6);
                Files.writeString(directory.resolve("discovery.json"), Preflight.JSON.writeValueAsString(Map.of("tools", Preflight.definitions(callbacks))));
                String arm = (String)job.get("arm");
                String answer = clients.get(arm).prompt().user((String)item.get("prompt"))
                    .options(settings.get(arm).mutate().toolCallbacks(callbacks)).call().content();
                Map<String, Object> actual = Preflight.JSON.readValue(answer, Map.class);
                var arguments = (Map<String, Object>)item.get("arguments");
                var expected = Map.of("project", arguments.get("project"), "record_id", arguments.get("record_id"), "data", item.get("data"));
                if (!actual.equals(expected)) throw new IllegalStateException("Incorrect final answer");
                result.put("passed", true); result.put("answer", actual);
            } catch (Exception error) {
                result.put("error_type", error.getClass().getSimpleName());
                result.put("error", String.valueOf(error.getMessage()));
            } finally {
                result.put("ended", System.currentTimeMillis() / 1000.0);
                result.put("elapsed_ms", (System.nanoTime() - start) / 1e6);
                Files.writeString(directory.resolve("task.json"), Preflight.JSON.writeValueAsString(result));
                System.out.println(Preflight.JSON.writeValueAsString(Map.of("task", job.get("task_id"), "passed", result.get("passed"))));
            }
            if (!Boolean.TRUE.equals(result.get("passed"))) throw new IllegalStateException("Task failed; stopping worker");
        }
    }
}
