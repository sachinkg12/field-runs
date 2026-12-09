package dev.sachin.speaking.workflow;

import dev.sachin.speaking.domain.StudioTypes.ReviewBundle;

/** Decides which review feedback merits another pass; the workflow owns the limit. */
@FunctionalInterface
public interface RevisionPolicy {
    boolean shouldRevise(ReviewBundle review);
    default boolean requiresResolution(dev.sachin.speaking.domain.StudioTypes.ReviewIssue issue) { return issue.blocksApproval(); }
    /** Invalid frozen claims or missing citations need a human source or scope change. */
    static RevisionPolicy respectingClaimPreservation(RevisionPolicy delegate) {return new RevisionPolicy() {
        public boolean shouldRevise(ReviewBundle review) {return !dev.sachin.speaking.agents.ClaimPreservation.requiresHumanChange(review.proposal().research())&&delegate.shouldRevise(review);}
        public boolean requiresResolution(dev.sachin.speaking.domain.StudioTypes.ReviewIssue issue) {return delegate.requiresResolution(issue);}
    };}
    static RevisionPolicy blockingIssues() { return ReviewBundle::hasBlockingIssues; }
    static RevisionPolicy allFeedback() { return new RevisionPolicy() {
        public boolean shouldRevise(ReviewBundle review) {return review.hasBlockingIssues() || !review.issues().isEmpty();}
        public boolean requiresResolution(dev.sachin.speaking.domain.StudioTypes.ReviewIssue issue) {return true;}
    }; }
}
