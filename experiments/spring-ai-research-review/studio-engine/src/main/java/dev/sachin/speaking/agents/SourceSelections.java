package dev.sachin.speaking.agents;

import java.util.List;

/** Private model output: select original evidence by identity, never regenerate quoted text. */
public record SourceSelections(List<Selection> findings) {
    public SourceSelections { findings=findings==null ? List.of() : List.copyOf(findings); }
    public record Selection(String statement,String sourceId,String passageId,String limitation) {}
}
