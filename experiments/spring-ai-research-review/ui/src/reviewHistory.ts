import type {ReviewComment,ReviewHistory} from './types';
export function confirmed(comment:ReviewComment,history:ReviewHistory) {
  const latest=comment.history.at(-1);
  return latest?.status==='resolved' && latest.confirmedBy===comment.reviewer && latest.round===history.round && latest.runId===history.runId;
}
export function unresolvedRequired(history:ReviewHistory|null|undefined) {return history?.comments.filter(c=>c.required&&!confirmed(c,history)).length||0;}
