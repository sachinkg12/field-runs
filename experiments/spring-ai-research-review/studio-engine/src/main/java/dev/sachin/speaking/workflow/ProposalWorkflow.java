package dev.sachin.speaking.workflow;

import java.util.*;
import java.util.function.Consumer;
import dev.sachin.speaking.agents.*;
import dev.sachin.speaking.domain.StudioTypes.*;
import dev.sachin.speaking.model.ModelProvider;
import dev.sachin.speaking.support.Json;
import dev.sachin.speaking.validation.*;
import org.springframework.ai.agent.*;
import org.springframework.ai.agent.checkpoint.*;
import org.springframework.ai.agent.graph.*;
import org.springframework.ai.agent.graph.builtins.AgentNodes;
import org.springframework.ai.agent.serialization.SerializableStorage.Key;
import org.springframework.ai.agent.session.SessionFeature;
import org.springframework.ai.graph.*;
import org.springframework.ai.session.SessionService;
import org.springframework.ai.session.compaction.*;
import org.springframework.ai.chat.messages.*;

/** Stable orchestration; providers, models, review rules and scenarios are injected. */
public final class ProposalWorkflow {
    private static final Key<ProposalPackage> CANDIDATE = Key.of("proposalCandidate", ProposalPackage.class);
    private static final int MAX_REVISIONS = 2;
    private final ModelProvider models;
    private final Map<String, ResearchAgentFactory> researchers;
    private final List<ProposalRule> rules;
    private final CheckpointStore checkpoints;
    private final SessionService sessions;
    private final List<ReviewerDefinition> reviewers;
    private final RevisionPolicy revisionPolicy;
    public ProposalWorkflow(ModelProvider models, Map<String, ResearchAgentFactory> researchers,
                            List<ProposalRule> rules, CheckpointStore checkpoints, SessionService sessions) {
        this(models, researchers, rules, checkpoints, sessions, ReviewerDefinition.defaults());
    }
    public ProposalWorkflow(ModelProvider models, Map<String, ResearchAgentFactory> researchers,
                            List<ProposalRule> rules, CheckpointStore checkpoints, SessionService sessions,
                            List<ReviewerDefinition> reviewers) {
        this(models, researchers, rules, checkpoints, sessions, reviewers, RevisionPolicy.blockingIssues());
    }
    public ProposalWorkflow(ModelProvider models, Map<String, ResearchAgentFactory> researchers,
                            List<ProposalRule> rules, CheckpointStore checkpoints, SessionService sessions,
                            List<ReviewerDefinition> reviewers, RevisionPolicy revisionPolicy) {
        this.models = models; this.researchers = Map.copyOf(researchers); this.rules = List.copyOf(rules);
        this.checkpoints = checkpoints; this.sessions = sessions;
        this.reviewers = List.copyOf(reviewers);
        this.revisionPolicy = RevisionPolicy.respectingClaimPreservation(Objects.requireNonNull(revisionPolicy));
        if (reviewers.isEmpty()) throw new IllegalArgumentException("Register at least one reviewer");
    }
    public Agent<ResearchRequest, ProposalPackage> create(WorkflowScenario scenario, Consumer<AgentEvent> events) {
        var model = models.forScenario(scenario);
        var factory = Optional.ofNullable(researchers.get(scenario.researchProvider()))
            .orElseThrow(() -> new IllegalArgumentException("Unregistered research provider"));
        var researcher = factory.create(model);
        var research = AgentNodes.builder("research").inputType(ResearchRequest.class).outputType(ResearchReport.class)
            .action((request, ctx) -> {
                var report = researcher.nestedResult(request, ctx, "researcher", ExecutionContextPropagation.ISOLATED).output();
                if (!report.request().equals(request)) throw new IllegalStateException("Researcher changed the original request or sources");
                return ClaimPreservation.prepare(report);
            }).build();
        var rememberRequest = AgentNodes.contributeMessage("remember-request", ResearchRequest.class, r -> new UserMessage(Json.write(r)));
        var draftAgent = StudioAgents.writer(model);
        Node<ResearchReport, TalkProposal> draft = AgentNodes.builder("draft").inputType(ResearchReport.class).outputType(TalkProposal.class)
            .action((report, ctx) -> {
                var result = draftAgent.nestedResult(report, ctx, "writer", ExecutionContextPropagation.DELEGATED).output();
                // The model must not rewrite the original evidence packet or conference requirements.
                if (!result.research().equals(report)) throw new IllegalStateException("Writer changed the original research report");
                ctx.getPipeline().publish(new StudioProgressEvent(ctx.getPath(), "draft", "Proposal revision " + result.revision(), result));
                return result;
            }).build();
        var reviewNodes = reviewers.stream().map(definition -> {
            var reviewer = definition.create(model);
            return AgentNodes.builder(definition.id()).inputType(TalkProposal.class).outputType(ReviewReport.class)
                .action((proposal, ctx) -> {
                    var report = reviewer.nestedResult(proposal, ctx, "reviewer", scenario.reviewerPropagation()).output();
                    if (!report.proposal().equals(proposal)) throw new IllegalStateException("Reviewer changed the original proposal");
                    return report;
                }).build();
        }).toList();
        Node<TalkProposal, ReviewBundle> reviews = AgentNodes.parallel("reviews", reviewNodes,
            SelectionPolicy.all(), results -> {
                var reports = results.stream().filter(Objects::nonNull).toList();
                return new ReviewBundle(reports.getFirst().proposal(), reports, reports.stream().flatMap(r -> r.issues().stream()).toList());
            }, ReviewBundle.class);
        Node<ReviewBundle, ReviewBundle> checks = AgentNodes.builder("checks").inputType(ReviewBundle.class).outputType(ReviewBundle.class)
            .action((bundle, ctx) -> {
                var issues = new ArrayList<>(bundle.issues());
                var validation=new RequirementsAgent(rules).nestedResult(bundle.proposal(), ctx, "requirements").output().issues();
                issues.addAll(validation);
                return new ReviewBundle(bundle.proposal(), bundle.reviews(), issues,null,validation);
            }).build();
        var reassessmentNodes=reviewers.stream().map(definition->{
            var agent=CommentReassessmentAgent.create(model,definition.id());
            return AgentNodes.builder("confirm-"+definition.id()).inputType(ReviewBundle.class).outputType(dev.sachin.speaking.domain.ReviewTracking.ReviewerReassessment.class)
                .action((bundle,ctx)->{
                    var input=CommentLedger.input(bundle,definition.id(),ctx.getRunId().runId());
                    if(input.obligations().isEmpty())return new dev.sachin.speaking.domain.ReviewTracking.ReviewerReassessment(definition.id(),List.of(),true);
                    return agent.nestedResult(input,ctx,"owner",ExecutionContextPropagation.ISOLATED).output();
                }).build();
        }).toList();
        var reassess=AgentNodes.parallel("reassess-comments",reassessmentNodes,SelectionPolicy.all(),List::copyOf,
            new org.springframework.core.ParameterizedTypeReference<List<dev.sachin.speaking.domain.ReviewTracking.ReviewerReassessment>>(){});
        var reassessmentAgent=GraphAgent.builder(Graph.sequence(reassess).build()).name("reviewer-confirmations").build();
        Node<ReviewBundle,ReviewBundle> reconcile=AgentNodes.builder("reconcile").inputType(ReviewBundle.class).outputType(ReviewBundle.class)
            .action((bundle,ctx)->{
                var confirmations=reassessmentAgent.nestedResult(bundle,ctx,"confirmations",ExecutionContextPropagation.ISOLATED).output();
                var checked=CommentLedger.reconcile(bundle,confirmations,ctx.getRunId().runId(),revisionPolicy);
                ctx.getPipeline().publish(new StudioProgressEvent(ctx.getPath(),"review","Fresh reviews, Java checks, and per-comment reassessments completed",checked));
                return checked;
            }).build();
        Node<ReviewBundle, ProposalPackage> validate = AgentNodes.builder("validate").inputType(ReviewBundle.class).outputType(ProposalPackage.class)
            .action((bundle, ctx) -> {
                var candidate = new ProposalPackage(bundle.proposal(), bundle.reviews(), bundle.issues(),
                    bundle.hasBlockingIssues() ? "NEEDS_REVIEW" : "AWAITING_APPROVAL", "",bundle.reviewHistory());
                ctx.getRoot().getStorage().set(CANDIDATE, candidate);
                ctx.getPipeline().publish(new StudioProgressEvent(ctx.getPath(), "validation",
                    bundle.hasBlockingIssues() ? "Required checks or current comment confirmations remain unresolved. Review the evidence and request changes; approval is disabled." : "Reviews and required comment confirmations finished. Handing the draft to your review.", candidate));
                return candidate;
            }).build();
        Node<ReviewBundle, ResearchRequest> revise = AgentNodes.builder("revise").inputType(ReviewBundle.class).outputType(ResearchRequest.class)
            .action((bundle,ctx) -> {
                int next=bundle.proposal().revision()+1;
                long blocking=bundle.issues().stream().filter(ReviewIssue::blocksApproval).count();
                long unresolved=bundle.reviewHistory().comments().stream().filter(c->c.required()&&c.unresolved()).count();
                ctx.getPipeline().publish(new StudioProgressEvent(ctx.getPath(),"revision",
                    "Starting revision "+next+" of "+MAX_REVISIONS+": "+blocking+" blocking and "+(bundle.issues().size()-blocking)+" advisory issue(s); "+unresolved+" required comment(s) remain unresolved. Returning to research.",
                    Map.of("nextRevision",next,"maxRevisions",MAX_REVISIONS,"blockingIssues",blocking,"advisoryIssues",bundle.issues().size()-blocking,"unresolvedRequiredComments",unresolved)));
                var request=bundle.proposal().research().request();
                return new ResearchRequest(request.brief(),CommentLedger.feedback(bundle),next,request.requestedChanges(),request.previousDraft(),request.editScope(),bundle.reviewHistory());
            }).build();
        var approve = AgentNodes.interrupt("approval", ProposalPackage.class, ApprovalDecision.class, candidate -> candidate);
        Node<ApprovalDecision, ProposalPackage> finish = AgentNodes.builder("finish").inputType(ApprovalDecision.class).outputType(ProposalPackage.class)
            .action((decision, ctx) -> ctx.getRoot().getStorage().get(CANDIDATE).decide(decision)).build();
        var rememberResult = AgentNodes.contributeMessage("remember-result", ProposalPackage.class,
            p -> new AssistantMessage("Proposal " + p.status() + ": " + p.proposal().title() + ". Human comment: " + p.approvalComment()));
        Graph<ResearchRequest, ProposalPackage> graph = Graph.builder().inputType(ResearchRequest.class).outputType(ProposalPackage.class)
            .build(g -> g.edge(g.start, rememberRequest).edge(rememberRequest, research).edge(research, draft).edge(draft, reviews).edge(reviews, checks).edge(checks,reconcile)
                .edge(reconcile, revise, b -> revisionPolicy.shouldRevise(b) && b.proposal().revision() < MAX_REVISIONS,b -> b)
                .edge(revise, research)
                .edge(reconcile, validate)
                .edge(validate, approve).edge(approve, finish).edge(finish, rememberResult).edge(rememberResult, g.end));
        return GraphAgent.builder(graph).name("proposal-workflow")
            .attribute(StudioFeature.CALLER, ctx -> "local-user")
            .attribute(GraphWalker.MAX_ITERATIONS, ctx -> 250)
            .enable(new StudioFeature(events))
            .enable(new SessionFeature(sessions, new TurnCountTrigger(12), WindowCompactionStrategy.builder().lastTurns(6).build()))
            .enable(new CheckpointFeature(checkpoints)).build();
    }
}
