package dev.sachin.speaking;

import java.util.*;
import dev.sachin.speaking.agents.*;
import dev.sachin.speaking.domain.SampleSources;
import dev.sachin.speaking.domain.StudioTypes.*;
import dev.sachin.speaking.support.Json;
import org.junit.jupiter.api.Test;
import org.springframework.ai.agent.test.ScriptedChatModel;
import static org.assertj.core.api.Assertions.*;

class DraftEditsTest {
    private PreviousDraft previous() {return new PreviousDraft("Keep title","Keep abstract",List.of("Keep first","Old second","Keep third"),List.of(new OutlineSection("Keep outline",20,"Keep description")),List.of("Old claim"),new ClaimSnapshot(List.of(new Claim("prior-claim","Old claim",List.of("prior-finding"))),List.of(),List.of()));}
    private ProposalContent generated() {return new ProposalContent("Unwanted title","Unwanted abstract",List.of("Unwanted first","Requested replacement","Unwanted third"),List.of(new OutlineSection("Unwanted outline",20,"Unwanted description")),List.of(new Claim("current-claim","Current claim",List.of("current-finding"))));}
    private ResearchRequest request(DraftEditScope scope) {return new ResearchRequest(SampleSources.brief(),List.of(),0,"Replace the second objective only.",previous(),scope);}
    @Test void writerEnforcesFocusedEditBeforeReviewDespiteUnrequestedModelChanges() {
        var candidate=generated();var model=new ScriptedChatModel().reply(Json.write(candidate));
        var request=request(new DraftEditScope(List.of("/learningObjectives/1")));
        var written=StudioAgents.writer(model).result(new ResearchReport(request,List.of())).output();
        assertThat(written.title()).isEqualTo(previous().title());assertThat(written.abstractText()).isEqualTo(previous().abstractText());
        assertThat(written.outline()).isEqualTo(previous().outline());
        assertThat(written.learningObjectives()).containsExactly("Keep first","Requested replacement","Keep third");
        assertThat(written.claims()).isEqualTo(previous().claimSnapshot().claims());
        assertThat(written.research().request().editScope()).isEqualTo(request.editScope());
        assertThat(model.getPrompts()).hasSize(1);
    }
    @Test void scopeRejectsMetadataUnknownOrOverlappingPathsAndOutOfRangeObjectives() {
        for(var path:List.of("/claims","/research","/learningObjectives/-1","/title/nested"))assertThatThrownBy(()->new DraftEditScope(List.of(path))).isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(()->new DraftEditScope(List.of("/learningObjectives","/learningObjectives/1"))).isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(()->request(new DraftEditScope(List.of("/learningObjectives/3")))).isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(()->new ResearchRequest(SampleSources.brief(),List.of(),0,"",null,new DraftEditScope(List.of("/title")))).isInstanceOf(IllegalArgumentException.class);
        var missing=new ProposalContent("Title","Abstract",List.of("Only first"),generated().outline(),generated().claims());
        assertThatThrownBy(()->DraftEdits.apply(request(new DraftEditScope(List.of("/learningObjectives/1"))),missing)).isInstanceOf(IllegalStateException.class).hasMessageContaining("omitted");
    }
    @Test void unrestrictedLegacyRequestsKeepExistingBehaviorAndScopeRoundTrips() {
        var legacy=Json.read(Json.write(request(null)),ResearchRequest.class);assertThat(legacy.editScope()).isNull();
        assertThat(DraftEdits.apply(legacy,generated())).isEqualTo(generated());
        var focused=request(new DraftEditScope(List.of("/abstractText","/outline")));
        assertThat(Json.read(Json.write(focused),ResearchRequest.class)).isEqualTo(focused);
        var edited=DraftEdits.apply(focused,generated());assertThat(edited.title()).isEqualTo(previous().title());
        assertThat(edited.abstractText()).isEqualTo(generated().abstractText());assertThat(edited.outline()).isEqualTo(generated().outline());
        assertThat(edited.learningObjectives()).isEqualTo(previous().learningObjectives());
    }
}
