package dev.fieldruns.toolsearch;

import static dev.fieldruns.toolsearch.Experiment.*;
import java.io.IOException;
import java.math.BigDecimal;
import java.nio.ByteBuffer;
import java.nio.channels.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import com.fasterxml.jackson.databind.JsonNode;

final class RunLog implements AutoCloseable {
    static final BigDecimal WORST_CACHE_OFF = Provider.INPUT.add(
            Provider.OUTPUT.multiply(BigDecimal.valueOf(MAX_OUTPUT)).movePointLeft(6));
    static final BigDecimal WORST_CACHE_ON = Provider.WRITE.add(
            Provider.OUTPUT.multiply(BigDecimal.valueOf(MAX_OUTPUT)).movePointLeft(6));
    private final FileChannel file;
    private final FileLock lock;
    private final BigDecimal allowance;
    private BigDecimal spent = BigDecimal.ZERO;
    private final Map<String, BigDecimal> held = new LinkedHashMap<>();
    private final Set<String> started = new LinkedHashSet<>();
    private final Set<String> completed = new LinkedHashSet<>();

    RunLog(Path directory, BigDecimal allowance) throws IOException {
        if (allowance.signum() <= 0) throw new IllegalArgumentException("Specify an approved USD allowance");
        this.allowance = allowance;
        Files.createDirectories(directory);
        Path path = directory.resolve("live.ndjson");
        file = FileChannel.open(path, StandardOpenOption.CREATE, StandardOpenOption.WRITE, StandardOpenOption.APPEND);
        FileLock acquired = null;
        try {
            acquired = file.tryLock();
            if (acquired == null) throw new IllegalStateException("A run already holds the live journal lock");
            for (String line : Files.readAllLines(path)) replay(parse(line));
            if (!held.isEmpty()) throw new IllegalStateException("An unresolved provider request is still reserved");
        }
        catch (IOException | RuntimeException failure) {
            file.close();
            throw failure;
        }
        lock = acquired;
    }

    void start(String runId, Schedule.Trial trial) throws IOException {
        start(runId, trial, trial.cache() ? WORST_CACHE_ON : WORST_CACHE_OFF);
    }

    void start(String runId, Schedule.Trial trial, BigDecimal minimum) throws IOException {
        if (started.contains(runId)) throw new IllegalArgumentException("Task already attempted: " + runId);
        if (encumbered().add(minimum).compareTo(allowance) > 0) {
            throw new IllegalStateException("Allowance cannot cover the next task's first request");
        }
        append(Map.of("event", "start", "run", runId, "trial", trial));
        started.add(runId);
    }

    void reserve(String run, int request, boolean caching, JsonNode payload) throws IOException {
        reserve(run, request, caching ? WORST_CACHE_ON : WORST_CACHE_OFF, payload);
    }

    void reserve(String run, int request, BigDecimal bound, JsonNode payload) throws IOException {
        String id = key(run, request);
        if (!started.contains(run) || completed.contains(run) || held.containsKey(id)
                || encumbered().add(bound).compareTo(allowance) > 0) {
            throw new IllegalStateException("Request exceeds the remaining allowance or has already been recorded");
        }
        append(Map.of("event", "reserve", "run", run, "number", request, "usd", bound, "request", payload));
        held.put(id, bound);
    }

    void response(String run, int request, int status, JsonNode response) throws IOException {
        append(Map.of("event", "provider-response", "run", run, "number", request, "status", status, "response", response));
    }

    void settle(String run, int request, BigDecimal cost) throws IOException {
        String id = key(run, request);
        var bound = held.get(id);
        if (bound == null || cost.signum() < 0 || cost.compareTo(bound) > 0) {
            throw new IllegalStateException("Invalid settlement");
        }
        append(Map.of("event", "settle", "run", run, "number", request, "usd", cost));
        held.remove(id);
        spent = spent.add(cost);
    }

    void complete(String run, Experiment.Result result) throws IOException {
        append(Map.of("event", "complete", "run", run, "result", result));
        completed.add(run);
    }

    void interrupted(String run, Exception error) throws IOException {
        append(Map.of("event", "interrupted", "run", run, "failureType", error.getClass().getSimpleName()));
    }

    boolean complete(String run) { return completed.contains(run); }
    BigDecimal spend() { return spent; }

    private BigDecimal encumbered() {
        return held.values().stream().reduce(spent, BigDecimal::add);
    }

    private void append(Object event) throws IOException {
        ByteBuffer bytes = ByteBuffer.wrap((format(event) + "\n").getBytes(StandardCharsets.UTF_8));
        while (bytes.hasRemaining()) file.write(bytes);
        file.force(true);
    }

    private void replay(JsonNode event) {
        String run = event.path("run").asText();
        String id = key(run, event.path("number").asInt());
        switch (event.path("event").asText()) {
            case "start" -> {
                if (!started.add(run)) throw new IllegalArgumentException("Duplicate attempt in journal");
            }
            case "reserve" -> {
                if (held.putIfAbsent(id, event.get("usd").decimalValue()) != null) {
                    throw new IllegalArgumentException("Duplicate reservation in journal");
                }
            }
            case "settle" -> {
                var bound = held.remove(id);
                var cost = event.get("usd").decimalValue();
                if (bound == null || cost.signum() < 0 || cost.compareTo(bound) > 0) {
                    throw new IllegalArgumentException("Invalid settlement in journal");
                }
                spent = spent.add(cost);
            }
            case "complete" -> completed.add(run);
            case "provider-response", "interrupted" -> { }
            default -> throw new IllegalArgumentException("Unknown journal event");
        }
    }

    private static String key(String run, int number) { return run + "/" + number; }

    @Override public void close() throws IOException {
        try { lock.release(); }
        finally { file.close(); }
    }
}
