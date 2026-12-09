package dev.sachin.speaking.model;

import dev.sachin.speaking.workflow.WorkflowScenario;
import org.springframework.ai.chat.model.ChatModel;

@FunctionalInterface
public interface ModelProvider {
    ChatModel forScenario(WorkflowScenario scenario);
    static ModelProvider demo() {
        return scenario -> new DemoChatModel(java.util.List.of(new ResearchReply(), new ProposalReply(scenario.injectUnsupportedClaim()),
            new ReviewReply("technical"), new ReviewReply("audience"),new CitationReply(),new ReassessmentReply("technical"),new ReassessmentReply("audience"),new IdeaReply()));
    }
}
