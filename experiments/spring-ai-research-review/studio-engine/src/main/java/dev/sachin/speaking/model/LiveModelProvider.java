package dev.sachin.speaking.model;

import io.micrometer.observation.ObservationRegistry;
import org.springframework.ai.openai.*;

public final class LiveModelProvider {
    private LiveModelProvider() {}
    public static ModelProvider create(String key, String model, ObservationRegistry observations) {
        if (key == null || key.isBlank()) throw new IllegalArgumentException("Live mode requires OPENAI_API_KEY");
        var chat = OpenAiChatModel.builder().options(OpenAiChatOptions.builder().apiKey(key).model(model).build())
            .observationRegistry(observations).build();
        return scenario -> chat;
    }
}
