package dev.fieldruns.toolsearch;

import static dev.fieldruns.toolsearch.Experiment.*;
import java.io.IOException;
import java.math.BigDecimal;
import java.util.*;
import java.util.function.Function;
import com.fasterxml.jackson.databind.JsonNode;
import okhttp3.*;
import okio.Buffer;

/** Records the exact JSON on the Spring Anthropic wire boundary, with headers excluded. */
final class Provider implements Interceptor, Experiment.Trace {
    static final BigDecimal INPUT = new BigDecimal("2");
    static final BigDecimal WRITE = new BigDecimal("2.50");
    static final BigDecimal READ = new BigDecimal("0.10");
    static final BigDecimal OUTPUT = new BigDecimal("10");
    private static final MediaType JSON_MEDIA = MediaType.get("application/json");
    private final Function<JsonNode, JsonNode> prepared;
    private final RunLog journal;
    private final String runId;
    private final String model;
    private final boolean cacheEnabled;
    private final boolean coldFirst;
    private final List<Exchange> exchanges = new ArrayList<>();
    private final Set<String> offered = new LinkedHashSet<>();
    private int requests;

    record Usage(long uncached, long write, long read, long output) {
        BigDecimal usd() {
            return INPUT.multiply(BigDecimal.valueOf(uncached)).add(WRITE.multiply(BigDecimal.valueOf(write)))
                    .add(READ.multiply(BigDecimal.valueOf(read))).add(OUTPUT.multiply(BigDecimal.valueOf(output)))
                    .movePointLeft(6);
        }
    }
    record Exchange(int number, JsonNode request, JsonNode response, Usage usage, long elapsedMillis) {}

    Provider(Function<JsonNode, JsonNode> prepared, RunLog journal, String runId,
             boolean cacheEnabled, boolean coldFirst) {
        this(prepared, journal, runId, cacheEnabled, coldFirst, MODEL);
    }

    Provider(Function<JsonNode, JsonNode> prepared, RunLog journal, String runId,
             boolean cacheEnabled, boolean coldFirst, String model) {
        if (!Set.of(MODEL, OPUS_MODEL).contains(model)) throw new IllegalArgumentException("Unexpected Claude model");
        this.model = model;
        if ((prepared == null) == (journal == null)) throw new IllegalArgumentException("Choose prepared or live mode");
        this.prepared = prepared;
        this.journal = journal;
        this.runId = runId;
        this.cacheEnabled = cacheEnabled;
        this.coldFirst = coldFirst;
    }

    @Override
    public Response intercept(Chain chain) throws IOException {
        Request request = chain.request();
        if (!request.url().isHttps() || !request.url().host().equals("api.anthropic.com")
                || !request.url().encodedPath().equals("/v1/messages") || !request.method().equals("POST")) {
            throw new IllegalStateException("Unexpected provider destination");
        }
        if (requests >= MAX_REQUESTS) throw new IllegalStateException("Request limit reached");
        Buffer bytes = new Buffer();
        Objects.requireNonNull(request.body()).writeTo(bytes);
        JsonNode sent = parse(bytes.readUtf8());
        if (!model.equals(sent.path("model").asText()) || sent.path("max_tokens").asInt() != MAX_OUTPUT) {
            throw new IllegalStateException("Unexpected model or output limit");
        }
        boolean marked = !sent.findValues("cache_control").isEmpty();
        if (marked != cacheEnabled || sent.findValues("ttl").stream().anyMatch(ttl -> !"5m".equals(ttl.asText()))) {
            throw new IllegalStateException("Unexpected request cache policy");
        }
        for (JsonNode tool : sent.path("tools")) offered.add(tool.path("name").asText());
        int number = ++requests;
        long start = System.nanoTime();
        if (prepared != null) {
            JsonNode received = prepared.apply(sent);
            capture(number, sent, received, start);
            return new Response.Builder().request(request).protocol(Protocol.HTTP_1_1).code(200).message("OK")
                    .body(ResponseBody.create(format(received), JSON_MEDIA)).build();
        }

        journal.reserve(runId, number, allowance(model, cacheEnabled), sent);
        try (Response response = chain.proceed(request)) {
            String raw = Objects.requireNonNull(response.body()).string();
            JsonNode received = parse(raw);
            journal.response(runId, number, response.code(), received);
            if (!response.isSuccessful()) throw new IOException("Model provider returned HTTP " + response.code());
            var entry = capture(number, sent, received, start);
            journal.settle(runId, number, entry.usage().usd().multiply(multiplier(model)));
            return response.newBuilder().body(ResponseBody.create(raw, JSON_MEDIA)).build();
        }
    }

    private Exchange capture(int number, JsonNode request, JsonNode response, long start) {
        if (!model.equals(response.path("model").asText())) throw new IllegalStateException("Unexpected response model");
        Usage usage = usage(response.path("usage"));
        var exchange = new Exchange(number, request, response, usage, (System.nanoTime() - start) / 1_000_000);
        exchanges.add(exchange);
        if (!cacheEnabled && (usage.read() != 0 || usage.write() != 0)) {
            throw new IllegalStateException("Cache usage in a cache-off task");
        }
        if (coldFirst && number == 1 && usage.read() != 0) {
            throw new IllegalStateException("Cache read on the first request of a cold batch");
        }
        return exchange;
    }

    static Usage usage(JsonNode node) {
        long input = count(node, "input_tokens");
        long output = count(node, "output_tokens");
        long reads = count(node, "cache_read_input_tokens");
        long writes = count(node, "cache_creation_input_tokens");
        var creation = node.path("cache_creation");
        if (creation.isObject() && (count(creation, "ephemeral_1h_input_tokens") != 0
                || count(creation, "ephemeral_5m_input_tokens") != writes)) {
            throw new IllegalArgumentException("Cache write counts do not match the five-minute policy");
        }
        if (input + reads + writes > 1_000_000 || output > MAX_OUTPUT) {
            throw new IllegalArgumentException("Provider usage exceeded the model or request limit");
        }
        return new Usage(input, writes, reads, output);
    }

    private static long count(JsonNode node, String key) {
        JsonNode field = node.path(key);
        if (!field.isIntegralNumber() || !field.canConvertToInt() || field.asLong() < 0) {
            throw new IllegalArgumentException("Missing or invalid usage field " + key);
        }
        return field.asLong();
    }

    String model() { return model; }

    static BigDecimal allowance(String model, boolean cache) {
        // Both Opus adapters reserve enough for a cache write even when cache use is disabled.
        var bound = cache || OPUS_MODEL.equals(model) ? RunLog.WORST_CACHE_ON : RunLog.WORST_CACHE_OFF;
        return bound.multiply(multiplier(model));
    }

    private static BigDecimal multiplier(String model) {
        // Opus 5.5 has twice the published input/output and five-minute cache rates.
        return OPUS_MODEL.equals(model) ? BigDecimal.valueOf(2) : BigDecimal.ONE;
    }

    @Override public Set<String> offered() { return Set.copyOf(offered); }
    @Override public int requests() { return requests; }
    List<Exchange> exchanges() { return List.copyOf(exchanges); }
}
