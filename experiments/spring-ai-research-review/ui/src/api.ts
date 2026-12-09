import type { Brief, RunRecord } from './types';
export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, { ...init, headers: { 'Content-Type': 'application/json', ...init?.headers } });
  if (!response.ok) { const body = await response.json().catch(() => ({})); throw new Error(body.error || body.message || `Request failed (${response.status})`); }
  return response.json() as Promise<T>;
}
export const startRun = (brief: Brief, scenarioId: string, sessionId?: string, requestedChanges?: string, continuationOf?: string, editScope?: { editablePaths: string[] },replaceHumanRequests=false) => api<RunRecord>('/runs', { method: 'POST', body: JSON.stringify({ brief, scenarioId, sessionId, requestedChanges, continuationOf, editScope,replaceHumanRequests }) });
export const approveRun = (id: string, approved: boolean, comment: string, expectedRevision: number) => api<RunRecord>(`/runs/${id}/approval`, { method: 'POST', body: JSON.stringify({ approved, comment, expectedRevision }) });
export const actionRun = (id: string, action: 'cancel' | 'recover') => api<RunRecord>(`/runs/${id}/${action}`, { method: 'POST' });
