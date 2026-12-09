import type { RunRecord } from './types';

/** Keep editing requirements; an approval comment is not a change request. */
export function continuationChanges(run: RunRecord | null): string {
  if (!run) return '';
  const instructions = [run.request.requestedChanges?.trim() || ''];
  if (run.status === 'RETURNED') instructions.push(run.result?.approvalComment?.trim() || '');
  return [...new Set(instructions.filter(Boolean))].join('\n\n');
}
