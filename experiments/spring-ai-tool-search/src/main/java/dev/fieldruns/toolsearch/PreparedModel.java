package dev.fieldruns.toolsearch;

import static dev.fieldruns.toolsearch.Experiment.*;
import java.util.*;
import java.util.function.Function;
import com.fasterxml.jackson.databind.JsonNode;

/** Replays declared steps against the actual tools made available by the framework. */
final class PreparedModel implements Function<JsonNode, JsonNode> {
    private final Catalog.Task task;
    private final boolean wrongAnswer;
    private final Set<String> queried = new HashSet<>();
    private int step;
    private int call;

    PreparedModel(Catalog.Task task, boolean wrongAnswer) {
        this.task = task;
        this.wrongAnswer = wrongAnswer;
    }

    @Override public JsonNode apply(JsonNode request) {
        var names = new LinkedHashSet<String>();
        request.path("tools").forEach(tool -> names.add(tool.path("name").asText()));
        Map<String,Object> action;
        if (step == task.requiredTools().size()) {
            action = text(Map.of("answer", task.answer(), "source", wrongAnswer ? "wrong-source" : task.source(),
                    "revision", task.revision()));
        }
        else {
            String tool = task.requiredTools().get(step);
            var search = names.stream().filter(name -> name.replace("_", "").equalsIgnoreCase("toolSearchTool")).findFirst();
            if (names.contains(tool)) {
                action = tool(tool, task.arguments(step++));
            }
            else if (search.isPresent() && queried.add(tool)) {
                action = tool(search.get(), Map.of("query", tool, "maxResults", KeywordIndex.LIMIT));
            }
            else {
                action = text(Map.of("answer", "", "source", "", "revision", ""));
            }
        }
        return JSON.valueToTree(Map.of("id", "msg_prepared_" + (++call), "type", "message", "role", "assistant",
                "model", MODEL, "content", List.of(action), "stop_reason",
                action.get("type").equals("tool_use") ? "tool_use" : "end_turn",
                "usage", Map.of("input_tokens", 101, "output_tokens", 17, "cache_read_input_tokens", 0,
                        "cache_creation_input_tokens", 0)));
    }

    private Map<String,Object> tool(String name, Map<String,Object> args) {
        return Map.of("type", "tool_use", "id", "toolu_prepared_" + (call + 1),
                "name", name, "input", args);
    }

    private static Map<String,Object> text(Map<String,String> answer) {
        return Map.of("type", "text", "text", format(answer));
    }
}
