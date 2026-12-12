package dev.fieldruns.release;

import java.util.List;
import dev.fieldruns.release.Contracts.*;

public final class DirectStrategy implements ExecutionStrategy {
    private final Gateway gateway;
    public DirectStrategy(Gateway gateway) { this.gateway = gateway; }
    public String name() { return "ordinary"; }
    public List<ToolSpec> definitions() { return gateway.definitions(); }
    public String dispatch(String name, String arguments) { return gateway.call(name, arguments); }
}
