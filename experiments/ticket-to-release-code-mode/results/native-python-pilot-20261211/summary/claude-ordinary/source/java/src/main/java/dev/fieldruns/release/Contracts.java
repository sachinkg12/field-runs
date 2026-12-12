package dev.fieldruns.release;

import java.util.List;
import java.util.Map;
import java.util.function.BiFunction;

/** Domain contracts have no Spring, MCP or model-provider imports. */
public final class Contracts {
    private Contracts() {}
    public record ToolSpec(String name, String description, Map<String,Object> schema) {}
    public interface Gateway extends AutoCloseable {
        List<ToolSpec> definitions();
        String call(String name, String arguments);
        default void close() {}
    }
    public interface Executor { String execute(String code); }
    public interface ExecutionStrategy {
        String name();
        List<ToolSpec> definitions();
        String dispatch(String name, String arguments);
    }
    public interface ModelSession {
        String complete(String task, List<ToolSpec> definitions, BiFunction<String,String,String> dispatch);
    }
}
