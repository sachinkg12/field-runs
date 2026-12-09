package dev.sachin.speaking.agents;

import java.util.*;
import dev.sachin.speaking.domain.StudioTypes.*;

/** Provider output contract: all fields have non-null types; domain optional values stay independent. */
public record ReviewOutput(String summary,List<ReviewCheck> checks,List<Issue> issues) {
    public ReviewOutput {Objects.requireNonNull(issues,"The reviewer must return an issues array, including when empty");}
    public record Evidence(String path,boolean exactReplacement,String expectedText) {
        public Evidence {if(exactReplacement)Objects.requireNonNull(expectedText,"An explicit exact replacement requires expectedText; the empty string is allowed");}
        ReviewEvidence domain(ProposalContent proposal){
            if(path==null||!path.startsWith("/"))throw new IllegalStateException("Review evidence needs a current JSON Pointer");
            var value=ProposalFields.node(proposal,path);
            if(value.isMissingNode()||value.isNull()||value.isContainer())throw new IllegalStateException("Review evidence must identify a current scalar proposal field");
            return new ReviewEvidence(path,ProposalFields.text(value),exactReplacement?expectedText:null);
        }
    }
    public record Issue(String code,String claimId,String severity,String message,String suggestedChange,Evidence evidence) {
        ReviewIssue domain(ProposalContent proposal){return new ReviewIssue(code,claimId,severity,message,suggestedChange,evidence==null?null:evidence.domain(proposal));}
    }
    public ReviewAssessment assessment(ProposalContent proposal){return new ReviewAssessment(summary,checks,issues.stream().map(i->i.domain(proposal)).toList());}
    public static ReviewOutput from(ReviewAssessment assessment) {
        return new ReviewOutput(assessment.summary(),assessment.checks(),assessment.issues().stream().map(i->{var e=i.evidence();return new Issue(i.code(),i.claimId(),i.severity(),i.message(),i.suggestedChange(),e==null?null:new Evidence(e.path(),e.expectedText()!=null,Objects.requireNonNullElse(e.expectedText(),"")));}).toList());
    }
}
