package dev.fieldruns.toolsearch;

import java.time.Duration;
import java.util.*;
import java.util.function.Function;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.anthropic.models.messages.OutputConfig;
import org.springframework.ai.anthropic.*;
import org.springframework.ai.chat.client.ChatClient;
import org.springframework.ai.chat.client.ChatClientRequest;
import org.springframework.ai.chat.client.advisor.ToolCallingAdvisor;
import org.springframework.ai.chat.client.advisor.api.CallAdvisorChain;
import org.springframework.ai.chat.client.advisor.toolsearch.ToolSearchToolCallingAdvisor;
import org.springframework.ai.chat.messages.MessageType;
import org.springframework.ai.chat.model.ChatModel;
import org.springframework.ai.chat.prompt.Prompt;
import org.springframework.ai.model.tool.ToolCallingChatOptions;
import org.springframework.ai.model.tool.ToolCallingManager;
import org.springframework.ai.tool.ToolCallback;
import org.springframework.ai.tool.definition.ToolDefinition;
import org.springframework.ai.tool.toolsearch.ToolReference;
import org.springframework.ai.tool.toolsearch.ToolSearchRequest;

final class Experiment {
    static final String MODEL = "claude-sonnet-5-5";
    static final String OPUS_MODEL = "claude-opus-5-5";
    static final int MAX_OUTPUT = 768;
    static final int MAX_REQUESTS = 12;
    static final ObjectMapper JSON = new ObjectMapper()
            .enable(com.fasterxml.jackson.databind.DeserializationFeature.USE_BIG_DECIMAL_FOR_FLOATS);
    static final String SESSION = "maintenanceSession";
    private static final String POLICY = """
            You are a maintenance manual assistant. Ground the answer in the tool results.
            When the question names a location but leaves asset or revision unknown, look up the
            installed equipment first, then use its revision to find the applicable manual.
            Return only a JSON object with keys answer, source, and revision. Copy the exact
            instruction and source identifier from the applicable result. If you cannot verify
            an instruction, use an empty string for each unavailable field.
            """;

    private record Context(Map<String, ToolCallback> callbacks, KeywordIndex index, String session,
                           String question, List<ToolEvent> events) {}
    record Mode(String id, Function<Context, ToolCallingAdvisor> advisor) {
        static final Mode ALL = new Mode("all", context -> ToolCallingAdvisor.builder().build());
        static final Mode KEYWORD = new Mode("keyword", AdaptiveKeyword::new);
        static final Mode SEARCH = new Mode("search", context -> ToolSearchToolCallingAdvisor.builder()
                .toolIndex(context.index()).sessionIdKeyName(SESSION)
                .maxResults(KeywordIndex.LIMIT).referenceToolNameAccumulation(true).build());
        static final List<Mode> METHODS = List.of(ALL, KEYWORD, SEARCH);
    }
    record ToolEvent(String name, String kind, Map<String,Object> arguments, Map<String,Object> result) {}
    record Grade(boolean correct, String category, boolean missingTool, boolean badSequence,
                 boolean wrongRevisionOrArguments, boolean badAnswerOrSource) {}
    record Result(String task, String category, String method, int catalogSize, boolean caching,
                  String answer, Grade grade, List<ToolEvent> calls, Map<String,String> offeredToolKinds,
                  int requests, long elapsedMillis) {}

    static Result run(Catalog catalog, Catalog.Task task, Mode mode, String cacheGroup,
                      String apiKey, Provider wire) {
        return run(catalog.entries(), task, mode, cacheGroup, apiKey, wire);
    }

    static Result run(List<Catalog.Entry> entries, Catalog.Task task, Mode mode, String cacheGroup,
                      String apiKey, Provider wire) {
        var options = AnthropicChatOptions.builder().apiKey(apiKey).baseUrl("https://api.anthropic.com")
                .model(wire.model()).maxTokens(MAX_OUTPUT).maxRetries(0).timeout(Duration.ofSeconds(50))
                .serviceTier(AnthropicServiceTier.STANDARD_ONLY).inferenceGeo("global")
                .thinkingAdaptive().effort(OutputConfig.Effort.LOW).disableParallelToolUse(true)
                .cacheOptions(cacheGroup == null ? AnthropicCacheOptions.disabled() : AnthropicCacheOptions.builder()
                        .strategy(AnthropicCacheStrategy.SYSTEM_ONLY)
                        .messageTypeTtl(MessageType.SYSTEM, AnthropicCacheTtl.FIVE_MINUTES)
                        .messageTypeMinContentLength(MessageType.SYSTEM, 0).build()).build();
        var model = AnthropicChatModel.builder().options(options)
                .httpClientBuilderCustomizer(builder -> builder.interceptor(wire)).build();
        try {
            return runWithModel(entries, task, mode, cacheGroup, model, wire);
        }
        finally {
            model.getAnthropicClient().close();
        }
    }

    interface Trace {
        Set<String> offered();
        int requests();
    }

    static Result runWithModel(Catalog catalog, Catalog.Task task, Mode mode, String cacheGroup,
                               ChatModel model, Trace wire) {
        return runWithModel(catalog.entries(), task, mode, cacheGroup, model, wire);
    }

    static Result runWithModel(List<Catalog.Entry> entries, Catalog.Task task, Mode mode, String cacheGroup,
                               ChatModel model, Trace wire) {
        var events = new ArrayList<ToolEvent>();
        var callbacks = new LinkedHashMap<String, ToolCallback>();
        var index = new KeywordIndex();
        // Each advisor is private to the task. The cache group affects only the outgoing prompt.
        String session = task.id();
        for (var entry : entries) {
            var definition = ToolDefinition.builder().name(entry.name()).description(entry.description())
                    .inputSchema(entry.inputSchema()).build();
            callbacks.put(entry.name(), new ToolCallback() {
                @Override public ToolDefinition getToolDefinition() { return definition; }
                @Override public String call(String input) {
                    Map<String,Object> arguments = JSON.convertValue(parse(input), new TypeReference<>() {});
                    Map<String,Object> result = entry.execute(arguments);
                    events.add(new ToolEvent(entry.name(), entry.kind(), arguments, result));
                    return format(result);
                }
            });
            if (mode == Mode.KEYWORD) {
                index.indexTool(session, new ToolReference(entry.name(), null, entry.description()));
            }
        }

        var context = new Context(callbacks, index, session, task.question(), events);
        var client = ChatClient.builder(model).defaultAdvisors(mode.advisor().apply(context)).build();
        String rootPrompt = cacheGroup == null ? POLICY : POLICY + "\nExperiment batch: " + cacheGroup;
        var start = System.nanoTime();
        String answer = client.prompt().system(rootPrompt).user(task.question())
                .advisors(a -> a.param(SESSION, session))
                .toolCallbacks(List.copyOf(callbacks.values())).call().content();
        if (answer == null) answer = "";
        var offered = new TreeMap<String,String>();
        var offeredNames = wire.offered();
        for (var entry : entries) {
            if (offeredNames.contains(entry.name())) offered.put(entry.name(), entry.kind());
        }
        return new Result(task.id(), task.category(), mode.id(), entries.size(), cacheGroup != null,
                answer, grade(task, answer, events, offeredNames), List.copyOf(events), offered,
                wire.requests(), Duration.ofNanos(System.nanoTime() - start).toMillis());
    }

    private static final class AdaptiveKeyword extends ToolCallingAdvisor {
        private final Context context;
        private final Set<String> offered = new LinkedHashSet<>();
        private int lastSelectionBefore = -1;
        AdaptiveKeyword(Context context) {
            super(ToolCallingManager.builder().build(), DEFAULT_TOOL_EXECUTION_ELIGIBILITY_CHECKER,
                    DEFAULT_ORDER, true);
            this.context = context;
        }

        @Override
        protected ChatClientRequest doBeforeCall(ChatClientRequest request, CallAdvisorChain chain) {
            if (lastSelectionBefore != context.events().size()) {
                var facts = new LinkedHashSet<String>();
                for (var call : context.events()) {
                    if (Boolean.TRUE.equals(call.result().get("ok"))) {
                        KeywordIndex.FACTS.stream().map(call.result()::get).filter(String.class::isInstance)
                                .map(String.class::cast).forEach(facts::add);
                    }
                }
                var query = context.question() + " " + String.join(" ", facts);
                context.index().search(new ToolSearchRequest(context.session(), query, KeywordIndex.LIMIT, null))
                        .toolReferences().stream().map(ToolReference::toolName).forEach(offered::add);
                lastSelectionBefore = context.events().size();
            }
            var selected = offered.stream().map(context.callbacks()::get).toList();
            var current = (ToolCallingChatOptions) request.prompt().getOptions();
            var options = current.mutate().toolCallbacks(selected).build();
            return request.mutate().prompt(new Prompt(request.prompt().getInstructions(), options)).build();
        }
    }

    static Grade grade(Catalog.Task task, String response, List<ToolEvent> events, Set<String> offered) {
        JsonNode answer;
        try {
            answer = parse(response);
        }
        catch (IllegalArgumentException invalidAnswer) {
            answer = JSON.nullNode();
        }
        boolean wrongAnswer = !answer.isObject() || !task.answer().equals(answer.path("answer").asText())
                || !task.source().equals(answer.path("source").asText())
                || !task.revision().equals(answer.path("revision").asText());
        boolean missing = !offered.containsAll(task.requiredTools());
        boolean badArgs = events.stream().filter(event -> task.requiredTools().contains(event.name()))
                .anyMatch(event -> !Boolean.TRUE.equals(event.result().get("ok"))
                        || event.arguments().containsKey("revision")
                        && !task.revision().equals(event.arguments().get("revision")));
        var valid = events.stream().filter(event -> Boolean.TRUE.equals(event.result().get("ok")))
                .filter(event -> task.revision().equals(event.result().get("revision")))
                .toList();
        int next = 0;
        boolean earlierCallOutOfOrder = false;
        for (var event : valid) {
            if (next >= task.requiredTools().size()) break;
            if (task.requiredTools().get(next).equals(event.name())) {
                if (next == task.requiredTools().size() - 1
                        && (!task.source().equals(event.result().get("source"))
                        || !task.answer().equals(event.result().get("answer")))) continue;
                next++;
            }
            else if (task.requiredTools().subList(next + 1, task.requiredTools().size()).contains(event.name())) {
                earlierCallOutOfOrder = true;
            }
        }
        boolean wrongTool = next < task.requiredTools().size();
        boolean wrongOrder = earlierCallOutOfOrder;
        boolean correct = !wrongAnswer && !wrongTool;
        String category = correct ? "correct" : missing ? "tool-not-offered"
                : badArgs ? "wrong-arguments-or-revision" : wrongOrder ? "prerequisite-or-order"
                : wrongTool ? (events.isEmpty() ? "no-required-tool-called" : "wrong-tool")
                : "wrong-answer-or-source";
        return new Grade(correct, category, missing, wrongOrder, badArgs, wrongAnswer);
    }

    static JsonNode parse(String text) {
        try {
            JsonNode node = JSON.reader().with(com.fasterxml.jackson.databind.DeserializationFeature.FAIL_ON_TRAILING_TOKENS)
                    .readTree(text);
            return node == null ? JSON.nullNode() : node;
        }
        catch (java.io.IOException invalidJson) {
            throw new IllegalArgumentException("Invalid JSON", invalidJson);
        }
    }

    static String format(Object value) {
        try {
            return JSON.writeValueAsString(value);
        }
        catch (com.fasterxml.jackson.core.JsonProcessingException error) {
            throw new IllegalArgumentException("Cannot serialize value", error);
        }
    }
}
