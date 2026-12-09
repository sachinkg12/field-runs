package dev.sachin.speaking.model;

import java.util.*;
import dev.sachin.speaking.domain.ReviewTracking.*;
import dev.sachin.speaking.support.Json;
import org.springframework.ai.chat.messages.AssistantMessage;
import org.springframework.ai.chat.prompt.Prompt;

/** Authored offline responses exercise the contract, not semantic model quality. */
public final class CitationReply implements DemoReply {
    @Override public String role(){return "cited-claims";}
    @Override public AssistantMessage reply(Prompt prompt) {
        var input=DemoChatModel.input(prompt,CitationInput.class);
        var claims=input.claims().stream().map(claim->{
            var match=claim.passages().stream().filter(p->p.text().contains(claim.text())).findFirst();
            return match.isPresent()?new ClaimSupport(claim.claimId(),"supported","Offline fixture: the claim is copied literally from its linked original passage; semantic quality is not evaluated.",List.of(new CitationQuote(match.get().findingId(),claim.text())))
                :new ClaimSupport(claim.claimId(),"unsupported","Offline fixture: no linked original passage literally contains this authored claim.",List.of());
        }).toList();
        return new AssistantMessage(Json.write(dev.sachin.speaking.agents.CitationOutput.from(new CitationAssessment("Offline citation fixture; live model quality is not measured.",claims))));
    }
}
