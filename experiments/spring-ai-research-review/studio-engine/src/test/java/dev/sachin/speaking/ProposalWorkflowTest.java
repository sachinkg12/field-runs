package dev.sachin.speaking;

import java.nio.file.Path;
import java.util.*;
import java.util.concurrent.CopyOnWriteArrayList;
import dev.sachin.speaking.agents.StudioAgents;
import dev.sachin.speaking.domain.SampleSources;
import dev.sachin.speaking.domain.StudioTypes.*;
import dev.sachin.speaking.model.ModelProvider;
import dev.sachin.speaking.validation.*;
import dev.sachin.speaking.workflow.*;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.ai.agent.*;
import org.springframework.ai.agent.checkpoint.*;
import org.springframework.ai.session.*;
import static org.assertj.core.api.Assertions.*;

class ProposalWorkflowTest {
    @Test void recoveryInsideCommentReassessmentKeepsStableThreadsWithoutRepeatingResearch() {
        var failOnce=new java.util.concurrent.atomic.AtomicBoolean(true);
        ModelProvider provider=scenario->{
            var delegate=ModelProvider.demo().forScenario(scenario);
            return new org.springframework.ai.chat.model.ChatModel(){
                public org.springframework.ai.chat.prompt.ChatOptions getOptions(){return delegate.getOptions();}
                public org.springframework.ai.chat.model.ChatResponse call(org.springframework.ai.chat.prompt.Prompt prompt){
                    if(prompt.getInstructions().stream().anyMatch(m->m.getText().startsWith("STUDIO_ROLE:reassess-technical"))&&failOnce.getAndSet(false))throw new IllegalStateException("Controlled reassessment failure");
                    return delegate.call(prompt);
                }
            };
        };
        var scenario=new WorkflowScenario("reassessment-recovery","Recovery","Controlled checkpoint test","local",true,false,ExecutionContextPropagation.ISOLATED);
        var events=new CopyOnWriteArrayList<AgentEvent>();var identity=RunIdentification.random();var request=new ResearchRequest(SampleSources.brief(),List.of(),0);
        java.util.function.Supplier<ProposalWorkflow> create=()->new ProposalWorkflow(provider,Map.of("local",StudioAgents::researcher),ProposalRules.defaults(),new FileCheckpointStore(directory.toFile()),sessions,ReviewerDefinition.defaults(),RevisionPolicy.allFeedback());
        assertThatThrownBy(()->create.get().create(scenario,events::add).result(request,identity)).isInstanceOf(RunException.class);
        var pause=catchThrowableOfType(InteractionRequiredException.class,()->create.get().create(scenario,events::add).result(request,identity));
        var pending=(ProposalPackage)pause.getPayload();
        assertThat(pending.reviewHistory().hasUnresolvedRequired()).isFalse();
        assertThat(pending.reviewHistory().comments()).isNotEmpty().allSatisfy(c->assertThat(c.history()).hasSize(2));
        assertThat(events.stream().filter(e->e instanceof org.springframework.ai.agent.graph.NodeEvent.NodeStartedEvent n&&n.path().isEmpty()&&n.node().equals("research"))).hasSize(2);
        var restored=create.get().create(scenario,e->{}).resumeResult(identity,new ApprovalDecision(true,"Reviewed after recovery")).output();
        assertThat(restored.reviewHistory()).isEqualTo(pending.reviewHistory());
    }
    @TempDir Path directory;
    private final SessionService sessions = DefaultSessionService.builder().sessionRepository(InMemorySessionRepository.builder().build()).build();
    private ProposalWorkflow workflow(List<ProposalRule> rules) {
        return workflow(rules, RevisionPolicy.blockingIssues());
    }
    private ProposalWorkflow workflow(List<ProposalRule> rules, RevisionPolicy policy) {
        return new ProposalWorkflow(ModelProvider.demo(), Map.of("local", StudioAgents::researcher), rules,
            new FileCheckpointStore(directory.toFile()), sessions, ReviewerDefinition.defaults(), policy);
    }
    @Test void revisesUnsupportedClaimAndResumesApprovalAfterRebuildingAgent() {
        var events = new CopyOnWriteArrayList<AgentEvent>();
        var scenario = ScenarioRegistry.defaults().require("review-loop");
        var agent = workflow(ProposalRules.defaults()).create(scenario, events::add);
        var id = RunIdentification.random();
        var request = new ResearchRequest(SampleSources.brief(), List.of(), 0);
        var interruption = catchThrowableOfType(InteractionRequiredException.class, () -> agent.result(request, id));
        assertThat(interruption).isNotNull();
        var pending = (ProposalPackage) interruption.getPayload();
        assertThat(pending.proposal().revision()).isEqualTo(1);
        assertThat(pending.issues()).isEmpty();
        assertThat(pending.proposal().abstractText()).doesNotContain("guarantee");
        assertThat(events).anyMatch(e -> e.getClass().getSimpleName().equals("ToolCallCompletedEvent"));
        var approved = workflow(ProposalRules.defaults()).create(scenario, events::add)
            .resumeResult(id, new ApprovalDecision(true, "Ready to use")).output();
        assertThat(approved.status()).isEqualTo("APPROVED");
        assertThat(approved.proposal()).isEqualTo(pending.proposal());
    }
    @Test void anAddedRuleStopsAfterBoundedRevisionsWithoutChangingWorkflow() {
        var rules = new ArrayList<>(ProposalRules.defaults());
        rules.add(p -> List.of(new ReviewIssue("EXTERNAL_RULE", "proposal", "blocking", "Additional registered rule", "Human review required")));
        var events = new CopyOnWriteArrayList<AgentEvent>();
        var agent = workflow(rules).create(ScenarioRegistry.defaults().require("standard"), events::add);
        var identity = RunIdentification.random();
        var pause = catchThrowableOfType(InteractionRequiredException.class,
            () -> agent.result(new ResearchRequest(SampleSources.brief(), List.of(), 0),identity));
        var result = (ProposalPackage) pause.getPayload();
        assertThat(result.status()).isEqualTo("NEEDS_REVIEW");
        assertThat(result.proposal().revision()).isEqualTo(2);
        assertThat(result.issues()).extracting(ReviewIssue::code).contains("EXTERNAL_RULE");
        assertThat(events.stream().filter(e -> e instanceof StudioProgressEvent p && p.stage().equals("revision"))).hasSize(2);
        assertThatThrownBy(() -> result.decide(new ApprovalDecision(true,"Bypass"))).isInstanceOf(IllegalStateException.class);
        assertThat(agent.resumeResult(identity,new ApprovalDecision(false,"Please resolve the remaining blocker")).output().status()).isEqualTo("RETURNED");
    }
    @Test void mixedCaseBlockingFeedbackCannotBeApproved() {
        var rules = new ArrayList<>(ProposalRules.defaults());
        rules.add(p -> List.of(new ReviewIssue("BLOCKER", "proposal", "BLOCKING", "Must be resolved", "Revise")));
        var agent=workflow(rules).create(ScenarioRegistry.defaults().require("standard"), e -> {});
        var pause=catchThrowableOfType(InteractionRequiredException.class,
            () -> agent.result(new ResearchRequest(SampleSources.brief(), List.of(), 0)));
        var result=(ProposalPackage)pause.getPayload();
        assertThat(result.status()).isEqualTo("NEEDS_REVIEW");
        assertThat(result.proposal().revision()).isEqualTo(2);
        assertThatThrownBy(() -> result.decide(new ApprovalDecision(true,"Bypass"))).isInstanceOf(IllegalStateException.class);
    }
    @Test void sourcePassageAndUnknownCitationAreRejected() {
        var report = new ResearchReport(new ResearchRequest(SampleSources.brief(), List.of(), 0),
            List.of(new Finding("f", "A claim", "spring-agent", "This passage was invented", "")));
        var draft = new TalkProposal(report, "Title", "Short abstract", List.of("Learn"),
            List.of(new OutlineSection("Session", 20, "")), List.of(new Claim("c", "Claim", List.of("missing"))));
        assertThat(ProposalRules.evaluate(draft, ProposalRules.defaults())).extracting(ReviewIssue::code)
            .contains("SOURCE_PASSAGE", "CITATION_REFERENCE");
    }
    private List<ProposalRule> advisoryRules() {
        var rules = new ArrayList<>(ProposalRules.defaults());
        rules.add(p -> List.of(new ReviewIssue("EDITORIAL_SUGGESTION", "proposal", "advisory", "Explain one concrete case", "Add a short example")));
        return rules;
    }
    @Test void advisoryFeedbackDoesNotReviseUnderTheDefaultPolicy() {
        var agent = workflow(advisoryRules()).create(ScenarioRegistry.defaults().require("standard"), e -> {});
        var interruption = catchThrowableOfType(InteractionRequiredException.class,
            () -> agent.result(new ResearchRequest(SampleSources.brief(), List.of(), 0)));
        var candidate = (ProposalPackage) interruption.getPayload();
        assertThat(candidate.proposal().revision()).isZero();
        assertThat(candidate.issues()).extracting(ReviewIssue::severity).containsOnly("advisory");
    }
    @Test void registeredAdvisoryPolicyRevisesButStillStopsAtTheLimit() {
        var events = new CopyOnWriteArrayList<AgentEvent>();
        var agent = workflow(advisoryRules(), RevisionPolicy.allFeedback())
            .create(ScenarioRegistry.defaults().require("standard"), events::add);
        var interruption = catchThrowableOfType(InteractionRequiredException.class,
            () -> agent.result(new ResearchRequest(SampleSources.brief(), List.of(), 0)));
        var candidate = (ProposalPackage) interruption.getPayload();
        assertThat(candidate.proposal().revision()).isEqualTo(2);
        assertThat(candidate.status()).isEqualTo("NEEDS_REVIEW");
        assertThat(candidate.reviewHistory().hasUnresolvedRequired()).isTrue();
        assertThatThrownBy(()->candidate.decide(new ApprovalDecision(true,"Bypass advisory requirement"))).isInstanceOf(IllegalStateException.class);
        assertThat(candidate.issues()).extracting(ReviewIssue::severity).containsOnly("advisory");
        assertThat(events.stream().filter(e -> e instanceof StudioProgressEvent p && p.data() instanceof TalkProposal)).hasSize(3);
    }
    @Test void humanInstructionsRemainSeparateFromModelFeedbackAcrossEveryRevision() {
        var events=new CopyOnWriteArrayList<AgentEvent>();
        var agent=workflow(advisoryRules(),RevisionPolicy.allFeedback()).create(ScenarioRegistry.defaults().require("standard"),events::add);
        var previous=new PreviousDraft("Previous title","Previous abstract",List.of("First","Second"),List.of(new OutlineSection("Session",20,"")),List.of("Previous claim without an obsolete finding ID"));
        var request=new ResearchRequest(SampleSources.brief(),List.of(),0,"PERSISTENT_HUMAN_INSTRUCTION",previous);
        var pause=catchThrowableOfType(InteractionRequiredException.class,() -> agent.result(request));
        var candidate=(ProposalPackage)pause.getPayload();
        assertThat(candidate.proposal().revision()).isEqualTo(2);
        var drafts=events.stream().filter(e -> e instanceof StudioProgressEvent p && p.data() instanceof TalkProposal)
            .map(e -> (TalkProposal)((StudioProgressEvent)e).data()).toList();
        assertThat(drafts).hasSize(3);
        assertThat(drafts).allSatisfy(draft -> {
            assertThat(draft.research().request().requestedChanges()).isEqualTo("PERSISTENT_HUMAN_INSTRUCTION");
            assertThat(ReviewInput.from(draft).requestedChanges()).isEqualTo("PERSISTENT_HUMAN_INSTRUCTION");
            assertThat(draft.research().request().previousDraft()).isEqualTo(previous);
            assertThat(dev.sachin.speaking.support.Json.write(ReviewInput.from(draft))).doesNotContain("Previous title","Previous abstract","previousDraft");
        });
    }
    @Test void focusedEditScopeAndProtectedContentSurviveEveryAutomaticRevision() {
        var events=new CopyOnWriteArrayList<AgentEvent>();
        var agent=workflow(advisoryRules(),RevisionPolicy.allFeedback()).create(ScenarioRegistry.defaults().require("standard"),events::add);
        var previous=new PreviousDraft("Protected title","Protected abstract",List.of("Original objective"),List.of(new OutlineSection("Protected outline",20,"Protected description")),List.of("A graph can include human approval"),new ClaimSnapshot(List.of(new Claim("frozen-claim","A graph can include human approval",List.of("frozen-evidence"))),List.of(new Finding("frozen-evidence","A graph can include human approval","spring-agent",SampleSources.documents().getFirst().text(),"Authored notes")),SampleSources.documents().stream().map(source->new SourceIdentity(source.id(),source.url())).toList()));
        var scope=new DraftEditScope(List.of("/learningObjectives/0"));
        var request=new ResearchRequest(SampleSources.brief(),List.of(),0,"Update the first objective only.",previous,scope);
        var pause=catchThrowableOfType(InteractionRequiredException.class,()->agent.result(request));
        assertThat(((ProposalPackage)pause.getPayload()).proposal().revision()).isEqualTo(2);
        var drafts=events.stream().filter(e->e instanceof StudioProgressEvent p && p.data() instanceof TalkProposal)
            .map(e->(TalkProposal)((StudioProgressEvent)e).data()).toList();
        assertThat(drafts).hasSize(3).allSatisfy(draft->{
            assertThat(draft.research().request().editScope()).isEqualTo(scope);
            assertThat(draft.title()).isEqualTo(previous.title());assertThat(draft.abstractText()).isEqualTo(previous.abstractText());
            assertThat(draft.outline()).isEqualTo(previous.outline());assertThat(draft.learningObjectives()).hasSize(1);
            assertThat(draft.claims()).isEqualTo(previous.claimSnapshot().claims());assertThat(draft.research().request().previousDraft().claimSnapshot()).isEqualTo(previous.claimSnapshot());
        });
    }
    @Test void removedSourceInFocusedEditHandsOffOnceWithFrozenClaimsAndApprovalBlocked() {
        var source=SampleSources.documents().getFirst();
        var claim=new Claim("protected-claim","A graph can include human approval",List.of("protected-finding"));
        var snapshot=new ClaimSnapshot(List.of(claim),List.of(new Finding("protected-finding",claim.text(),source.id(),source.text(),"Authored notes")),List.of(new SourceIdentity(source.id(),source.url())));
        var previous=new PreviousDraft("Protected title","Protected abstract",List.of("First","Second"),List.of(new OutlineSection("Session",20,"")),List.of(claim.text()),snapshot);
        var brief=new Brief("Topic","Java developers",20,250,SampleSources.documents().subList(1,3));
        var request=new ResearchRequest(brief,List.of(),0,"Change objective 2 only",previous,new DraftEditScope(List.of("/learningObjectives/1")));
        var events=new CopyOnWriteArrayList<AgentEvent>();
        var agent=workflow(ProposalRules.defaults(),RevisionPolicy.allFeedback()).create(ScenarioRegistry.defaults().require("standard"),events::add);
        var pause=catchThrowableOfType(InteractionRequiredException.class,()->agent.result(request));
        var pending=(ProposalPackage)pause.getPayload();
        assertThat(pending.proposal().revision()).isZero();assertThat(pending.proposal().claims()).containsExactly(claim);
        assertThat(pending.issues()).anyMatch(i->i.code().equals("CITATION_REFERENCE"));
        assertThat(events.stream().filter(e->e instanceof StudioProgressEvent p&&p.data() instanceof TalkProposal)).hasSize(1);
        assertThatThrownBy(()->pending.decide(new ApprovalDecision(true,"Bypass missing evidence"))).isInstanceOf(IllegalStateException.class);
    }
}
