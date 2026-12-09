package dev.sachin.speaking.server;

import java.nio.file.*;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.ConcurrentHashMap;
import java.util.function.UnaryOperator;
import dev.sachin.speaking.domain.StudioTypes.*;
import dev.sachin.speaking.support.Json;
import dev.sachin.speaking.workflow.StudioProgressEvent;
import org.springframework.ai.agent.*;
import org.springframework.ai.agent.RunEvent.*;
import org.springframework.ai.agent.graph.NodeEvent.*;
import org.springframework.ai.agent.model.ModelEvent.*;
import org.springframework.ai.chat.model.frame.ChatModelFrame.TextDelta;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

/** Durable local snapshots. Each update is serialized and atomically replaces its file. */
@Component
public final class RunStore {
    private final Path directory;
    private final Map<String,RunRecord> records = new ConcurrentHashMap<>();
    public RunStore(@Value("${studio.data-directory}") String root) throws Exception {
        directory = Path.of(root, "runs"); Files.createDirectories(directory);
        try (var paths = Files.list(directory)) {
            for (var path : paths.filter(p -> p.toString().endsWith(".json")).toList()) {
                var record = Json.read(Files.readString(path), RunRecord.class);
                if (record.status().equals("RUNNING")) record = record.state("RECOVERABLE", "Application stopped during execution. Resume from the latest available checkpoint.", record.result(), record.pendingApproval());
                records.put(record.id(), record);
            }
        }
    }
    public synchronized RunRecord create(String session, String scenario, String mode, ResearchRequest request) {
        if (records.values().stream().anyMatch(r -> r.sessionId().equals(session) && Set.of("RUNNING", "AWAITING_APPROVAL", "RECOVERABLE").contains(r.status())))
            throw new IllegalStateException("This session already has an unfinished proposal");
        var run = new RunRecord(UUID.randomUUID().toString(), session, scenario, mode, Instant.now().toString(), "RUNNING", "", request,
            null, null, List.of(), List.of(), List.of(), 0, null, null);
        records.put(run.id(), run); save(run); return run;
    }
    public RunRecord require(String id) {
        return Optional.ofNullable(records.get(id)).orElseThrow(() -> new NoSuchElementException("Run not found"));
    }
    public List<RunRecord> all() { return records.values().stream().sorted(Comparator.comparing(RunRecord::createdAt).reversed()).toList(); }
    public synchronized RunRecord update(String id, UnaryOperator<RunRecord> operation) {
        var next = operation.apply(require(id)); records.put(id, next); save(next); return next;
    }
    public synchronized void record(String id, AgentEvent event) {
        var r = require(id);
        // Cancellation is an application transition; late framework completion must not overwrite it.
        if (r.status().equals("CANCELLED")) return;
        var drafts = new ArrayList<>(r.drafts()); var reviews = new ArrayList<>(r.reviews());
        String status = r.status(), message = event.getClass().getSimpleName(), error = r.error();
        Object data = null; var pending = r.pendingApproval(); var result = r.result();
        Long inputTokens = r.inputTokens(), outputTokens = r.outputTokens();
        int calls = r.modelCalls();
        if (event instanceof StudioProgressEvent e) {
            message = e.message(); data = e.data();
            if (e.data() instanceof TalkProposal draft) {drafts.removeIf(d->d.revision()==draft.revision());drafts.add(draft);drafts.sort(Comparator.comparingInt(TalkProposal::revision));}
            if (e.data() instanceof ReviewBundle review) {reviews.removeIf(b->b.proposal().revision()==review.proposal().revision());reviews.add(review);reviews.sort(Comparator.comparingInt(b->b.proposal().revision()));}
        }
        if (event instanceof NodeStartedEvent e) message = "Started " + e.node();
        if (event instanceof NodeCompletedEvent e) message = "Completed " + e.node();
        if (event instanceof ModelCallStartedEvent) { calls++; message = "Model call started"; }
        if (event instanceof ModelFrameEvent e) {
            if (!(e.frame() instanceof TextDelta delta)) return;
            message = "Provisional model response"; data = Map.of("delta", delta.text());
        }
        if (event instanceof RunInterruptedEvent e) {
            status = "AWAITING_APPROVAL"; pending = (ProposalPackage)e.payload();
            message = pending.reviewHistory()==null || pending.reviewHistory().hasUnresolvedRequired() || pending.issues().stream().anyMatch(ReviewIssue::blocksApproval) ? "Waiting for your review; issues or required comments remain unresolved" : "Waiting for your approval";
        }
        if (event instanceof RunCompletedEvent e) {
            result = (ProposalPackage)e.output(); pending = null; status = result.status(); message = "Proposal " + status.toLowerCase(Locale.ROOT);
            if (r.mode().equals("live")) {
                inputTokens = (long)e.result().usage().getPromptTokens(); outputTokens = (long)e.result().usage().getCompletionTokens();
            }
        }
        if (event instanceof RunFailedEvent e) { status = "FAILED"; error = safeError(e.error()); message = error; }
        var events = new ArrayList<>(r.events());
        events.add(new RunRecord.RecordedEvent(events.size()+1L, event.getClass().getSimpleName(), event.path(), message, data, Instant.now().toString()));
        var next = new RunRecord(r.id(), r.sessionId(), r.scenarioId(), r.mode(), r.createdAt(), status, error, r.request(), result,
            pending, List.copyOf(drafts), List.copyOf(reviews), List.copyOf(events), calls, inputTokens, outputTokens);
        records.put(id, next); save(next);
    }
    public static String safeError(Throwable error) {
        // Do not expose provider response bodies or credentials in UI errors.
        if (error instanceof IllegalArgumentException || error instanceof IllegalStateException) return Objects.toString(error.getMessage(), "Operation failed");
        return error.getClass().getSimpleName() + ": execution failed. See the local server log for details.";
    }
    private void save(RunRecord record) {
        try {
            Path temporary = Files.createTempFile(directory, "run-", ".tmp");
            Files.writeString(temporary, Json.write(record));
            Files.move(temporary, directory.resolve(record.id()+".json"), StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
        } catch (Exception e) { throw new IllegalStateException("Cannot persist proposal run", e); }
    }
}
