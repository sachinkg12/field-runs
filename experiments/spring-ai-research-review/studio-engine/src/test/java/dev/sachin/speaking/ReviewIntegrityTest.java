package dev.sachin.speaking;

import java.util.*;
import dev.sachin.speaking.agents.StudioAgents;
import dev.sachin.speaking.agents.SourceSelections;
import dev.sachin.speaking.agents.SourceTools;
import dev.sachin.speaking.domain.SampleSources;
import dev.sachin.speaking.domain.StudioTypes.*;
import dev.sachin.speaking.support.Json;
import dev.sachin.speaking.validation.ProposalRules;
import org.junit.jupiter.api.Test;
import org.springframework.ai.agent.test.ScriptedChatModel;
import org.springframework.ai.agent.ExecutionContextPropagation;
import org.springframework.ai.agent.graph.GraphAgent;
import org.springframework.ai.agent.graph.builtins.AgentNodes;
import org.springframework.ai.chat.messages.AssistantMessage;
import org.springframework.ai.graph.Graph;
import static org.assertj.core.api.Assertions.*;

class ReviewIntegrityTest {
    private String assessment(ReviewAssessment value){return Json.write(dev.sachin.speaking.agents.ReviewOutput.from(value));}
    @Test void invalidResearchSelectionRetriesOnceAgainstTheCatalogueAndKeepsOriginalRequest() {
        var request=new ResearchRequest(SampleSources.brief(),List.of(),0);String source=request.brief().sources().getFirst().id();
        var bad=new SourceSelections(List.of(new SourceSelections.Selection("Fact",source,"finding-99","")));
        var good=new SourceSelections(List.of(new SourceSelections.Selection("Fact",source,"passage-1","")));
        var model=new ScriptedChatModel().reply(Json.write(bad)).reply(Json.write(good));
        var report=StudioAgents.researcher(model).result(request).output();assertThat(report.request()).isEqualTo(request);assertThat(report.findings()).hasSize(1);
        assertThat(model.getPrompts()).hasSize(2);assertThat(model.getPrompts().getLast().getSystemMessage().getText()).contains("selection was rejected","exact sourceId/passageId");
        var rejected=new ScriptedChatModel().reply(Json.write(bad)).reply(Json.write(bad));
        assertThatThrownBy(()->StudioAgents.researcher(rejected).result(request)).isInstanceOf(org.springframework.ai.agent.RunException.class).hasRootCauseMessage("Research selected an unknown passage in the specified source");
        assertThat(rejected.getPrompts()).hasSize(2);
    }
    @Test void applicationClaimSnapshotsNeverEnterResearchOrWriterModelContext() {
        var current=proposal(List.of());var snapshot=PreviousDraft.from(current);
        var privateFinding=new Finding("PRIVATE_SNAPSHOT_ID","PRIVATE_SNAPSHOT_STATEMENT",current.research().findings().getFirst().sourceId(),"PRIVATE_SNAPSHOT_QUOTE","PRIVATE_SNAPSHOT_LIMIT");
        var previous=new PreviousDraft(snapshot.title(),snapshot.abstractText(),snapshot.learningObjectives(),snapshot.outline(),snapshot.claims(),new ClaimSnapshot(snapshot.claimSnapshot().claims(),List.of(privateFinding),snapshot.claimSnapshot().sources()));
        var request=new ResearchRequest(current.research().request().brief(),List.of(),0,"Focused change",previous,new DraftEditScope(List.of("/title")));
        var research=new ScriptedChatModel().reply(Json.write(new SourceSelections(List.of())));
        assertThat(StudioAgents.researcher(research).result(request).output().request()).isEqualTo(request);
        var content=new ProposalContent("New title",current.abstractText(),current.learningObjectives(),current.outline(),current.claims());
        var writer=new ScriptedChatModel().reply(Json.write(content));StudioAgents.writer(writer).result(new ResearchReport(request,current.research().findings()));
        for(var model:List.of(research,writer))assertThat(model.getPrompts().getFirst().getUserMessage().getText()).doesNotContain("PRIVATE_SNAPSHOT_ID","PRIVATE_SNAPSHOT_STATEMENT","PRIVATE_SNAPSHOT_QUOTE","PRIVATE_SNAPSHOT_LIMIT");
        assertThat(request.previousDraft().claimSnapshot().findings()).containsExactly(privateFinding);
    }
    @Test void malformedScalarEvidenceRetriesOnlyTheReviewAndNeverBecomesAnEmptyPass() {
        var malformed="{\"summary\":\"Wrong shape\",\"checks\":[],\"issues\":[{\"code\":\"X\",\"claimId\":\"proposal\",\"severity\":\"blocking\",\"message\":\"Wrong\",\"suggestedChange\":\"Fix\",\"evidence\":{\"path\":\"/learningObjectives\",\"observedText\":[\"An array\"],\"expectedText\":null}}]}";
        var model=new ScriptedChatModel().reply(malformed).reply(assessment(new ReviewAssessment("Current content reviewed",checks(),List.of())));
        assertThat(StudioAgents.reviewer(model,"audience","Review").result(proposal(List.of())).output().issues()).isEmpty();
        assertThat(model.getPrompts()).hasSize(2);
        assertThat(String.join("\n",model.getPrompts().getLast().getInstructions().stream().map(m->m.getText()).toList())).contains("previous response could not be parsed","validationFeedback");
    }
    private List<ReviewCheck> checks() {return List.of(new ReviewCheck("Support","supported","The current claim is qualified.",List.of("c1"),List.of("spring-agent")),new ReviewCheck("Limits","not_assessed","External accuracy was not evaluated.",List.of(),List.of()));}
    @Test void freshIssueOnlyResponseCannotMasqueradeAsDetailedReview() {
        var model=new ScriptedChatModel().reply("{\"issues\":[]}").reply("{\"issues\":[]}");
        assertThatThrownBy(()->StudioAgents.reviewer(model,"technical","Review current claims").result(proposal(List.of())))
            .isInstanceOf(org.springframework.ai.agent.RunException.class).hasRootCauseMessage("Reviewer returned an incomplete assessment: a summary and at least two checks are required");
    }
    @Test void freshReviewCannotInventAnEvidenceReference() {
        var checks=new ArrayList<>(checks());checks.set(0,new ReviewCheck("Support","supported","A claimed original source",List.of("c1"),List.of("invented-source")));
        var invalid=assessment(new ReviewAssessment("A detailed review",checks,List.of()));
        var model=new ScriptedChatModel().reply(invalid).reply(invalid);
        assertThatThrownBy(()->StudioAgents.reviewer(model,"technical","Review").result(proposal(List.of())))
            .isInstanceOf(org.springframework.ai.agent.RunException.class).hasRootCauseMessage("Reviewer referenced a claim or source outside the current proposal");
    }
    @Test void contradictoryExactValueReviewIsRepairedWithoutRestartingResearch() {
        var current=proposal(List.of());String actual=current.learningObjectives().getFirst();
        var falseIssue=new ReviewIssue("ARBITRARY_CODE","proposal","blocking","OLD_FALSE_CONCLUSION","Replace the objective",new ReviewEvidence("/learningObjectives/0",actual,actual));
        var invalid=new ReviewAssessment("Incorrect mismatch",checks(),List.of(falseIssue));
        var valid=new ReviewAssessment("The objective already matches the requirement.",checks(),List.of());
        var model=new ScriptedChatModel().reply(assessment(invalid)).reply(assessment(valid));
        var events=new java.util.concurrent.CopyOnWriteArrayList<org.springframework.ai.agent.AgentEvent>();
        var agent=GraphAgent.builder(Graph.sequence(AgentNodes.subAgent("review",StudioAgents.reviewer(model,"audience","Check current content"))).build())
            .enable(new dev.sachin.speaking.workflow.StudioFeature(events::add)).build();
        assertThat(agent.result(current).output().issues()).isEmpty();assertThat(model.getPrompts()).hasSize(2);
        String repair=String.join("\n",model.getPrompts().getLast().getInstructions().stream().map(m->m.getText()).toList());
        assertThat(repair).contains("already exactly matches","validationFeedback",actual).doesNotContain("OLD_FALSE_CONCLUSION");
        assertThat(events.stream().filter(e->e instanceof dev.sachin.speaking.workflow.StudioProgressEvent p&&p.stage().equals("review-validation"))).hasSize(1);
    }
    @Test void researcherAssignsUniqueReferenceIdsBeforeAnyWriterUsesFindings() {
        var request=new ResearchRequest(SampleSources.brief(),List.of(),0);var source=request.brief().sources().getFirst();
        var findings=new SourceSelections(List.of(new SourceSelections.Selection("First statement",source.id(),"passage-1",""),new SourceSelections.Selection("Second statement",source.id(),"passage-1","")));
        var model=new ScriptedChatModel().reply(Json.write(findings));
        var result=StudioAgents.researcher(model).result(request).output();
        assertThat(result.request()).isEqualTo(request);assertThat(result.findings()).extracting(Finding::id).containsExactly("finding-1","finding-2");
        assertThat(result.findings()).extracting(Finding::statement).containsExactly("First statement","Second statement");
        var original=new SourceTools(request.brief().sources()).readSources().getFirst().passages().getFirst().text();
        assertThat(result.findings()).allSatisfy(f->assertThat(f.passage()).isEqualTo(original));
    }
    private TalkProposal proposal(List<ReviewIssue> priorIssues) {
        var brief=SampleSources.brief(); var source=brief.sources().getFirst();
        var report=new ResearchReport(new ResearchRequest(brief,priorIssues,1),
            List.of(new Finding("f1","Current qualified claim",source.id(),source.text(),"Demonstration notes")));
        return new TalkProposal(report,"Current title","Current qualified abstract",List.of("Learn current behavior"),
            List.of(new OutlineSection("Current scope",20,"A concrete example")),List.of(new Claim("c1","Current qualified claim",List.of("f1"))));
    }
    @Test void reviewerReceivesCurrentContentAndOriginalSourcesWithoutPriorConclusions() {
        var prior=new ReviewIssue("OLD","c1","advisory","REMOVED_WORDING_MARKER","Rewrite obsolete statement");
        var base=proposal(List.of(prior));
        var old=new PreviousDraft("OLD_DRAFT_TITLE","OLD_DRAFT_ABSTRACT",List.of("OLD_OBJECTIVE"),base.outline(),List.of("OLD_CLAIM"));
        var request=new ResearchRequest(base.research().request().brief(),List.of(prior),1,"Use CURRENT_REQUESTED_TEXT",old);
        var current=new TalkProposal(new ResearchReport(request,base.research().findings()),base.title(),base.abstractText(),base.learningObjectives(),base.outline(),base.claims());
        var model=new ScriptedChatModel().reply(assessment(new ReviewAssessment("Current content matches the supplied evidence.",checks(),List.of())));
        var report=StudioAgents.reviewer(model,"technical","Check current claims against sources").result(current).output();
        assertThat(report.proposal()).isEqualTo(current);
        assertThat(model.getPrompts()).hasSize(1);
        var messages=model.getPrompts().getFirst().getInstructions().stream().map(message -> message.getText()).toList();
        assertThat(String.join("\n",messages)).contains("Current qualified claim",Json.write(current.research().request().brief().sources().getFirst().text()))
            .contains("CURRENT_REQUESTED_TEXT","empty issues array","Successful checks never belong in issues")
            .doesNotContain("REMOVED_WORDING_MARKER","Rewrite obsolete statement","\"feedback\"","previousDraft","OLD_OBJECTIVE","OLD_DRAFT_TITLE","OLD_DRAFT_ABSTRACT","OLD_CLAIM");
    }
    @Test void freshModelReviewStaysIsolatedEvenWhenOuterScenarioForksParentHistory() {
        var model=new ScriptedChatModel().reply(assessment(new ReviewAssessment("Current only",checks(),List.of())));
        var seed=AgentNodes.contributeMessage("prior",TalkProposal.class,p->new AssistantMessage("STALE_REVIEW_VERDICT_MARKER"));
        var agent=GraphAgent.builder(Graph.sequence(seed).then(AgentNodes.subAgent("review",StudioAgents.reviewer(model,"audience","Review current content"),ExecutionContextPropagation.FORKED)).build()).build();
        agent.result(proposal(List.of()));
        assertThat(String.join("\n",model.getPrompts().getFirst().getInstructions().stream().map(m->m.getText()).toList())).doesNotContain("STALE_REVIEW_VERDICT_MARKER");
    }
    @Test void reviewerPreservesActualExplanationWithoutTurningPassedChecksIntoIssues() {
        var assessment=new ReviewAssessment("The current claim is qualified by the supplied source.",List.of(
            new ReviewCheck("Claim support","supported","c1 uses the original source and avoids an execution guarantee.",List.of("c1"),List.of("spring-agent")),new ReviewCheck("Limits","not_assessed","No external factual accuracy evaluation was performed.",List.of(),List.of())),List.of());
        var model=new ScriptedChatModel().reply(assessment(assessment));
        var report=StudioAgents.reviewer(model,"technical","Check claims").result(proposal(List.of())).output();
        assertThat(report.summary()).isEqualTo(assessment.summary());assertThat(report.checks()).isEqualTo(assessment.checks());assertThat(report.issues()).isEmpty();
        var old=Json.read("{\"proposal\":"+Json.write(proposal(List.of()))+",\"reviewer\":\"technical\",\"issues\":[]}",ReviewReport.class);
        assertThat(old.summary()).isEmpty();assertThat(old.checks()).isEmpty();
    }
    @Test void writerUsesOnlyCurrentEvidenceAndExplicitFeedbackRatherThanOldConversation() {
        var original=proposal(List.of(new ReviewIssue("CURRENT","c1","advisory","CURRENT_FEEDBACK_MARKER","Use current evidence")));
        var old=new PreviousDraft("PREVIOUS_TITLE_CONTEXT","Previous editable abstract",List.of("Old objective"),original.outline(),List.of("Prior claim"));
        var request=original.research().request();
        var current=new ResearchReport(new ResearchRequest(request.brief(),request.feedback(),request.revision(),"TARGETED_EDIT_INSTRUCTION",old),original.research().findings());
        var content=new ProposalContent(original.title(),original.abstractText(),original.learningObjectives(),original.outline(),original.claims());
        var model=new ScriptedChatModel().reply(Json.write(content));
        var seed=AgentNodes.contributeMessage("old-draft",ResearchReport.class,r -> new AssistantMessage("OBSOLETE_WRITER_CONTEXT_MARKER old-finding-id"));
        var agent=GraphAgent.builder(Graph.sequence(seed).then(AgentNodes.subAgent("writer",StudioAgents.writer(model),ExecutionContextPropagation.DELEGATED)).build()).build();
        assertThat(agent.result(current).output().research()).isEqualTo(current);
        var prompt=String.join("\n",model.getPrompts().getFirst().getInstructions().stream().map(message -> message.getText()).toList());
        assertThat(prompt).contains("CURRENT_FEEDBACK_MARKER","Current qualified claim","PREVIOUS_TITLE_CONTEXT","TARGETED_EDIT_INSTRUCTION").doesNotContain("OBSOLETE_WRITER_CONTEXT_MARKER","old-finding-id");
    }
    @Test void modelSeverityIsNormalizedAndUnknownValuesAreRejected() {
        for (var severity:List.of("blocking","Blocking"," BLOCKING ")) {
            var issue=Json.read("{\"code\":\"X\",\"claimId\":\"c1\",\"severity\":\""+severity+"\",\"message\":\"Fix\",\"suggestedChange\":\"Revise\"}",ReviewIssue.class);
            assertThat(issue.blocksApproval()).isTrue();
            assertThat(new ReviewBundle(proposal(List.of()),List.of(),List.of(issue)).hasBlockingIssues()).isTrue();
            assertThat(Json.write(issue)).doesNotContain("blocksApproval");
        }
        assertThatThrownBy(() -> new ReviewIssue("X","c1","critical","Fix","Revise")).isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> new ReviewIssue("X","c1",null,"Fix","Revise")).isInstanceOf(IllegalArgumentException.class);
        assertThat(new ReviewIssue("X","c1"," ADVISORY ","Note","Consider").blocksApproval()).isFalse();
    }
    @Test void invalidSeverityInAModelResponseFailsTheReviewRatherThanBecomingAdvisory() {
        var model=new ScriptedChatModel().reply("{\"issues\":[{\"code\":\"X\",\"claimId\":\"c1\",\"severity\":\"critical\",\"message\":\"Fix\",\"suggestedChange\":\"Revise\"}]}");
        assertThatThrownBy(() -> StudioAgents.reviewer(model,"technical","Check current claims").result(proposal(List.of())))
            .isInstanceOf(org.springframework.ai.agent.RunException.class);
    }
    @Test void duplicateOrBlankClaimAndFindingIdsCannotPassValidation() {
        var p=proposal(List.of()); var finding=p.research().findings().getFirst();
        var duplicateResearch=new ResearchReport(p.research().request(),List.of(finding,finding));
        var broken=new TalkProposal(duplicateResearch,p.title(),p.abstractText(),p.learningObjectives(),p.outline(),
            List.of(p.claims().getFirst(),p.claims().getFirst(),new Claim(" ","Blank ID",List.of("f1"))));
        assertThat(ProposalRules.evaluate(broken,ProposalRules.defaults())).extracting(ReviewIssue::code).contains("CLAIM_ID","FINDING_ID");
    }
    @Test void nonpositiveOrOverflowingSectionTimesCannotSatisfyTotalDuration() {
        var p=proposal(List.of());
        for (var outline:List.of(
            List.of(new OutlineSection("A",-5,""),new OutlineSection("B",25,"")),
            List.of(new OutlineSection("A",0,""),new OutlineSection("B",20,"")))) {
            var broken=new TalkProposal(p.research(),p.title(),p.abstractText(),p.learningObjectives(),outline,p.claims());
            assertThat(ProposalRules.evaluate(broken,ProposalRules.defaults())).extracting(ReviewIssue::code).contains("OUTLINE_SECTION_DURATION");
        }
        var overflow=new TalkProposal(p.research(),p.title(),p.abstractText(),p.learningObjectives(),
            List.of(new OutlineSection("A",Integer.MAX_VALUE,""),new OutlineSection("B",Integer.MAX_VALUE,""),new OutlineSection("C",22,"")),p.claims());
        assertThat(ProposalRules.evaluate(overflow,ProposalRules.defaults())).extracting(ReviewIssue::code).contains("OUTLINE_DURATION");
    }
}
