import { Check, Circle, LoaderCircle, ArrowRight, AlertCircle } from 'lucide-react';
import type { RunRecord } from '../types';
import {unresolvedRequired} from '../reviewHistory';

const stages = [
  { id: 'research', title: 'Research', description: 'Read the evidence', nodes: ['research', 'revise'] },
  { id: 'draft', title: 'Draft', description: 'Shape the proposal', nodes: ['draft'] },
  { id: 'reviews', title: 'Review', description: 'Review and confirm fixes', nodes: ['reviews', 'reconcile'] },
  { id: 'validate', title: 'Validate', description: 'Check original sources', nodes: ['checks', 'validate'] },
  { id: 'approval', title: 'Your approval', description: 'Make the final call', nodes: ['approval', 'finish'] },
];
export function WorkflowDiagram({ run, onSelect }: { run: RunRecord | null; onSelect: (stage: string) => void }) {
  const researchStart = run?.events.filter(e => e.type === 'NodeStartedEvent' && e.path === '' && e.message === 'Started research').at(-1)?.sequence || 0;
  const completed = new Set(run?.events.filter(e => e.sequence >= researchStart && e.type === 'NodeCompletedEvent' && e.path === '').map(e => e.message.replace('Completed ', '')) ?? []);
  const lastStarted = run?.events.filter(e => e.type === 'NodeStartedEvent' && e.path === '').at(-1)?.message.replace('Started ', '');
  const revisionEvent = run?.events.filter(e => e.type === 'StudioProgressEvent' && e.data && typeof e.data === 'object' && 'nextRevision' in e.data).at(-1);
  const revision = revisionEvent?.data as { nextRevision: number; maxRevisions: number; blockingIssues: number; advisoryIssues: number;unresolvedRequiredComments?:number } | undefined;
  const candidate=run?.pendingApproval || run?.result;
  const blockers = (candidate?.issues.filter(issue => issue.severity === 'blocking').length || 0)+unresolvedRequired(candidate?.reviewHistory)+(run?.pendingApproval&&!candidate?.reviewHistory?1:0);
  return <section className="workflow panel" aria-label="Agent workflow">
    <div className="section-label"><span>THE WORKFLOW</span><span>{run ? `${run.drafts.length ? `Draft ${run.drafts.length}` : 'Preparing first draft'} · ${run.mode === 'demo' ? 'Fixture responses' : 'Live model'}` : 'Five steps. Evidence at every stage.'}</span></div>
    {revision && <p className="workflow-revision" role="status">Revision {revision.nextRevision} of {revision.maxRevisions}: the previous draft had {revision.blockingIssues} blocking and {revision.advisoryIssues} advisory issue(s), with {revision.unresolvedRequiredComments||0} unresolved required comment(s). Research, drafting, and review run again before your review.</p>}
    <div className="workflow-track">{stages.map((stage, index) => {
      const needsChanges = stage.id === 'validate' && blockers > 0;
      const waiting = stage.id === 'approval' && run?.status === 'AWAITING_APPROVAL';
      const active = !waiting && run?.status === 'RUNNING' && stage.nodes.includes(lastStarted || '');
      const done = !active && !needsChanges && (stage.nodes.some(n => completed.has(n)) || (stage.id === 'approval' && run?.status === 'APPROVED'));
      return <div className="stage-wrap" key={stage.id}>
        <button className={`stage ${done ? 'done' : ''} ${active ? 'active' : ''} ${waiting || needsChanges ? 'waiting' : ''}`} onClick={() => onSelect(stage.id)} aria-label={`Inspect ${stage.title}`}>
          <span className="stage-symbol">{needsChanges ? <AlertCircle size={17}/> : done ? <Check size={17}/> : active ? <LoaderCircle size={17} className="spin"/> : <Circle size={14}/>}</span>
          <span><strong>{stage.title}</strong><small>{needsChanges ? 'Changes required' : waiting ? 'Waiting for you' : stage.description}</small></span>
        </button>{index < stages.length - 1 && <ArrowRight className="stage-arrow" size={16} aria-hidden="true"/>}
      </div>;
    })}</div>
  </section>;
}
