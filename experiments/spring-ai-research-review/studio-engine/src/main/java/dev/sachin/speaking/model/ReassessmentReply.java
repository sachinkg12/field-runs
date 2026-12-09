package dev.sachin.speaking.model;

import java.util.*;
import dev.sachin.speaking.agents.ProposalFields;
import dev.sachin.speaking.domain.ReviewTracking.*;
import dev.sachin.speaking.support.Json;
import org.springframework.ai.chat.messages.AssistantMessage;
import org.springframework.ai.chat.prompt.Prompt;

/** Deterministic authored responses for framework tests only. */
public final class ReassessmentReply implements DemoReply {
    private final String reviewer;
    public ReassessmentReply(String reviewer){this.reviewer=reviewer;}
    public String role(){return "reassess-"+reviewer;}
    public AssistantMessage reply(Prompt prompt){
        var input=DemoChatModel.input(prompt,ReassessmentInput.class);
        var decisions=input.obligations().stream().map(o->{
            var indices=new ArrayList<Integer>();for(int i=0;i<input.freshIssues().size();i++)if(input.freshIssues().get(i).suggestedChange().equals(o.requirement()))indices.add(i);
            if(!indices.isEmpty()) {var e=input.freshIssues().get(indices.getFirst()).evidence();return new CommentDecision(o.commentId(),"open","Offline fixture: the authored defect is still reported.","present",e.path(),e.observedText(),indices);}
            if(o.originalPath()!=null&&o.originalPath().matches("/(claims|learningObjectives|outline)/.*")&&o.originalText()!=null&&!ProposalFields.containsText(ProposalFields.tree(input.proposal()),o.originalText()))
                return new CommentDecision(o.commentId(),"resolved","Offline fixture: the original criticized text was removed.","removed",null,null,List.of());
            return new CommentDecision(o.commentId(),"not_assessed","Offline fixture cannot confirm this change.","not_located",null,null,List.of());
        }).toList();
        return new AssistantMessage(Json.write(dev.sachin.speaking.agents.ReassessmentOutput.from(new Reassessment(decisions),input)));
    }
}
