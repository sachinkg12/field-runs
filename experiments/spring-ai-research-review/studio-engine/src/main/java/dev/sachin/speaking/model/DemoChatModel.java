package dev.sachin.speaking.model;

import java.time.Duration;
import java.util.*;
import java.util.function.Function;
import java.util.stream.Collectors;
import org.springframework.ai.chat.messages.*;
import org.springframework.ai.chat.model.*;
import org.springframework.ai.chat.prompt.*;
import org.springframework.ai.model.tool.ToolCallingChatOptions;
import reactor.core.publisher.Flux;

/** Offline response fixtures, not simulated agent orchestration or fabricated token usage. */
public final class DemoChatModel implements ChatModel {
    private final Map<String, DemoReply> replies;
    public DemoChatModel(List<DemoReply> replies) {
        this.replies = replies.stream().collect(Collectors.toUnmodifiableMap(DemoReply::role, Function.identity()));
    }
    @Override public ChatResponse call(Prompt prompt) {
        String role = prompt.getInstructions().stream().filter(SystemMessage.class::isInstance)
            .map(Message::getText).filter(t -> t.startsWith("STUDIO_ROLE:")).map(t -> t.split("\\n", 2)[0].substring(12).trim())
            .findFirst().orElseThrow(() -> new IllegalArgumentException("No registered studio model role"));
        return new ChatResponse(List.of(new Generation(Objects.requireNonNull(replies.get(role), "Unknown role: " + role).reply(prompt))));
    }
    @Override public Flux<ChatResponse> stream(Prompt prompt) {
        return Flux.defer(() -> {
            AssistantMessage full = call(prompt).getResult().getOutput();
            String text = Objects.requireNonNullElse(full.getText(), "");
            if (full.hasToolCalls()) return Flux.just(new ChatResponse(List.of(new Generation(full))));
            List<ChatResponse> chunks = new ArrayList<>();
            for (int i = 0; i < text.length(); i += 160) {
                chunks.add(new ChatResponse(List.of(new Generation(new AssistantMessage(text.substring(i, Math.min(text.length(), i + 160)))))));
            }
            return Flux.fromIterable(chunks).delayElements(Duration.ofMillis(12));
        });
    }
    @Override public ChatOptions getOptions() { return ToolCallingChatOptions.builder().build(); }
    public static <T> T input(Prompt prompt, Class<T> type) {
        return prompt.getInstructions().reversed().stream().filter(UserMessage.class::isInstance)
            .map(Message::getText).filter(t -> t.trim().startsWith("{"))
            // ChatClient appends output-format instructions after the JSON user input.
            .map(t -> dev.sachin.speaking.support.Json.MAPPER.readerFor(type)
                .without(tools.jackson.databind.DeserializationFeature.FAIL_ON_TRAILING_TOKENS).<T>readValue(t)).findFirst().orElseThrow();
    }
    public static boolean toolReturned(Prompt prompt) {
        for (var message : prompt.getInstructions().reversed()) {
            if (message instanceof ToolResponseMessage) return true;
            if (message instanceof UserMessage) return false;
        }
        return false;
    }
    public static AssistantMessage tool(String name, Object args) {
        return AssistantMessage.builder().content("").toolCalls(List.of(new AssistantMessage.ToolCall(
            UUID.randomUUID().toString(), "function", name, dev.sachin.speaking.support.Json.write(args)))).build();
    }
}
