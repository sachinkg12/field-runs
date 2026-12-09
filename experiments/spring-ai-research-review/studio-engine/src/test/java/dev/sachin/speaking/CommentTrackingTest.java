package dev.sachin.speaking;

import java.util.*;
import dev.sachin.speaking.agents.*;
import dev.sachin.speaking.domain.ReviewTracking.*;
import dev.sachin.speaking.domain.StudioTypes.*;
import dev.sachin.speaking.support.Json;
import dev.sachin.speaking.workflow.*;
import org.junit.jupiter.api.Test;
import org.springframework.ai.agent.test.ScriptedChatModel;
import static org.assertj.core.api.Assertions.*;

class CommentTrackingTest {
    TalkProposal proposal(ReviewHistory history,int revision,String text) {
        var source=new SourceDocument("source","Original","","SELECTED original passage. UNLINKED page context.");
        var request=new ResearchRequest(new Brief("Topic","Java developers",20,250,List.of(source)),List.of(),revision,"",null,null,history);
        return new TalkProposal(new ResearchReport(request,List.of(new Finding("f","PARAPHRASE not evidence","source","SELECTED original passage.","Limited example"))),"Title","Abstract",List.of("Learn"),List.of(new OutlineSection("Example",20,"Example")),List.of(new Claim("c",text,List.of("f"))));
    }
    ReviewIssue issue(String text) {return new ReviewIssue("SUPPORT","c","blocking","Citation is insufficient","Narrow this claim",new ReviewEvidence("/claims/0/text",text,null));}
    ReviewBundle bundle(ReviewHistory history,int revision,String text,List<ReviewIssue> issues) {
        var p=proposal(history,revision,text);return new ReviewBundle(p,List.of(new ReviewReport(p,"technical",issues)),issues,null,List.of());
    }
    ReviewHistory raised() {return CommentLedger.reconcile(bundle(null,0,"Overclaim",List.of(issue("Overclaim"))),List.of(),"run",RevisionPolicy.allFeedback()).reviewHistory();}
    ReviewerReassessment decision(ReviewHistory h,String status,String text) {return new ReviewerReassessment("technical",List.of(new CommentDecision(h.comments().getFirst().id(),status,"Current evidence checked","present","/claims/0/text",text,List.of())),true);}
    @Test void emptyFreshReviewDoesNotClosePriorCommentAndBlocksApproval() {
        var h=raised();var current=CommentLedger.reconcile(bundle(h,1,"Narrow claim",List.of()),List.of(),"run",RevisionPolicy.allFeedback());
        assertThat(current.reviewHistory().comments()).hasSize(1);
        assertThat(current.reviewHistory().comments().getFirst().id()).isEqualTo(h.comments().getFirst().id());
        assertThat(current.reviewHistory().comments().getFirst().latest().status()).isEqualTo("not_assessed");
        assertThat(current.hasBlockingIssues()).isTrue();
        assertThatThrownBy(()->new ProposalPackage(current.proposal(),current.reviews(),current.issues(),"NEEDS_REVIEW","",current.reviewHistory()).decide(new ApprovalDecision(true,""))).isInstanceOf(IllegalStateException.class);
    }
    @Test void ownerCanKeepAClaimOpenEvenWhenTheFreshReviewPassesAndThenConfirmItsRevision() {
        var h=raised();var current=bundle(h,1,"Overclaim",List.of());var id=h.comments().getFirst().id();
        var pending=new ReassessmentOutput(List.of(new ReassessmentOutput.Decision(id,ReassessmentOutput.Resolution.open_current_field,"The selected passage only names the setting; the claimed runtime effect remains unsupported.","c","",List.of())));
        var confirmation=CommentReassessmentAgent.create(new ScriptedChatModel().reply(Json.write(pending)),"technical").result(CommentLedger.input(current,"technical","run")).output();
        var open=CommentLedger.reconcile(current,List.of(confirmation),"run",RevisionPolicy.allFeedback());
        assertThat(open.hasBlockingIssues()).isTrue();assertThat(open.reviewHistory().comments()).hasSize(1);assertThat(open.reviewHistory().comments().getFirst().latest().status()).isEqualTo("open");
        assertThat(CommentLedger.feedback(open)).anySatisfy(i->assertThat(i.message()).contains("runtime effect remains unsupported"));
        var revised=bundle(open.reviewHistory(),2,"Only the setting is documented",List.of());
        var completed=new ReassessmentOutput(List.of(new ReassessmentOutput.Decision(id,ReassessmentOutput.Resolution.resolved_current_field,"The current claim now states only the documented setting and no longer asserts runtime effects.","c","",List.of())));
        var rechecked=CommentReassessmentAgent.create(new ScriptedChatModel().reply(Json.write(completed)),"technical").result(CommentLedger.input(revised,"technical","run")).output();
        var resolved=CommentLedger.reconcile(revised,List.of(rechecked),"run",RevisionPolicy.allFeedback());
        assertThat(resolved.hasBlockingIssues()).isFalse();assertThat(resolved.reviewHistory().comments().getFirst().id()).isEqualTo(id);assertThat(resolved.reviewHistory().comments().getFirst().history()).hasSize(3);
    }
    @Test void invalidOwnerResponseKeepsItsValidationReasonVisibleWithoutClosingTheComment() {
        var h=raised();var id=h.comments().getFirst().id();
        var rejected=new ReviewerReassessment("technical",List.of(new CommentDecision(id,"not_assessed","Reviewer output rejected: no current field was selected","not_located",null,null,List.of())),false);
        var current=CommentLedger.reconcile(bundle(h,1,"Overclaim",List.of()),List.of(rejected),"run",RevisionPolicy.allFeedback());
        assertThat(current.hasBlockingIssues()).isTrue();assertThat(current.reviewHistory().comments().getFirst().latest().explanation()).contains("no current field was selected");assertThat(current.reviewHistory().comments().getFirst().latest().confirmedBy()).isNull();
    }
    @Test void ownerConfirmationPreservesBeforeAfterAndLaterRegressionReopensSameComment() {
        var h=raised();var resolved=CommentLedger.reconcile(bundle(h,1,"Narrow claim",List.of()),List.of(decision(h,"resolved","Narrow claim")),"run",RevisionPolicy.allFeedback()).reviewHistory();
        assertThat(resolved.hasUnresolvedRequired()).isFalse();var comment=resolved.comments().getFirst();
        assertThat(comment.beforeText()).isEqualTo("Overclaim");assertThat(comment.latest().afterText()).isEqualTo("Narrow claim");assertThat(comment.latest().confirmedBy()).isEqualTo("technical");
        var stillOpen=new CommentDecision(comment.id(),"open","The claim has regressed","present","/claims/0/text","Overclaim",List.of(0));
        var reopened=CommentLedger.reconcile(bundle(resolved,2,"Overclaim",List.of(issue("Overclaim"))),List.of(new ReviewerReassessment("technical",List.of(stillOpen),true)),"run",RevisionPolicy.allFeedback()).reviewHistory();
        assertThat(reopened.hasUnresolvedRequired()).isTrue();assertThat(reopened.comments()).hasSize(1);assertThat(reopened.comments().getFirst().history()).hasSize(3);
        assertThat(reopened.comments().getFirst().id()).isEqualTo(comment.id());
    }
    @Test void omittedDecisionsRetryOnceThenRemainUnconfirmedThroughActualAgent() {
        var h=raised();var input=CommentLedger.input(bundle(h,1,"Narrow claim",List.of()),"technical","run");
        var model=new ScriptedChatModel().reply("{\"decisions\":[]}").reply("{\"decisions\":[]}");
        var output=CommentReassessmentAgent.create(model,"technical").result(input).output();
        assertThat(output.confirmed()).isFalse();assertThat(output.decisions()).hasSize(1);assertThat(output.decisions().getFirst().status()).isEqualTo(DecisionStatus.not_assessed);assertThat(model.getPrompts()).hasSize(2);
    }
    @Test void unknownDuplicateStaleAndInvalidRemovalEvidenceCannotCloseComments() {
        var h=raised();var input=CommentLedger.input(bundle(h,1,"Overclaim",List.of()),"technical","run");var id=h.comments().getFirst().id();
        for(var decisions:List.of(
            List.of(new CommentDecision("invented","resolved","Checked","present","/claims/0/text","Overclaim",List.of())),
            List.of(new CommentDecision(id,"resolved","Checked","present","/claims/0/text","Stale text",List.of())),
            List.of(new CommentDecision(id,"resolved","Removed","removed",null,null,List.of())),
            List.of(new CommentDecision(id,"resolved","No proof","not_located",null,null,List.of())),
            List.of(new CommentDecision(id,"not_applied","Defer required","present","/claims/0/text","Overclaim",List.of())),
            List.of(new CommentDecision(id,"resolved","Checked","present","/claims/0/text","Overclaim",List.of()),new CommentDecision(id,"resolved","Checked","present","/claims/0/text","Overclaim",List.of()))))
            assertThatThrownBy(()->CommentReassessmentAgent.validate(input,new Reassessment(decisions))).isInstanceOf(IllegalStateException.class);
    }
    @Test void confirmedRemovalRequiresOldTextToBeAbsentAndCannotUseAnUnrelatedField() {
        var h=raised();var input=CommentLedger.input(bundle(h,1,"Narrow claim",List.of()),"technical","run");var id=h.comments().getFirst().id();
        assertThatCode(()->CommentReassessmentAgent.validate(input,new Reassessment(List.of(new CommentDecision(id,"resolved","Removed the guarantee","removed",null,null,List.of()))))).doesNotThrowAnyException();
        assertThatThrownBy(()->CommentReassessmentAgent.validate(input,new Reassessment(List.of(new CommentDecision(id,"resolved","Changed title","present","/title","Title",List.of()))))).isInstanceOf(IllegalStateException.class);
    }
    @Test void continuationAndForkIdentitiesAreStableAndOldConfirmationsDoNotClearNewRound() {
        var h=raised();var p=proposal(h,0,"Overclaim");
        var history=CommentLedger.continueWith(new ProposalPackage(p,List.of(),List.of(),"RETURNED","",h),"parent","Use a smaller example",new DraftEditScope(List.of("/learningObjectives/0")));
        assertThat(history.comments()).hasSize(2);assertThat(history.comments().getLast().beforeText()).isEqualTo("Learn");assertThat(history.comments().getLast().reviewer()).isEqualTo("audience");
        var first=CommentLedger.reconcile(bundle(null,0,"Overclaim",List.of(issue("Overclaim"))),List.of(),"fork-a",RevisionPolicy.allFeedback());
        var replay=CommentLedger.reconcile(bundle(null,0,"Overclaim",List.of(issue("Overclaim"))),List.of(),"fork-a",RevisionPolicy.allFeedback());
        var other=CommentLedger.reconcile(bundle(null,0,"Overclaim",List.of(issue("Overclaim"))),List.of(),"fork-b",RevisionPolicy.allFeedback());
        assertThat(first.reviewHistory()).isEqualTo(replay.reviewHistory());assertThat(first.reviewHistory().comments().getFirst().id()).isNotEqualTo(other.reviewHistory().comments().getFirst().id());
    }
    @Test void javaChecksConfirmOwnResolutionAndDoNotClaimAModelConfirmedIt() {
        var p=proposal(null,0,"Claim");var defect=new ReviewIssue("DURATION","outline","blocking","Wrong time","Fix duration");
        var first=CommentLedger.reconcile(new ReviewBundle(p,List.of(),List.of(defect),null,List.of(defect)),List.of(),"run",RevisionPolicy.allFeedback());
        var current=CommentLedger.reconcile(new ReviewBundle(proposal(first.reviewHistory(),1,"Claim"),List.of(),List.of(),null,List.of()),List.of(),"run",RevisionPolicy.allFeedback());
        assertThat(current.reviewHistory().hasUnresolvedRequired()).isFalse();assertThat(current.reviewHistory().comments().getFirst().latest().confirmedBy()).isEqualTo("requirements");
    }
    @Test void legacyPendingPackageCannotBeApprovedWithoutCurrentTracking() {
        assertThatThrownBy(()->new ProposalPackage(proposal(null,0,"Claim"),List.of(),List.of(),"AWAITING_APPROVAL","").decide(new ApprovalDecision(true,""))).isInstanceOf(IllegalStateException.class);
    }
    @Test void fixingOneOfTwoSameCodeJavaDefectsConfirmsOnlyItsOwnTarget() {
        var p=proposal(null,0,"Claim");
        var a=new ReviewIssue("SOURCE_PASSAGE","finding-1","blocking","Bad A","Fix A",null,"source:A");
        var b=new ReviewIssue("SOURCE_PASSAGE","finding-2","blocking","Bad B","Fix B",null,"source:B");
        var first=CommentLedger.reconcile(new ReviewBundle(p,List.of(),List.of(a,b),null,List.of(a,b)),List.of(),"run",RevisionPolicy.allFeedback());
        var movedB=new ReviewIssue("SOURCE_PASSAGE","finding-1","blocking","Bad B","Fix B",null,"source:B");
        var current=CommentLedger.reconcile(new ReviewBundle(proposal(first.reviewHistory(),1,"Claim"),List.of(),List.of(movedB),null,List.of(movedB)),List.of(),"run",RevisionPolicy.allFeedback());
        assertThat(current.reviewHistory().comments()).hasSize(2);
        assertThat(current.reviewHistory().comments().get(0).latest().status()).isEqualTo("resolved");
        assertThat(current.reviewHistory().comments().get(1).latest().status()).isEqualTo("open");
        assertThat(current.reviewHistory().comments().get(1).latest().currentIssue().targetKey()).isEqualTo("source:B");
    }
    @Test void regeneratedFindingIdsCannotIdentifyAnOlderJavaCommentWithoutATargetKey() {
        var a=new ReviewIssue("SOURCE_PASSAGE","finding-1","blocking","Bad old A","Fix A");
        var first=CommentLedger.reconcile(new ReviewBundle(proposal(null,0,"Claim"),List.of(),List.of(a),null,List.of(a)),List.of(),"run",RevisionPolicy.allFeedback());
        var b=new ReviewIssue("SOURCE_PASSAGE","finding-1","blocking","Bad new B","Fix B",null,"source:B");
        var current=CommentLedger.reconcile(new ReviewBundle(proposal(first.reviewHistory(),1,"Claim"),List.of(),List.of(b),null,List.of(b)),List.of(),"run",RevisionPolicy.allFeedback());
        assertThat(current.reviewHistory().comments().getFirst().latest().status()).isEqualTo("not_assessed");
        assertThat(current.reviewHistory().comments().getFirst().latest().currentIssue()).isNull();assertThat(current.hasBlockingIssues()).isTrue();
    }
    @Test void humanReplacementCannotBeConfirmedByRemovalOrByCitingAnotherField() {
        var p=proposal(null,0,"Claim");var h=CommentLedger.continueWith(new ProposalPackage(p,List.of(),List.of(),"RETURNED",""),"parent","Replace objective one with the requested text",new DraftEditScope(List.of("/learningObjectives/0")));
        var input=CommentLedger.input(bundle(h,1,"Claim",List.of()),"audience","next");var id=h.comments().getFirst().id();
        assertThatThrownBy(()->CommentReassessmentAgent.validate(input,new Reassessment(List.of(new CommentDecision(id,"resolved","Old wording removed","removed",null,null,List.of()))))).isInstanceOf(IllegalStateException.class);
        assertThatThrownBy(()->CommentReassessmentAgent.validate(input,new Reassessment(List.of(new CommentDecision(id,"resolved","Title checked","present","/title","Title",List.of()))))).isInstanceOf(IllegalStateException.class);
    }
    @Test void humanArrayScopesRequireTheWholeCurrentArrayAndCanActuallyResolve() {
        var p=proposal(null,0,"Claim");
        for(var path:List.of("/outline","/learningObjectives")) {
            var h=CommentLedger.continueWith(new ProposalPackage(p,List.of(),List.of(),"RETURNED",""),"parent","Improve the selected content",new DraftEditScope(List.of(path)));
            var bundle=bundle(h,1,"Claim",List.of());var input=CommentLedger.input(bundle,"audience","next");var id=h.comments().getFirst().id();
            var decision=new CommentDecision(id,"resolved","Reviewed all selected content and confirmed the requested changes","present",path,ProposalFields.at(input.proposal(),path),List.of());
            var model=new ScriptedChatModel().reply(Json.write(ReassessmentOutput.from(new Reassessment(List.of(decision)))));
            var output=CommentReassessmentAgent.create(model,"audience").result(input).output();
            assertThat(CommentLedger.reconcile(bundle,List.of(output),"next",RevisionPolicy.allFeedback()).reviewHistory().hasUnresolvedRequired()).isFalse();
            assertThatThrownBy(()->CommentReassessmentAgent.validate(input,new Reassessment(List.of(new CommentDecision(id,"resolved","Only checked title","present","/title","Title",List.of()))))).isInstanceOf(IllegalStateException.class);
        }
    }
    @Test void humanScopeBindsInJavaAndWholeProposalProofCannotBeReplacedByOneClaim() {
        var p=proposal(null,0,"Claim");
        for(var scope:Arrays.asList(null,new DraftEditScope(List.of("/learningObjectives/0")))) {
            var h=CommentLedger.continueWith(new ProposalPackage(p,List.of(),List.of(),"RETURNED",""),"parent","Apply the requested change",scope);
            var b=bundle(h,1,"Claim",List.of());var in=CommentLedger.input(b,"audience","next");var id=h.comments().getFirst().id();
            var raw=new ReassessmentOutput(List.of(new ReassessmentOutput.Decision(id,ReassessmentOutput.Resolution.resolved_current_field,"Reviewed every requested change in the selected scope","wrong-old-claim","/title",List.of())));
            var model=new ScriptedChatModel().reply(Json.write(raw));
            var assessed=CommentReassessmentAgent.create(model,"audience").result(in).output();
            var decision=assessed.decisions().getFirst();String expected=scope==null?"":"/learningObjectives/0";
            assertThat(decision.path()).isEqualTo(expected);assertThat(decision.currentText()).isEqualTo(ProposalFields.at(in.proposal(),expected));
            assertThat(CommentLedger.reconcile(b,List.of(assessed),"next",RevisionPolicy.allFeedback()).hasBlockingIssues()).isFalse();
            var forged=new CommentDecision(id,"resolved","Checked one unrelated field","present","/claims/0/text","Claim",List.of());
            assertThatThrownBy(()->CommentReassessmentAgent.validate(in,new Reassessment(List.of(forged)))).isInstanceOf(IllegalStateException.class);
        }
    }
    @Test void onlyExplicitHumanReplacementCanRetireAnEarlierRequestWhoseFieldDisappeared() {
        var p=proposal(null,0,"Claim");
        var human=new ReviewComment("old-human","human","audience",new ReviewIssue("HUMAN_REQUEST","proposal","blocking","Change objective two","Use an exact replacement"),"parent",1,"/learningObjectives/1","Old second objective",true,List.of());
        var h=new ReviewHistory("parent",1,"parent",List.of(human));var previous=new ProposalPackage(p,List.of(),List.of(),"RETURNED","",h);
        var inherited=CommentLedger.continueWith(previous,"parent","",null,false);
        assertThat(CommentLedger.reconcile(bundle(inherited,1,"Claim",List.of()),List.of(),"next",RevisionPolicy.allFeedback()).hasBlockingIssues()).isTrue();
        var replaced=CommentLedger.continueWith(previous,"parent","",null,true);
        var current=CommentLedger.reconcile(bundle(replaced,1,"Claim",List.of()),List.of(),"next",RevisionPolicy.allFeedback());
        assertThat(current.hasBlockingIssues()).isFalse();assertThat(CommentLedger.input(current,"audience","next").obligations()).isEmpty();
        var saved=current.reviewHistory().comments().getFirst();assertThat(saved.issue()).isEqualTo(human.issue());assertThat(saved.latest().status()).isEqualTo("superseded");assertThat(saved.latest().confirmedBy()).isEqualTo("human");assertThat(saved.required()).isFalse();
        var technical=raised().comments().getFirst();var mixed=new ReviewHistory("parent",1,"parent",List.of(human,technical));
        var untouched=CommentLedger.continueWith(new ProposalPackage(p,List.of(),List.of(),"RETURNED","",mixed),"parent","",null,true);
        assertThat(untouched.comments().get(1)).isEqualTo(technical);assertThat(untouched.hasUnresolvedRequired()).isTrue();
    }
    @Test void technicalModelNeverSeesUnlinkedPageContextOrFindingParaphrase() {
        var assessment=new CitationAssessment("Insufficient selected support",List.of(new ClaimSupport("c","unsupported","The selected text establishes no registration behavior",List.of())));
        var model=new ScriptedChatModel().reply(Json.write(CitationOutput.from(assessment)));var output=CitedClaimReviewer.create(model,"technical","Review").result(proposal(null,0,"Automatic registration")).output();
        var prompt=String.join("\n",model.getPrompts().getFirst().getInstructions().stream().map(m->m.getText()).toList());
        assertThat(prompt).contains("SELECTED original passage.").doesNotContain("UNLINKED page context","PARAPHRASE not evidence");
        assertThat(output.issues()).hasSize(1);assertThat(output.issues().getFirst().evidence().path()).isEqualTo("/claims/0/text");
    }
    @Test void missingClaimCoverageOrQuoteFromAnotherClaimCannotPassCitationValidation() {
        var input=new CitationInput(List.of(new CitedClaim("c","Claim",List.of(new Passage("f","s","Selected passage","")))),"");
        for(var result:List.of(new CitationAssessment("Missing",List.of()),new CitationAssessment("Unquoted",List.of(new ClaimSupport("c","supported","Checked",List.of()))),new CitationAssessment("Wrong passage",List.of(new ClaimSupport("c","supported","Checked",List.of(new CitationQuote("other","Selected passage")))))))
            assertThatThrownBy(()->CitedClaimReviewer.validate(input,result)).isInstanceOf(IllegalStateException.class);
    }
    @Test void reviewerSelectsOnlyLinkedIdsAndJavaAttachesTheUnchangedOriginalQuotation() {
        String original="First original paragraph.\n\n  Code with exact whitespace and \"quotes\".";
        var input=new CitationInput(List.of(new CitedClaim("c","Claim",List.of(new Passage("linked","s",original,"")))),"");
        var selected=new CitationOutput("Checked",List.of(new CitationOutput.Assessment("c",CitationOutput.Outcome.supported,"The linked original text supports the claim",List.of("linked"))));
        var result=selected.assessment(input);CitedClaimReviewer.validate(input,result);
        assertThat(result.claims().getFirst().evidence().getFirst().quote()).isEqualTo(original);
        var unknown=new CitationOutput("Checked",List.of(new CitationOutput.Assessment("c",CitationOutput.Outcome.supported,"A different passage",List.of("unlinked"))));
        assertThatThrownBy(()->unknown.assessment(input)).isInstanceOf(IllegalStateException.class).hasMessageContaining("unlinked evidence ID");
    }
}
