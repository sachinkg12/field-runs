package dev.sachin.speaking.validation;

import java.util.*;
import dev.sachin.speaking.domain.StudioTypes.*;
import org.springframework.ai.agent.*;
import org.springframework.core.ParameterizedTypeReference;

/** A deterministic custom Agent. Rules are supplied, not selected by a central switch. */
public final class RequirementsAgent extends AbstractAgent<TalkProposal, ReviewReport> {
    private final List<ProposalRule> rules;
    public RequirementsAgent(List<ProposalRule> rules) {
        super("requirements", "Check source references and proposal requirements with ordinary Java rules.",
            ParameterizedTypeReference.forType(TalkProposal.class), ParameterizedTypeReference.forType(ReviewReport.class),
            Map.of(), ExecutionPipeline.builder().build());
        this.rules=List.copyOf(rules);
    }
    @Override protected ReviewReport execute(TalkProposal input, ExecutionContext context) {
        return new ReviewReport(input, "requirements", ProposalRules.evaluate(input, rules));
    }
}
