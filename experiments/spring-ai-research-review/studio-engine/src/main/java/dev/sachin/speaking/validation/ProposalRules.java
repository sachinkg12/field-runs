package dev.sachin.speaking.validation;

import java.util.*;
import java.util.stream.Collectors;
import dev.sachin.speaking.domain.StudioTypes.*;

public final class ProposalRules {
    private ProposalRules() {}
    public static List<ProposalRule> defaults() { return List.of(ProposalRules::identifiers, ProposalRules::citations, ProposalRules::passages, ProposalRules::requirements,ProposalRules::preservedClaims); }
    private static List<ReviewIssue> preservedClaims(TalkProposal p) {
        var request=p.research().request();if(request.editScope()==null)return List.of();
        var saved=request.previousDraft().claimSnapshot();
        if(saved==null)return List.of(issue("CLAIM_PRESERVATION","proposal","This focused request has no verifiable prior claim snapshot.","Start a fresh continuation from the saved proposal."));
        if(!p.claims().equals(saved.claims()))return List.of(issue("CLAIM_PRESERVATION","proposal","A focused edit changed protected claim content or references.","Restore the exact prior claims, or request a whole-proposal edit."));
        return List.of();
    }
    public static List<ReviewIssue> evaluate(TalkProposal proposal, List<ProposalRule> rules) {
        return rules.stream().flatMap(r -> r.check(proposal).stream()).toList();
    }
    private static ReviewIssue issue(String code, String claim, String message, String fix) {
        return new ReviewIssue(code, claim, "blocking", message, fix,null,code+":"+claim);
    }
    private static String target(String text) {
        try{return java.util.HexFormat.of().formatHex(java.security.MessageDigest.getInstance("SHA-256").digest(text.getBytes(java.nio.charset.StandardCharsets.UTF_8)));}
        catch(java.security.NoSuchAlgorithmException impossible){throw new IllegalStateException(impossible);}
    }
    private static List<ReviewIssue> identifiers(TalkProposal proposal) {
        var issues = new ArrayList<ReviewIssue>();
        checkIds(proposal.claims().stream().map(Claim::id).toList(), "CLAIM_ID", issues);
        checkIds(proposal.research().findings().stream().map(Finding::id).toList(), "FINDING_ID", issues);
        return issues;
    }
    private static void checkIds(List<String> ids, String code, List<ReviewIssue> issues) {
        var seen = new HashSet<String>();
        for (var id : ids) {
            if (id == null || id.isBlank() || !seen.add(id))
                issues.add(issue(code, Objects.requireNonNullElse(id, ""), "Claim and finding IDs must be nonblank and unique within their type.", "Assign a unique nonblank ID and update its references."));
        }
    }
    private static List<ReviewIssue> citations(TalkProposal p) {
        var ids = p.research().findings().stream().map(Finding::id).collect(Collectors.toSet());
        List<ReviewIssue> issues = new ArrayList<>();
        for (var c : p.claims()) {
            if (c.findingIds().isEmpty() || !ids.containsAll(c.findingIds())) issues.add(new ReviewIssue("CITATION_REFERENCE", c.id(), "blocking","Claim has missing or unknown finding references.", "Use an existing supporting finding or remove the claim.",new ReviewEvidence("/claims/"+p.claims().indexOf(c)+"/text",c.text(),null),"claim-text:"+target(c.text())));
        }
        return issues;
    }
    private static List<ReviewIssue> passages(TalkProposal p) {
        var sources = p.research().request().brief().sources().stream().collect(Collectors.toMap(SourceDocument::id, s -> s));
        return p.research().findings().stream().filter(f -> !sources.containsKey(f.sourceId()) || f.passage()==null || f.passage().isBlank()
            || !sources.get(f.sourceId()).text().contains(f.passage())).map(f -> new ReviewIssue("SOURCE_PASSAGE", f.id(),"blocking",
                "Supporting passage is absent from the supplied source.", "Quote an exact passage from the original supplied document.",new ReviewEvidence("/research/findings/"+p.research().findings().indexOf(f)+"/passage",f.passage(),null),"source-passage:"+target(f.sourceId()+"\n"+f.passage()))).toList();
    }
    private static List<ReviewIssue> requirements(TalkProposal p) {
        List<ReviewIssue> issues = new ArrayList<>();
        var brief = p.research().request().brief();
        if (p.abstractText().strip().split("\\s+").length > brief.abstractWordLimit()) issues.add(issue("ABSTRACT_LENGTH", "abstract", "Abstract exceeds the requested word limit.", "Shorten the abstract."));
        if (p.outline().stream().anyMatch(section -> section.minutes() <= 0)) issues.add(issue("OUTLINE_SECTION_DURATION", "outline", "Each outline section must have a positive duration.", "Use positive section times."));
        if (p.outline().stream().mapToLong(OutlineSection::minutes).sum() != brief.durationMinutes()) issues.add(issue("OUTLINE_DURATION", "outline", "Outline duration does not equal the requested duration.", "Adjust section times."));
        if (p.title().isBlank() || p.learningObjectives().isEmpty() || p.claims().isEmpty()) issues.add(issue("REQUIRED_CONTENT", "proposal", "Required proposal content is missing.", "Include a title, objectives, and supported claims."));
        return issues;
    }
}
