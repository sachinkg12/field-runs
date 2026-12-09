package dev.sachin.speaking.workflow;

import org.springframework.ai.agent.AgentEvent;

public record StudioProgressEvent(String path, String stage, String message, Object data) implements AgentEvent {}
