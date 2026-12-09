package dev.sachin.speaking.model;

import org.springframework.ai.chat.messages.AssistantMessage;
import org.springframework.ai.chat.prompt.Prompt;

/** Strategy boundary for deterministic fixtures; the actual agent runtime remains real. */
public interface DemoReply {
    String role();
    AssistantMessage reply(Prompt prompt);
}
