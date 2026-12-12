package dev.fieldruns.release;

import java.util.Comparator;
import java.util.List;
import java.util.Map;
import java.util.Set;
import dev.fieldruns.release.Contracts.*;

public final class CodeStrategy implements ExecutionStrategy {
    private final Gateway gateway;
    private final Executor executor;
    private final String description;
    private final Map<String,Object> schema;
    public CodeStrategy(Gateway gateway, Executor executor) { this(gateway,executor,null,null); }
    public CodeStrategy(Gateway gateway, Executor executor,String description,Map<String,Object> schema) {
        this.gateway = gateway; this.executor = executor;this.description=description;this.schema=schema;
    }
    public String name() { return "code"; }
    public List<ToolSpec> definitions() {
        var tools = gateway.definitions().stream().sorted(Comparator.comparing(ToolSpec::name))
            .map(d -> Map.of("name", d.name(), "description", d.description(), "input_schema", d.schema())).toList();
        String description = this.description!=null ? this.description : "Run a JavaScript async arrow function in an isolated executor. The release namespace exposes "
            + "the same tools as direct calling. Each returns a JSON object with ok, plus its result or error. "
            + "Use loops, conditions and Promise.all for independent work. There is no filesystem or outbound "
            + "network access. Tool permissions still apply. Return the information needed for the next decision. "
            + "Read the actual ticket and tool results. Tool definitions: " + Json.write(Json.sorted(tools));
        return List.of(new ToolSpec("codemode", description, schema!=null ? schema : Map.of("type", "object",
            "properties", Map.of("code", Map.of("type", "string", "maxLength", 64000)),
            "required", List.of("code"), "additionalProperties", false)));
    }
    public String dispatch(String name, String arguments) {
        var input = Json.object(arguments);
        if (!name.equals("codemode") || !input.keySet().equals(Set.of("code"))
                || !(input.get("code") instanceof String code) || code.length() > 64000)
            throw new IllegalArgumentException("Invalid code tool call");
        return executor.execute(code);
    }
}
