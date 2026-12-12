package dev.fieldruns.release;

import java.util.HashMap;
import java.util.List;
import java.util.Map;
import dev.fieldruns.release.Contracts.ExecutionStrategy;

public final class StrategyRegistry {
    private final Map<String,ExecutionStrategy> strategies;
    public StrategyRegistry(List<ExecutionStrategy> entries) {
        var values = new HashMap<String,ExecutionStrategy>();
        for (var entry : entries)
            if (values.putIfAbsent(entry.name(), entry) != null)
                throw new IllegalArgumentException("Duplicate execution strategy");
        strategies = Map.copyOf(values);
    }
    public ExecutionStrategy select(String name) {
        var value = strategies.get(name);
        if (value == null) throw new IllegalArgumentException("Unknown execution strategy");
        return value;
    }
}
