package dev.sachin.speaking.domain;

import java.util.*;
import dev.sachin.speaking.domain.StudioTypes.*;

/** Application-owned review identities/history, independent of model conversation memory. */
public final class ReviewTracking {
    private ReviewTracking() {}
    public record Passage(String findingId,String sourceId,String text,String limitation) {}
    public record CitedClaim(String claimId,String text,List<Passage> passages) {
        public CitedClaim {passages=List.copyOf(passages);}
    }
    public record CitationInput(List<CitedClaim> claims,String validationFeedback) {
        public CitationInput {claims=List.copyOf(claims);validationFeedback=validationFeedback==null?"":validationFeedback;}
    }
    public record CitationQuote(String findingId,String quote) {}
    public record ClaimSupport(String claimId,String outcome,String explanation,List<CitationQuote> evidence) {
        public ClaimSupport {evidence=evidence==null?List.of():List.copyOf(evidence);}
    }
    public record CitationAssessment(String summary,List<ClaimSupport> claims) {
        public CitationAssessment {claims=claims==null?List.of():List.copyOf(claims);}
    }
    public record CommentRevision(String runId,int round,int draftRevision,String status,String explanation,String path,
                                  String afterText,String disposition,String confirmedBy,ReviewIssue currentIssue) {}
    public record ReviewComment(String id,String requestedBy,String reviewer,ReviewIssue issue,String raisedRunId,int raisedRound,
                                String beforePath,String beforeText,boolean required,List<CommentRevision> history) {
        public ReviewComment {history=history==null?List.of():List.copyOf(history);}
        public CommentRevision latest() {return history.isEmpty()?null:history.getLast();}
        public boolean unresolved() {return latest()==null || !"resolved".equals(latest().status()) || !reviewer.equals(latest().confirmedBy());}
    }
    public record ReviewHistory(String lineageId,int round,String runId,List<ReviewComment> comments) {
        public ReviewHistory {comments=comments==null?List.of():List.copyOf(comments);}
        public boolean hasUnresolvedRequired() {return comments.stream().anyMatch(c->c.required()&&(c.unresolved()||c.latest().round()!=round||!Objects.equals(c.latest().runId(),runId)));}
    }
    /** Prior obligations are explicit questions, not facts about the current draft. */
    public record Obligation(String commentId,String requestedBy,String requirement,String originalConcern,
                             String originalPath,String originalText,boolean required) {}
    public record ReassessmentInput(ProposalContent proposal,List<CitedClaim> citedClaims,List<Obligation> obligations,
                                    String requestedChanges,List<ReviewIssue> freshIssues,String validationFeedback) {
        public ReassessmentInput {citedClaims=List.copyOf(citedClaims);obligations=List.copyOf(obligations);freshIssues=List.copyOf(freshIssues);validationFeedback=validationFeedback==null?"":validationFeedback;}
        public ReassessmentInput repair(String message) {return new ReassessmentInput(proposal,citedClaims,obligations,requestedChanges,freshIssues,message);}
    }
    public enum DecisionStatus {resolved,open,not_assessed,not_applied}
    public enum Disposition {present,removed,not_located}
    public record CommentDecision(String commentId,DecisionStatus status,String explanation,Disposition disposition,
                                   String path,String currentText,List<Integer> relatedIssueIndices) {
        public CommentDecision(String id,String status,String explanation,String disposition,String path,String currentText,List<Integer> indices) {this(id,DecisionStatus.valueOf(status),explanation,Disposition.valueOf(disposition),path,currentText,indices);}
        public CommentDecision {relatedIssueIndices=relatedIssueIndices==null?List.of():List.copyOf(relatedIssueIndices);}
    }
    public record Reassessment(List<CommentDecision> decisions) {
        public Reassessment {decisions=decisions==null?List.of():List.copyOf(decisions);}
    }
    public record ReviewerReassessment(String reviewer,List<CommentDecision> decisions,boolean confirmed) {
        public ReviewerReassessment {decisions=List.copyOf(decisions);}
    }
}
