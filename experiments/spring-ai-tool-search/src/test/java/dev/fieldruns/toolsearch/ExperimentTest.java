package dev.fieldruns.toolsearch;

import static dev.fieldruns.toolsearch.Experiment.*;
import static org.junit.jupiter.api.Assertions.*;
import org.junit.jupiter.api.Test;

final class ExperimentTest {
    @Test void test_SPEC_ts_002_nativeAdvisorDiscoversCallsAndReturnsTheExactSource() {
        var task = Schedule.tasksById().get("chained-pump");
        var wire = new Provider(new PreparedModel(task, false), null, "prepared-search", false, false);
        var result = run(Catalog.create(100), task, Mode.SEARCH, null, "prepared", wire);
        assertTrue(result.grade().correct(), result::toString);
        assertEquals(task.requiredTools(), result.calls().stream().map(ToolEvent::name).toList());
        assertEquals(1, wire.exchanges().getFirst().request().path("tools").size());
        assertTrue(wire.exchanges().stream().anyMatch(ex -> ex.request().path("tools").size() > 1));
    }

    @Test void test_SPEC_ts_002_fullAndKeywordUseDifferentToolListsAndRejectWrongSource() {
        var task = Schedule.tasksById().get("direct-compressor");
        for (var mode : java.util.List.of(Mode.ALL, Mode.KEYWORD)) {
            var wire = new Provider(new PreparedModel(task, true), null, "prepared-" + mode.id(), false, false);
            var result = run(Catalog.create(30), task, mode, null, "prepared", wire);
            assertEquals(task.requiredTools(), result.calls().stream().map(ToolEvent::name).toList());
            assertEquals("wrong-answer-or-source", result.grade().category());
            assertEquals(mode == Mode.ALL ? 30 : KeywordIndex.LIMIT,
                    wire.exchanges().getFirst().request().path("tools").size());
        }
    }

    @Test void test_SPEC_ts_003_cachePolicyIsOnTheActualRequestAndBlocksContamination() {
        var task = Schedule.tasksById().get("direct-compressor");
        var wire = new Provider(new PreparedModel(task, false), null, "prepared-cached", true, true);
        var result = run(Catalog.create(100), task, Mode.ALL, "fixed-test", "prepared", wire);
        assertTrue(result.grade().correct());
        for (var request : wire.exchanges()) {
            assertEquals(1, request.request().findValues("cache_control").size());
            assertTrue(request.request().path("system").toString().contains("fixed-test"));
        }
    }
    @Test void test_SPEC_ts_002_checksPrerequisitesEvenWhenTheAnswerTextMatches() {
        var task = Schedule.tasksById().get("chained-pump");
        var entries = Catalog.create(30).entries().stream().collect(java.util.stream.Collectors.toMap(
                Catalog.Entry::name, java.util.function.Function.identity()));
        var events = new java.util.ArrayList<ToolEvent>();
        for (int index : java.util.List.of(1, 0)) {
            var tool = entries.get(task.requiredTools().get(index));
            events.add(new ToolEvent(tool.name(), tool.kind(), task.arguments(index), tool.execute(task.arguments(index))));
        }
        String answer = format(java.util.Map.of("answer", task.answer(), "source", task.source(),
                "revision", task.revision()));
        var exposed = java.util.Set.copyOf(task.requiredTools());
        assertEquals("prerequisite-or-order", grade(task, answer, events, exposed).category());
        events.add(events.getFirst());
        assertTrue(grade(task, answer, events, exposed).correct());
    }
}
