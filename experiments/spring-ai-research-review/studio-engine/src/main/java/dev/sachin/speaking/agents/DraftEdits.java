package dev.sachin.speaking.agents;

import dev.sachin.speaking.domain.StudioTypes.*;
import dev.sachin.speaking.support.Json;
import tools.jackson.databind.node.ArrayNode;
import tools.jackson.databind.node.ObjectNode;

/** Apply chosen presentation edits while keeping prior claims exactly. */
public final class DraftEdits {
    private DraftEdits() {}
    public static ProposalContent apply(ResearchRequest request,ProposalContent candidate) {
        if(request.editScope()==null)return candidate;
        var original=(ObjectNode)Json.MAPPER.readTree(Json.write(request.previousDraft()));
        original.remove("claimSnapshot");
        var generated=Json.MAPPER.readTree(Json.write(candidate));
        original.set("claims",Json.MAPPER.readTree(Json.write(ClaimPreservation.snapshot(request).claims())));
        for(var path:request.editScope().editablePaths()) {
            var selected=generated.at(path);
            if(selected.isMissingNode() || selected.isNull())throw new IllegalStateException("The model omitted a selected editable field");
            int split=path.lastIndexOf('/');var parent=original.at(path.substring(0,split));var key=path.substring(split+1);
            if(parent instanceof ObjectNode object)object.set(key,selected);
            else if(parent instanceof ArrayNode array)array.set(Integer.parseInt(key),selected);
            else throw new IllegalStateException("Editable field has no previous draft location");
        }
        return Json.read(original.toString(),ProposalContent.class);
    }
}
