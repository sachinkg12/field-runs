package dev.sachin.speaking;

import java.util.*;
import dev.sachin.speaking.agents.*;
import dev.sachin.speaking.domain.ReviewTracking.*;
import dev.sachin.speaking.domain.StudioTypes.*;
import dev.sachin.speaking.support.Json;
import org.junit.jupiter.api.Test;
import org.springframework.ai.converter.BeanOutputConverter;
import tools.jackson.databind.JsonNode;
import static org.assertj.core.api.Assertions.*;

class NativeOutputContractTest {
    private ProposalContent current(){return new ProposalContent("Current","Abstract",List.of("Learn"),List.of(),List.of());}
    private ReassessmentInput input(){return new ReassessmentInput(current(),List.of(),List.of(),"",List.of(),"");}
    @Test void nativeWireSchemasRequireAllFieldsWithoutForcingNullIntoAString() {
        for(var schema:List.of(new BeanOutputConverter<>(ReviewOutput.class).getJsonSchema(),new BeanOutputConverter<>(ReassessmentOutput.class).getJsonSchema(),new BeanOutputConverter<>(CitationOutput.class).getJsonSchema()))check(Json.MAPPER.readTree(schema));
        var schema=Json.MAPPER.readTree(new BeanOutputConverter<>(ReviewOutput.class).getJsonSchema());
        assertThat(schema.at("/properties/issues/items/properties").has("targetKey")).isFalse();
        assertThat(schema.at("/properties/issues/items/properties/evidence/properties/exactReplacement/type").asString()).isEqualTo("boolean");
        var decisions=Json.MAPPER.readTree(new BeanOutputConverter<>(ReassessmentOutput.class).getJsonSchema()).at("/properties/decisions/items/properties");
        assertThat(decisions.has("status")).isFalse();assertThat(decisions.has("disposition")).isFalse();assertThat(decisions.has("resolution")).isTrue();
        assertThat(decisions.has("path")).isFalse();assertThat(decisions.has("currentClaimId")).isTrue();assertThat(decisions.has("presentationPath")).isTrue();
    }
    @Test void contradictoryOldResolvedAndNotLocatedReplyCannotBecomeAConfirmation() {
        var raw="{\"decisions\":[{\"commentId\":\"c\",\"status\":\"resolved\",\"disposition\":\"not_located\",\"explanation\":\"The current claim remains unsupported\",\"path\":\"/title\",\"relatedIssueIndices\":[]}]}";
        assertThatThrownBy(()->new BeanOutputConverter<>(ReassessmentOutput.class).convert(raw).assessment(input())).isInstanceOf(RuntimeException.class);
    }
    private void check(JsonNode node) {
        if(node.has("properties")) {
            var names=new HashSet<String>();node.get("properties").propertyNames().forEach(names::add);
            var required=new HashSet<String>();node.get("required").forEach(n->required.add(n.asString()));
            assertThat(required).isEqualTo(names);assertThat(node.get("additionalProperties").asBoolean()).isFalse();
        }
        if(node.isContainer())for(var child:node)check(child);
    }
    @Test void explicitWirePresencePreservesBothAbsentAndLiteralEmptyReplacement() {
        for(var expected:Arrays.asList(null,"","Required wording")) {
            var original=new ReviewAssessment("Assessed",List.of(),List.of(new ReviewIssue("X","proposal","blocking","Concern","Change",new ReviewEvidence("/title","Current",expected))));
            var converted=new BeanOutputConverter<>(ReviewOutput.class).convert(Json.write(ReviewOutput.from(original))).assessment(current());
            assertThat(converted).isEqualTo(original);
        }
        var original=new Reassessment(List.of(new CommentDecision("c","resolved","Removed the unsupported item","removed",null,null,List.of())));
        assertThat(new BeanOutputConverter<>(ReassessmentOutput.class).convert(Json.write(ReassessmentOutput.from(original))).assessment(input())).isEqualTo(original);
    }
    @Test void fallbackOutputCannotSilentlyLoseAnExplicitExactReplacement() {
        for(var field:List.of(",\"expectedText\":null","")) {
            var raw="{\"summary\":\"Reviewed\",\"checks\":[],\"issues\":[{\"code\":\"X\",\"claimId\":\"proposal\",\"severity\":\"blocking\",\"message\":\"Concern\",\"suggestedChange\":\"Replace\",\"evidence\":{\"path\":\"/title\",\"observedText\":\"Current\",\"exactReplacement\":true"+field+"}}]}";
            assertThatThrownBy(()->new BeanOutputConverter<>(ReviewOutput.class).convert(raw)).isInstanceOf(RuntimeException.class);
        }
    }
    @Test void fieldProofsAreAttachedFromCurrentDataAndInvalidPointersCannotPass() {
        var evidence=new ReviewOutput.Evidence("/title",false,"");
        var result=new ReviewOutput("Reviewed",List.of(),List.of(new ReviewOutput.Issue("X","proposal","blocking","Concern","Revise",evidence))).assessment(current());
        assertThat(result.issues().getFirst().evidence().observedText()).isEqualTo("Current");
        var decision=new ReassessmentOutput.Decision("comment",ReassessmentOutput.Resolution.resolved_current_field,"Confirmed","","/title",List.of());
        assertThat(new ReassessmentOutput(List.of(decision)).assessment(input()).decisions().getFirst().currentText()).isEqualTo("Current");
        var missing=new ReviewOutput("Reviewed",List.of(),List.of(new ReviewOutput.Issue("X","proposal","blocking","Concern","Revise",new ReviewOutput.Evidence("/missing",false,""))));
        assertThatThrownBy(()->missing.assessment(current())).isInstanceOf(IllegalStateException.class);
    }
    @Test void claimEvidenceBindsByCurrentIdentityInsteadOfTreatingItsNumberAsAnArrayIndex() {
        var content=new ProposalContent("Title","Abstract",List.of("Learn"),List.of(),List.of(new Claim("claim-3","The SYNC setting",List.of()),new Claim("claim-4","The HTTP transport",List.of())));
        var input=new ReassessmentInput(content,List.of(),List.of(),"",List.of(),"");
        var decision=new ReassessmentOutput.Decision("comment",ReassessmentOutput.Resolution.open_current_field,"The SYNC behavior remains unsupported","claim-3","",List.of());
        var result=new ReassessmentOutput(List.of(decision)).assessment(input).decisions().getFirst();
        assertThat(result.status()).isEqualTo(DecisionStatus.open);assertThat(result.path()).isEqualTo("/claims/0/text");assertThat(result.currentText()).isEqualTo("The SYNC setting");
        for(var invalid:List.of("/claims/1/text","claim-99","3")) {
            var wrong=new ReassessmentOutput.Decision("comment",ReassessmentOutput.Resolution.resolved_current_field,"Wrong target",invalid,"",List.of());
            assertThatThrownBy(()->new ReassessmentOutput(List.of(wrong)).assessment(input)).isInstanceOf(IllegalStateException.class);
        }
    }
}
