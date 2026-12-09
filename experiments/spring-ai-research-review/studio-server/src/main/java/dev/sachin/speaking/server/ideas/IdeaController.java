package dev.sachin.speaking.server.ideas;
import dev.sachin.speaking.ideas.IdeaTypes.*;
import dev.sachin.speaking.server.RunRecord;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/ideas")
public final class IdeaController {
    private final IdeaService ideas;
    public IdeaController(IdeaService ideas) {this.ideas=ideas;}
    public record ApproveIdea(String ideaId,int durationMinutes,int abstractWordLimit,String scenarioId) {}
    @PostMapping public IdeaSet suggest(@RequestBody IdeaRequest request) {return ideas.suggest(request);}
    @GetMapping("/{id}") public IdeaSet get(@PathVariable String id) {return ideas.get(id);}
    @PostMapping("/{id}/refine") public IdeaSet refine(@PathVariable String id,@RequestBody RefineIdea request) {return ideas.refine(id,request);}
    @PostMapping("/{id}/approve") public RunRecord approve(@PathVariable String id,@RequestBody ApproveIdea request) {return ideas.approve(id,request.ideaId(),request.durationMinutes(),request.abstractWordLimit(),request.scenarioId()==null ? "remote-research" : request.scenarioId());}
}
