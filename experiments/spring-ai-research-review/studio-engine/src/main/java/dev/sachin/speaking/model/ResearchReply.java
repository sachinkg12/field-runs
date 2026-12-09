package dev.sachin.speaking.model;

import java.util.*;
import dev.sachin.speaking.agents.SourceTools;
import dev.sachin.speaking.agents.SourceSelections;
import dev.sachin.speaking.domain.StudioTypes.*;
import dev.sachin.speaking.support.Json;
import org.springframework.ai.chat.messages.AssistantMessage;
import org.springframework.ai.chat.prompt.Prompt;

public final class ResearchReply implements DemoReply {
    @Override public String role() { return "research"; }
    @Override public AssistantMessage reply(Prompt prompt) {
        var request = DemoChatModel.input(prompt, ResearchRequest.class);
        if (!DemoChatModel.toolReturned(prompt)) return DemoChatModel.tool("readSources", Map.of());
        List<SourceSelections.Selection> findings = new ArrayList<>();
        for (var source : new SourceTools(request.brief().sources()).readSources()) {
            if(source.passages().isEmpty())continue;
            var passage=source.passages().getFirst();
            findings.add(new SourceSelections.Selection(passage.text(), source.id(), passage.id(),
                "Fixture extraction from supplied text; relevance and meaning require human review."));
        }
        return new AssistantMessage(Json.write(new SourceSelections(findings)));
    }
}
