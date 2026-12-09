import type { ReviewBundle,TalkProposal } from '../types';
import {assessClaim,claimLabels,reviewerName} from '../claimReview';
import {ReviewCheckCard} from './ReviewCheckCard';

export function ClaimInspection({draft,review,claimId}:{draft:TalkProposal;review?:ReviewBundle;claimId:string}) {
  const claim=draft.claims.find(c=>c.id===claimId);if(!claim)return null;
  const assessment=assessClaim(draft,review,claimId);
  return <section className="claim-inspection" aria-label="Selected claim assessment"><p className="eyebrow">DRAFT {draft.research.request.revision+1}</p><h3>Proposed claim</h3><p className="proposed-claim">{claim.text}</p>
    <span className={`claim-status claim-${assessment.status}`}>{claimLabels[assessment.status]}</span>
    <p className="citation-verdict"><strong>Citation check:</strong> {assessment.evidenceMatches?'Linked passages match the original source text.':'Linked evidence is missing, ambiguous, or does not match the original source text.'}</p>
    <h4>What reviewers checked</h4>{assessment.checks.length?assessment.checks.map(({reviewer,check},i)=><div className="claim-review-check" key={i}><p className="field-help">{reviewerName(reviewer)}</p><ReviewCheckCard check={check} draft={draft}/></div>):<p className="field-help">{review?'No claim-specific assessment was saved. Proposal-wide checks are available under Reviews.':'This draft has not been reviewed yet.'}</p>}
    {review?.reviews.flatMap(report=>(report.claimSupport||[]).filter(support=>support.claimId===claimId).flatMap(support=>support.evidence.map((proof,index)=><div className="review-evidence" key={`${report.reviewer}-${index}`}><strong>Reviewer-cited passage ({proof.findingId})</strong><blockquote>{proof.quote}</blockquote></div>)))}
    {!!assessment.issues.length&&<div className="claim-objections"><h4>Objections to resolve</h4>{assessment.issues.map((issue,i)=><article key={i}><strong>{issue.severity}: {issue.message}</strong><p>{issue.suggestedChange}</p></article>)}</div>}
    <p className="field-help">Reviewer support is a judgment, not proof. Check the selected passages below against the claim.</p>
  </section>;
}
