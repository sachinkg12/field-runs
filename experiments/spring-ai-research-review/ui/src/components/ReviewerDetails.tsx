import type { ReviewReport, TalkProposal } from '../types';
import {reviewerName} from '../claimReview';
import {ReviewCheckCard} from './ReviewCheckCard';

export function ReviewerDetails({report,draft,onInspect}:{report:ReviewReport;draft:TalkProposal;onInspect:(id:string)=>void}) {
  return <article className="reviewer-report">
    <div className="reviewer-summary"><span className="reviewer-avatar">{report.reviewer.charAt(0).toUpperCase()}</span><div><strong>{reviewerName(report.reviewer)}</strong><p>{report.issues.length} actionable issue(s) · Draft {draft.research.request.revision+1}</p></div></div>
    {report.summary ? <p className="review-assessment">{report.summary}</p> : <p className="field-help">This saved review has no detailed assessment. Its original issues are shown below.</p>}
    {!!report.checks?.length && <div className="review-checks">{report.checks.map((check,index)=><ReviewCheckCard key={index} check={check} draft={draft} onInspect={onInspect}/>)}</div>}
    <details className="raw-review"><summary>View saved assessment JSON</summary><pre>{JSON.stringify({summary:report.summary || null,checks:report.checks || [],issues:report.issues,claimSupport:report.claimSupport||[]},null,2)}</pre></details>
  </article>;
}
