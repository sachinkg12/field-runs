package dev.sachin.speaking.server;

import java.nio.file.*;
import java.util.*;
import dev.sachin.speaking.ideas.IdeaTypes.*;
import dev.sachin.speaking.ideas.SourceDiscovery;
import dev.sachin.speaking.server.ideas.*;
import dev.sachin.speaking.model.ModelProvider;
import dev.sachin.speaking.workflow.ScenarioRegistry;
import dev.sachin.speaking.support.Json;
import dev.sachin.speaking.domain.SampleSources;
import dev.sachin.speaking.domain.StudioTypes.*;
import org.junit.jupiter.api.Test;
import org.springframework.ai.session.SessionService;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import static org.assertj.core.api.Assertions.*;

@SpringBootTest(webEnvironment=SpringBootTest.WebEnvironment.NONE, properties="studio.mode=demo")
class RunLifecycleTest {
    @Test void olderStartPayloadDefaultsHumanReplacementToFalse() {
        var parsed=Json.read("{\"brief\":"+Json.write(SampleSources.brief())+",\"scenarioId\":\"standard\"}",StudioController.StartRequest.class);
        assertThat(parsed.replaceHumanRequests()).isFalse();
    }
    static final Path data=temporaryDirectory();
    static Path temporaryDirectory() { try{return Files.createTempDirectory("studio-lifecycle-");}catch(Exception e){throw new IllegalStateException(e);} }
    @DynamicPropertySource static void properties(DynamicPropertyRegistry p) {
        p.add("studio.data-directory",data::toString);
        p.add("spring.datasource.url",() -> "jdbc:h2:mem:lifecycle;DB_CLOSE_DELAY=-1");
    }
    @Autowired RunService runs;
    @Autowired RunStore store;
    @Autowired SessionService sessions;
    @Autowired StudioController controller;
    @Autowired IdeaService ideaService;
    @Autowired IdeaStore ideaStore;
    @Test void refinementPreservesHistoryAndRequiresApprovalOfTheLatestIdea() throws Exception {
        int before=store.all().size();
        var parent=ideaService.suggest(new IdeaRequest("MCP","Java developers",SampleSources.documents()));
        var child=ideaService.refine(parent.id(),new RefineIdea(parent.ideas().getFirst().id(),"Focus on permission boundaries."));
        assertThat(child.refinement().parentSetId()).isEqualTo(parent.id());assertThat(child.rootId()).isEqualTo(parent.id());
        assertThat(child.sources()).isEqualTo(parent.sources());assertThat(store.all()).hasSize(before);
        assertThat(ideaService.get(parent.id()).supersededBy()).isEqualTo(child.id());
        assertThatThrownBy(()->ideaService.approve(parent.id(),parent.ideas().getFirst().id(),20,250,"standard")).isInstanceOf(IllegalStateException.class).hasMessageContaining("refined");
        var latest=ideaService.refine(child.id(),new RefineIdea(child.ideas().getFirst().id(),"Keep beginner prerequisites."));
        assertThat(latest.instructions()).containsExactly("Focus on permission boundaries.","Keep beginner prerequisites.");
        var run=ideaService.approve(latest.id(),latest.ideas().getFirst().id(),20,250,"standard");
        assertThat(run.sessionId()).isEqualTo(parent.id());assertThat(run.request().requestedChanges()).contains("Focus on permission boundaries.","Keep beginner prerequisites.");
        assertThat(ideaService.approve(latest.id(),latest.ideas().getFirst().id(),20,250,"standard").id()).isEqualTo(run.id());
        assertThatThrownBy(()->ideaService.approve(latest.id(),latest.ideas().getFirst().id(),25,250,"standard")).isInstanceOf(IllegalStateException.class).hasMessageContaining("different settings");
        assertThatThrownBy(()->ideaService.refine(latest.id(),new RefineIdea(latest.ideas().getFirst().id(),"Again"))).isInstanceOf(IllegalStateException.class);
        var waiting=await(run.id(),"AWAITING_APPROVAL");runs.respond(run.id(),new ApprovalDecision(false,"End refinement fixture"),waiting.pendingApproval().proposal().revision());await(run.id(),"RETURNED");
    }
    @Test void webRefinementSearchesAgainAndFailedResearchLeavesTheParentUsable() throws Exception {
        var calls=new java.util.concurrent.atomic.AtomicInteger();var queries=new ArrayList<String>();
        SourceDiscovery discovery=query->{queries.add(query);int n=calls.incrementAndGet();if(n==3)throw new IllegalStateException("Controlled search failure");return new SourcePacket(List.of(new SourceDocument("web-"+n,"Original page "+n,"https://example.com/"+n,"Original MCP documentation excerpt "+n)),List.of());};
        var local=new IdeaService(discovery,ModelProvider.demo(),ideaStore,runs,store,ScenarioRegistry.defaults());
        var parent=local.suggest(new IdeaRequest("MCP","Java developers",List.of()));
        var child=local.refine(parent.id(),new RefineIdea(parent.ideas().getFirst().id(),"Investigate authorization."));
        assertThat(queries).hasSize(2);assertThat(queries.getLast()).contains(parent.ideas().getFirst().title(),"Investigate authorization.");
        assertThat(child.sources()).extracting(SourceDocument::id).containsExactly("web-2");assertThat(child.ideas().getFirst().sourceIds()).containsExactly("web-2");
        assertThatThrownBy(()->local.refine(child.id(),new RefineIdea(child.ideas().getFirst().id(),"More detail"))).hasMessage("Controlled search failure");
        assertThat(local.get(child.id()).supersededBy()).isEmpty();assertThat(local.get(child.id()).runId()).isEmpty();
    }
    @Test void exactApprovalReservationRecoversButRejectsAnotherVersionWithIdenticalContent() throws Exception {
        var parent=ideaService.suggest(new IdeaRequest("MCP recovery","Java developers",SampleSources.documents()));
        var selected=parent.ideas().getFirst();
        var reservation=new IdeaApproval(parent.id(),parent.id(),selected.id(),20,250,"standard");
        ideaStore.reserve(reservation);
        assertThatThrownBy(()->ideaService.refine(parent.id(),new RefineIdea(selected.id(),"Refine"))).isInstanceOf(IllegalStateException.class).hasMessageContaining("approval already began");
        var run=ideaService.approve(parent.id(),selected.id(),20,250,"standard");await(run.id(),"AWAITING_APPROVAL");
        // Reproduce a saved-run response lost before the idea set's runId was persisted.
        ideaStore.save(parent);assertThat(ideaService.approve(parent.id(),selected.id(),20,250,"standard").id()).isEqualTo(run.id());
        var clone=new IdeaSet(UUID.randomUUID().toString(),parent.direction(),parent.audience(),parent.sourceMode(),parent.createdAt(),parent.sources(),parent.ideas(),parent.warnings(),"","",new Refinement(parent.id(),parent.id(),selected.id(),selected.title(),List.of()),"");ideaStore.save(clone);
        assertThatThrownBy(()->ideaService.approve(clone.id(),selected.id(),20,250,"standard")).isInstanceOf(IllegalStateException.class).hasMessageContaining("Another idea version");
        runs.respond(run.id(),new ApprovalDecision(false,"End reservation fixture"),0);await(run.id(),"RETURNED");
    }
    @Test void oversizedRefinedInstructionsFailBeforeSupersedingOrStartingAnything() {
        var valid=new TalkIdea("one","MCP","A small example","A relevant direction",List.of("spring-agent"),"");
        var invalid=new TalkIdea("one","MCP","Long angle. ".repeat(500),"A relevant direction",List.of("spring-agent"),"");
        var model=org.mockito.Mockito.mock(org.springframework.ai.chat.model.ChatModel.class);
        org.mockito.Mockito.when(model.getOptions()).thenReturn(org.springframework.ai.chat.prompt.ChatOptions.builder().build());
        var validJson=Json.write(new IdeaSuggestions(List.of(valid)));
        var invalidJson=Json.write(new IdeaSuggestions(List.of(invalid)));
        var validResponse=new org.springframework.ai.chat.model.ChatResponse(List.of(new org.springframework.ai.chat.model.Generation(new org.springframework.ai.chat.messages.AssistantMessage(validJson))));
        var invalidResponse=new org.springframework.ai.chat.model.ChatResponse(List.of(new org.springframework.ai.chat.model.Generation(new org.springframework.ai.chat.messages.AssistantMessage(invalidJson))));
        org.mockito.Mockito.when(model.call(org.mockito.ArgumentMatchers.any(org.springframework.ai.chat.prompt.Prompt.class))).thenReturn(validResponse,invalidResponse);
        var local=new IdeaService(q->{throw new AssertionError("Supplied documents must not search the web");},scenario->model,ideaStore,runs,store,ScenarioRegistry.defaults());
        int before=store.all().size();var parent=local.suggest(new IdeaRequest("MCP","Java developers",SampleSources.documents()));
        assertThatThrownBy(()->local.refine(parent.id(),new RefineIdea("one","Narrow the focus")))
            .isInstanceOf(IllegalStateException.class).hasMessageContaining("4000-character proposal limit");
        assertThat(local.get(parent.id()).supersededBy()).isEmpty();assertThat(store.all()).hasSize(before);
    }
    @Test void unreadableWebRefreshIsExplicitAboutReusingExistingEvidence() {
        var count=new java.util.concurrent.atomic.AtomicInteger();
        SourceDiscovery discovery=query->{if(count.incrementAndGet()>1)throw new dev.sachin.speaking.ideas.NoReadableSources("No readable pages");return new SourcePacket(SampleSources.documents(),List.of());};
        var local=new IdeaService(discovery,ModelProvider.demo(),ideaStore,runs,store,ScenarioRegistry.defaults());
        var parent=local.suggest(new IdeaRequest("MCP","Java developers",List.of()));
        int before=store.all().size();var child=local.refine(parent.id(),new RefineIdea(parent.ideas().getFirst().id(),"Narrow the introduction"));
        assertThat(child.sources()).isEqualTo(parent.sources());assertThat(child.refinement().sourcesReused()).isTrue();assertThat(child.warnings()).anyMatch(w->w.contains("no new evidence"));
        assertThat(child.runId()).isEmpty();assertThat(store.all()).hasSize(before);
    }
    @Test void ideasUseSuppliedDocumentsWaitForApprovalAndStartOnlyOneWorkflow() throws Exception {
        int before=store.all().size();
        var set=ideaService.suggest(new IdeaRequest("Spring AI recovery", "Java developers",SampleSources.documents()));
        assertThat(store.all()).hasSize(before);assertThat(set.sourceMode()).isEqualTo("supplied");assertThat(set.ideas()).hasSize(2);
        assertThat(set.sources()).isEqualTo(SampleSources.documents());assertThat(set.runId()).isEmpty();
        var restored=new IdeaStore(data.toString()).require(set.id());assertThat(restored).isEqualTo(set);
        var selected=set.ideas().getFirst();var run=ideaService.approve(set.id(),selected.id(),20,250,"standard");
        assertThat(run.request().brief().topic()).isEqualTo(selected.title());assertThat(run.request().brief().sources()).isEqualTo(set.sources());
        assertThat(run.request().requestedChanges()).contains("Spring AI recovery",selected.angle());
        assertThat(ideaService.approve(set.id(),selected.id(),20,250,"standard").id()).isEqualTo(run.id());
        assertThat(store.all()).hasSize(before+1);
        assertThatThrownBy(()->ideaService.approve(set.id(),set.ideas().getLast().id(),20,250,"standard")).isInstanceOf(IllegalStateException.class);
        var waiting=await(run.id(),"AWAITING_APPROVAL");
        assertThat(waiting.pendingApproval().reviews()).allSatisfy(review->{assertThat(review.summary()).isNotBlank();assertThat(review.checks()).hasSizeGreaterThanOrEqualTo(2);});
        runs.respond(run.id(),new ApprovalDecision(false,"End fixture check"),0);await(run.id(),"RETURNED");
    }
    @Test void missingDocumentsDoNotPretendThatDemoPerformedWebSearch() {
        int before=store.all().size();
        assertThatThrownBy(()->ideaService.suggest(new IdeaRequest("MCP","Java developers",List.of())))
            .isInstanceOf(IllegalStateException.class).hasMessageContaining("Public web search needs live mode");
        assertThat(store.all()).hasSize(before);
    }
    @Test void approvalIsSingleUseAndChecksTheCurrentRevision() throws Exception {
        var run=runs.start(SampleSources.brief(),"standard",null);
        var waiting=await(run.id(),"AWAITING_APPROVAL");
        assertThatThrownBy(() -> runs.respond(run.id(),new ApprovalDecision(true,""),99)).isInstanceOf(IllegalStateException.class);
        runs.respond(run.id(),new ApprovalDecision(true,"Human reviewed sources"),waiting.pendingApproval().proposal().revision());
        var approved=await(run.id(),"APPROVED");
        assertThatThrownBy(() -> runs.respond(run.id(),new ApprovalDecision(true,"duplicate"),0)).isInstanceOf(IllegalStateException.class);
        assertThat(sessions.getActiveMessages(run.sessionId())).isNotEmpty();
        var reloaded=new RunStore(data.toString());
        assertThat(reloaded.require(run.id()).result()).isEqualTo(approved.result());
        assertThat(reloaded.require(run.id()).inputTokens()).isNull();
    }
    @Test void concurrentWorkInOneSessionIsRejected() throws Exception {
        var session=UUID.randomUUID().toString(); var run=runs.start(SampleSources.brief(),"standard",session);
        assertThatThrownBy(() -> runs.start(SampleSources.brief(),"standard",session)).isInstanceOf(IllegalStateException.class);
        var waiting=await(run.id(),"AWAITING_APPROVAL");
        runs.respond(run.id(),new ApprovalDecision(false,"Please narrow the scope"),waiting.pendingApproval().proposal().revision());
        assertThat(await(run.id(),"RETURNED").result().approvalComment()).contains("narrow the scope");
        var continuation=runs.start(SampleSources.brief(),"standard",session);
        assertThat(continuation.request().requestedChanges()).isEqualTo("Please narrow the scope");
        var next=await(continuation.id(),"AWAITING_APPROVAL");
        runs.respond(next.id(),new ApprovalDecision(false,"Finished continuation check"),next.pendingApproval().proposal().revision());
        await(next.id(),"RETURNED");
    }
    @Test void invalidSourcesAreRejectedBeforeStartingAnAgent() {
        var b=SampleSources.brief();
        var bad=new Brief(b.topic(),b.audience(),20,250,List.of(new SourceDocument("duplicate","One","","text"),new SourceDocument("duplicate","Two","","text")));
        assertThatThrownBy(() -> controller.start(new StudioController.StartRequest(bad,"standard",null))).isInstanceOf(IllegalArgumentException.class);
    }
    @Test void unresolvedIssuesReachHumanReviewButCannotBeApproved() throws Exception {
        var localStore=new RunStore(data.resolve("unresolved").toString());
        var rules=new ArrayList<>(dev.sachin.speaking.validation.ProposalRules.defaults());
        rules.add(proposal -> List.of(new ReviewIssue("UNRESOLVED","proposal","blocking","More evidence is needed","Supply the missing evidence")));
        var workflow=new dev.sachin.speaking.workflow.ProposalWorkflow(ModelProvider.demo(),
            Map.of("local",dev.sachin.speaking.agents.StudioAgents::researcher),rules,
            new org.springframework.ai.agent.checkpoint.FileCheckpointStore(data.resolve("blocked-checkpoints").toFile()),sessions);
        var localRuns=new RunService(workflow,ScenarioRegistry.defaults(),localStore,"demo");
        try {
            var run=localRuns.start(SampleSources.brief(),"standard",null);
            var waiting=await(localStore,run.id(),"AWAITING_APPROVAL");
            assertThat(waiting.drafts()).hasSize(3);
            assertThat(waiting.pendingApproval().status()).isEqualTo("NEEDS_REVIEW");
            assertThat(waiting.events().stream().filter(e -> e.type().equals("RunInterruptedEvent")).toList()).extracting(RunRecord.RecordedEvent::message).contains("Waiting for your review; issues or required comments remain unresolved");
            assertThatThrownBy(() -> localRuns.respond(run.id(),new ApprovalDecision(true,"Bypass"),2)).isInstanceOf(IllegalStateException.class);
            assertThat(localStore.require(run.id()).status()).isEqualTo("AWAITING_APPROVAL");
            localRuns.respond(run.id(),new ApprovalDecision(false,"Please add the missing evidence"),2);
            assertThat(await(localStore,run.id(),"RETURNED").result().approvalComment()).contains("missing evidence");
        } finally {localRuns.stop();}
    }
    @Test void explicitHumanChangesAreCurrentInputAndOversizedChangesAreRejected() throws Exception {
        var created=controller.start(new StudioController.StartRequest(SampleSources.brief(),"standard",null,"CURRENT_HUMAN_CHANGE_MARKER")).getBody();
        assertThat(created.request().requestedChanges()).isEqualTo("CURRENT_HUMAN_CHANGE_MARKER");
        assertThatThrownBy(() -> controller.start(new StudioController.StartRequest(SampleSources.brief(),"standard",null,"x".repeat(4001)))).isInstanceOf(IllegalArgumentException.class);
        var waiting=await(created.id(),"AWAITING_APPROVAL");
        runs.respond(created.id(),new ApprovalDecision(false,"Finished explicit-feedback check"),waiting.pendingApproval().proposal().revision());
        await(created.id(),"RETURNED");
    }
    @Test void continuationKeepsSelectedContentAndHumanRequirementsButNotApprovalComments() throws Exception {
        var first=runs.start(SampleSources.brief(),"standard",null,"REQUIREMENT_A");
        var firstReview=await(first.id(),"AWAITING_APPROVAL");
        runs.respond(first.id(),new ApprovalDecision(false,"REQUIREMENT_B"),firstReview.pendingApproval().proposal().revision());
        await(first.id(),"RETURNED");
        var scope=new DraftEditScope(List.of("/learningObjectives/1"));
        var second=controller.start(new StudioController.StartRequest(SampleSources.brief(),"standard",first.sessionId(),null,first.id(),scope)).getBody();
        assertThat(second.request().editScope()).isEqualTo(scope);
        assertThat(new RunStore(data.toString()).require(second.id()).request().editScope()).isEqualTo(scope);
        assertThat(second.request().requestedChanges()).isEqualTo("REQUIREMENT_A\n\nREQUIREMENT_B");
        assertThat(second.request().previousDraft()).isEqualTo(PreviousDraft.from(firstReview.pendingApproval().proposal()));
        assertThat(second.request().previousDraft().claimSnapshot().claims()).isEqualTo(firstReview.pendingApproval().proposal().claims());
        assertThat(second.request().previousDraft().claimSnapshot().findings()).isNotEmpty();
        assertThat(Json.write(second.request().previousDraft())).doesNotContain("feedback");
        var secondReview=await(second.id(),"AWAITING_APPROVAL");
        assertThat(secondReview.pendingApproval().reviewHistory().hasUnresolvedRequired()).isTrue();
        assertThatThrownBy(()->runs.respond(second.id(),new ApprovalDecision(true,"Bypass unconfirmed requirements"),secondReview.pendingApproval().proposal().revision())).isInstanceOf(IllegalStateException.class);
        runs.respond(second.id(),new ApprovalDecision(false,"Finished continuation fixture"),secondReview.pendingApproval().proposal().revision());
        await(second.id(),"RETURNED");
        assertThatThrownBy(() -> runs.start(SampleSources.brief(),"standard","different-session",null,first.id())).isInstanceOf(IllegalArgumentException.class);
    }
    @Test void approvalCommentsDoNotBecomeContinuationRequirements() throws Exception {
        var first=runs.start(SampleSources.brief(),"standard",null,"REQUIREMENT_A");
        var review=await(first.id(),"AWAITING_APPROVAL");
        runs.respond(first.id(),new ApprovalDecision(true,"APPROVAL_COMMENT_C"),review.pendingApproval().proposal().revision());
        await(first.id(),"APPROVED");
        var next=runs.start(SampleSources.brief(),"standard",first.sessionId(),null,first.id());
        assertThat(next.request().requestedChanges()).isEqualTo("REQUIREMENT_A").doesNotContain("APPROVAL_COMMENT_C");
        var waiting=await(next.id(),"AWAITING_APPROVAL");
        runs.respond(next.id(),new ApprovalDecision(false,"Finished fixture"),waiting.pendingApproval().proposal().revision());
        await(next.id(),"RETURNED");
    }
    private RunRecord await(String id,String status) throws Exception {
        return await(store,id,status);
    }
    private RunRecord await(RunStore target,String id,String status) throws Exception {
        long end=System.nanoTime()+java.time.Duration.ofSeconds(20).toNanos();
        while(System.nanoTime()<end) {
            var r=target.require(id); if(r.status().equals(status)) return r;
            if(r.status().equals("FAILED")) fail("Run failed: " + r.error()); Thread.sleep(40);
        }
        throw new AssertionError("Did not reach " + status + "; current=" + target.require(id).status());
    }
}
