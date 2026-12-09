package dev.sachin.speaking.workflow;

import org.springframework.ai.agent.ExecutionContextPropagation;

/** Data registration, not a case-specific branch in the stable workflow. */
public record WorkflowScenario(String id, String title, String description, String researchProvider,
                               boolean injectUnsupportedClaim, boolean streaming,
                               ExecutionContextPropagation reviewerPropagation) {}
