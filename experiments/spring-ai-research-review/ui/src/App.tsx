import { useState } from 'react';
import { ArrowUpRight, AudioLines, BookOpen, CheckCircle2, History, LayoutDashboard, X, CircleHelp, Lightbulb } from 'lucide-react';
import { useStudio } from './useStudio';
import type { ViewId } from './types';
import { Workspace } from './components/Workspace';
import { SourcesView, CoverageView, HistoryView } from './components/SecondaryViews';
import { NewProposalDialog } from './components/NewProposalDialog';
import { continuationChanges } from './continuation';
import { IdeasView } from './components/IdeasView';
import {selectedView,selectView,selectSaved} from './selection';

const navigation = [
  { id:'workspace' as const, label:'Workspace', icon:LayoutDashboard },
  { id:'ideas' as const, label:'Explore ideas', icon:Lightbulb },
  { id:'sources' as const, label:'Sources', icon:BookOpen },
  { id:'coverage' as const, label:'Feature coverage', icon:CheckCircle2 },
  { id:'history' as const, label:'Run history', icon:History },
];
export default function App() {
  const studio=useStudio(); const [view,setViewState]=useState<ViewId>(selectedView); const [newProposal,setNewProposal]=useState(false); const [continueSession,setContinueSession]=useState(false);
  const setView=(value:ViewId)=>{selectView(value);setViewState(value);};
  const startFresh=()=>{studio.clearRun();selectSaved('ideas');setView('workspace');};
  const openNew = () => { setContinueSession(false); setNewProposal(true); };
  const openContinuation = () => { setContinueSession(true); setNewProposal(true); };
  const pages = {
    workspace:<Workspace run={studio.run} onRun={studio.setRun} onNew={openNew} onExplore={() => setView('ideas')} onContinue={openContinuation} onFresh={startFresh} onError={studio.setError} reconnecting={studio.reconnecting}/>,
    ideas:studio.config ? <IdeasView config={studio.config} onCreated={run => {studio.setRun(run);setView('workspace');}}/> : null,
    sources:<SourcesView sources={studio.run?.request.brief.sources || []} onNew={openNew}/>,
    coverage:<CoverageView/>,
    history:<HistoryView current={studio.run} onSelect={id => { void studio.loadRun(id); setView('workspace'); }}/>,
  };
  return <div className="app-shell"><a className="skip-link" href="#main">Skip to content</a>
    <aside className="sidebar"><a className="brand" href="#workspace" onClick={() => setView('workspace')}><span className="brand-icon"><AudioLines size={21}/></span><span>Speaking<span className="brand-second">Studio</span></span></a><p className="sidebar-caption">IDEAS, BACKED BY EVIDENCE</p><nav aria-label="Main navigation">{navigation.map(({id,label,icon:Icon}) => <button key={id} aria-current={view === id ? 'page' : undefined} className={view === id ? 'nav-item selected' : 'nav-item'} onClick={() => setView(id)}><Icon size={17}/>{label}</button>)}</nav><div className="sidebar-bottom"><div className="runtime-label"><span className={`runtime-dot ${studio.config ? 'connected' : ''}`}/><span>{studio.config ? 'Backend connected' : 'Connecting to backend'}</span></div><p>Spring AI Agent {studio.config?.agentVersion || '0.8.0'}</p><a href="https://github.com/spring-projects-experimental/spring-ai-agent" target="_blank" rel="noreferrer">Framework documentation <ArrowUpRight size={13}/></a><div className="sidebar-footnote">Built to make the work visible.</div></div></aside>
    <div className="main-shell"><header className="topbar"><div className="breadcrumb">Speaking Studio <span>/</span> <strong>{navigation.find(n => n.id === view)?.label}</strong></div><div className="topbar-right"><span className="version-label">SPRING AI AGENT {studio.config?.agentVersion || '0.8.0'}</span><span className="mode-badge"><span/>{studio.config?.mode === 'live' ? 'Live model' : 'Demo mode'}</span><a className="help-button" href="https://github.com/spring-projects-experimental/spring-ai-agent/blob/v0.8.0/DESIGN.md" target="_blank" rel="noreferrer" aria-label="Open framework documentation"><CircleHelp size={18}/></a></div></header>
      <main id="main"><div className="content">{studio.error && <div className="error-banner" role="alert"><span>{studio.error}</span><button className="icon-button" onClick={() => studio.setError('')} aria-label="Dismiss error"><X size={16}/></button></div>}{studio.config ? pages[view] : <div className="loading-page"><h1>Speaking Studio</h1><p>{studio.error ? 'Start the Spring backend, then reload this page.' : 'Connecting to your workspace…'}</p><button className="button secondary" onClick={() => window.location.reload()}>Reload</button></div>}<footer className="app-footer"><span>Research. Review. Make it yours.</span><span>{studio.config?.mode === 'live' ? 'Live model responses · Human judgment required' : 'Offline fixtures · Real Spring AI Agent execution'}</span></footer></div></main>
    </div>{studio.config && <NewProposalDialog config={studio.config} initialBrief={studio.run?.request.brief} continuationOf={continueSession ? studio.run?.id : undefined} initialScenarioId={continueSession ? studio.run?.scenarioId : undefined} initialRequestedChanges={continueSession ? continuationChanges(studio.run) : ''} initialObjectives={continueSession ? studio.run?.result?.proposal.learningObjectives : undefined} sessionId={continueSession ? studio.run?.sessionId : undefined} open={newProposal} onClose={() => setNewProposal(false)} onCreated={run => { studio.setRun(run); setView('workspace'); }}/>}</div>;
}
