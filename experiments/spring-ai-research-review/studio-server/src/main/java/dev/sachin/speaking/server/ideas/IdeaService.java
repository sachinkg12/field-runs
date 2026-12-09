package dev.sachin.speaking.server.ideas;

import java.time.Instant;
import java.util.*;
import dev.sachin.speaking.ideas.*;
import dev.sachin.speaking.ideas.IdeaTypes.*;
import dev.sachin.speaking.domain.StudioTypes.*;
import dev.sachin.speaking.model.ModelProvider;
import dev.sachin.speaking.server.*;
import dev.sachin.speaking.support.Json;
import dev.sachin.speaking.workflow.ScenarioRegistry;
import org.springframework.stereotype.Service;

@Service
public final class IdeaService {
    private final SourceDiscovery discovery;private final ModelProvider models;private final IdeaStore ideas;private final RunService runs;private final RunStore runStore;private final ScenarioRegistry scenarios;
    public IdeaService(SourceDiscovery discovery,ModelProvider models,IdeaStore ideas,RunService runs,RunStore runStore,ScenarioRegistry scenarios) {this.discovery=discovery;this.models=models;this.ideas=ideas;this.runs=runs;this.runStore=runStore;this.scenarios=scenarios;}
    public IdeaSet suggest(IdeaRequest request) {
        if(request.direction()==null || request.direction().isBlank() || request.direction().length()>1000)throw new IllegalArgumentException("Enter a research direction of 1–1000 characters");
        if(request.audience()==null || request.audience().isBlank() || request.audience().length()>400)throw new IllegalArgumentException("Enter an audience of 1–400 characters");
        SourcePacket packet=request.sources().isEmpty() ? discovery.discover(request.direction()) : new SourcePacket(request.sources(),List.of());
        BriefValidation.validate(new Brief("Idea discovery",request.audience(),20,250,packet.sources()));
        var input=new IdeaInput(request.direction(),request.audience(),packet.sources());
        var suggestions=generate(input);
        return ideas.save(new IdeaSet(UUID.randomUUID().toString(),request.direction().strip(),request.audience(),request.sources().isEmpty() ? "web" : "supplied",Instant.now().toString(),packet.sources(),suggestions.ideas(),packet.warnings(),"",""));
    }
    private IdeaSuggestions generate(IdeaInput input) {
        var suggestions=IdeaAgents.suggest(models.forScenario(scenarios.require("standard"))).result(Json.write(input)).output();
        if(suggestions.ideas().size()>3)throw new IllegalStateException("Idea generator returned too many suggestions");
        var ids=new HashSet<String>();var sources=input.sources().stream().map(SourceDocument::id).collect(java.util.stream.Collectors.toSet());
        for(var idea:suggestions.ideas()) {
            if(idea.id()==null || idea.id().isBlank() || !ids.add(idea.id()))throw new IllegalStateException("Idea generator returned a missing or duplicate idea ID");
            if(idea.title()==null || idea.title().isBlank() || idea.title().length()>200)throw new IllegalStateException("Idea generator must return a title of 1–200 characters");
            if(idea.angle()==null || idea.angle().isBlank() || idea.rationale()==null || idea.rationale().isBlank() || idea.limitations()==null)throw new IllegalStateException("Idea generator omitted its angle, rationale, or limitations");
            if(idea.sourceIds().isEmpty() || !sources.containsAll(idea.sourceIds()))throw new IllegalStateException("Idea generator referenced a source outside the current research packet");
            if(approvalInstructions(input.direction(),input.refinements(),idea).length()>4000)throw new IllegalStateException("Idea generator returned research instructions exceeding the 4000-character proposal limit");
        }
        return suggestions;
    }
    public synchronized IdeaSet refine(String id,RefineIdea request) {
        var parent=ideas.require(id);
        if(!parent.supersededBy().isBlank())throw new IllegalStateException("These ideas were already refined. Reload to open the latest version.");
        if(!parent.runId().isBlank() || runStore.all().stream().anyMatch(r -> r.sessionId().equals(parent.rootId())))throw new IllegalStateException("This research already started a proposal. Request changes there to continue it.");
        if(ideas.approval(parent.rootId()).isPresent())throw new IllegalStateException("Idea approval already began. Retry that approval or continue the proposal.");
        if(request==null || request.instructions()==null || request.instructions().isBlank() || request.instructions().length()>1000)throw new IllegalArgumentException("Enter refinement instructions of 1–1000 characters");
        var selected=parent.ideas().stream().filter(i -> i.id().equals(request.ideaId())).findFirst().orElseThrow(() -> new IllegalArgumentException("Select a saved idea to refine"));
        var instructions=new ArrayList<>(parent.instructions());instructions.add(request.instructions().strip());
        if(String.join("\n",instructions).length()>1200)throw new IllegalArgumentException("Cumulative refinement instructions must fit within 1200 characters");
        SourcePacket packet;boolean reused=false;
        if(parent.sourceMode().equals("web")) {
            var domains=parent.sources().stream().map(source -> java.net.URI.create(source.url()).getHost()).filter(Objects::nonNull).distinct().toList();
            var query=parent.direction()+"\nSelected idea: "+selected.title()+"\nCurrent angle: "+selected.angle()+"\nRefine the research:\n"+String.join("\n",instructions)+"\nPreferred source domains: "+String.join(", ",domains);
            try {packet=discovery.discover(query);}
            catch(NoReadableSources unavailable) {
                reused=true;
                packet=new SourcePacket(parent.sources(),List.of("The web refresh found no readable source pages. This refinement uses the previously retrieved source packet; no new evidence was obtained."));
            }
        } else packet=new SourcePacket(parent.sources(),List.of());
        BriefValidation.validate(new Brief("Refined idea discovery",parent.audience(),20,250,packet.sources()));
        var suggestions=generate(new IdeaInput(parent.direction(),parent.audience(),packet.sources(),IdeaOutline.from(selected),instructions,packet.warnings()));
        if(suggestions.ideas().isEmpty())throw new IllegalStateException("No supported refined ideas were found. The original ideas remain available.");
        if(runStore.all().stream().anyMatch(r -> r.sessionId().equals(parent.rootId())))throw new IllegalStateException("A proposal started while refining. Continue that proposal instead.");
        var child=new IdeaSet(UUID.randomUUID().toString(),parent.direction(),parent.audience(),parent.sourceMode(),Instant.now().toString(),packet.sources(),suggestions.ideas(),packet.warnings(),"","",new Refinement(parent.rootId(),parent.id(),selected.id(),selected.title(),instructions,reused),"");
        ideas.save(child);ideas.save(parent.supersede(child.id()));return child;
    }
    private String approvalInstructions(IdeaSet set,TalkIdea selected) {return approvalInstructions(set.direction(),set.instructions(),selected);}
    private String approvalInstructions(String direction,List<String> refinements,TalkIdea selected) {
        return "Research direction: "+direction+"\nApproved angle: "+selected.angle()
            +(refinements==null || refinements.isEmpty() ? "" : "\nRefinement instructions, in order:\n"+String.join("\n",refinements))
            +"\nKnown limits: "+selected.limitations();
    }
    public synchronized RunRecord approve(String id,String ideaId,int duration,int wordLimit,String scenarioId) {
        var set=ideas.require(id);
        if(!set.supersededBy().isBlank())throw new IllegalStateException("These ideas were refined. Reload and approve the latest version.");
        if(!set.runId().isBlank()) {
            if(!set.approvedIdeaId().equals(ideaId))throw new IllegalStateException("An idea was already approved from this set");
            var saved=runStore.require(set.runId());
            if(saved.request().brief().durationMinutes()!=duration || saved.request().brief().abstractWordLimit()!=wordLimit || !saved.scenarioId().equals(scenarioId))
                throw new IllegalStateException("This idea was already approved with different settings. Open its existing proposal.");
            return saved;
        }
        var selected=set.ideas().stream().filter(i -> i.id().equals(ideaId)).findFirst().orElseThrow(() -> new IllegalArgumentException("Select a saved idea"));
        var brief=new Brief(selected.title(),set.audience(),duration,wordLimit,set.sources());BriefValidation.validate(brief);
        scenarios.require(scenarioId);
        String instructions=approvalInstructions(set,selected);
        if(instructions.length()>4000)throw new IllegalArgumentException("Approved research instructions are too long");
        var selection=new IdeaApproval(set.rootId(),set.id(),ideaId,duration,wordLimit,scenarioId);
        var existing=runStore.all().stream().filter(r -> r.sessionId().equals(set.rootId())).findFirst();
        if(existing.isPresent()) {
            if(ideas.approval(set.rootId()).filter(selection::equals).isEmpty()
                || !existing.get().request().brief().equals(brief) || !existing.get().request().requestedChanges().equals(instructions))
                throw new IllegalStateException("Another idea version already started this research");
            ideas.save(set.approve(ideaId,existing.get().id()));return existing.get();
        }
        // Durable exact identity survives a lost response or a stop between reservation and start.
        ideas.reserve(selection);
        var run=runs.start(brief,scenarioId,set.rootId(),instructions);
        ideas.save(set.approve(ideaId,run.id()));return run;
    }
    public IdeaSet get(String id) {return ideas.require(id);}
}
