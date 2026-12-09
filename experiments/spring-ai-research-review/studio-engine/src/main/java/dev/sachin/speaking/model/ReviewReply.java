package dev.sachin.speaking.model;

import java.util.*;
import dev.sachin.speaking.domain.StudioTypes.*;
import dev.sachin.speaking.support.Json;
import org.springframework.ai.chat.messages.AssistantMessage;
import org.springframework.ai.chat.prompt.Prompt;

public final class ReviewReply implements DemoReply {
    private final String reviewer;
    public ReviewReply(String reviewer) { this.reviewer = reviewer; }
    @Override public String role() { return reviewer; }
    @Override public AssistantMessage reply(Prompt prompt) {
        var proposal = DemoChatModel.input(prompt, ReviewInput.class).proposal();
        List<ReviewIssue> issues = new ArrayList<>();
        if (reviewer.equals("technical")) {
            for(int i=0;i<proposal.claims().size();i++) {
                var c=proposal.claims().get(i);if(c.findingIds().isEmpty())issues.add(
                    new ReviewIssue("UNSUPPORTED_CLAIM", c.id(), "blocking", "The claim has no supporting finding: " + c.text(), "Remove the guarantee or provide appropriate evidence.",new ReviewEvidence("/claims/"+i+"/text",c.text(),null)));
            }
        }
        var checks=reviewer.equals("technical") ? List.of(
            new ReviewCheck("Claim references",issues.isEmpty() ? "supported" : "concern","The fixture inspected "+proposal.claims().size()+" claims for linked findings; "+issues.size()+" lacked references. This fixture does not assess semantic support.",proposal.claims().stream().map(Claim::id).toList(),List.of()),
            new ReviewCheck("Factual meaning","not_assessed","Offline fixtures cannot establish that sources support the meaning of each claim.",List.of(),List.of())) : List.of(
            new ReviewCheck("Learning objectives","not_assessed","The fixture received "+proposal.learningObjectives().size()+" learning objectives. Audience suitability requires live model or human review.",List.of(),List.of()),
            new ReviewCheck("Audience fit","not_assessed","This deterministic audience fixture does not evaluate clarity or prerequisites.",List.of(),List.of()));
        return new AssistantMessage(Json.write(dev.sachin.speaking.agents.ReviewOutput.from(new ReviewAssessment("Offline fixture review: "+issues.size()+" actionable issue(s). This is not a live model assessment.",checks,issues))));
    }
}
