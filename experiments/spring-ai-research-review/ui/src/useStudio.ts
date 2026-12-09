import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from './api';
import type { RunRecord, StudioConfig } from './types';
import { selection, selectSaved } from './selection';
export function useStudio() {
  const [config, setConfig] = useState<StudioConfig | null>(null);
  const [run, setRunState] = useState<RunRecord | null>(null);
  const [error, setError] = useState('');
  const [reconnecting, setReconnecting] = useState(false);
  const selectionVersion=useRef(0);
  const setRun = useCallback((value: RunRecord) => { selectionVersion.current++;selectSaved('run',value.id); setRunState(value); }, []);
  const clearRun = useCallback(() => { selectionVersion.current++;selectSaved('run');setRunState(null);setError('');setReconnecting(false); }, []);
  const loadRun = useCallback(async (id: string) => {const version=++selectionVersion.current; try { const value=await api<RunRecord>(`/runs/${id}`);if(version!==selectionVersion.current)return;setRun(value); setError(''); } catch (e) { if(version===selectionVersion.current)setError((e as Error).message); } }, [setRun]);
  useEffect(() => {
    api<StudioConfig>('/config').then(setConfig).catch(e => setError(e.message));
    const id = selection('run'); if (id) void loadRun(id);
  }, [loadRun]);
  useEffect(() => {
    if (!run || run.status !== 'RUNNING') return;
    const stream = new EventSource(`/api/runs/${run.id}/events`);
    stream.addEventListener('snapshot', event => {
      const value = JSON.parse((event as MessageEvent).data) as RunRecord;
      setRunState(current=>current?.id===value.id ? value : current); setReconnecting(false);
      if (value.status !== 'RUNNING') stream.close();
    });
    stream.onopen = () => setReconnecting(false);
    stream.onerror = () => setReconnecting(true);
    return () => stream.close();
  }, [run?.id, run?.status, setRun]);
  return { config, run, setRun, clearRun, loadRun, error, setError, reconnecting };
}
