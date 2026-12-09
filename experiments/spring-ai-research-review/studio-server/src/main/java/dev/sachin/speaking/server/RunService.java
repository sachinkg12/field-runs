package dev.sachin.speaking.server;

import java.util.*;
import java.util.concurrent.*;
import dev.sachin.speaking.domain.StudioTypes.*;
import dev.sachin.speaking.workflow.*;
import org.springframework.ai.agent.*;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;
import jakarta.annotation.PreDestroy;

@Service
public final class RunService {
    private final ProposalWorkflow workflow;
    private final ScenarioRegistry scenarios;
    private final RunStore store;
    private final String mode;
    private final ExecutorService workers = Executors.newVirtualThreadPerTaskExecutor();
    private final Map<String,AgentRun<ProposalPackage>> active = new ConcurrentHashMap<>();
    public RunService(ProposalWorkflow workflow, ScenarioRegistry scenarios, RunStore store, @Value("${studio.mode}") String mode) {
        this.workflow=workflow; this.scenarios=scenarios; this.store=store; this.mode=mode;
    }
    public synchronized RunRecord start(Brief brief, String scenarioId, String sessionId) {
        return start(brief,scenarioId,sessionId,null);
    }
    public synchronized RunRecord start(Brief brief, String scenarioId, String sessionId, String requestedChanges) {
        return start(brief,scenarioId,sessionId,requestedChanges,null);
    }
    public synchronized RunRecord start(Brief brief, String scenarioId, String sessionId, String requestedChanges,String continuationOf) {
        return start(brief,scenarioId,sessionId,requestedChanges,continuationOf,null);
    }
    public synchronized RunRecord start(Brief brief, String scenarioId, String sessionId, String requestedChanges,String continuationOf,DraftEditScope editScope) {
        return start(brief,scenarioId,sessionId,requestedChanges,continuationOf,editScope,false);
    }
    public synchronized RunRecord start(Brief brief, String scenarioId, String sessionId, String requestedChanges,String continuationOf,DraftEditScope editScope,boolean replaceHumanRequests) {
        scenarios.require(scenarioId);
        var previous=continuationOf==null || continuationOf.isBlank() ?
            store.all().stream().filter(r -> sessionId!=null && r.sessionId().equals(sessionId)).findFirst().orElse(null) : store.require(continuationOf);
        boolean canContinue=previous!=null && Set.of("APPROVED","RETURNED","NEEDS_REVIEW").contains(previous.status()) && previous.result()!=null;
        if (continuationOf!=null && !continuationOf.isBlank()) {
            if (!canContinue) throw new IllegalStateException("Finish the selected proposal before continuing it");
            if (sessionId!=null && !sessionId.isBlank() && !sessionId.equals(previous.sessionId())) throw new IllegalArgumentException("Continuation session does not match the selected proposal");
        }
        if(replaceHumanRequests&&(!canContinue||continuationOf==null||continuationOf.isBlank()||requestedChanges==null))throw new IllegalArgumentException("Replacing human requests requires a selected continuation and explicit new instructions (which may be empty)");
        String targetSession=canContinue ? previous.sessionId() : sessionId;
        String changes=requestedChanges;
        if (changes==null && canContinue) {
            var instructions=new LinkedHashSet<String>();
            if (!previous.request().requestedChanges().isBlank()) instructions.add(previous.request().requestedChanges().strip());
            if (previous.status().equals("RETURNED") && previous.result().approvalComment()!=null && !previous.result().approvalComment().isBlank()) instructions.add(previous.result().approvalComment().strip());
            changes=String.join("\n\n",instructions);
        }
        if (changes!=null && changes.length()>4000) throw new IllegalArgumentException("Requested changes are too long");
        var history=canContinue?CommentLedger.continueWith(previous.result(),previous.id(),changes,editScope,replaceHumanRequests):null;
        var run = store.create(targetSession == null || targetSession.isBlank() ? UUID.randomUUID().toString() : targetSession,
            scenarioId, mode, new ResearchRequest(brief, List.of(), 0,changes==null ? "" : changes.strip(),canContinue ? PreviousDraft.from(previous.result().proposal()) : null,editScope,history));
        execute(run, null); return run;
    }
    public synchronized RunRecord respond(String id, ApprovalDecision response, int expectedRevision) {
        var run = store.require(id);
        if (!run.status().equals("AWAITING_APPROVAL") || run.pendingApproval() == null) throw new IllegalStateException("Run is not waiting for approval");
        if (run.pendingApproval().proposal().revision() != expectedRevision) throw new IllegalStateException("Proposal revision changed; refresh before approving");
        if(response.approved())run.pendingApproval().decide(response); // One domain predicate before resuming any checkpoint.
        var next = store.update(id, r -> r.state("RUNNING", "", r.result(), r.pendingApproval()));
        execute(next, response); return next;
    }
    public synchronized RunRecord recover(String id) {
        var run = store.require(id);
        if (!Set.of("FAILED", "RECOVERABLE").contains(run.status())) throw new IllegalStateException("Run has no recoverable failure");
        var next = store.update(id, r -> r.state("RUNNING", "", r.result(), r.pendingApproval())); execute(next, null); return next;
    }
    public synchronized RunRecord cancel(String id) {
        var run = store.require(id);
        if (!run.status().equals("RUNNING")) throw new IllegalStateException("Only running proposals can be cancelled");
        var next = store.update(id, r -> r.state("CANCELLED", "Cancelled by user", r.result(), null));
        Optional.ofNullable(active.get(id)).ifPresent(AgentRun::cancel); return next;
    }
    private void execute(RunRecord run, ApprovalDecision response) {
        workers.submit(() -> {
            var owned = new java.util.concurrent.atomic.AtomicReference<AgentRun<ProposalPackage>>();
            try {
                var scenario = scenarios.require(run.scenarioId());
                var agent = workflow.create(scenario, e -> store.record(run.id(), e));
                if (!store.require(run.id()).status().equals("RUNNING")) return;
                var identity = new RunIdentification(run.sessionId(), run.id());
                try (var handle = response == null ? agent.run(run.request(), identity, scenario.streaming()) : agent.resumeRun(identity, response, scenario.streaming())) {
                    owned.set(handle);
                    active.put(run.id(), handle);
                    if (store.require(run.id()).status().equals("CANCELLED")) handle.cancel();
                    // One consumer owns the framework Source. Browsers read our recorded events.
                    var events = handle.events();
                    while (events.receiveNext()) { events.next(); }
                }
            } catch (Exception e) {
                System.getLogger(getClass().getName()).log(System.Logger.Level.WARNING, "Run failed: " + run.id(), e);
                store.update(run.id(), r -> r.status().equals("CANCELLED") ? r : r.state("FAILED", RunStore.safeError(e), r.result(), r.pendingApproval()));
            } finally { if (owned.get() != null) active.remove(run.id(), owned.get()); }
        });
    }
    @PreDestroy void stop() { active.values().forEach(AgentRun::cancel); workers.shutdownNow(); }
}
