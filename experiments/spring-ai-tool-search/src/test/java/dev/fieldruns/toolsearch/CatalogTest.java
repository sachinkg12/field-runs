package dev.fieldruns.toolsearch;

import org.junit.jupiter.api.Test;

import java.util.List;
import java.util.Map;
import java.util.function.Function;
import java.util.stream.Collectors;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class CatalogTest {

    @Test
    void largerCatalogPreservesThirtyToolsAndAddsSeventyWorkingAlternatives() {
        Catalog small = Catalog.create(30);
        Catalog large = Catalog.create(100);
        assertEquals(30, small.entries().size());
        assertEquals(100, large.entries().stream().map(Catalog.Entry::name).distinct().count());
        assertEquals(Map.of("core", 30L, "near-duplicate", 35L, "unrelated", 35L), large.entries().stream()
                .collect(Collectors.groupingBy(Catalog.Entry::kind, Collectors.counting())));
        assertEquals(small.entries().stream().map(Catalog.Entry::name).toList(),
                large.entries().subList(0, 30).stream().map(Catalog.Entry::name).toList());
        for (int i = 0; i < small.entries().size(); i++) {
            Catalog.Entry before = small.entries().get(i);
            Catalog.Entry after = large.entries().get(i);
            assertEquals(before.description(), after.description());
            assertEquals(before.inputSchema(), after.inputSchema());
            assertEquals(before.execute(validExample(before)), after.execute(validExample(after)));
        }
        for (Catalog.Entry entry : large.entries()) {
            var result = entry.execute(validExample(entry));
            assertEquals(true, result.get("ok"), entry.name());
            assertEquals(false, entry.execute(Map.of()).get("ok"), entry.name());
            assertTrue(result.get("source") instanceof String source && !source.isBlank(), entry.name());
        }
        assertThrows(IllegalArgumentException.class, () -> Catalog.create(31));
    }

    @Test
    void frozenAnswersMatchBothCatalogsAndChainedTasksUseTheInstalledRevision() {
        List<Catalog.Task> tasks = Catalog.tasks();
        assertEquals(6, tasks.stream().map(Catalog.Task::id).distinct().count());
        assertEquals(Map.of("direct", 2L, "confusable", 2L, "chained", 2L), tasks.stream()
                .collect(Collectors.groupingBy(Catalog.Task::category, Collectors.counting())));
        for (int size : List.of(30, 100)) {
            var entries = Catalog.create(size).entries().stream()
                    .collect(Collectors.toMap(Catalog.Entry::name, Function.identity()));
            for (Catalog.Task task : tasks) {
                int finalStep = task.requiredTools().size() - 1;
                assertEquals("chained".equals(task.category()) ? 1 : 0, finalStep, task.id());
                if (finalStep == 1) {
                    var inventory = entries.get(task.requiredTools().getFirst()).execute(task.arguments(0));
                    assertEquals(true, inventory.get("ok"), task.id());
                    assertEquals(task.arguments(1).get("revision"), inventory.get("revision"), task.id());
                }
                var evidence = entries.get(task.requiredTools().getLast()).execute(task.arguments(finalStep));
                assertEquals(true, evidence.get("ok"), task.id());
                assertEquals(task.answer(), evidence.get("answer"), task.id());
                assertEquals(task.source(), evidence.get("source"), task.id());
                assertEquals(task.revision(), evidence.get("revision"), task.id());
            }
        }
    }

    @Test
    void alternateRevisionReturnsARealButDifferentInstructionAndCitation() {
        var inspection = Catalog.create(30).entries().stream()
                .filter(tool -> tool.name().equals("get_centrifugal_pump_inspection"))
                .findFirst().orElseThrow();
        var older = inspection.execute(Map.of("revision", "R2"));
        var installed = inspection.execute(Map.of("revision", "R4"));
        assertEquals(true, older.get("ok"));
        assertEquals(true, installed.get("ok"));
        assertNotEquals(installed.get("answer"), older.get("answer"));
        assertNotEquals(installed.get("source"), older.get("source"));
        assertEquals(false, inspection.execute(Map.of("revision", "R9")).get("ok"));
        assertEquals(false, inspection.execute(Map.of("revision", "R4", "location", "Building A")).get("ok"));
    }

    private static Map<String, Object> validExample(Catalog.Entry entry) {
        if ("unrelated".equals(entry.kind())) {
            return Map.of("site", "Main Campus");
        }
        if (entry.name().startsWith("find_")) {
            return Map.of("location", Map.of(
                    "find_centrifugal_pump_inventory", "Building A",
                    "find_diaphragm_pump_inventory", "Building B",
                    "find_air_compressor_inventory", "Building C",
                    "find_air_handler_inventory", "Building D",
                    "find_belt_conveyor_inventory", "Building E",
                    "find_plate_heat_exchanger_inventory", "Building F").get(entry.name()));
        }
        return Map.of("revision", "R4");
    }
}
