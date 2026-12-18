package dev.fieldruns.toolsearch;

import static dev.fieldruns.toolsearch.Experiment.*;
import java.io.IOException;
import java.math.BigDecimal;
import java.nio.file.Path;
import java.nio.file.Files;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.List;
import java.util.UUID;

public final class OpenAiMain {
    private OpenAiMain() {}

    public static void main(String[] args) throws IOException {
        if (args.length != 3 || !List.of("initial", "repeat", "cache").contains(args[0])) {
            throw new IllegalArgumentException("Use <initial|repeat|cache> <approved-usd> <journal-directory>");
        }
        String phase = args[0];
        var allowance = new BigDecimal(args[1]);
        Path directory = Path.of(args[2]);
        String apiKey = System.getenv("OPENAI_API_KEY");
        if (allowance.signum() <= 0 || apiKey == null || apiKey.isBlank()) {
            throw new IllegalArgumentException("Set an approved allowance and OPENAI_API_KEY");
        }
        var tasks = Schedule.tasksById();
        var schedule = Schedule.create(Catalog.tasks());
        try (var log = new RunLog(directory, allowance)) {
            if ((!phase.equals("initial") && schedule.stream().anyMatch(t -> t.phase().equals("initial")
                    && !log.complete(t.id()))) || (phase.equals("cache") && schedule.stream()
                    .anyMatch(t -> t.phase().equals("repeat") && !log.complete(t.id())))) {
                throw new IllegalStateException("Complete preceding phases before running " + phase);
            }
            Path studyFile = directory.resolve("study-id");
            if (!Files.exists(studyFile)) Files.writeString(studyFile, UUID.randomUUID().toString());
            String study = UUID.fromString(Files.readString(studyFile)).toString();
            Instant firstStarted = null;
            for (var trial : schedule) {
                if (!trial.phase().equals(phase) || log.complete(trial.id())) continue;
                String group = null;
                if (trial.cache()) {
                    if (trial.coldFirst()) firstStarted = Instant.now();
                    else if (firstStarted == null || !Instant.now().isBefore(firstStarted.plusSeconds(240))) {
                        throw new IllegalStateException("Cache batch did not reach its second task within the planned interval");
                    }
                    group = UUID.nameUUIDFromBytes((study + "/" + trial.method() + "/" + trial.batch())
                            .getBytes(StandardCharsets.UTF_8)).toString();
                }
                var mode = Mode.METHODS.stream().filter(item -> item.id().equals(trial.method())).findFirst().orElseThrow();
                log.start(trial.id(), trial, trial.cache() ? OpenAiProvider.CACHE_RESERVE : OpenAiProvider.RESERVE);
                try {
                    var wire = new OpenAiProvider(log, trial.id(), group, trial.coldFirst());
                    var result = wire.run(Catalog.create(trial.size()), tasks.get(trial.task()), mode, apiKey, null);
                    log.complete(trial.id(), result);
                    System.out.println(format(java.util.Map.of("run", trial.id(), "grade", result.grade(),
                            "estimatedTotalUsd", log.spend())));
                }
                catch (RuntimeException error) {
                    log.interrupted(trial.id(), error);
                    throw new IllegalStateException("Live attempt stopped and was preserved: " + trial.id()
                            + " (" + error.getClass().getSimpleName() + ")");
                }
            }
        }
    }
}
