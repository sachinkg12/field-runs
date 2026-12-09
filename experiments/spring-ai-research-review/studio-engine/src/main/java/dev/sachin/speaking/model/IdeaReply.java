package dev.sachin.speaking.model;
import java.util.List;
import dev.sachin.speaking.ideas.IdeaTypes.*;
import dev.sachin.speaking.support.Json;
import org.springframework.ai.chat.messages.AssistantMessage;
import org.springframework.ai.chat.prompt.Prompt;

public final class IdeaReply implements DemoReply {
    @Override public String role() {return "ideas";}
    @Override public AssistantMessage reply(Prompt prompt) {
        var input=DemoChatModel.input(prompt,IdeaInput.class);var ids=input.sources().stream().map(s -> s.id()).toList();
        String angle=input.refinements()!=null && !input.refinements().isEmpty() ? "Refined focus: "+String.join("; ",input.refinements()) : "Explain the concepts through a small Java demonstration.";
        if(angle.length()>950)angle=angle.substring(0,949)+"…";
        return new AssistantMessage(Json.write(new IdeaSuggestions(List.of(
            new TalkIdea("practical","A practical introduction: "+input.direction(),angle,"The supplied packet provides the concepts to investigate.",ids,"Offline idea fixture; relevance needs human review."),
            new TalkIdea("tradeoffs","Design trade-offs: "+input.direction(),"Compare capabilities, limitations, and failure cases.","The supplied sources can frame a comparison without claiming measured results.",ids,"No benchmark or deployment result is established.")))));
    }
}
