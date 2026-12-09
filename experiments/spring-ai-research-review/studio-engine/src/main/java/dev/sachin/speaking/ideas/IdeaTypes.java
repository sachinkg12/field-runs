package dev.sachin.speaking.ideas;
import java.util.*;
import dev.sachin.speaking.domain.StudioTypes.SourceDocument;

public final class IdeaTypes {
    private IdeaTypes() {}
    public record IdeaRequest(String direction,String audience,List<SourceDocument> sources) {
        public IdeaRequest {sources=sources==null ? List.of() : List.copyOf(sources);}
    }
    public record IdeaOutline(String title,String angle,String rationale,String limitations) {
        public static IdeaOutline from(TalkIdea idea) {return new IdeaOutline(idea.title(),idea.angle(),idea.rationale(),idea.limitations());}
    }
    public record IdeaInput(String direction,String audience,List<SourceDocument> sources,IdeaOutline previousIdea,List<String> refinements,List<String> researchNotes) {
        public IdeaInput(String direction,String audience,List<SourceDocument> sources) {this(direction,audience,sources,null,List.of());}
        public IdeaInput(String direction,String audience,List<SourceDocument> sources,IdeaOutline previousIdea,List<String> refinements) {this(direction,audience,sources,previousIdea,refinements,List.of());}
    }
    public record RefineIdea(String ideaId,String instructions) {}
    public record IdeaApproval(String rootId,String setId,String ideaId,int durationMinutes,int abstractWordLimit,String scenarioId) {}
    public record Refinement(String rootId,String parentSetId,String parentIdeaId,String parentTitle,List<String> instructions,boolean sourcesReused) {
        public Refinement(String rootId,String parentSetId,String parentIdeaId,String parentTitle,List<String> instructions) {this(rootId,parentSetId,parentIdeaId,parentTitle,instructions,false);}
        public Refinement {instructions=List.copyOf(instructions);}
    }
    public record TalkIdea(String id,String title,String angle,String rationale,List<String> sourceIds,String limitations) {
        public TalkIdea {sourceIds=List.copyOf(sourceIds);}
    }
    public record IdeaSuggestions(List<TalkIdea> ideas) {public IdeaSuggestions {ideas=List.copyOf(ideas);}}
    public record SourcePacket(List<SourceDocument> sources,List<String> warnings) {
        public SourcePacket {sources=List.copyOf(sources);warnings=List.copyOf(warnings);}
    }
    public record IdeaSet(String id,String direction,String audience,String sourceMode,String createdAt,
                          List<SourceDocument> sources,List<TalkIdea> ideas,List<String> warnings,String approvedIdeaId,String runId,Refinement refinement,String supersededBy) {
        public IdeaSet(String id,String direction,String audience,String sourceMode,String createdAt,List<SourceDocument> sources,List<TalkIdea> ideas,List<String> warnings,String approvedIdeaId,String runId) {this(id,direction,audience,sourceMode,createdAt,sources,ideas,warnings,approvedIdeaId,runId,null,"");}
        public IdeaSet {supersededBy=supersededBy==null ? "" : supersededBy;}
        public String rootId() {return refinement==null ? id : refinement.rootId();}
        public List<String> instructions() {return refinement==null ? List.of() : refinement.instructions();}
        public IdeaSet approve(String ideaId,String runId) {return new IdeaSet(id,direction,audience,sourceMode,createdAt,sources,ideas,warnings,ideaId,runId,refinement,supersededBy);}
        public IdeaSet supersede(String childId) {return new IdeaSet(id,direction,audience,sourceMode,createdAt,sources,ideas,warnings,approvedIdeaId,runId,refinement,childId);}
    }
}
