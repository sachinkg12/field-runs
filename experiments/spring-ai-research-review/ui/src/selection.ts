import type { ViewId } from './types';

// Only explicit URL selections reopen saved work. The plain app URL always starts empty.
export function selection(key: 'run'|'ideas') { return new URL(window.location.href).searchParams.get(key); }
export function selectSaved(key: 'run'|'ideas', id?: string) {
  const url=new URL(window.location.href);
  if(id)url.searchParams.set(key,id);else url.searchParams.delete(key);
  window.history.replaceState(null,'',url);
}
export function selectedView(): ViewId {
  const query=new URL(window.location.href).searchParams;
  const view=query.get('view');
  if(view && ['workspace','ideas','sources','coverage','history'].includes(view))return view as ViewId;
  return query.has('ideas') && !query.has('run') ? 'ideas' : 'workspace';
}
export function selectView(view: ViewId) {
  const url=new URL(window.location.href);
  if(view==='workspace')url.searchParams.delete('view');else url.searchParams.set('view',view);
  window.history.replaceState(null,'',url);
}
