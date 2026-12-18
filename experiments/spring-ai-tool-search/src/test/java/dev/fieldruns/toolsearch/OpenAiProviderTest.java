package dev.fieldruns.toolsearch;

import static dev.fieldruns.toolsearch.Experiment.*;
import static org.junit.jupiter.api.Assertions.*;
import java.math.BigDecimal;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.atomic.AtomicInteger;
import okhttp3.*;
import okio.Buffer;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

final class OpenAiProviderTest {
    @Test void runsActualResponsesAdapterWithTheMatchedCacheAndToolSettings(@TempDir Path directory) throws Exception {
        var trial = Schedule.create(Catalog.tasks()).getFirst();
        var task = Schedule.tasksById().get(trial.task());
        var step = new AtomicInteger();
        try (var log = new RunLog(directory, new BigDecimal("5"))) {
            log.start(trial.id(), trial, OpenAiProvider.RESERVE);
            var bridge = new OpenAiProvider(log, trial.id());
            var result = bridge.run(Catalog.create(30), task, Mode.ALL, "prepared", chain -> {
                Buffer buffer = new Buffer();
                chain.request().body().writeTo(buffer);
                var body = parse(buffer.readUtf8());
                assertFalse(body.hasNonNull("temperature"));
                int current = step.incrementAndGet();
                Map<String, Object> output;
                if (current == 1) {
                    assertEquals(30, body.path("tools").size());
                    output = Map.of("type", "function_call", "id", "fc_fixture", "call_id", "call_fixture",
                            "name", task.requiredTools().getFirst(), "arguments", format(task.arguments(0)),
                            "status", "completed");
                }
                else {
                    assertTrue(body.path("input").toString().contains("function_call_output"));
                    String answer = format(Map.of("answer", task.answer(), "source", task.source(), "revision", task.revision()));
                    output = Map.of("type", "message", "id", "msg_fixture", "role", "assistant", "status", "completed",
                            "content", List.of(Map.of("type", "output_text", "text", answer, "annotations", List.of())));
                }
                Map<String,Object> response = new LinkedHashMap<>();
                response.put("id", "resp_fixture_" + current);
                response.put("created_at", 1);
                response.put("status", "completed");
                response.put("model", OpenAiProvider.MODEL_ID);
                response.put("object", "response");
                response.put("output", List.of(output));
                response.put("service_tier", "default");
                response.put("parallel_tool_calls", false);
                response.put("tool_choice", "auto");
                response.put("tools", List.of());
                response.put("temperature", 1);
                response.put("top_p", 1);
                response.put("error", null);
                response.put("incomplete_details", null);
                response.put("instructions", null);
                response.put("metadata", Map.of());
                response.put("usage", Map.of(
                        "input_tokens", 100, "output_tokens", 20, "total_tokens", 120,
                        "input_tokens_details", Map.of("cached_tokens", 0, "cache_write_tokens", 0),
                        "output_tokens_details", Map.of("reasoning_tokens", 0)));
                return new Response.Builder().request(chain.request()).protocol(Protocol.HTTP_1_1).code(200).message("OK")
                        .body(ResponseBody.create(format(response), MediaType.get("application/json"))).build();
            });
            assertEquals(2, result.requests());
            assertTrue(result.grade().correct(), result::toString);
            assertEquals(0, new BigDecimal("0.0008").compareTo(log.spend()));
            assertFalse(Files.readString(directory.resolve("live.ndjson")).contains("Bearer prepared"));
        }
    }

    @Test void chargesTheLongContextRateAndRejectsUnexpectedCacheUsage() {
        var payload = JSON.createObjectNode().put("model", OpenAiProvider.MODEL_ID).put("service_tier", "default");
        var usage = payload.putObject("usage").put("input_tokens", 300000).put("output_tokens", 100).put("total_tokens", 300100);
        var details = usage.putObject("input_tokens_details").put("cached_tokens", 0).put("cache_write_tokens", 0);
        assertEquals(0, new BigDecimal("1.2015").compareTo(OpenAiProvider.usage(payload)));
        details.put("cache_write_tokens", 1);
        assertThrows(IllegalArgumentException.class, () -> OpenAiProvider.usage(payload));
    }
    @Test void cachesOnlyTheStableDeveloperPrefixAndPricesReadsAndWrites() {
        var wire = parse("""
                {"model":"gpt-6.1-sol","max_output_tokens":768,"store":false,
                 "parallel_tool_calls":false,"service_tier":"default","reasoning":{"effort":"low"},
                 "prompt_cache_key":"batch-id","prompt_cache_options":{"mode":"explicit","ttl":"30m"},
                 "instructions":"Maintenance policy. Experiment batch: batch-id",
                 "input":[{"type":"message","role":"user","content":"First job"}],"tools":[]}
                """);
        OpenAiProvider.installCacheBoundary(wire, "batch-id");
        OpenAiProvider.verifyRequest(wire, true);
        assertFalse(wire.has("instructions"));
        assertEquals("developer", wire.path("input").path(0).path("role").asText());
        assertEquals("First job", wire.path("input").path(1).path("content").asText());
        assertThrows(IllegalStateException.class, () -> OpenAiProvider.verifyRequest(wire, false));

        var body = parse("""
                {"model":"gpt-6.1-sol","service_tier":"default",
                 "usage":{"input_tokens":3000,"output_tokens":20,"total_tokens":3020,
                 "input_tokens_details":{"cached_tokens":1024,"cache_write_tokens":1024,
                 "cache_write_tokens_details":{"ttl_30m_tokens":1024,"ttl_12h_tokens":0}}}}
                """);
        assertEquals(0, new BigDecimal("0.0047664").compareTo(OpenAiProvider.usage(body, true)));
    }
}
