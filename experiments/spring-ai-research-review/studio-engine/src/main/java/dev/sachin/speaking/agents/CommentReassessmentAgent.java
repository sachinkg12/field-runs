package dev.sachin.speaking.agents;

import java.util.*;
import dev.sachin.speaking.domain.ReviewTracking.*;
import dev.sachin.speaking.support.Json;
import dev.sachin.speaking.workflow.StudioProgressEvent;
import org.springframework.ai.agent.*;
import org.springframework.ai.agent.chatclient.ChatClientAgent;
import org.springframework.ai.agent.graph.*;
import org.springframework.ai.agent.graph.builtins.AgentNodes;
import org.springframework.ai.chat.client.ChatClient;
import org.springframework.ai.chat.model.ChatModel;
import org.springframework.ai.graph.Graph;

/** Separate from fresh review: explicitly answer every carried obligation against current content. */
public final class CommentReassessmentAgent {
    private CommentReassessmentAgent() {}
    public static Agent<ReassessmentInput,ReviewerReassessment> create(ChatModel model,String reviewer) {
        var client=StructuredChat.builder(model).defaultSystem("STUDIO_ROLE:reassess-"+reviewer+"\n"
            +"Reassess each supplied prior obligation against ONLY the current proposal and its cited original passages. "
            +"Past concerns are questions to check, not facts about this draft. Original paths/IDs/text refer to an older draft; locate the current target. "
            +"Return Reassessment with exactly one decision for every commentId, including previously resolved obligations. Never create or omit IDs. "
            +"For each comment choose exactly one resolution: resolved_current_field, resolved_removed_item, open_current_field, not_assessed, or optional_not_applied. "
            +"Judge whether the requested CHANGE has been completed, not whether the original criticism is valid. If the current claim remains unsupported or only partly supported, choose open_current_field and select its current claim ID. Never call an unsupported current claim resolved. "
            +"optional_not_applied is allowed ONLY for optional (required=false) obligations and needs an explicit reason. "
            +"Resolve only when actual current content satisfies the obligation. A fresh empty issue list, writer statement, or unchanged wording alone is not proof. "
            +"For factual claims, use only that claim's linked passages, not outside knowledge or other source-page content. "
            +"Check every assertion separately: a setting name, allowed values, or default does not establish a behavioral effect, conversion rule, or compatibility guarantee. Implied, plausible, or inferred behavior is insufficient. If any assertion lacks explicit support in the linked passages, keep the comment open and identify that unsupported assertion. "
            +"For human requirements assess every requested change and current requestedChanges; later explicit human corrections can supersede earlier requirements. "
            +"For resolved_current_field, open_current_field, and optional_not_applied, select the CURRENT target using exactly one of two fields. "
            +"For a claim, currentClaimId must exactly copy its ID from proposal.claims (example: claim-3), and presentationPath must be an empty string. Java looks up this current ID and attaches exact text. Never put an array pointer or an old ID in currentClaimId. "
            +"For HUMAN requests choose resolved_current_field, open_current_field, or not_assessed and leave both target fields empty: Java binds the proof to the human-selected edit scope automatically. For a whole-proposal human request this proof contains the complete current proposal. Never choose resolved_removed_item for a human request. "
            +"For other presentation fields, currentClaimId must be empty and presentationPath a JSON Pointer such as /title or /learningObjectives/1. "
            +"Original paths and original text describe the OLD draft; they do not establish where an assertion exists now. A removed claim must not be mapped to a different claim just because it reused its old array position. "
            +"If a REVIEWER requested substantiating, narrowing, or removing a claim, and its criticized assertion no longer appears ANYWHERE in the current proposal, the requested removal is completed: choose resolved_removed_item and leave both target fields empty. Do not require a citation for a claim that is no longer asserted. Absence of a removed assertion is not a reason to choose not_assessed. Check title, abstract, objectives, outline, and claims before confirming removal. If it survives anywhere, keep the obligation open. Human requests cannot resolve by removal. "
            +"For a human focus on /outline or /learningObjectives, use that exact presentationPath; Java attaches the complete array. Assess the whole request, not one child. All other evidence must be scalar. "
            +"If no current target or actual removal can be established, choose not_assessed with both target fields empty. This never closes a comment. "
            +"relatedIssueIndices are zero-based indices into freshIssues identifying a current issue that repeats this still-open obligation. "
            +"Link only genuinely related issues; an index may be linked once. A resolved decision must have an empty relatedIssueIndices list. "
            +"Give a concise evidence-based explanation, not private deliberation. If validationFeedback exists, return the complete corrected decision set.").build();
        var agent=ChatClientAgent.of(client,ReassessmentOutput.class);
        var node=AgentNodes.builder("reassess-obligations").inputType(ReassessmentInput.class).outputType(ReviewerReassessment.class).action((input,ctx)->{
            var current=input;
            for(int attempt=0;attempt<2;attempt++) {
                ReassessmentOutput output;
                try{output=agent.nestedResult(Json.write(current),ctx,attempt==0?"model":"repair",ExecutionContextPropagation.ISOLATED).output();}
                catch(RuntimeException malformed){if(attempt==1||!AssessmentFormat.malformed(malformed))throw malformed;
                    ctx.getPipeline().publish(new StudioProgressEvent(ctx.getPath(),"reassessment-validation","Malformed comment reassessment; retrying once",Map.of("reviewer",reviewer,"reason","Malformed structured assessment")));
                    current=input.repair(AssessmentFormat.REPAIR);continue;}
                try {var result=output.assessment(current);validate(current,result);return new ReviewerReassessment(reviewer,result.decisions(),true);}
                catch(IllegalStateException invalid){
                    ctx.getPipeline().publish(new StudioProgressEvent(ctx.getPath(),"reassessment-validation","Reassessment rejected: "+invalid.getMessage(),Map.of("reviewer",reviewer,"reason",invalid.getMessage(),"rejectedAssessment",output)));
                    if(attempt==1)return new ReviewerReassessment(reviewer,input.obligations().stream().map(o->new CommentDecision(o.commentId(),"not_assessed","No reviewer confirmation: the reassessment failed validation twice. "+invalid.getMessage(),"not_located",null,null,List.of())).toList(),false);
                    current=input.repair(invalid.getMessage());
                }
            }
            throw new IllegalStateException("Reassessment did not complete");
        }).build();
        return GraphAgent.builder(Graph.sequence(node).build()).name(reviewer+"-reassessment").build();
    }
    public static void validate(ReassessmentInput input,Reassessment result) {
        if(result.decisions().size()!=input.obligations().size())throw new IllegalStateException("Exactly one decision per prior comment is required. Expected "+input.obligations().size()+" decisions for IDs "+input.obligations().stream().map(Obligation::commentId).toList()+"; received "+result.decisions().size()+". Return the entire set, including previously resolved and unassessed comments.");
        var ids=new HashSet<String>();var linked=new HashSet<Integer>();var tree=ProposalFields.tree(input.proposal());
        for(var decision:result.decisions()) {
            var obligation=input.obligations().stream().filter(o->o.commentId().equals(decision.commentId())).findFirst().orElseThrow(()->new IllegalStateException("Unknown comment ID"));
            if(!ids.add(decision.commentId())||decision.status()==null||decision.explanation()==null||decision.explanation().isBlank())throw new IllegalStateException("Decisions require a unique current comment ID, valid status and explanation");
            if(decision.status()==DecisionStatus.not_applied&&obligation.required())throw new IllegalStateException("Required comments cannot be deferred or dismissed");
            for(var index:decision.relatedIssueIndices())if(index==null||index<0||index>=input.freshIssues().size()||!linked.add(index))throw new IllegalStateException("Related issue indices must identify unique current issues for this reviewer");
            if(!decision.relatedIssueIndices().isEmpty()&&decision.status()!=DecisionStatus.open)throw new IllegalStateException("A current repeated issue requires an open decision");
            if(decision.disposition()==Disposition.present) {
                if("human".equals(obligation.requestedBy())&&obligation.originalPath()==null&&!"".equals(decision.path()))throw new IllegalStateException("A whole-proposal human request requires the complete current proposal as evidence");
                boolean humanWhole="human".equals(obligation.requestedBy())&&obligation.originalPath()==null&&"".equals(decision.path());
                if(decision.path()==null||!humanWhole&&!decision.path().startsWith("/"))throw new IllegalStateException("Current-field evidence needs a JSON Pointer");
                tools.jackson.databind.JsonNode value;
                try{value=tree.at(decision.path());}catch(IllegalArgumentException malformed){throw new IllegalStateException("Malformed current-field JSON Pointer");}
                boolean humanArray="human".equals(obligation.requestedBy())&&("/outline".equals(obligation.originalPath())||"/learningObjectives".equals(obligation.originalPath()))&&Objects.equals(obligation.originalPath(),decision.path());
                boolean exact=Objects.equals(ProposalFields.text(value),decision.currentText());
                if(humanArray||humanWhole)try{exact=decision.currentText()!=null&&value.equals(Json.MAPPER.readTree(decision.currentText()));}catch(RuntimeException malformed){exact=false;}
                if(value.isMissingNode()||value.isNull()||value.isContainer()&&!humanArray&&!humanWhole||!exact)throw new IllegalStateException("Reassessment evidence must exactly identify the current scalar field, or the complete human-selected scope as a JSON string");
                if(obligation.originalPath()!=null && obligation.originalPath().startsWith("/claims/") && !decision.path().matches("/claims/[0-9]+/text"))throw new IllegalStateException("A claim obligation needs current claim text as its target");
                if("human".equals(obligation.requestedBy())&&obligation.originalPath()!=null&&!obligation.originalPath().equals(decision.path()))throw new IllegalStateException("A focused human request requires evidence at its selected current field");
            } else if(decision.disposition()==Disposition.removed) {
                if("human".equals(obligation.requestedBy()))throw new IllegalStateException("Removing old wording does not confirm a human request; cite the requested current content");
                if(decision.status()!=DecisionStatus.resolved||obligation.originalPath()==null||!obligation.originalPath().matches("/(claims|learningObjectives|outline)/.*")||obligation.originalText()==null||obligation.originalText().isBlank()||ProposalFields.containsText(tree,obligation.originalText())||decision.path()!=null||decision.currentText()!=null)throw new IllegalStateException("Removal must be a prior list item whose original text no longer appears in the current proposal");
            } else if(decision.disposition()!=Disposition.not_located||decision.status()!=DecisionStatus.not_assessed||decision.path()!=null||decision.currentText()!=null)throw new IllegalStateException("A decision without current evidence must remain not assessed");
        }
    }
}
