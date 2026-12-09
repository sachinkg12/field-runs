package dev.sachin.speaking.agents;

import java.net.URI;
import java.time.Duration;
import java.util.Map;
import dev.sachin.speaking.domain.StudioTypes.ResearchReport;
import org.springframework.ai.agent.SelectionPolicy;

/** Composition root. New provider registrations do not alter the workflow. */
public final class ResearchProviders {
    private ResearchProviders() {}
    public static Map<String,ResearchAgentFactory> defaults(URI remote) {
        return Map.of(
            "local", StudioAgents::researcher,
            "a2a", new A2AResearchFactory(remote),
            "parallel-all", new ParallelResearchFactory(SelectionPolicy.all()),
            "parallel-first", new ParallelResearchFactory(SelectionPolicy.first()),
            "parallel-match", new ParallelResearchFactory(SelectionPolicy.<ResearchReport>firstMatching(r -> !r.findings().isEmpty()).withTimeout(Duration.ofSeconds(30))),
            "parallel-quorum", new ParallelResearchFactory(SelectionPolicy.atLeast(2,Duration.ofSeconds(30))),
            "parallel-window", new ParallelResearchFactory(SelectionPolicy.succeededWithin(Duration.ofSeconds(30)))
        );
    }
}
