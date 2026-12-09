import { useEffect, useRef, useState } from 'react';
import { Plus, X, Upload, ArrowRight, Trash2 } from 'lucide-react';
import { startRun } from '../api';
import type { Brief, RunRecord, StudioConfig } from '../types';
import {useRequestScope} from '../useRequestScope';

export function NewProposalDialog({ config, initialBrief, sessionId, continuationOf, initialScenarioId, initialRequestedChanges, initialObjectives, open, onClose, onCreated }: { config: StudioConfig; initialBrief?: Brief; sessionId?: string; continuationOf?: string; initialScenarioId?: string; initialRequestedChanges?: string; initialObjectives?: string[]; open: boolean; onClose: () => void; onCreated: (run: RunRecord) => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [brief, setBrief] = useState<Brief>(initialBrief || config.sampleBrief);
  const [scenario, setScenario] = useState(config.mode === 'demo' ? 'review-loop' : 'standard');
  const [requestedChanges,setRequestedChanges] = useState(initialRequestedChanges || '');
  const [editPath,setEditPath] = useState('');
  const [replaceHumanRequests,setReplaceHumanRequests]=useState(false);
  const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  const requests=useRequestScope(open?'proposal-dialog':null);
  // Streaming updates in the parent must never overwrite edits in an open form.
  useEffect(() => { if (open && !dialog.current?.open) { setBrief(initialBrief || config.sampleBrief); setScenario(initialScenarioId || (config.mode === 'demo' ? 'review-loop' : 'standard')); setRequestedChanges(initialRequestedChanges || ''); setEditPath(''); setReplaceHumanRequests(false); setError('');setBusy(false); dialog.current?.showModal(); } else if (!open) dialog.current?.close(); }, [open]);
  function editSource(index: number, values: Partial<Brief['sources'][number]>) { setBrief(b => ({ ...b, sources: b.sources.map((s, i) => i === index ? { ...s, ...values } : s) })); }
  async function submit(e: React.FormEvent) {
    e.preventDefault();const current=requests.begin(); setBusy(true); setError('');
    try { const run = await startRun(brief, scenario, sessionId, requestedChanges, continuationOf, editPath ? {editablePaths:[editPath]} : undefined,replaceHumanRequests);if(current()){onCreated(run); onClose();} } catch (e) {if(current())setError((e as Error).message); } finally {if(current())setBusy(false); }
  }
  return <dialog ref={dialog} className="proposal-dialog" onCancel={onClose} aria-labelledby="new-proposal-title">
    <form onSubmit={submit}>
      <div className="dialog-heading"><div><span className="eyebrow">{sessionId ? 'CONTINUE THE CONVERSATION' : 'START WITH A QUESTION'}</span><h2 id="new-proposal-title">{sessionId ? 'Continue this proposal' : 'Prepare a new proposal'}</h2></div><button className="icon-button" type="button" onClick={onClose} aria-label="Close new proposal"><X size={20}/></button></div>
      <p className="muted">Give the agents a topic and the sources they can use. You make the final call.</p>
      <label>Topic<input required maxLength={200} value={brief.topic} onChange={e => setBrief({ ...brief, topic: e.target.value })}/></label>
      <label>Audience<input required maxLength={400} value={brief.audience} onChange={e => setBrief({ ...brief, audience: e.target.value })}/></label>
      <div className="form-grid"><label>Session duration <span className="muted">(minutes)</span><input type="number" required min={5} max={180} value={brief.durationMinutes} onChange={e => setBrief({ ...brief, durationMinutes: +e.target.value })}/></label><label>Abstract word limit<input type="number" required min={100} max={1000} value={brief.abstractWordLimit} onChange={e => setBrief({ ...brief, abstractWordLimit: +e.target.value })}/></label></div>
      <label>{sessionId ? 'Requested changes (optional)' : 'Additional instructions (optional)'}<textarea rows={3} maxLength={4000} value={requestedChanges} onChange={e => setRequestedChanges(e.target.value)}/><span className="field-help">These instructions are included in the new research and writing request.</span></label>
      {continuationOf&&<div><label className="checkbox-label"><input type="checkbox" checked={replaceHumanRequests} onChange={e=>setReplaceHumanRequests(e.target.checked)}/> Replace earlier human requests</label><p className="field-help">Use this when your new instructions supersede earlier requests, such as reducing the number of objectives. Remove outdated wording from Requested changes above. Earlier requests remain in history as superseded by you; reviewer objections still require review.</p></div>}
      {continuationOf && <label>Edit scope<select aria-label="Edit scope" value={editPath} onChange={e=>setEditPath(e.target.value)}><option value="">Whole proposal</option><option value="/title">Title only</option><option value="/abstractText">Abstract only</option><option value="/outline">Outline only</option><option value="/learningObjectives">All learning objectives only</option>{initialObjectives?.map((_,i)=><option key={i} value={`/learningObjectives/${i}`}>Learning objective {i+1} only</option>)}</select><span className="field-help">A focused edit keeps other fields and technical claims unchanged. Evidence is checked again. Choose Whole proposal to revise claims.</span></label>}
      <label>Workflow scenario<select value={scenario} onChange={e => setScenario(e.target.value)}>{config.scenarios.map(s => <option key={s.id} value={s.id}>{s.title}</option>)}</select></label>
      <p className="field-help">{config.scenarios.find(s => s.id === scenario)?.description}</p>
      <div className="source-heading"><h3>Source documents <span className="count">{brief.sources.length}</span></h3><div className="inline-actions"><label className="button small secondary upload-label"><Upload size={14}/> Import text<input type="file" accept=".txt,.md,text/plain,text/markdown" hidden onChange={async e => { const file=e.target.files?.[0]; if (!file) return; if (file.size > 100000) { setError('Choose a text file smaller than 100 KB.'); return; } const text=await file.text(); setBrief(b => ({ ...b, sources: [...b.sources, { id: `source-${Date.now()}`, title: file.name, url: '', text }] })); e.target.value=''; }}/></label><button type="button" className="button small secondary" disabled={brief.sources.length >= 10} onClick={() => setBrief(b => ({ ...b, sources: [...b.sources, { id: `source-${Date.now()}`, title: '', url: '', text: '' }] }))}><Plus size={14}/> Add source</button></div></div>
      <p className="field-help">The defaults are authored sample notes, not quotations from the linked pages. Replace them with your evidence. Links are references; this app reads the supplied text.</p>
      <div className="source-editors">{brief.sources.map((source, i) => <details className="source-editor" key={source.id} open={i === 0}>
        <summary>{source.title || `Source ${i + 1}`}<span className="mono">{source.text.length.toLocaleString()} chars</span></summary>
        <div className="source-fields"><label>Source title<input required value={source.title} onChange={e => editSource(i, { title: e.target.value })}/></label><label>Reference URL <span className="muted">(optional)</span><input type="url" value={source.url} onChange={e => editSource(i, { url: e.target.value })}/></label><label>Source text<textarea required rows={5} value={source.text} onChange={e => editSource(i, { text: e.target.value })}/></label><button type="button" className="text-button danger" disabled={brief.sources.length === 1} onClick={() => setBrief(b => ({ ...b, sources: b.sources.filter((_, j) => i !== j) }))}><Trash2 size={14}/> Remove source</button></div>
      </details>)}</div>
      {error && <p role="alert" className="error-banner">{error}</p>}
      <div className="dialog-footer"><span className="field-help">{config.mode === 'demo' ? 'Demo mode · No API key or model charges' : 'Live mode · Uses your configured model'}</span><button className="button primary" disabled={busy}>{busy ? 'Starting…' : 'Start research'}<ArrowRight size={16}/></button></div>
    </form>
  </dialog>;
}
