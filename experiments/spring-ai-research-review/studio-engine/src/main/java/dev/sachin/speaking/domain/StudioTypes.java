package dev.sachin.speaking.domain;

import java.util.List;
import java.util.Locale;
import dev.sachin.speaking.domain.ReviewTracking.*;

/** Domain values shared by agents and transports; no framework dependencies. */
public final class StudioTypes {
    private StudioTypes() {}

    public record SourceDocument(String id, String title, String url, String text) {}
    public record Brief(String topic, String audience, int durationMinutes, int abstractWordLimit,
                        List<SourceDocument> sources) {
        public Brief { sources = List.copyOf(sources); }
    }
    public record DraftEditScope(List<String> editablePaths) {
        public DraftEditScope {
            editablePaths=List.copyOf(editablePaths);
            if(editablePaths.isEmpty() || editablePaths.size()>64)throw new IllegalArgumentException("Choose at least one draft field to edit");
            for(var path:editablePaths)if(!List.of("/title","/abstractText","/outline","/learningObjectives").contains(path) && !path.matches("/learningObjectives/(0|[1-9][0-9]{0,2})"))
                throw new IllegalArgumentException("Unknown editable draft field");
            for(var path:editablePaths)if(editablePaths.stream().anyMatch(other->other.startsWith(path+"/")))
                throw new IllegalArgumentException("Choose either all objectives or individual objectives, not overlapping fields");
        }
    }
    public record ResearchRequest(Brief brief, List<ReviewIssue> feedback, int revision, String requestedChanges, PreviousDraft previousDraft,DraftEditScope editScope,ReviewHistory reviewHistory) {
        public ResearchRequest(Brief brief,List<ReviewIssue> feedback,int revision) {this(brief,feedback,revision,"");}
        public ResearchRequest(Brief brief,List<ReviewIssue> feedback,int revision,String requestedChanges) {this(brief,feedback,revision,requestedChanges,null);}
        public ResearchRequest(Brief brief,List<ReviewIssue> feedback,int revision,String requestedChanges,PreviousDraft previousDraft) {this(brief,feedback,revision,requestedChanges,previousDraft,null);}
        public ResearchRequest(Brief brief,List<ReviewIssue> feedback,int revision,String requestedChanges,PreviousDraft previousDraft,DraftEditScope editScope) {this(brief,feedback,revision,requestedChanges,previousDraft,editScope,null);}
        public ResearchRequest {
            feedback = List.copyOf(feedback); requestedChanges = requestedChanges == null ? "" : requestedChanges;
            if(editScope!=null) {
                if(previousDraft==null)throw new IllegalArgumentException("Focused edits require a previous draft");
                for(var path:editScope.editablePaths())if(path.startsWith("/learningObjectives/") && Integer.parseInt(path.substring(path.lastIndexOf('/')+1))>=previousDraft.learningObjectives().size())
                    throw new IllegalArgumentException("Editable learning objective is outside the previous draft");
            }
        }
        public ResearchRequest withHistory(ReviewHistory history) {return new ResearchRequest(brief,feedback,revision,requestedChanges,previousDraft,editScope,history);}
        /** Model editing context excludes application-owned snapshots and prior reviewer conclusions. */
        public ResearchRequest modelInput() {
            var previous=previousDraft==null?null:new PreviousDraft(previousDraft.title(),previousDraft.abstractText(),previousDraft.learningObjectives(),previousDraft.outline(),previousDraft.claims());
            return new ResearchRequest(brief,feedback,revision,requestedChanges,previous,editScope,null);
        }
    }
    public record Finding(String id, String statement, String sourceId, String passage, String limitation) {}
    public record ResearchFindings(List<Finding> findings) {
        public ResearchFindings { findings = List.copyOf(findings); }
    }
    public record ResearchReport(ResearchRequest request, List<Finding> findings) {
        public ResearchReport { findings = List.copyOf(findings); }
    }
    public record Claim(String id, String text, List<String> findingIds) {
        public Claim { findingIds = List.copyOf(findingIds); }
    }
    public record OutlineSection(String title, int minutes, String description) {}
    public record ProposalContent(String title, String abstractText, List<String> learningObjectives,
                                  List<OutlineSection> outline, List<Claim> claims) {}
    public record SourceIdentity(String id,String url) {}
    /** Server-owned evidence snapshot; each passage must be checked against the current sources. */
    public record ClaimSnapshot(List<Claim> claims,List<Finding> findings,List<SourceIdentity> sources) {
        public ClaimSnapshot {claims=List.copyOf(claims);findings=List.copyOf(findings);sources=List.copyOf(sources);}
    }
    /** Prior editable content plus exact claim identities and evidence for focused continuations. */
    public record PreviousDraft(String title,String abstractText,List<String> learningObjectives,List<OutlineSection> outline,List<String> claims,ClaimSnapshot claimSnapshot) {
        public PreviousDraft(String title,String abstractText,List<String> learningObjectives,List<OutlineSection> outline,List<String> claims) {this(title,abstractText,learningObjectives,outline,claims,null);}
        public PreviousDraft {learningObjectives=List.copyOf(learningObjectives);outline=List.copyOf(outline);claims=List.copyOf(claims);}
        public static PreviousDraft from(TalkProposal proposal) {
            var cited=proposal.claims().stream().flatMap(c->c.findingIds().stream()).collect(java.util.stream.Collectors.toSet());
            var findings=proposal.research().findings().stream().filter(f->cited.contains(f.id())).toList();
            var sources=proposal.research().request().brief().sources().stream().map(s->new SourceIdentity(s.id(),s.url())).toList();
            return new PreviousDraft(proposal.title(),proposal.abstractText(),proposal.learningObjectives(),proposal.outline(),proposal.claims().stream().map(Claim::text).toList(),new ClaimSnapshot(proposal.claims(),findings,sources));
        }
    }
    public record ReviewCheck(String criterion,String outcome,String explanation,List<String> claimIds,List<String> sourceIds) {
        public ReviewCheck {
            outcome=outcome==null ? "not_assessed" : outcome.strip().toLowerCase(Locale.ROOT);
            if (!List.of("supported","concern","not_assessed").contains(outcome)) throw new IllegalArgumentException("Unknown review check outcome");
            claimIds=claimIds==null ? List.of() : List.copyOf(claimIds);sourceIds=sourceIds==null ? List.of() : List.copyOf(sourceIds);
        }
    }
    public record ReviewAssessment(String summary,List<ReviewCheck> checks,List<ReviewIssue> issues) {
        public ReviewAssessment(List<ReviewIssue> issues) {this("",List.of(),issues);}
        public ReviewAssessment {summary=summary==null ? "" : summary;checks=checks==null ? List.of() : List.copyOf(checks);issues=List.copyOf(issues);}
    }
    public record TalkProposal(ResearchReport research, String title, String abstractText,
                               List<String> learningObjectives, List<OutlineSection> outline,
                               List<Claim> claims) {
        public TalkProposal { learningObjectives = List.copyOf(learningObjectives); outline = List.copyOf(outline); claims = List.copyOf(claims); }
        public int revision() { return research.request().revision(); }
    }
    /** Current content and original evidence; old drafts and review conclusions are excluded. */
    public record ReviewInput(Brief brief, List<Finding> findings, ProposalContent proposal, String requestedChanges,String validationFeedback) {
        public ReviewInput(Brief brief,List<Finding> findings,ProposalContent proposal,String requestedChanges) {this(brief,findings,proposal,requestedChanges,"");}
        public ReviewInput { findings = List.copyOf(findings);validationFeedback=validationFeedback==null ? "" : validationFeedback; }
        public ReviewInput repair(String message) {return new ReviewInput(brief,findings,proposal,requestedChanges,message);}
        public static ReviewInput from(TalkProposal proposal) {
            return new ReviewInput(proposal.research().request().brief(), proposal.research().findings(),
                new ProposalContent(proposal.title(), proposal.abstractText(), proposal.learningObjectives(), proposal.outline(), proposal.claims()),proposal.research().request().requestedChanges());
        }
    }
    public record ReviewEvidence(String path,String observedText,String expectedText) {}
    public record ReviewIssue(String code, String claimId, String severity, String message, String suggestedChange,ReviewEvidence evidence,String targetKey) {
        public ReviewIssue(String code,String claimId,String severity,String message,String suggestedChange,ReviewEvidence evidence) {this(code,claimId,severity,message,suggestedChange,evidence,null);}
        public ReviewIssue(String code,String claimId,String severity,String message,String suggestedChange) {this(code,claimId,severity,message,suggestedChange,null);}
        public ReviewIssue {
            if (severity == null) throw new IllegalArgumentException("Review severity is required");
            severity = severity.strip().toLowerCase(Locale.ROOT);
            if (!severity.equals("blocking") && !severity.equals("advisory"))
                throw new IllegalArgumentException("Review severity must be blocking or advisory");
        }
        public boolean blocksApproval() { return severity.equals("blocking"); }
    }
    public record ReviewReport(TalkProposal proposal, String reviewer, List<ReviewIssue> issues,String summary,List<ReviewCheck> checks,List<ClaimSupport> claimSupport) {
        public ReviewReport(TalkProposal proposal,String reviewer,List<ReviewIssue> issues) {this(proposal,reviewer,issues,"",List.of());}
        public ReviewReport(TalkProposal proposal,String reviewer,List<ReviewIssue> issues,String summary,List<ReviewCheck> checks) {this(proposal,reviewer,issues,summary,checks,List.of());}
        public ReviewReport { issues = List.copyOf(issues);summary=summary==null ? "" : summary;checks=checks==null ? List.of() : List.copyOf(checks);claimSupport=claimSupport==null?List.of():List.copyOf(claimSupport); }
    }
    public record ReviewBundle(TalkProposal proposal, List<ReviewReport> reviews, List<ReviewIssue> issues,ReviewHistory reviewHistory,List<ReviewIssue> validationIssues) {
        public ReviewBundle(TalkProposal proposal,List<ReviewReport> reviews,List<ReviewIssue> issues) {this(proposal,reviews,issues,null,List.of());}
        public ReviewBundle { reviews = List.copyOf(reviews); issues = List.copyOf(issues);validationIssues=validationIssues==null?List.of():List.copyOf(validationIssues); }
        public boolean hasBlockingIssues() { return issues.stream().anyMatch(ReviewIssue::blocksApproval) || reviewHistory!=null&&reviewHistory.hasUnresolvedRequired(); }
    }
    public record ApprovalDecision(boolean approved, String comment) {}
    public record ProposalPackage(TalkProposal proposal, List<ReviewReport> reviews,
                                  List<ReviewIssue> issues, String status, String approvalComment,ReviewHistory reviewHistory) {
        public ProposalPackage(TalkProposal proposal,List<ReviewReport> reviews,List<ReviewIssue> issues,String status,String approvalComment) {this(proposal,reviews,issues,status,approvalComment,null);}
        public ProposalPackage { reviews = List.copyOf(reviews); issues = List.copyOf(issues); }
        public ProposalPackage decide(ApprovalDecision decision) {
            var request=proposal.research().request();
            if(decision.approved()&&request.editScope()!=null) {
                var snapshot=request.previousDraft().claimSnapshot();
                if(snapshot==null||snapshot.claims().isEmpty()||!proposal.claims().equals(snapshot.claims()))
                    throw new IllegalStateException("Focused approval requires exact preserved claims and a verifiable prior snapshot. Start a fresh continuation from the saved proposal.");
            }
            if(decision.approved() && (reviewHistory==null || reviewHistory.hasUnresolvedRequired()))
                throw new IllegalStateException("A current reviewer-confirmed comment history is required before approval");
            if (decision.approved() && issues.stream().anyMatch(ReviewIssue::blocksApproval))
                throw new IllegalStateException("Blocking issues must be resolved before approval");
            return new ProposalPackage(proposal, reviews, issues, decision.approved() ? "APPROVED" : "RETURNED", decision.comment(),reviewHistory);
        }
    }
}
