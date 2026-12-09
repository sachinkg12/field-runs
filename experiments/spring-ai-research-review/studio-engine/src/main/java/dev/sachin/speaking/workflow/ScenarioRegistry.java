package dev.sachin.speaking.workflow;

import java.util.*;
import java.util.function.Function;
import java.util.stream.Collectors;
import org.springframework.ai.agent.ExecutionContextPropagation;

public final class ScenarioRegistry {
    private final Map<String, WorkflowScenario> scenarios;
    public ScenarioRegistry(List<WorkflowScenario> scenarios) {
        this.scenarios = scenarios.stream().collect(Collectors.toMap(WorkflowScenario::id, Function.identity(),
            (a,b) -> { throw new IllegalArgumentException("Duplicate scenario " + a.id()); }, LinkedHashMap::new));
    }
    public WorkflowScenario require(String id) {
        return Optional.ofNullable(scenarios.get(id)).orElseThrow(() -> new IllegalArgumentException("Unknown scenario: " + id));
    }
    public Collection<WorkflowScenario> all() { return Collections.unmodifiableCollection(scenarios.values()); }
    public static ScenarioRegistry defaults() {
        return new ScenarioRegistry(List.of(
            new WorkflowScenario("review-loop", "Find and revise an unsupported claim", "Offline fixture introduces an unsupported guarantee in revision 0. The real workflow reviews and revises it.", "local", true, true, ExecutionContextPropagation.ISOLATED),
            new WorkflowScenario("standard", "Research and prepare a proposal", "Run the complete workflow with supplied sources and two isolated reviewers.", "local", false, true, ExecutionContextPropagation.ISOLATED),
            new WorkflowScenario("remote-research", "Delegate research over A2A", "Call the separate research service over the real A2A JSON-RPC transport.", "a2a", false, true, ExecutionContextPropagation.ISOLATED),
            new WorkflowScenario("shared-context", "Compare shared review context", "Fork the parent conversation into parallel reviewers; their private exchanges are not merged back.", "local", false, true, ExecutionContextPropagation.FORKED),
            new WorkflowScenario("complete-responses", "Observe complete model responses", "Keep asynchronous progress events, but request complete model responses instead of token deltas.", "local", false, false, ExecutionContextPropagation.ISOLATED),
            new WorkflowScenario("research-all", "Parallel research: wait for both", "Run two researchers on the same supplied packet and combine their findings. This compares execution, not independent factual agreement.", "parallel-all", false, true, ExecutionContextPropagation.ISOLATED),
            new WorkflowScenario("research-first", "Parallel research: first successful result", "Race two researchers and cooperatively cancel the unselected branch. Both reviewers still run afterwards.", "parallel-first", false, true, ExecutionContextPropagation.ISOLATED),
            new WorkflowScenario("research-match", "Parallel research: first usable result", "Select the first research result containing findings. This predicate checks presence, not truth.", "parallel-match", false, true, ExecutionContextPropagation.ISOLATED),
            new WorkflowScenario("research-quorum", "Parallel research: minimum two results", "Require two completed research results within the configured timeout. This is not a truth vote.", "parallel-quorum", false, true, ExecutionContextPropagation.ISOLATED),
            new WorkflowScenario("research-window", "Parallel research: results within a window", "Collect successful research results within the configured time window.", "parallel-window", false, true, ExecutionContextPropagation.ISOLATED)
        ));
    }
}
