package dev.fieldruns.toolsearch;

import static org.junit.jupiter.api.Assertions.*;
import java.util.*;
import org.junit.jupiter.api.Test;

final class ScheduleTest {
    @Test void test_SPEC_ts_003_balancesMethodPositionsAndPairsCacheTrials() {
        var runs = Schedule.create(Catalog.tasks());
        assertEquals(126, runs.size());
        assertEquals(126, runs.stream().map(Schedule.Trial::id).distinct().count());
        assertEquals(36, runs.stream().filter(t -> t.phase().equals("initial")).count());
        assertEquals(72, runs.stream().filter(t -> t.phase().equals("repeat")).count());
        for (var task : Catalog.tasks()) {
            for (int size : List.of(30, 100)) {
                for (var mode : Experiment.Mode.METHODS) {
                    var matched = runs.stream().filter(t -> !t.cache() && t.size() == size
                            && task.id().equals(t.task()) && mode.id().equals(t.method())).toList();
                    assertEquals(3, matched.size());
                    assertEquals(Set.of(0,1,2), new HashSet<>(matched.stream().map(Schedule.Trial::position).toList()));
                }
            }
        }
        var cached = runs.stream().filter(Schedule.Trial::cache).toList();
        assertEquals(18, cached.size());
        for (int batch = 0; batch < 3; batch++) {
            List<String> expected = null;
            for (var mode : Experiment.Mode.METHODS) {
                int number = batch;
                var group = cached.stream().filter(t -> t.batch() == number && t.method().equals(mode.id())).toList();
                assertEquals(List.of(true, false), group.stream().map(Schedule.Trial::coldFirst).toList());
                var pair = group.stream().map(Schedule.Trial::task).toList();
                if (expected == null) expected = pair;
                assertEquals(expected, pair);
            }
        }
    }
}
