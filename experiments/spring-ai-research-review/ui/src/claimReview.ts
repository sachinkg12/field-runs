import type { ReviewBundle, ReviewCheck, ReviewIssue, TalkProposal } from './types';

const reviewers:Record<string,string>={technical:'Technical reviewer',audience:'Audience reviewer',requirements:'Java requirements checks',human:'You'};
export const reviewerName=(role:string)=>reviewers[role] || role;
export const checkLabels:Record<string,string>={supported:'Supported',concern:'Needs attention',not_assessed:'Not assessed'};
export const claimLabels={supported:'Supported in review',concern:'Needs attention',partial:'Partly assessed',not_assessed:'Not assessed',pending:'Awaiting review'};
export type ClaimStatus=keyof typeof claimLabels;
export interface ClaimAssessment {
  status:ClaimStatus;
  checks:{reviewer:string;check:ReviewCheck}[];
  issues:ReviewIssue[];
  evidenceMatches:boolean;
}
export function issueApplies(issue:ReviewIssue,draft:TalkProposal,claimId:string) {
  const index=draft.claims.findIndex(c=>c.id===claimId);const claim=draft.claims[index];
  if(!claim)return false;
  return issue.claimId===claimId || claim.findingIds.includes(issue.claimId)
    || new RegExp(`^/claims/${index}(?:/|$)`).test(issue.evidence?.path || '');
}
export function assessClaim(draft:TalkProposal,review:ReviewBundle|undefined,claimId:string):ClaimAssessment {
  const claim=draft.claims.find(c=>c.id===claimId)!;
  const evidenceMatches=claim.findingIds.length>0 && claim.findingIds.every(id=>{
    const findings=draft.research.findings.filter(f=>f.id===id);if(findings.length!==1)return false;
    const finding=findings[0];const sources=draft.research.request.brief.sources.filter(s=>s.id===finding.sourceId);
    return sources.length===1 && !!finding.passage.trim() && sources[0].text.includes(finding.passage);
  });
  // A proposal-wide check does not establish a conclusion for every individual claim.
  const checks=review?.reviews.flatMap(r=>(r.checks || []).filter(check=>check.claimIds.includes(claimId)).map(check=>({reviewer:r.reviewer,check}))) || [];
  const issues=review?.issues.filter(issue=>issueApplies(issue,draft,claimId)) || [];
  const status:ClaimStatus=!review ? 'pending' : issues.length || !evidenceMatches || checks.some(c=>c.check.outcome==='concern') ? 'concern'
    : checks.some(c=>c.check.outcome==='supported') ? checks.every(c=>c.check.outcome==='supported') ? 'supported' : 'partial' : 'not_assessed';
  return {status,checks,issues,evidenceMatches};
}
