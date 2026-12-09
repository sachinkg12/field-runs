package dev.sachin.speaking.workflow;

import java.util.List;
import dev.sachin.speaking.agents.*;
import dev.sachin.speaking.domain.StudioTypes.*;
import org.springframework.ai.agent.Agent;
import org.springframework.ai.chat.model.ChatModel;

/** A new model reviewer is added by registration, without editing orchestration. */
public record ReviewerDefinition(String id, String instructions,Factory factory) {
    @FunctionalInterface public interface Factory {Agent<TalkProposal,ReviewReport> create(ChatModel model,String id,String instructions);}
    public ReviewerDefinition(String id,String instructions) {this(id,instructions,StudioAgents::reviewer);}
    public Agent<TalkProposal,ReviewReport> create(ChatModel model) {return factory.create(model,id,instructions);}
    public static List<ReviewerDefinition> defaults() {
        return List.of(new ReviewerDefinition("technical", "Challenge every factual claim against its cited original passages. Flag unsupported guarantees, contradictions, missing qualifications, and invented results.",CitedClaimReviewer::create),
            new ReviewerDefinition("audience", "Check the proposal's scope, clarity, learning objectives and fit for the requested audience and duration."));
    }
}
