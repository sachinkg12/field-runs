package dev.sachin.speaking.server.ideas;
import java.net.URI;
import java.util.List;
import dev.sachin.speaking.domain.StudioTypes.Brief;
import dev.sachin.speaking.server.BriefValidation;
import org.junit.jupiter.api.Test;
import static org.assertj.core.api.Assertions.*;

class PublicPageReaderTest {
    @Test void fetchedLongTitleFitsSourceContractWithoutChangingSourceText() {
        String body="MCP connects applications to tools and resources. ".repeat(8);
        var source=PublicPageReader.extract(URI.create("https://example.com/mcp"),"text/html","<html><head><title>"+"Long MCP documentation title ".repeat(25)+"</title></head><body><main>"+body+"</main></body></html>");
        assertThat(source.title()).hasSizeLessThanOrEqualTo(300).endsWith("…");
        assertThat(source.text()).isEqualTo(body.strip());
        assertThatCode(()->BriefValidation.validate(new Brief("MCP","Java developers",20,250,List.of(source)))).doesNotThrowAnyException();
    }
    @Test void titlelessPageGetsUrlLabelAndBlankPageIsRejected() {
        var uri=URI.create("https://example.com/mcp");
        var source=PublicPageReader.extract(uri,"text/html","<main>"+"MCP source material. ".repeat(12)+"</main>");
        assertThat(source.title()).isEqualTo("example.com/mcp");
        assertThatThrownBy(()->PublicPageReader.extract(uri,"text/html","<title>MCP</title><main> </main>")).isInstanceOf(IllegalStateException.class).hasMessageContaining("too little readable text");
    }
}
