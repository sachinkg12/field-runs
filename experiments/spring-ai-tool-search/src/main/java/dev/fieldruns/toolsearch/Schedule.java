package dev.fieldruns.toolsearch;

import java.util.*;
import dev.fieldruns.toolsearch.Experiment.Mode;

final class Schedule {
    record Trial(String id, String phase, String task, int size, String method,
                 int repeat, int position, boolean cache, int batch, boolean coldFirst) {}

    static List<Trial> create(List<Catalog.Task> tasks) {
        if (tasks.size() != 6 || tasks.stream().map(Catalog.Task::id).distinct().count() != 6) {
            throw new IllegalArgumentException("Expected six distinct tasks");
        }
        List<Trial> runs = new ArrayList<>();
        for (int repeat = 0; repeat < 3; repeat++) {
            for (int size : List.of(30, 100)) {
                for (int taskIndex = 0; taskIndex < tasks.size(); taskIndex++) {
                    var task = tasks.get(taskIndex);
                    int offset = repeat + taskIndex + (size == 100 ? 1 : 0);
                    for (int position = 0; position < Mode.METHODS.size(); position++) {
                        int step = taskIndex % 2 == 0 ? position : -position;
                        var mode = Mode.METHODS.get(Math.floorMod(offset + step, Mode.METHODS.size()));
                        runs.add(trial(repeat == 0 ? "initial" : "repeat", task.id(), size, mode,
                                repeat, position, false, -1));
                    }
                }
            }
        }
        for (int batch = 0; batch < 3; batch++) {
            List<String> pair = batch % 2 == 0 ? List.of("direct-compressor", "chained-pump")
                    : List.of("chained-pump", "direct-compressor");
            for (int index = 0; index < Mode.METHODS.size(); index++) {
                var mode = Mode.METHODS.get((index + batch) % Mode.METHODS.size());
                for (int position = 0; position < pair.size(); position++) {
                    runs.add(trial("cache", pair.get(position), 100, mode, batch, position, true, batch));
                }
            }
        }
        return List.copyOf(runs);
    }

    private static Trial trial(String phase, String task, int size, Mode mode, int repeat,
                               int position, boolean cache, int batch) {
        String id = phase + "-" + size + "-" + task + "-" + mode.id() + "-" + repeat;
        return new Trial(id, phase, task, size, mode.id(), repeat, position, cache, batch, cache && position == 0);
    }

    static Map<String, Catalog.Task> tasksById() {
        return Catalog.tasks().stream().collect(java.util.stream.Collectors.toUnmodifiableMap(
                Catalog.Task::id, java.util.function.Function.identity()));
    }
}
