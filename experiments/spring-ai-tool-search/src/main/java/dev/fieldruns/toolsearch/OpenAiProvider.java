package dev.fieldruns.toolsearch;

import static dev.fieldruns.toolsearch.Experiment.*;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.openai.client.OpenAIClientImpl;
import com.openai.core.ClientOptions;
import java.io.IOException;
import java.math.BigDecimal;
import java.time.Duration;
import java.util.*;
import okhttp3.*;
import okio.Buffer;
import org.springframework.ai.openai.http.okhttp.SpringAiOpenAiHttpClient;
import org.springframework.ai.openai.responses.OpenAiResponsesChatModel;
import org.springframework.ai.openai.responses.OpenAiResponsesChatOptions;

final class OpenAiProvider implements Interceptor, Experiment.Trace {
    static final String MODEL_ID = "gpt-6.1-sol";
    private static final int LONG_CONTEXT = 272_000;
    private static final int MAX_CONTEXT = 1_050_000;
    static final BigDecimal RESERVE = BigDecimal.valueOf(4L * MAX_CONTEXT + 15L * MAX_OUTPUT).movePointLeft(6);
    static final BigDecimal CACHE_RESERVE = BigDecimal.valueOf(5L * MAX_CONTEXT + 15L * MAX_OUTPUT).movePointLeft(6);
    private static final MediaType JSON_MEDIA = MediaType.get("application/json");
    private final RunLog journal;
    private final String runId;
    private final Set<String> offered = new LinkedHashSet<>();
    private final String cacheGroup;
    private final boolean coldFirst;
    private int requests;

    OpenAiProvider(RunLog journal, String runId) {
        this(journal, runId, null, false);
    }

    OpenAiProvider(RunLog journal, String runId, String cacheGroup, boolean coldFirst) {
        this.journal = journal;
        this.runId = runId;
        this.cacheGroup = cacheGroup;
        this.coldFirst = coldFirst;
    }

    Experiment.Result run(Catalog catalog, Catalog.Task task, Mode mode, String apiKey, Interceptor testReply) {
        return run(catalog.entries(), task, mode, apiKey, testReply);
    }

    Experiment.Result run(List<Catalog.Entry> entries, Catalog.Task task, Mode mode, String apiKey, Interceptor testReply) {
        var http = SpringAiOpenAiHttpClient.builder().timeout(Duration.ofSeconds(50)).interceptor(this);
        if (testReply != null) http.interceptor(testReply);
        var sdk = new OpenAIClientImpl(ClientOptions.builder().baseUrl("https://api.openai.com/v1")
                .apiKey(apiKey).httpClient(http.build()).maxRetries(0).timeout(Duration.ofSeconds(50)).build());
        var optionsBuilder = OpenAiResponsesChatOptions.builder()
                .model(MODEL_ID).maxOutputTokens(MAX_OUTPUT).reasoningEffort("low")
                .parallelToolCalls(false).strict(false).serviceTier("default")
                .include(List.of("reasoning.encrypted_content"))
                .extraBody(Map.of("prompt_cache_options", Map.of("mode", "explicit", "ttl", "30m")));
        if (cacheGroup != null) optionsBuilder.promptCacheKey(cacheGroup);
        try {
            var model = OpenAiResponsesChatModel.builder().options(optionsBuilder.build())
                    .openAiClient(sdk).openAiClientAsync(sdk.async()).build();
            return Experiment.runWithModel(entries, task, mode, cacheGroup, model, this);
        }
        finally {
            sdk.close();
        }
    }

    @Override public Response intercept(Chain chain) throws IOException {
        Request request = chain.request();
        if (!request.url().isHttps() || !request.url().host().equals("api.openai.com")
                || !request.url().encodedPath().equals("/v1/responses") || !request.method().equals("POST")) {
            throw new IllegalStateException("Unexpected OpenAI destination");
        }
        if (requests >= MAX_REQUESTS) throw new IllegalStateException("Request limit reached");
        Buffer bytes = new Buffer();
        Objects.requireNonNull(request.body()).writeTo(bytes);
        JsonNode sent = parse(bytes.readUtf8());
        if (cacheGroup != null) {
            installCacheBoundary(sent, cacheGroup);
            request = request.newBuilder().post(RequestBody.create(format(sent), JSON_MEDIA)).build();
        }
        verifyRequest(sent, cacheGroup != null);
        for (JsonNode tool : sent.path("tools")) offered.add(tool.path("name").asText());
        int number = ++requests;
        journal.reserve(runId, number, cacheGroup == null ? RESERVE : CACHE_RESERVE, sent);
        try (Response response = chain.proceed(request)) {
            String raw = Objects.requireNonNull(response.body()).string();
            JsonNode received = parse(raw);
            journal.response(runId, number, response.code(), received);
            if (!response.isSuccessful()) throw new IOException("OpenAI provider returned HTTP " + response.code());
            var billed = usage(received, cacheGroup != null || hasCacheActivity(received));
            journal.settle(runId, number, billed);
            if ((cacheGroup == null && hasCacheActivity(received))
                    || (coldFirst && number == 1 && cachedReads(received) != 0)) {
                throw new IllegalStateException("OpenAI returned cache activity contrary to the trial policy");
            }
            return response.newBuilder().body(ResponseBody.create(raw, JSON_MEDIA)).build();
        }
    }

    static void installCacheBoundary(JsonNode sent, String cacheGroup) {
        if (!(sent instanceof ObjectNode request) || !(request.get("input") instanceof ArrayNode input)
                || !cacheGroup.equals(request.path("prompt_cache_key").asText())) {
            throw new IllegalStateException("OpenAI cache boundary requires a scoped message request");
        }
        JsonNode instructions = request.remove("instructions");
        if (instructions == null || !instructions.isTextual()
                || !instructions.textValue().contains("Experiment batch: " + cacheGroup)) {
            throw new IllegalStateException("Cannot establish an isolated instruction prefix");
        }
        var block = JSON.createObjectNode().put("type", "input_text").put("text", instructions.textValue());
        block.putObject("prompt_cache_breakpoint").put("mode", "explicit");
        var developer = JSON.createObjectNode().put("type", "message").put("role", "developer");
        developer.putArray("content").add(block);
        input.insert(0, developer);
    }

    static void verifyRequest(JsonNode sent, boolean cache) {
        if (!MODEL_ID.equals(sent.path("model").asText()) || sent.path("max_output_tokens").asInt() != MAX_OUTPUT
                || !sent.path("store").isBoolean() || sent.path("store").booleanValue()
                || !sent.path("parallel_tool_calls").isBoolean() || sent.path("parallel_tool_calls").booleanValue()
                || !"low".equals(sent.path("reasoning").path("effort").asText())
                || !"default".equals(sent.path("service_tier").asText())
                || !"explicit".equals(sent.path("prompt_cache_options").path("mode").asText())
                || sent.findValues("prompt_cache_breakpoint").size() != (cache ? 1 : 0)
                || cache && !"explicit".equals(sent.path("input").path(0).path("content").path(0)
                        .path("prompt_cache_breakpoint").path("mode").asText())) {
            throw new IllegalStateException("Unexpected OpenAI model or request policy");
        }
        for (JsonNode tool : sent.path("tools")) {
            if (!"function".equals(tool.path("type").asText())) {
                throw new IllegalStateException("An application tool was expected");
            }
        }
    }

    static BigDecimal usage(JsonNode response) {
        return usage(response, false);
    }

    static BigDecimal usage(JsonNode response, boolean cache) {
        if (!MODEL_ID.equals(response.path("model").asText())
                || !"default".equals(response.path("service_tier").asText())) {
            throw new IllegalArgumentException("Unexpected OpenAI response model or tier");
        }
        var usage = response.path("usage");
        int input = count(usage, "input_tokens");
        int output = count(usage, "output_tokens");
        var detail = usage.path("input_tokens_details");
        int read = count(detail, "cached_tokens");
        int write = count(detail, "cache_write_tokens");
        var writes = detail.path("cache_write_tokens_details");
        if ((write != 0 || writes.isObject()) && (count(writes, "ttl_30m_tokens") != write
                || count(writes, "ttl_12h_tokens") != 0)) {
            throw new IllegalArgumentException("Invalid OpenAI cache write breakdown");
        }
        if ((!cache && (read != 0 || write != 0)) || read + write > input
                || count(usage, "total_tokens") != input + output || output > MAX_OUTPUT || input > MAX_CONTEXT) {
            throw new IllegalArgumentException("Invalid OpenAI usage");
        }
        boolean longContext = input > LONG_CONTEXT;
        long rate = longContext ? 400L : 200L;
        long readRate = longContext ? 20L : 10L;
        long writeRate = longContext ? 500L : 250L;
        long outputRate = longContext ? 1500L : 1000L;
        return BigDecimal.valueOf(rate * (input - read - write) + readRate * read
                + writeRate * write + outputRate * output).movePointLeft(8);
    }

    private static boolean hasCacheActivity(JsonNode response) {
        return cachedReads(response) != 0
                || count(response.path("usage").path("input_tokens_details"), "cache_write_tokens") != 0;
    }

    private static int cachedReads(JsonNode response) {
        return count(response.path("usage").path("input_tokens_details"), "cached_tokens");
    }

    private static int count(JsonNode object, String field) {
        var node = object.path(field);
        if (!node.isIntegralNumber() || !node.canConvertToInt() || node.intValue() < 0) {
            throw new IllegalArgumentException("Invalid OpenAI usage field " + field);
        }
        return node.intValue();
    }

    @Override public Set<String> offered() { return Set.copyOf(offered); }
    @Override public int requests() { return requests; }
}
