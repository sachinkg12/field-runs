package dev.sachin.speaking.agents;

import java.util.*;
import dev.sachin.speaking.domain.StudioTypes.*;
import dev.sachin.speaking.domain.ReviewTracking.*;

/** Only literal, linked original passages cross the claim-support boundary. */
public final class CitedClaims {
    private CitedClaims() {}
    public static List<CitedClaim> from(TalkProposal proposal) {
        return proposal.claims().stream().map(claim->{
            var passages=new ArrayList<Passage>();
            for(var id:claim.findingIds()) {
                var found=proposal.research().findings().stream().filter(f->Objects.equals(f.id(),id)).toList();
                if(found.size()!=1)continue;var f=found.getFirst();
                var sources=proposal.research().request().brief().sources().stream().filter(s->Objects.equals(s.id(),f.sourceId())).toList();
                if(sources.size()==1 && f.passage()!=null && !f.passage().isBlank() && sources.getFirst().text().contains(f.passage()))
                    passages.add(new Passage(f.id(),f.sourceId(),f.passage(),f.limitation()));
            }
            return new CitedClaim(claim.id(),claim.text(),passages);
        }).toList();
    }
}
