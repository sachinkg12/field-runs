package dev.sachin.speaking.agents;

import java.util.*;
import dev.sachin.speaking.domain.ReviewTracking.*;

/** Native schemas require every output field; absent targets use explicit empty strings on this boundary. */
public record ReassessmentOutput(List<Decision> decisions) {
    /** One outcome avoids contradictory status/location combinations in model output. */
    public enum Resolution {resolved_current_field,resolved_removed_item,open_current_field,not_assessed,optional_not_applied}
    public record Decision(String commentId,Resolution resolution,String explanation,String currentClaimId,String presentationPath,List<Integer> relatedIssueIndices) {
        CommentDecision domain(ReassessmentInput input){
            if(resolution==null)throw new IllegalStateException("Choose one explicit resolution outcome for each comment");
            var status=switch(resolution){case resolved_current_field,resolved_removed_item->DecisionStatus.resolved;case open_current_field->DecisionStatus.open;case not_assessed->DecisionStatus.not_assessed;case optional_not_applied->DecisionStatus.not_applied;};
            var disposition=switch(resolution){case resolved_removed_item->Disposition.removed;case not_assessed->Disposition.not_located;default->Disposition.present;};
            String selected=null;
            if(disposition==Disposition.present) {
                var human=input.obligations().stream().filter(o->o.commentId().equals(commentId)&&"human".equals(o.requestedBy())).findFirst();
                selected=human.isPresent()?Objects.requireNonNullElse(human.get().originalPath(),""):currentPath(input,currentClaimId,presentationPath);
            }
            else if(!"".equals(currentClaimId)||!"".equals(presentationPath))throw new IllegalStateException("An absent target needs empty currentClaimId and presentationPath");
            return new CommentDecision(commentId,status,explanation,disposition,selected,disposition==Disposition.present?ProposalFields.at(input.proposal(),selected):null,relatedIssueIndices);
        }
        private static String currentPath(ReassessmentInput input,String claimId,String presentationPath) {
            if(claimId==null||presentationPath==null)throw new IllegalStateException("Return both currentClaimId and presentationPath; use an empty string for the unused field");
            if(!claimId.isEmpty()) {
                if(!presentationPath.isEmpty())throw new IllegalStateException("Choose either a current claim ID or a presentation path, never both");
                var positions=java.util.stream.IntStream.range(0,input.proposal().claims().size()).filter(i->Objects.equals(input.proposal().claims().get(i).id(),claimId)).boxed().toList();
                if(positions.size()!=1)throw new IllegalStateException("Copy currentClaimId from these CURRENT proposal claim IDs: "+input.proposal().claims().stream().map(c->c.id()).toList());
                return "/claims/"+positions.getFirst()+"/text";
            }
            if(!presentationPath.startsWith("/")||presentationPath.startsWith("/claims/"))throw new IllegalStateException("Claims require currentClaimId, not a presentationPath; presentationPath is for fields such as /title or /learningObjectives/1");
            return presentationPath;
        }
    }
    public Reassessment assessment(ReassessmentInput input){return new Reassessment(decisions==null?List.of():decisions.stream().map(d->d.domain(input)).toList());}
    public static ReassessmentOutput from(Reassessment assessment) {
        return from(assessment,null);
    }
    public static ReassessmentOutput from(Reassessment assessment,ReassessmentInput input) {
        return new ReassessmentOutput(assessment.decisions().stream().map(d->{
            var resolution=switch(d.status()){case resolved->d.disposition()==Disposition.removed?Resolution.resolved_removed_item:Resolution.resolved_current_field;case open->Resolution.open_current_field;case not_assessed->Resolution.not_assessed;case not_applied->Resolution.optional_not_applied;};
            String target=Objects.requireNonNullElse(d.path(),"");String claimId="";
            if(target.matches("/claims/[0-9]+/text")) {
                if(input==null)throw new IllegalArgumentException("Encoding a claim target requires the current proposal");
                int index=Integer.parseInt(target.split("/")[2]);claimId=input.proposal().claims().get(index).id();target="";
            }
            return new Decision(d.commentId(),resolution,d.explanation(),claimId,target,d.relatedIssueIndices());
        }).toList());
    }
}
