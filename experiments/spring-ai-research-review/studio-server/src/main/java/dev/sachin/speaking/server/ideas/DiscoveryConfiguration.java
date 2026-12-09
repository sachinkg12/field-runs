package dev.sachin.speaking.server.ideas;
import java.time.Duration;
import dev.sachin.speaking.ideas.SourceDiscovery;
import org.springframework.ai.openai.responses.*;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.*;

@Configuration
public class DiscoveryConfiguration {
    @Bean SourceDiscovery sourceDiscovery(@Value("${studio.mode}") String mode,@Value("${OPENAI_API_KEY:}") String key,
        @Value("${STUDIO_SEARCH_MODEL:${studio.model}}") String model) {
        if(mode.equals("demo"))return direction -> {throw new IllegalStateException("Public web search needs live mode. Add source text to try idea discovery in demo mode.");};
        var search=OpenAiResponsesChatModel.builder().options(OpenAiResponsesChatOptions.builder().apiKey(key).model(model)
            .timeout(Duration.ofSeconds(60)).maxRetries(1).hostedTools(HostedTool.WebSearch.of()).toolChoice("required").maxToolCalls(2).build()).build();
        return new WebSourceDiscovery(search,new PublicPageReader());
    }
}
