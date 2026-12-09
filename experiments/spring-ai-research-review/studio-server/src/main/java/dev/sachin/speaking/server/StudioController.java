package dev.sachin.speaking.server;

import java.time.Duration;
import java.util.*;
import java.util.concurrent.atomic.AtomicBoolean;
import dev.sachin.speaking.domain.SampleSources;
import dev.sachin.speaking.domain.StudioTypes.*;
import dev.sachin.speaking.support.Json;
import dev.sachin.speaking.workflow.ScenarioRegistry;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.io.ClassPathResource;
import org.springframework.http.*;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;

@RestController
@RequestMapping("/api")
public final class StudioController {
    private final RunService runs;
    private final RunStore store;
    private final ScenarioRegistry scenarios;
    private final String mode;
    private final String model;
    private final String revisionPolicy;
    public StudioController(RunService runs, RunStore store, ScenarioRegistry scenarios, @Value("${studio.mode}") String mode,
                            @Value("${studio.model}") String model, @Value("${studio.revision-policy:all-feedback}") String revisionPolicy) {
        this.runs=runs; this.store=store; this.scenarios=scenarios; this.mode=mode;
        this.model=model; this.revisionPolicy=revisionPolicy;
    }
    public record StartRequest(Brief brief, String scenarioId, String sessionId, String requestedChanges, String continuationOf,DraftEditScope editScope,Boolean replaceHumanRequests) {
        public StartRequest {replaceHumanRequests=Boolean.TRUE.equals(replaceHumanRequests);}
        public StartRequest(Brief brief,String scenarioId,String sessionId,String changes,String continuationOf,DraftEditScope scope) {this(brief,scenarioId,sessionId,changes,continuationOf,scope,false);}
        public StartRequest(Brief brief,String scenarioId,String sessionId) {this(brief,scenarioId,sessionId,null);}
        public StartRequest(Brief brief,String scenarioId,String sessionId,String requestedChanges) {this(brief,scenarioId,sessionId,requestedChanges,null);}
        public StartRequest(Brief brief,String scenarioId,String sessionId,String requestedChanges,String continuationOf) {this(brief,scenarioId,sessionId,requestedChanges,continuationOf,null);}
    }
    public record ApprovalRequest(boolean approved, String comment, int expectedRevision) {}
    @GetMapping("/config") public Object config() {
        return Map.of("mode", mode, "model", model, "revisionPolicy", revisionPolicy, "agentVersion", "0.8.0", "springAiVersion", "2.1.0", "sampleBrief", SampleSources.brief(),
            "scenarios", scenarios.all().stream().map(s -> Map.of("id", s.id(), "title", s.title(), "description", s.description())).toList());
    }
    @GetMapping("/runs") public Object history() {
        return store.all().stream().map(r -> Map.of("id", r.id(), "topic", r.request().brief().topic(), "status", r.status(),
            "createdAt", r.createdAt(), "mode", r.mode(), "scenarioId", r.scenarioId())).toList();
    }
    @PostMapping("/runs") public ResponseEntity<RunRecord> start(@RequestBody StartRequest request) {
        BriefValidation.validate(request.brief());
        return ResponseEntity.accepted().body(runs.start(request.brief(), Objects.requireNonNullElse(request.scenarioId(), "standard"), request.sessionId(),request.requestedChanges(),request.continuationOf(),request.editScope(),request.replaceHumanRequests()));
    }
    @GetMapping("/runs/{id}") public RunRecord get(@PathVariable String id) { return store.require(id); }
    @PostMapping("/runs/{id}/approval") public RunRecord approve(@PathVariable String id, @RequestBody ApprovalRequest request) {
        if (request.comment() != null && request.comment().length() > 4000) throw new IllegalArgumentException("Comment is too long");
        return runs.respond(id, new ApprovalDecision(request.approved(), Objects.requireNonNullElse(request.comment(), "")), request.expectedRevision());
    }
    @PostMapping("/runs/{id}/cancel") public RunRecord cancel(@PathVariable String id) { return runs.cancel(id); }
    @PostMapping("/runs/{id}/recover") public RunRecord recover(@PathVariable String id) { return runs.recover(id); }
    @GetMapping(value="/runs/{id}/events", produces=MediaType.TEXT_EVENT_STREAM_VALUE)
    public SseEmitter events(@PathVariable String id) {
        store.require(id);
        var emitter = new SseEmitter(Duration.ofMinutes(5).toMillis());
        var connected = new AtomicBoolean(true);
        emitter.onCompletion(() -> connected.set(false)); emitter.onTimeout(() -> connected.set(false)); emitter.onError(e -> connected.set(false));
        Thread.startVirtualThread(() -> {
            String previous = "";
            try {
                while (connected.get()) {
                    var run = store.require(id); String version = run.events().size() + ":" + run.status();
                    if (!version.equals(previous)) {
                        emitter.send(SseEmitter.event().name("snapshot").id(version).data(Json.write(run), MediaType.APPLICATION_JSON));
                        previous = version;
                    }
                    if (!run.status().equals("RUNNING")) { emitter.complete(); break; }
                    Thread.sleep(250);
                }
            } catch (Exception e) { connected.set(false); emitter.complete(); }
        });
        return emitter;
    }
    @GetMapping(value="/coverage", produces=MediaType.APPLICATION_JSON_VALUE)
    public String coverage() throws Exception {
        return new ClassPathResource("feature-coverage.json").getContentAsString(java.nio.charset.StandardCharsets.UTF_8);
    }
    @GetMapping(value="/runs/{id}/export", produces="text/markdown")
    public ResponseEntity<String> export(@PathVariable String id) {
        var run=store.require(id); var result=run.result();
        if (result==null || !result.status().equals("APPROVED")) throw new IllegalStateException("Approve the proposal before exporting it");
        var p=result.proposal(); var text=new StringBuilder("# ").append(p.title()).append("\n\n").append(p.abstractText()).append("\n\n## Learning objectives\n\n");
        p.learningObjectives().forEach(o -> text.append("- ").append(o).append('\n'));
        text.append("\n## Outline\n\n"); p.outline().forEach(o -> text.append("- ").append(o.title()).append(" (").append(o.minutes()).append(" min): ").append(o.description()).append('\n'));
        text.append("\n## Evidence\n\n"); p.research().findings().forEach(f -> text.append("- ").append(f.id()).append(" [").append(f.sourceId()).append("]: ").append(f.passage()).append('\n'));
        return ResponseEntity.ok().header(HttpHeaders.CONTENT_DISPOSITION, "attachment; filename=proposal.md").body(text.toString());
    }
}
