package dev.fieldruns.release;

import dev.fieldruns.release.Contracts.ExecutionStrategy;
import dev.fieldruns.release.Contracts.ModelSession;

/** Stable application loop: no tool, provider or mode-specific dispatch branches. */
public final class TicketAgent {
    private final ModelSession model;
    public TicketAgent(ModelSession model) { this.model = model; }
    public String run(String task, ExecutionStrategy strategy) {
        return model.complete(task, strategy.definitions(), strategy::dispatch);
    }
}
