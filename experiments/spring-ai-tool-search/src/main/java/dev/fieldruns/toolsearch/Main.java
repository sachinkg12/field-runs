package dev.fieldruns.toolsearch;

import static dev.fieldruns.toolsearch.Experiment.*;
import java.io.IOException;
import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.time.Instant;
import java.util.*;

public final class Main {
    private Main() {}

    public static void main(String[] args) throws IOException {
        if (args.length == 1 && args[0].equals("schedule")) {
            System.out.println(format(Schedule.create(Catalog.tasks())));
        }
        else if (args.length == 1 && args[0].equals("rehearse")) {
            rehearse();
        }
        else if (args.length == 4 && args[0].equals("live")) {
            live(args[1], new BigDecimal(args[2]), Path.of(args[3]));
        }
        else {
            throw new IllegalArgumentException("Use schedule, rehearse, or live <initial|repeat|cache> <approved-usd> <journal-directory>");
        }
    }

    private static void rehearse() {
        var tasks = Schedule.tasksById();
        var runs = new ArrayList<Map<String,Object>>();
        for (var trial : Schedule.create(Catalog.tasks())) {
            var task = tasks.get(trial.task());
            var wire = new Provider(new PreparedModel(task, false), null, trial.id(), trial.cache(), trial.coldFirst());
            var result = run(Catalog.create(trial.size()), task, mode(trial), group("rehearsal", trial),
                    "prepared", wire);
            int bytes = wire.exchanges().stream().mapToInt(exchange ->
                    format(exchange.request()).getBytes(StandardCharsets.UTF_8).length).sum();
            int toolsInitially = wire.exchanges().getFirst().request().path("tools").size();
            runs.add(Map.of("trial", trial, "requests", result.requests(), "grade", result.grade(),
                    "wireBytes", bytes, "initialTools", toolsInitially,
                    "initialToolNames", java.util.stream.StreamSupport.stream(
                            wire.exchanges().getFirst().request().path("tools").spliterator(), false)
                            .map(tool -> tool.path("name").asText()).toList(),
                    "offeredToolKinds", result.offeredToolKinds()));
        }
        System.out.println(format(Map.of("evidence", "prepared-responses", "providerRequests", 0,
                "taskRuns", runs.size(), "runs", runs)));
    }

    private static void live(String phase, BigDecimal allowance, Path directory) throws IOException {
        if (!List.of("initial", "repeat", "cache").contains(phase)) throw new IllegalArgumentException("Unknown phase");
        if (allowance.signum() <= 0) throw new IllegalArgumentException("Specify an approved USD allowance");
        String apiKey = System.getenv("ANTHROPIC_API_KEY");
        if (apiKey == null || apiKey.isBlank()) throw new IllegalStateException("Set ANTHROPIC_API_KEY through your secret store");
        var schedule = Schedule.create(Catalog.tasks());
        var tasks = Schedule.tasksById();
        try (var log = new RunLog(directory, allowance)) {
            String study = studyId(directory);
            if (!phase.equals("initial")) {
                var required = schedule.stream().filter(t -> t.phase().equals("initial")
                        || phase.equals("cache") && t.phase().equals("repeat")).toList();
                if (required.stream().anyMatch(t -> !log.complete(t.id()))) {
                    throw new IllegalStateException("Complete the preceding phase before running " + phase);
                }
            }
            Instant firstStarted = null;
            for (var trial : schedule) {
                if (!phase.equals(trial.phase()) || log.complete(trial.id())) continue;
                if (trial.cache() && !trial.coldFirst()
                        && (firstStarted == null || !Instant.now().isBefore(firstStarted.plusSeconds(240)))) {
                    throw new IllegalStateException("Cache batch did not reach its second task within the planned interval");
                }
                if (trial.coldFirst()) firstStarted = Instant.now();
                log.start(trial.id(), trial);
                var wire = new Provider(null, log, trial.id(), trial.cache(), trial.coldFirst());
                try {
                    var result = run(Catalog.create(trial.size()), tasks.get(trial.task()), mode(trial),
                            group(study, trial), apiKey, wire);
                    log.complete(trial.id(), result);
                    System.out.println(format(Map.of("run", trial.id(), "grade", result.grade(),
                            "estimatedTotalUsd", log.spend())));
                }
                catch (RuntimeException failure) {
                    log.interrupted(trial.id(), failure);
                    // Provider bodies and the last reservation are already in the private journal.
                    throw new IllegalStateException("Live attempt stopped and was preserved: " + trial.id()
                            + " (" + failure.getClass().getSimpleName() + ")");
                }
            }
        }
    }

    private static Mode mode(Schedule.Trial trial) {
        return Mode.METHODS.stream().filter(mode -> mode.id().equals(trial.method())).findFirst().orElseThrow();
    }

    private static String group(String study, Schedule.Trial trial) {
        if (!trial.cache()) return null;
        String seed = study + "/" + trial.method() + "/" + trial.batch();
        return UUID.nameUUIDFromBytes(seed.getBytes(StandardCharsets.UTF_8)).toString();
    }

    private static String studyId(Path directory) throws IOException {
        Path id = directory.resolve("study-id");
        if (!Files.exists(id)) Files.writeString(id, UUID.randomUUID().toString(), StandardOpenOption.CREATE_NEW);
        return UUID.fromString(Files.readString(id)).toString();
    }
}
