package dev.sachin.speaking;

import dev.sachin.speaking.agents.SourceTools;
import dev.sachin.speaking.agents.SourceSelections;
import dev.sachin.speaking.agents.StudioAgents;
import dev.sachin.speaking.domain.StudioTypes.*;
import org.springframework.ai.agent.test.ScriptedChatModel;
import dev.sachin.speaking.domain.StudioTypes.SourceDocument;
import dev.sachin.speaking.support.Json;
import java.util.*;
import org.junit.jupiter.api.Test;
import org.springframework.ai.support.ToolCallbacks;
import static org.assertj.core.api.Assertions.*;

class SourceToolsTest {
    @Test void modelCallsZeroArgumentToolBoundToAnImmutableOriginalPacket() {
        var original=new SourceDocument("original","Original source","https://example.com","Exact original evidence.");
        var supplied=new ArrayList<>(List.of(original));
        var tool=new SourceTools(supplied);
        supplied.clear();
        var callback=ToolCallbacks.from(tool)[0];
        assertThat(callback.getToolDefinition().inputSchema()).doesNotContain("request","brief","sources");
        assertThat(Json.MAPPER.readTree(callback.call("{}"))).isEqualTo(Json.MAPPER.readTree(Json.write(tool.readSources())));
        assertThat(tool.readSources().getFirst().passages().getFirst().text()).isEqualTo(original.text());
        assertThatThrownBy(()->tool.readSources().clear()).isInstanceOf(UnsupportedOperationException.class);
    }
    @Test void researcherSelectsOriginalCodeWithoutGeneratingOrStitchingItsQuotation() {
        String text="Introductory sentence.\n\nif ready:\n    print(\"$5.00 (ready)\")\n\nA separate qualification.";
        var source=new SourceDocument("code","Original code","",text);
        var selected=new SourceSelections(List.of(new SourceSelections.Selection("The example prints a price when ready.","code","passage-1","An illustrative example.")));
        var model=new ScriptedChatModel().reply(Json.write(selected));
        var request=new ResearchRequest(new Brief("Code","Java developers",20,250,List.of(source)),List.of(),0);
        var report=StudioAgents.researcher(model).result(request).output();
        assertThat(report.request()).isEqualTo(request);
        assertThat(report.findings().getFirst().passage()).isEqualTo(text).contains("if ready:\n    print(\"$5.00 (ready)\")");
        assertThat(text).contains(report.findings().getFirst().passage());
        assertThat(report.findings().getFirst().id()).isEqualTo("finding-1");
    }
    @Test void selectionMustIdentifyAPassageWithinTheSpecifiedCurrentSource() {
        var tools=new SourceTools(List.of(new SourceDocument("a","A","","Only one paragraph."),new SourceDocument("b","B","","First.\n\nSecond.")));
        assertThatThrownBy(()->tools.resolve(new SourceSelections(List.of(new SourceSelections.Selection("Claim","a","passage-2","")))))
            .isInstanceOf(IllegalStateException.class).hasMessageContaining("unknown passage");
        assertThatThrownBy(()->tools.resolve(new SourceSelections(List.of(new SourceSelections.Selection("Claim","old-source","passage-1","")))))
            .isInstanceOf(IllegalStateException.class).hasMessageContaining("unknown source");
    }
    @Test void longPassagesPreserveUnicodeAndEveryExcerptIsAnOriginalContiguousSpan() {
        String text="x".repeat(1999)+"\uD83D\uDE80"+"y".repeat(1600);
        var passages=new SourceTools(List.of(new SourceDocument("a","A","",text))).readSources().getFirst().passages();
        assertThat(String.join("",passages.stream().map(SourceTools.Passage::text).toList())).isEqualTo(text);
        assertThat(passages).allSatisfy(p->{assertThat(text).contains(p.text());assertThat(p.text().length()).isLessThanOrEqualTo(2000);assertThat(Character.isHighSurrogate(p.text().charAt(p.text().length()-1))).isFalse();});
    }
}
