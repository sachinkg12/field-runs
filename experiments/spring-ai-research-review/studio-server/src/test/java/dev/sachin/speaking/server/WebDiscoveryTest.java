package dev.sachin.speaking.server;

import java.net.URI;
import java.util.*;
import dev.sachin.speaking.domain.StudioTypes.SourceDocument;
import dev.sachin.speaking.server.ideas.*;
import org.junit.jupiter.api.Test;
import org.springframework.ai.chat.model.*;
import org.springframework.ai.chat.messages.AssistantMessage;
import org.springframework.ai.chat.metadata.ChatGenerationMetadata;
import org.springframework.ai.chat.prompt.Prompt;
import org.springframework.ai.openai.responses.OpenAiResponsesMetadata;
import static org.assertj.core.api.Assertions.*;
import static org.mockito.Mockito.*;

class WebDiscoveryTest {
    @Test void invalidFetchedPageDoesNotDiscardAnotherUsableSearchResult() throws Exception {
        var model=mock(ChatModel.class);var reader=mock(PublicPageReader.class);
        var metadata=ChatGenerationMetadata.builder().metadata(OpenAiResponsesMetadata.HOSTED_TOOL_CALLS,List.of(Map.of("type","web_search_call")))
            .metadata(OpenAiResponsesMetadata.ANNOTATIONS,List.of(Map.of("type","url_citation","url","https://example.com/bad"),Map.of("type","url_citation","url","https://example.com/good"))).build();
        when(model.call(any(Prompt.class))).thenReturn(new ChatResponse(List.of(new Generation(new AssistantMessage("Search results"),metadata))));
        when(reader.read("https://example.com/bad")).thenReturn(new SourceDocument("bad","x".repeat(301),"https://example.com/bad","Readable page text"));
        var good=new SourceDocument("good","Valid page","https://example.com/good","Readable original text");
        when(reader.read("https://example.com/good")).thenReturn(good);
        var result=new WebSourceDiscovery(model,reader).discover("MCP");assertThat(result.sources()).containsExactly(good);assertThat(result.warnings()).hasSize(1);
    }
    @Test void publicReaderRejectsLocalAndCredentialBearingTargetsBeforeFetching() {
        for(String address:List.of("http://example.com","https://127.0.0.1","https://10.1.2.3","https://[::1]","https://user:pass@example.com","https://example.com:8090","https://100.64.1.1"))
            assertThatThrownBy(()->PublicPageReader.validate(URI.create(address))).isInstanceOf(IllegalArgumentException.class);
    }
    @Test void discoveryUsesProviderCitationsAndFetchedTextRatherThanGeneratedSummary() throws Exception {
        var model=mock(ChatModel.class);var reader=mock(PublicPageReader.class);
        var metadata=ChatGenerationMetadata.builder().metadata(OpenAiResponsesMetadata.HOSTED_TOOL_CALLS,List.of(Map.of("type","web_search_call")))
            .metadata(OpenAiResponsesMetadata.ANNOTATIONS,List.of(Map.of("type","url_citation","url","https://example.com/original"))).build();
        when(model.call(any(Prompt.class))).thenReturn(new ChatResponse(List.of(new Generation(new AssistantMessage("Generated summary is not original evidence"),metadata))));
        var original=new SourceDocument("web-1","Original documentation","https://example.com/original","The exact fetched original page text.");
        when(reader.read("https://example.com/original")).thenReturn(original);
        var packet=new WebSourceDiscovery(model,reader).discover("MCP");
        assertThat(packet.sources()).containsExactly(original);assertThat(packet.sources().getFirst().text()).doesNotContain("Generated summary");
        verify(reader).read("https://example.com/original");
    }
    @Test void absentSearchExecutionCannotClaimWebDiscovery() {
        var model=mock(ChatModel.class);
        when(model.call(any(Prompt.class))).thenReturn(new ChatResponse(List.of(new Generation(new AssistantMessage("I know this from memory")))));
        assertThatThrownBy(()->new WebSourceDiscovery(model,new PublicPageReader()).discover("MCP")).isInstanceOf(IllegalStateException.class).hasMessageContaining("No public web search was executed");
    }
}
