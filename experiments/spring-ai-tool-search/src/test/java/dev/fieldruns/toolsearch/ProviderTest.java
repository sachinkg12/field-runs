package dev.fieldruns.toolsearch;

import static dev.fieldruns.toolsearch.Experiment.parse;
import static org.junit.jupiter.api.Assertions.*;
import java.io.IOException;
import java.math.BigDecimal;
import java.nio.file.Files;
import java.nio.file.Path;
import okhttp3.*;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

final class ProviderTest {
    @Test void test_SPEC_ts_003_pricesUsageComponentsAndRejectsMissingCounts() {
        var usage = Provider.usage(parse("""
                {"input_tokens":100,"output_tokens":10,"cache_read_input_tokens":1000,
                 "cache_creation_input_tokens":1200,"cache_creation":{"ephemeral_1h_input_tokens":0,
                 "ephemeral_5m_input_tokens":1200}}
                """));
        assertEquals(0, new BigDecimal("0.0034").compareTo(usage.usd()));
        assertThrows(IllegalArgumentException.class, () -> Provider.usage(parse("{\"input_tokens\":100}")));
        assertThrows(IllegalArgumentException.class, () -> Provider.usage(parse("""
                {"input_tokens":100,"output_tokens":10,"cache_read_input_tokens":0,
                 "cache_creation_input_tokens":10,"cache_creation":{"ephemeral_1h_input_tokens":10,
                 "ephemeral_5m_input_tokens":0}}
                """)));
    }

    @Test void test_SPEC_ts_003_preservesUnknownChargeAndRejectsUnaffordableRequest(@TempDir Path directory)
            throws IOException {
        var trial = Schedule.create(Catalog.tasks()).getFirst();
        try (var log = new RunLog(directory, new BigDecimal("1"))) {
            assertThrows(IllegalStateException.class, () -> log.start(trial.id(), trial));
        }
        try (var log = new RunLog(directory, new BigDecimal("3"))) {
            log.start(trial.id(), trial);
            log.reserve(trial.id(), 1, false, parse("{}"));
        }
        assertThrows(IllegalStateException.class, () -> new RunLog(directory, new BigDecimal("3")));
    }

    @Test void test_SPEC_ts_003_retainsSettledSpendAcrossRestarts(@TempDir Path directory) throws IOException {
        var trial = Schedule.create(Catalog.tasks()).getFirst();
        var cost = new BigDecimal("0.0134681");
        try (var log = new RunLog(directory, new BigDecimal("3"))) {
            log.start(trial.id(), trial);
            log.reserve(trial.id(), 1, false, parse("{}"));
            log.settle(trial.id(), 1, cost);
        }
        try (var log = new RunLog(directory, new BigDecimal("3"))) {
            assertEquals(cost, log.spend());
            assertThrows(IllegalArgumentException.class, () -> log.start(trial.id(), trial));
        }
    }
    @Test void test_SPEC_ts_003_serializesLiveEvidenceBeforeAndAfterTransport(@TempDir Path directory)
            throws IOException {
        var trial = Schedule.create(Catalog.tasks()).getFirst();
        try (var log = new RunLog(directory, new BigDecimal("3"))) {
            log.start(trial.id(), trial);
            var provider = new Provider(null, log, trial.id(), false, false);
            var client = new OkHttpClient.Builder().addInterceptor(provider).addInterceptor(chain -> {
                assertTrue(Files.readString(directory.resolve("live.ndjson")).contains("reserve"));
                var body = """
                        {"id":"msg_stub","model":"claude-sonnet-5-5","usage":{"input_tokens":100,
                         "output_tokens":20,"cache_read_input_tokens":0,"cache_creation_input_tokens":0}}
                        """;
                return new Response.Builder().request(chain.request()).protocol(Protocol.HTTP_1_1)
                        .code(200).message("OK")
                        .body(ResponseBody.create(body, MediaType.get("application/json"))).build();
            }).build();
            var request = new Request.Builder().url("https://api.anthropic.com/v1/messages")
                    .header("x-api-key", "fixture-header-value")
                    .post(RequestBody.create("""
                            {"model":"claude-sonnet-5-5","max_tokens":768,
                             "tools":[{"name":"fixture_tool"}]}
                            """, MediaType.get("application/json"))).build();
            try (var reply = client.newCall(request).execute()) {
                assertEquals(200, reply.code());
                assertTrue(reply.body().string().contains("msg_stub"));
            }
            assertEquals(0, new BigDecimal("0.0004").compareTo(log.spend()));
            String journal = Files.readString(directory.resolve("live.ndjson"));
            assertTrue(journal.contains("fixture_tool") && journal.contains("msg_stub") && journal.contains("settle"));
            assertFalse(journal.contains("fixture-header-value"));
        }
    }
}
