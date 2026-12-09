import {useCallback,useEffect,useRef} from 'react';

/** Ignore asynchronous UI results after leaving their view/selection or starting newer work. */
export function useRequestScope(selection:string|null) {
  const generation=useRef(0);const mounted=useRef(false);const currentSelection=useRef(selection);
  currentSelection.current=selection;
  useEffect(()=>{mounted.current=true;generation.current++;return()=>{mounted.current=false;generation.current++;};},[selection]);
  const invalidate=useCallback(()=>{generation.current++;},[]);
  const begin=useCallback(()=>{const version=++generation.current;const origin=currentSelection.current;
    return ()=>mounted.current && generation.current===version && currentSelection.current===origin;
  },[]);
  return {begin,invalidate};
}
