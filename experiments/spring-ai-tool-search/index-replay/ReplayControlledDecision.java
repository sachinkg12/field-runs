import java.nio.file.Path;
import java.time.Duration;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.atomic.AtomicReference;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.ai.decision.DecisionModel;
import org.springframework.ai.decision.DecisionResponse;
import org.springframework.ai.systemone.SystemOneDecisionModel;
import org.springframework.ai.systemone.SystemOneDecisionOptions;
import org.springframework.ai.systemone.api.SystemOneClient;
import org.springframework.ai.tool.toolsearch.ToolReference;
import org.springframework.ai.tool.toolsearch.ToolSearchRequest;
import org.springframework.ai.tool.toolsearch.index.decision.DecisionToolIndex;
import org.springframework.ai.tool.toolsearch.index.lucene.LuceneToolIndex;

public class ReplayControlledDecision {
    private static final String APPROVED = "get_centrifugal_pump_inspection";
    private static final String ARCHIVE = "get_centrifugal_pump_archived_inspection";
    private static final Set<String> CONTROL_TOOLS =
        Set.of(APPROVED, "get_cafe_seating_area", "get_library_opening_hours");
    private static final String POSITIVE = "Read the inspection instructions for the centrifugal pump at revision R4.";
    private static final String NEGATIVE = "Translate this sentence into Spanish";
    private static final int OUTPUT_LIMIT = 5;
    private static final ObjectMapper JSON = new ObjectMapper();

    private record Scenario(String catalog, String purpose, String query, List<ToolReference> tools,
                            Integer prefilterLimit) {}

    private final String modelName;
    private final AtomicReference<DecisionResponse> response = new AtomicReference<>();
    private final DecisionToolIndex index;

    private ReplayControlledDecision(String modelName) {
        this.modelName = modelName;
        var client = SystemOneClient.builder().baseUrl("http://127.0.0.1:45187")
            .apiKey("ollama").timeout(Duration.ofSeconds(90)).build();
        var model = SystemOneDecisionModel.builder(client)
            .options(SystemOneDecisionOptions.builder().model(modelName).build())
            .build();
        DecisionModel capture = prompt -> {
            var answer = model.call(prompt);
            response.set(answer);
            return answer;
        };
        this.index = DecisionToolIndex.builder(capture).build();
    }

    public static void main(String[] args) throws Exception {
        var input = JSON.readTree(Path.of(args[0]).toFile());
        var tools = new ArrayList<ToolReference>();
        var queries = new ArrayList<String>();
        for (var tool : input.get("tools")) {
            tools.add(new ToolReference(tool.get("name").asText(), null, tool.get("description").asText()));
        }
        input.get("queries").forEach(query -> queries.add(query.asText()));
        if (tools.size() != 100 || queries.size() != 3) {
            throw new IllegalArgumentException("The replay requires the saved 100 tools and three distinct queries");
        }

        var replay = new ReplayControlledDecision(args[1]);
        var small = tools.stream().filter(tool -> CONTROL_TOOLS.contains(tool.toolName())).toList();
        if (small.size() != CONTROL_TOOLS.size()) {
            throw new IllegalArgumentException("A control tool is missing from the saved catalog");
        }
        replay.runControls("three-tool", small);
        replay.runControls("original-catalog", tools);
        replay.runQueries("original-catalog", tools, queries);
        var withoutApproved = tools.stream().filter(tool -> !tool.toolName().equals(APPROVED)).toList();
        replay.runQueries("approved-tool-removed", withoutApproved, queries);
    }

    private void runControls(String catalog, List<ToolReference> tools) throws Exception {
        write(new Scenario(catalog, "positive-control", POSITIVE, tools, null));
        write(new Scenario(catalog, "negative-control", NEGATIVE, tools, null));
    }

    private void runQueries(String catalog, List<ToolReference> tools, List<String> queries) throws Exception {
        try (var lucene = new LuceneToolIndex()) {
            lucene.indexTools(catalog, tools);
            for (String query : queries) {
                write(new Scenario(catalog, "saved-query", query, tools, null));
                for (int width : List.of(10, 20)) {
                    var found = lucene.search(new ToolSearchRequest(catalog, query, width, null)).toolReferences();
                    write(new Scenario(catalog, "saved-query", query, found, width));
                }
            }
        }
    }

    private void write(Scenario scenario) throws Exception {
        String session = scenario.catalog() + "/" + scenario.purpose() + "/" + scenario.query()
            + "/" + scenario.prefilterLimit();
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("model", modelName);
        out.put("catalog", scenario.catalog());
        out.put("purpose", scenario.purpose());
        out.put("query", scenario.query());
        out.put("prefilter_limit", scenario.prefilterLimit());
        out.put("output_limit", OUTPUT_LIMIT);
        out.put("candidates", names(scenario.tools()));
        response.set(null);
        index.indexTools(session, scenario.tools());
        try {
            var returned = index.search(new ToolSearchRequest(session, scenario.query(), OUTPUT_LIMIT, null));
            var answer = response.get();
            if (answer == null) {
                throw new IllegalStateException("The index returned without calling the decision model");
            }
            var shortlist = names(returned.toolReferences());
            out.put("shortlist", shortlist);
            out.put("approved_rank", rank(shortlist, APPROVED));
            out.put("archive_rank", rank(shortlist, ARCHIVE));
            out.put("input_tokens", answer.getMetadata().getUsage().getPromptTokens());
            String applicability = DecisionToolIndex.APPLICABILITY_QUESTION;
            String choice = DecisionToolIndex.SELECTION_QUESTION;
            out.put("applicability_refused", answer.isRefused(applicability));
            out.put("choice_refused", answer.isRefused(choice));
            if (!answer.isRefused(applicability)) {
                out.put("applicability_probability", answer.getYesNo(applicability).getProbability());
            }
            if (!answer.isRefused(choice)) {
                var selection = answer.getChoice(choice);
                out.put("model_choice", selection.getValue());
                out.put("choice_probabilities", selection.getProbabilities());
            }
            out.put("status", "completed");
        }
        catch (RuntimeException error) {
            out.put("status", "error");
            out.put("error_type", error.getClass().getName());
            out.put("message", error.getMessage());
        }
        finally {
            index.clearIndex(session);
        }
        System.out.println(JSON.writeValueAsString(out));
    }

    private static List<String> names(List<ToolReference> tools) {
        return tools.stream().map(ToolReference::toolName).toList();
    }

    private static Integer rank(List<String> tools, String name) {
        int position = tools.indexOf(name);
        return position >= 0 ? position + 1 : null;
    }
}
