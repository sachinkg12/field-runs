package dev.sachin.speaking.agents;

import java.util.*;
import dev.sachin.speaking.domain.StudioTypes.*;
import org.springframework.ai.agent.*;
import org.springframework.ai.agent.graph.GraphAgent;
import org.springframework.ai.agent.graph.builtins.AgentNodes;
import org.springframework.ai.chat.model.ChatModel;
import org.springframework.ai.graph.Graph;

/** Demonstrates selection policies without weakening the mandatory review policy. */
public final class ParallelResearchFactory implements ResearchAgentFactory {
    private record FindingContent(String sourceId, String passage, String statement, String limitation) {}
    private final SelectionPolicy<ResearchReport> policy;
    public ParallelResearchFactory(SelectionPolicy<ResearchReport> policy) { this.policy=policy; }
    @Override public Agent<ResearchRequest,ResearchReport> create(ChatModel model) {
        var branches=List.of(AgentNodes.subAgent("research-a",StudioAgents.researcher(model)), AgentNodes.subAgent("research-b",StudioAgents.researcher(model)));
        var parallel=AgentNodes.parallel("research-options", branches, policy, reports -> {
            var selected=reports.stream().filter(Objects::nonNull).toList();
            if (selected.isEmpty()) throw new IllegalStateException("No research branch produced a usable result");
            // Branch-local IDs cannot identify evidence across independently generated reports.
            // Assign merged IDs before the writer creates references; collapse exact duplicates only.
            Map<FindingContent,Finding> findings=new LinkedHashMap<>();
            selected.forEach(r -> r.findings().forEach(f -> findings.computeIfAbsent(
                new FindingContent(f.sourceId(),f.passage(),f.statement(),f.limitation()),
                content -> new Finding("finding-"+(findings.size()+1),f.statement(),f.sourceId(),f.passage(),f.limitation()))));
            return new ResearchReport(selected.getFirst().request(),List.copyOf(findings.values()));
        },ResearchReport.class);
        return GraphAgent.builder(Graph.sequence(parallel).build()).name("parallel-research").build();
    }
}
