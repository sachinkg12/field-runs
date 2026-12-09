package dev.sachin.speaking.agents;

import java.util.*;
import dev.sachin.speaking.domain.ReviewTracking.*;

/** The model selects evidence identities; Java supplies unchanged original quotations. */
public record CitationOutput(String summary,List<Assessment> claims) {
    public enum Outcome {supported,partial,unsupported,not_assessed}
    public record Assessment(String claimId,Outcome outcome,String explanation,List<String> evidenceFindingIds) {}
    public CitationAssessment assessment(CitationInput input) {
        if(claims==null)throw new IllegalStateException("A complete claim assessment list is required");
        return new CitationAssessment(summary,claims.stream().map(result->{
            var claim=input.claims().stream().filter(c->Objects.equals(c.claimId(),result.claimId())).findFirst().orElseThrow(()->new IllegalStateException("Unknown claim ID in citation assessment"));
            if(result.outcome()==null||result.evidenceFindingIds()==null)throw new IllegalStateException("Citation decisions require an outcome and evidence identity list");
            var quotes=result.evidenceFindingIds().stream().distinct().map(id->{
                var passage=claim.passages().stream().filter(p->p.findingId().equals(id)).findFirst().orElseThrow(()->new IllegalStateException("Claim "+result.claimId()+" selected an unlinked evidence ID "+id+"; allowed IDs: "+claim.passages().stream().map(Passage::findingId).toList()));
                return new CitationQuote(id,passage.text());
            }).toList();
            return new ClaimSupport(result.claimId(),result.outcome().name(),result.explanation(),quotes);
        }).toList());
    }
    public static CitationOutput from(CitationAssessment assessment) {
        return new CitationOutput(assessment.summary(),assessment.claims().stream().map(c->new Assessment(c.claimId(),Outcome.valueOf(c.outcome()),c.explanation(),c.evidence().stream().map(CitationQuote::findingId).distinct().toList())).toList());
    }
}
