package dev.sachin.speaking.agents;

import org.springframework.ai.chat.client.*;
import org.springframework.ai.chat.model.ChatModel;

/** Let Spring send the typed output schema to supporting providers; other models retain its format fallback. */
public final class StructuredChat {
    private StructuredChat() {}
    public static ChatClient.Builder builder(ChatModel model) {
        return ChatClient.builder(model).defaultAdvisors(spec->spec.param(ChatClientAttributes.STRUCTURED_OUTPUT_NATIVE.getKey(),true));
    }
}
