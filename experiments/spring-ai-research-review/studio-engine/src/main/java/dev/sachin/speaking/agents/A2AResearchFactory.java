package dev.sachin.speaking.agents;

import java.net.URI;
import java.net.http.*;
import java.time.Duration;
import dev.sachin.speaking.domain.StudioTypes.*;
import dev.sachin.speaking.support.Json;
import org.a2aproject.sdk.jsonrpc.common.json.JsonUtil;
import org.a2aproject.sdk.spec.*;
import org.springframework.ai.agent.Agent;
import org.springframework.ai.agent.a2a.client.A2ARemoteAgent;
import org.springframework.ai.chat.model.ChatModel;

/** Protocol adapter. The workflow sees the same typed Agent as for local research. */
public final class A2AResearchFactory implements ResearchAgentFactory {
    private final URI base;
    public A2AResearchFactory(URI base) { this.base = base; }
    @Override public Agent<ResearchRequest, ResearchReport> create(ChatModel ignored) {
        try {
            var response = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(3)).build().send(
                HttpRequest.newBuilder(base.resolve("/.well-known/agent-card.json")).timeout(Duration.ofSeconds(5)).GET().build(),
                HttpResponse.BodyHandlers.ofString());
            if (response.statusCode() != 200) throw new IllegalStateException("Research service agent card returned " + response.statusCode());
            var card = JsonUtil.fromJson(response.body(), AgentCard.class);
            return A2ARemoteAgent.builder(card).inputType(ResearchRequest.class)
                .outputConverter(ResearchReport.class, (artifacts, context) -> {
                    if (artifacts.size() != 1 || artifacts.getFirst().parts().size() != 1
                        || !(artifacts.getFirst().parts().getFirst() instanceof DataPart part))
                        throw new IllegalStateException("Research service returned an unexpected artifact");
                    return Json.MAPPER.convertValue(part.data(), ResearchReport.class);
                }).timeout(Duration.ofSeconds(90)).build();
        } catch (InterruptedException e) { Thread.currentThread().interrupt(); throw new IllegalStateException("Research connection interrupted", e); }
        catch (Exception e) { throw new IllegalStateException("Cannot connect to the A2A research service at " + base + ". Start research-server first.", e); }
    }
}
