package dev.sachin.speaking;

import java.util.*;
import dev.sachin.speaking.agents.*;
import dev.sachin.speaking.domain.StudioTypes.*;
import dev.sachin.speaking.domain.ReviewTracking.*;
import dev.sachin.speaking.support.Json;
import dev.sachin.speaking.validation.*;
import dev.sachin.speaking.workflow.*;
import org.junit.jupiter.api.Test;
import static org.assertj.core.api.Assertions.*;

class ClaimPreservationTest {
    private final SourceDocument source=new SourceDocument("s","Original","https://example.org/reference","Original supporting passage. Another documented behavior.");
    private final Finding original=new Finding("finding-1","Original fact","s","Original supporting passage.","No guarantee");
    private final Claim claim=new Claim("claim-3","Exact original claim",List.of("finding-1"));
    private TalkProposal originalProposal(List<Claim> claims,List<Finding> findings) {
        var brief=new Brief("Topic","Java developers",20,250,List.of(source));
        var report=new ResearchReport(new ResearchRequest(brief,List.of(),0),findings);
        return new TalkProposal(report,"Original title","Original abstract",List.of("First objective","Second objective"),List.of(new OutlineSection("Session",20,"Description")),claims);
    }
    private ResearchRequest focused(List<SourceDocument> sources,PreviousDraft previous) {
        return new ResearchRequest(new Brief("Topic","Java developers",20,250,sources),List.of(),0,"Change objective 2 only",previous,new DraftEditScope(List.of("/learningObjectives/1")));
    }
    private ProposalContent generated() {return new ProposalContent("Unwanted title","Unwanted abstract",List.of("Unwanted first","Requested objective"),List.of(new OutlineSection("Unwanted outline",20,"Changed")),List.of(new Claim("invented","Rewritten claim",List.of("finding-1"))));}
    private TalkProposal project(ResearchReport report) {
        var c=DraftEdits.apply(report.request(),generated());return new TalkProposal(report,c.title(),c.abstractText(),c.learningObjectives(),c.outline(),c.claims());
    }
    @Test void currentIdCollisionCannotReplaceThePriorPassageOrChangeClaims() {
        var previous=PreviousDraft.from(originalProposal(List.of(claim),List.of(original)));
        var different=new Finding("finding-1","Different fact","s","Another documented behavior.","");
        var report=ClaimPreservation.prepare(new ResearchReport(focused(List.of(source),previous),List.of(different)));
        assertThat(report.findings()).hasSize(2);assertThat(report.findings().getFirst()).isEqualTo(original);
        assertThat(report.findings().getLast().id()).isNotEqualTo(original.id());assertThat(report.findings().getLast().passage()).isEqualTo(different.passage());
        var p=project(report);assertThat(p.claims()).containsExactly(claim);
        assertThat(CitedClaims.from(p).getFirst().passages().getFirst().text()).isEqualTo(original.passage());
        assertThat(ProposalRules.evaluate(p,ProposalRules.defaults())).isEmpty();
    }
    @Test void exactClaimsSurviveOmissionReorderingAndAllUnrequestedModelChanges() {
        var second=new Claim("claim-8","Second exact claim",List.of("finding-1"));
        var previous=PreviousDraft.from(originalProposal(List.of(claim,second),List.of(original)));
        var request=focused(List.of(source),previous);
        for(var candidate:List.of(generated(),new ProposalContent("Bad","Bad",List.of("Bad","Requested"),generated().outline(),List.of()))) {
            assertThat(DraftEdits.apply(request,candidate).claims()).containsExactly(claim,second);
        }
        assertThat(Json.read(Json.write(request),ResearchRequest.class)).isEqualTo(request);
    }
    @Test void removedChangedOrReplacedSourcesNeverSilentlyRebindReservedReferences() {
        var previous=PreviousDraft.from(originalProposal(List.of(claim),List.of(original)));
        for(var sources:List.of(List.<SourceDocument>of(),List.of(new SourceDocument("s","Changed",source.url(),"Another documented behavior.")),List.of(new SourceDocument("s","Replaced","https://other.example/reference",source.text())))) {
            var collision=new Finding("finding-1","Fresh fact","s","Another documented behavior.","");
            var report=ClaimPreservation.prepare(new ResearchReport(focused(sources,previous),List.of(collision)));
            var p=project(report);assertThat(p.claims()).containsExactly(claim);assertThat(report.findings()).noneMatch(f->f.id().equals("finding-1"));
            assertThat(CitedClaims.from(p).getFirst().passages()).isEmpty();
            var issues=ProposalRules.evaluate(p,ProposalRules.defaults());assertThat(issues).anyMatch(i->i.code().equals("CITATION_REFERENCE"));
            assertThat(RevisionPolicy.respectingClaimPreservation(RevisionPolicy.allFeedback()).shouldRevise(new ReviewBundle(p,List.of(),issues))).isFalse();
            var candidate=new ProposalPackage(p,List.of(),issues,"NEEDS_REVIEW","",new ReviewHistory("l",1,"r",List.of()));
            assertThatThrownBy(()->candidate.decide(new ApprovalDecision(true,"Bypass"))).isInstanceOf(IllegalStateException.class);
        }
    }
    @Test void originallyMissingAndDuplicateFindingIdsCannotBeRepairedByAnAccidentalCurrentCollision() {
        var duplicated=new Finding("finding-1","Different fact","s","Another documented behavior.","");
        for(var findings:List.of(List.<Finding>of(),List.of(original,duplicated))) {
            var previous=PreviousDraft.from(originalProposal(List.of(claim),findings));
            var report=ClaimPreservation.prepare(new ResearchReport(focused(List.of(source),previous),List.of(original)));
            assertThat(report.findings()).noneMatch(f->f.id().equals("finding-1"));
            assertThat(ProposalRules.evaluate(project(report),ProposalRules.defaults())).anyMatch(i->i.code().equals("CITATION_REFERENCE"));
        }
    }
    @Test void duplicateClaimIdsRemainVisibleAsBlockersRatherThanBeingRenumbered() {
        var duplicate=new Claim(claim.id(),"Another exact claim",claim.findingIds());
        var previous=PreviousDraft.from(originalProposal(List.of(claim,duplicate),List.of(original)));
        var p=project(ClaimPreservation.prepare(new ResearchReport(focused(List.of(source),previous),List.of())));
        assertThat(p.claims()).containsExactly(claim,duplicate);
        assertThat(ProposalRules.evaluate(p,ProposalRules.defaults())).anyMatch(i->i.code().equals("CLAIM_ID"));
    }
    @Test void legacyFocusedRecordsRemainReadableButCannotApproveOrFabricateAClaimIdentity() {
        var old=new PreviousDraft("Title","Abstract",List.of("First","Second"),List.of(new OutlineSection("Session",20,"")),List.of(claim.text()));
        var request=Json.read(Json.write(focused(List.of(source),old)),ResearchRequest.class);assertThat(request.previousDraft().claimSnapshot()).isNull();
        assertThatThrownBy(()->ClaimPreservation.prepare(new ResearchReport(request,List.of(original)))).hasMessageContaining("fresh continuation");
        var p=new TalkProposal(new ResearchReport(request,List.of(original)),"Title","Abstract",old.learningObjectives(),old.outline(),List.of(claim));
        var pending=new ProposalPackage(p,List.of(),List.of(),"AWAITING_APPROVAL","",new ReviewHistory("l",1,"r",List.of()));
        assertThatThrownBy(()->pending.decide(new ApprovalDecision(true,"Resumed old checkpoint"))).hasMessageContaining("verifiable prior snapshot");
        assertThat(pending.decide(new ApprovalDecision(false,"Start fresh continuation")).status()).isEqualTo("RETURNED");
        assertThat(PreviousDraft.from(p).claimSnapshot().claims()).containsExactly(claim);
    }
    @Test void domainApprovalAlsoRejectsTamperedFocusedClaimsEvenWithACompleteCommentHistory() {
        var previous=PreviousDraft.from(originalProposal(List.of(claim),List.of(original)));
        var report=ClaimPreservation.prepare(new ResearchReport(focused(List.of(source),previous),List.of()));
        var p=new TalkProposal(report,"Title","Abstract",previous.learningObjectives(),previous.outline(),generated().claims());
        assertThatThrownBy(()->new ProposalPackage(p,List.of(),List.of(),"AWAITING_APPROVAL","",new ReviewHistory("l",1,"r",List.of())).decide(new ApprovalDecision(true,"Bypass"))).hasMessageContaining("exact preserved claims");
    }
}
