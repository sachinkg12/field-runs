package dev.sachin.speaking.agents;

import java.util.*;
import dev.sachin.speaking.domain.StudioTypes.*;

/** Preserve claim references without trusting stale finding IDs or restoring removed sources. */
public final class ClaimPreservation {
    private ClaimPreservation() {}
    public static ClaimSnapshot snapshot(ResearchRequest request) {
        var saved=request.previousDraft()==null?null:request.previousDraft().claimSnapshot();
        if(saved==null)throw new IllegalStateException("This focused request predates claim preservation. Start a fresh continuation from the saved proposal.");
        return saved;
    }
    public static ResearchReport prepare(ResearchReport report) {
        if(report.request().editScope()==null)return report;
        var saved=snapshot(report.request());
        var reserved=new HashSet<String>();saved.claims().forEach(c->reserved.addAll(c.findingIds()));
        var retained=saved.findings().stream().filter(f->reserved.contains(f.id())&&saved.findings().stream().filter(other->Objects.equals(other.id(),f.id())).count()==1&&valid(f,saved,report.request().brief().sources())).toList();
        var occupied=new HashSet<>(reserved);report.findings().forEach(f->occupied.add(f.id()));
        var findings=new ArrayList<Finding>(retained);int sequence=0;
        for(var finding:report.findings()) {
            if(retained.contains(finding))continue;
            String id=finding.id();
            if(reserved.contains(id)) {do{id="current-finding-"+(++sequence);}while(!occupied.add(id));}
            findings.add(new Finding(id,finding.statement(),finding.sourceId(),finding.passage(),finding.limitation()));
        }
        // Invalid old references stay missing and reserved. A new finding-1 cannot silently
        // replace a missing original finding-1, even if its paragraph concerns another claim.
        return new ResearchReport(report.request(),findings);
    }
    public static boolean requiresHumanChange(ResearchReport report) {
        if(report.request().editScope()==null)return false;
        var claims=snapshot(report.request()).claims();var ids=new HashSet<String>();
        if(claims.isEmpty()||claims.stream().anyMatch(c->c.id()==null||c.id().isBlank()||!ids.add(c.id())))return true;
        var present=report.findings().stream().map(Finding::id).collect(java.util.stream.Collectors.toSet());
        return claims.stream().anyMatch(c->c.findingIds().isEmpty()||!present.containsAll(c.findingIds()));
    }
    private static boolean valid(Finding finding,ClaimSnapshot saved,List<SourceDocument> current) {
        var before=saved.sources().stream().filter(s->Objects.equals(s.id(),finding.sourceId())).toList();
        var now=current.stream().filter(s->Objects.equals(s.id(),finding.sourceId())).toList();
        return before.size()==1&&now.size()==1&&Objects.equals(before.getFirst().url(),now.getFirst().url())
            &&finding.passage()!=null&&!finding.passage().isBlank()&&now.getFirst().text().contains(finding.passage());
    }
}
