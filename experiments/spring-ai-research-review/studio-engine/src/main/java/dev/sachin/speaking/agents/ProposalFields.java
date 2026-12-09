package dev.sachin.speaking.agents;

import dev.sachin.speaking.domain.StudioTypes.*;
import dev.sachin.speaking.support.Json;
import tools.jackson.databind.JsonNode;

/** Current-field snapshots used to validate review citations and display changes. */
public final class ProposalFields {
    private ProposalFields() {}
    public static ProposalContent content(TalkProposal p){return new ProposalContent(p.title(),p.abstractText(),p.learningObjectives(),p.outline(),p.claims());}
    public static JsonNode tree(ProposalContent p){return Json.MAPPER.readTree(Json.write(p));}
    public static String text(JsonNode value){return value.isString()?value.asString():value.toString();}
    public static JsonNode node(ProposalContent p,String path){
        if(path==null||!path.isEmpty()&&!path.startsWith("/"))throw new IllegalStateException("Select a current proposal field with a JSON Pointer");
        JsonNode value;try{value=tree(p).at(path);}catch(IllegalArgumentException malformed){throw new IllegalStateException("Malformed current-field JSON Pointer");}
        if(value.isMissingNode()||value.isNull())throw new IllegalStateException("The selected current proposal field does not exist");
        return value;
    }
    public static String at(ProposalContent p,String path){return text(node(p,path));}
    public static boolean containsText(JsonNode value,String text){
        if(value.isString())return value.asString().contains(text);
        if(value.isContainer())for(var child:value)if(containsText(child,text))return true;
        return false;
    }
}
