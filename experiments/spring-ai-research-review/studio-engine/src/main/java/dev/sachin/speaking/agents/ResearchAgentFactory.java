package dev.sachin.speaking.agents;

import dev.sachin.speaking.domain.StudioTypes.*;
import org.springframework.ai.agent.Agent;
import org.springframework.ai.chat.model.ChatModel;

@FunctionalInterface
public interface ResearchAgentFactory {
    Agent<ResearchRequest, ResearchReport> create(ChatModel model);
}
