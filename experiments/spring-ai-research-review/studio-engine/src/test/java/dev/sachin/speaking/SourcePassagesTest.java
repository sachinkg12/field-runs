package dev.sachin.speaking;

import java.util.*;
import dev.sachin.speaking.agents.*;
import dev.sachin.speaking.domain.SampleSources;
import dev.sachin.speaking.domain.StudioTypes.*;
import dev.sachin.speaking.support.Json;
import dev.sachin.speaking.validation.ProposalRules;
import org.junit.jupiter.api.Test;
import org.springframework.ai.agent.test.ScriptedChatModel;
import static org.assertj.core.api.Assertions.*;

class SourcePassagesTest {
    @Test void researcherRestoresTheExactOriginalParagraphBreaksFromTheFailedRun() {
        var brief=SampleSources.brief();var source=brief.sources().get(1);
        var copied=new Finding("f1","A2A collaboration",source.id(),source.text().replace("\n\n"," "),"");
        var findings=SourcePassages.restoreOriginalText(new ResearchRequest(brief,List.of(),0),List.of(copied));
        assertThat(findings.getFirst().passage()).isEqualTo(source.text());
    }
    @Test void restoredCodeQuotesRetainOriginalIndentationAndPunctuation() {
        var original="if ready:\n    print(\"$5.00 (ready)\")";
        var source=new SourceDocument("code","Code","",original);
        var request=new ResearchRequest(new Brief("Topic","Java developers",20,250,List.of(source)),List.of(),0);
        var finding=new Finding("f1","Example","code","if ready: print(\"$5.00 (ready)\")","");
        assertThat(SourcePassages.restoreOriginalText(request,List.of(finding)).getFirst().passage()).isEqualTo(original);
    }
    @Test void changedWordsOrUnknownSourcesRemainBlocked() {
        var brief=SampleSources.brief();var source=brief.sources().getFirst();
        var request=new ResearchRequest(brief,List.of(),0);
        var changed=new Finding("f1","Unsupported",source.id(),"Spring AI Agent guarantees factual correctness.","");
        var unknown=new Finding("f2","Unknown","missing",source.text(),"");
        var findings=SourcePassages.restoreOriginalText(request,List.of(changed,unknown));
        assertThat(findings).containsExactly(changed,unknown);
        var proposal=new TalkProposal(new ResearchReport(request,findings),"Title","Abstract",List.of("Learn"),
            List.of(new OutlineSection("Part",20,"")),List.of(new Claim("c1","Claim",List.of("f1"))));
        assertThat(ProposalRules.evaluate(proposal,ProposalRules.defaults()).stream().filter(i -> i.code().equals("SOURCE_PASSAGE"))).hasSize(2);
    }
}
