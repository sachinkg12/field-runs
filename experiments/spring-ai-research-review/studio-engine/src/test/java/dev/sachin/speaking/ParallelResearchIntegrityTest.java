package dev.sachin.speaking;

import java.util.*;
import dev.sachin.speaking.agents.ParallelResearchFactory;
import dev.sachin.speaking.agents.SourceSelections;
import dev.sachin.speaking.domain.SampleSources;
import dev.sachin.speaking.domain.StudioTypes.*;
import dev.sachin.speaking.support.Json;
import org.junit.jupiter.api.Test;
import org.springframework.ai.agent.SelectionPolicy;
import org.springframework.ai.agent.test.ScriptedChatModel;
import static org.assertj.core.api.Assertions.*;

class ParallelResearchIntegrityTest {
    @Test void branchLocalIdCollisionsPreserveDistinctFindingsAndAssignUniqueMergedIds() {
        var sources=SampleSources.brief().sources();
        var first=new SourceSelections.Selection("First fact",sources.get(0).id(),"passage-1","First qualification");
        var second=new SourceSelections.Selection("Second fact",sources.get(1).id(),"passage-1","Second qualification");
        var model=new ScriptedChatModel().reply(Json.write(new SourceSelections(List.of(first))))
            .reply(Json.write(new SourceSelections(List.of(second))));
        var result=new ParallelResearchFactory(SelectionPolicy.all()).create(model)
            .result(new ResearchRequest(SampleSources.brief(),List.of(),0)).output();
        assertThat(result.findings()).hasSize(2);
        assertThat(result.findings()).extracting(Finding::statement).containsExactlyInAnyOrder("First fact","Second fact");
        assertThat(result.findings()).extracting(Finding::id).doesNotHaveDuplicates();
    }
    @Test void exactDuplicateFindingsCollapseWithoutDiscardingDifferentQualifications() {
        var source=SampleSources.brief().sources().getFirst();
        var first=new SourceSelections.Selection("Fact",source.id(),"passage-1","First qualification");
        var duplicate=new SourceSelections.Selection("Fact",source.id(),"passage-1","First qualification");
        var different=new SourceSelections.Selection("Fact",source.id(),"passage-1","Different qualification");
        var model=new ScriptedChatModel().reply(Json.write(new SourceSelections(List.of(first))))
            .reply(Json.write(new SourceSelections(List.of(duplicate,different))));
        var result=new ParallelResearchFactory(SelectionPolicy.all()).create(model)
            .result(new ResearchRequest(SampleSources.brief(),List.of(),0)).output();
        assertThat(result.findings()).hasSize(2);
        assertThat(result.findings()).extracting(Finding::limitation).containsExactlyInAnyOrder("First qualification","Different qualification");
    }
}
