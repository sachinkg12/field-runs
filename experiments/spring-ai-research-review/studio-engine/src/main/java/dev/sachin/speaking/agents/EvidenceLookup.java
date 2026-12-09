package dev.sachin.speaking.agents;

import java.util.List;
import dev.sachin.speaking.domain.StudioTypes.Finding;
import org.springframework.ai.agent.Agent;
import org.springframework.ai.agent.graph.GraphAgent;
import org.springframework.ai.agent.graph.builtins.AgentNodes;
import org.springframework.ai.graph.Graph;

public final class EvidenceLookup {
    public record Question(String question, List<Finding> findings) {}
    public record Answer(List<Finding> candidates, String limitation) {}
    private EvidenceLookup() {}
    public static Agent<Question, Answer> agent() {
        var node = AgentNodes.builder("select-evidence").inputType(Question.class).outputType(Answer.class)
            .action(q -> new Answer(q.findings(), "Candidate passages only. Their presence does not establish entailment.")).build();
        return GraphAgent.builder(Graph.sequence(node).build()).name("lookup_evidence")
            .description("Return candidate evidence passages for a specific proposal question.").build();
    }
}
