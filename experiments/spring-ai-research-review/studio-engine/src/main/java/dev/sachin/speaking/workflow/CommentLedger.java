package dev.sachin.speaking.workflow;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.*;
import dev.sachin.speaking.agents.*;
import dev.sachin.speaking.domain.ReviewTracking.*;
import dev.sachin.speaking.domain.StudioTypes.*;

/** Serial, deterministic reconciliation after the parallel agents have returned. */
public final class CommentLedger {
    private CommentLedger() {}
    public static ReviewHistory previous(TalkProposal proposal,String runId) {
        var previous=proposal.research().request().reviewHistory();
        return previous==null?new ReviewHistory(runId,0,runId,List.of()):previous;
    }
    public static ReassessmentInput input(ReviewBundle bundle,String owner,String runId) {
        var prior=previous(bundle.proposal(),runId);
        var obligations=prior.comments().stream().filter(c->c.reviewer().equals(owner)&&!superseded(c))
            .map(c->new Obligation(c.id(),c.requestedBy(),c.issue().suggestedChange(),c.issue().message(),c.beforePath(),c.beforeText(),c.required())).toList();
        var fresh=bundle.reviews().stream().filter(r->r.reviewer().equals(owner)).flatMap(r->r.issues().stream()).toList();
        return new ReassessmentInput(ProposalFields.content(bundle.proposal()),CitedClaims.from(bundle.proposal()),obligations,
            bundle.proposal().research().request().requestedChanges(),fresh,"");
    }
    public static ReviewBundle reconcile(ReviewBundle bundle,List<ReviewerReassessment> assessments,String runId,RevisionPolicy policy) {
        var prior=previous(bundle.proposal(),runId);int round=prior.round()+1;
        var comments=new ArrayList<ReviewComment>();
        var consumed=new HashMap<String,Set<Integer>>();
        for(var old:prior.comments()) {
            if(superseded(old)){comments.add(old);continue;}
            var fresh=old.reviewer().equals("requirements")?bundle.validationIssues():bundle.reviews().stream().filter(r->r.reviewer().equals(old.reviewer())).flatMap(r->r.issues().stream()).toList();
            var used=consumed.computeIfAbsent(old.reviewer(),ignored->new HashSet<>());
            boolean required=old.required()||policy.requiresResolution(old.issue());
            CommentRevision revision;
            if(old.reviewer().equals("requirements")) {
                var matching=fresh.stream().filter(i->i.code().equals(old.issue().code())&&old.issue().targetKey()!=null&&old.issue().targetKey().equals(i.targetKey())).toList();
                for(int i=0;i<fresh.size();i++)if(!used.contains(i)&&matching.contains(fresh.get(i))){used.add(i);break;}
                var current=matching.isEmpty()?null:matching.getFirst();
                boolean ambiguous=current==null&&old.issue().targetKey()==null&&fresh.stream().anyMatch(i->i.code().equals(old.issue().code()));
                revision=new CommentRevision(runId,round,bundle.proposal().revision(),ambiguous?"not_assessed":current==null?"resolved":"open",
                    ambiguous?"Another issue has the same rule code, but this older comment has no stable target identity. Its resolution is not confirmed.":current==null?"The registered Java rules were rerun on this draft and returned no issue for this rule target ("+old.issue().code()+"). The defective item was corrected or removed.":"The registered Java rules still report "+old.issue().code()+" for this target on this draft.",
                    current==null?null:current.evidence()==null?null:current.evidence().path(),
                    current==null?null:current.evidence()==null?null:current.evidence().observedText(),"rule_result",ambiguous?null:"requirements",current);
            } else {
                var matches=assessments.stream().filter(a->a.reviewer().equals(old.reviewer())).toList();
                var assessment=matches.size()==1?matches.getFirst():null;
                var decisions=assessment==null?List.<CommentDecision>of():assessment.decisions().stream().filter(d->d.commentId().equals(old.id())).toList();
                var decision=decisions.size()==1?decisions.getFirst():null;
                if(assessment==null||!assessment.confirmed()||decision==null) {
                    revision=new CommentRevision(runId,round,bundle.proposal().revision(),"not_assessed",decision==null?"No valid confirmation was returned by the responsible reviewer.":decision.explanation(),null,null,"not_located",null,null);
                } else {
                    // Validate again at the boundary; callers cannot close a thread with a forged result.
                    CommentReassessmentAgent.validate(input(bundle,old.reviewer(),runId),new Reassessment(assessment.decisions()));
                    used.addAll(decision.relatedIssueIndices());
                    ReviewIssue current=decision.relatedIssueIndices().isEmpty()?null:fresh.get(decision.relatedIssueIndices().getFirst());
                    revision=new CommentRevision(runId,round,bundle.proposal().revision(),decision.status().name(),decision.explanation(),decision.path(),decision.currentText(),decision.disposition().name(),old.reviewer(),current);
                }
            }
            var history=new ArrayList<>(old.history());history.add(revision);
            comments.add(new ReviewComment(old.id(),old.requestedBy(),old.reviewer(),old.issue(),old.raisedRunId(),old.raisedRound(),old.beforePath(),old.beforeText(),required,history));
        }
        var groups=new LinkedHashMap<String,List<ReviewIssue>>();
        for(var report:bundle.reviews())groups.put(report.reviewer(),report.issues());
        groups.put("requirements",bundle.validationIssues());
        groups.forEach((owner,issues)->{
            for(int i=0;i<issues.size();i++)if(!consumed.getOrDefault(owner,Set.of()).contains(i)) {
                var issue=issues.get(i);var evidence=issue.evidence();
                var revision=new CommentRevision(runId,round,bundle.proposal().revision(),"open",issue.message(),evidence==null?null:evidence.path(),evidence==null?null:evidence.observedText(),"raised",owner,issue);
                comments.add(new ReviewComment(id(prior.lineageId()+"|"+runId+"|"+round+"|"+owner+"|"+i),owner,owner,issue,runId,round,evidence==null?null:evidence.path(),evidence==null?null:evidence.observedText(),policy.requiresResolution(issue),List.of(revision)));
            }
        });
        return new ReviewBundle(bundle.proposal(),bundle.reviews(),bundle.issues(),new ReviewHistory(prior.lineageId(),round,runId,comments),bundle.validationIssues());
    }
    public static List<ReviewIssue> feedback(ReviewBundle bundle) {
        var feedback=new ArrayList<>(bundle.issues());
        if(bundle.reviewHistory()!=null)for(var comment:bundle.reviewHistory().comments())if(comment.required()&&comment.unresolved()&&comment.latest().currentIssue()==null) {
            var latest=comment.latest();
            feedback.add(new ReviewIssue("COMMENT_UNRESOLVED",comment.issue().claimId(),"blocking",comment.issue().message()+" Latest reassessment: "+latest.explanation(),comment.issue().suggestedChange(),latest.path()==null?null:new ReviewEvidence(latest.path(),latest.afterText(),null)));
        }
        return feedback;
    }
    public static ReviewHistory continueWith(ProposalPackage previous,String parentRunId,String humanChanges,DraftEditScope scope) {
        return continueWith(previous,parentRunId,humanChanges,scope,false);
    }
    public static ReviewHistory continueWith(ProposalPackage previous,String parentRunId,String humanChanges,DraftEditScope scope,boolean replaceHumanRequests) {
        var history=previous.reviewHistory();
        if(history==null)history=new ReviewHistory(parentRunId,0,parentRunId,List.of());
        if(replaceHumanRequests) {
            var replaced=new ArrayList<ReviewComment>();
            for(var comment:history.comments()) {
                if(!"human".equals(comment.requestedBy())||superseded(comment)){replaced.add(comment);continue;}
                var decisions=new ArrayList<>(comment.history());
                decisions.add(new CommentRevision(parentRunId,history.round(),previous.proposal().revision(),"superseded","You explicitly replaced earlier human requests when starting this continuation. This is a human instruction change, not a reviewer-confirmed resolution.",null,null,"human_instruction","human",null));
                replaced.add(new ReviewComment(comment.id(),comment.requestedBy(),comment.reviewer(),comment.issue(),comment.raisedRunId(),comment.raisedRound(),comment.beforePath(),comment.beforeText(),false,decisions));
            }
            history=new ReviewHistory(history.lineageId(),history.round(),history.runId(),replaced);
        }
        if(humanChanges==null||humanChanges.isBlank())return history;
        var comments=new ArrayList<>(history.comments());
        String path=scope!=null&&scope.editablePaths().size()==1?scope.editablePaths().getFirst():null;
        String before=path==null?null:ProposalFields.at(ProposalFields.content(previous.proposal()),path);
        var issue=new ReviewIssue("HUMAN_REQUEST","proposal","blocking","Human requested changes",humanChanges,path==null?null:new ReviewEvidence(path,before,null));
        var key=id(history.lineageId()+"|human|"+parentRunId+"|"+humanChanges);
        if(comments.stream().noneMatch(c->c.id().equals(key)))comments.add(new ReviewComment(key,"human","audience",issue,parentRunId,history.round(),path,before,true,List.of()));
        return new ReviewHistory(history.lineageId(),history.round(),history.runId(),comments);
    }
    private static boolean superseded(ReviewComment c) {return "human".equals(c.requestedBy())&&!c.required()&&c.latest()!=null&&"superseded".equals(c.latest().status())&&"human".equals(c.latest().confirmedBy());}
    private static String id(String value) {
        try{return "comment-"+HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(value.getBytes(StandardCharsets.UTF_8))).substring(0,20);}
        catch(java.security.NoSuchAlgorithmException impossible){throw new IllegalStateException(impossible);}
    }
}
