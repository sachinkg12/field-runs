import type { ReviewCheck,TalkProposal } from '../types';
import {checkLabels} from '../claimReview';

export function ReviewCheckCard({check,draft,onInspect}:{check:ReviewCheck;draft:TalkProposal;onInspect?:(id:string)=>void}) {
  return <section className="review-check"><div className="review-check-heading"><strong>{check.criterion}</strong><span className={`check-outcome check-${check.outcome}`}>{checkLabels[check.outcome] || check.outcome}</span></div><p>{check.explanation}</p>
    {!!check.claimIds?.length && <div className="review-references">{check.claimIds.map(id=>id==='proposal'?<span key={id}>Whole proposal</span>:draft.claims.some(c=>c.id===id)?onInspect?<button className="text-button" key={id} onClick={()=>onInspect(id)}>Inspect {id}</button>:<span key={id}>{id}</span>:<span key={id}>{id} (not in this draft)</span>)}</div>}
    {!!check.sourceIds?.length && <p className="review-source-links">Sources: {check.sourceIds.map(id=>{const source=draft.research.request.brief.sources.find(s=>s.id===id);return source?<span key={id}>{source.url?<a href={source.url} target="_blank" rel="noreferrer">{source.title}</a>:source.title} </span>:<span key={id}>{id} (not in this packet) </span>;})}</p>}
  </section>;
}
