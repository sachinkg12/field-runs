import {chromium,expect} from '@playwright/test';
import {writeFile} from 'node:fs/promises';
import path from 'node:path';

const base=process.env.STUDIO_LIVE_TEST_URL || 'http://127.0.0.1:18090';
const directory=process.env.STUDIO_LIVE_ARTIFACT_DIRECTORY;
const focus='Focus on MCP tool registration and tool discovery for Java developers, using official Spring AI documentation. Include exactly three learning objectives in the eventual proposal. Do not claim measured security or reliability improvements.';
const replacement='Trace an MCP tool discovery request from a Spring AI client to a server.';
const changes=`Keep the title, abstract, outline, and all other learning objectives exactly unchanged. Replace only the second learning objective with: "${replacement}"`;
const approvalNote='Approved for the isolated full MCP functional test; this is not a writing instruction.';
const report={status:'failed',checks:{},runs:[]};let browser,page;
async function save(name,value){await writeFile(path.join(directory,name),JSON.stringify(value,null,2)+'\n');}
async function call(path){return(await page.request.get(base+'/api'+path)).json();}
async function waitForHuman(id,label){
  const deadline=Date.now()+600000;let previous='';let run;
  while(Date.now()<deadline){run=await call('/runs/'+id);const state=`${label}: ${run.status}, ${run.drafts.length} drafts, ${run.reviews.length} review rounds`;if(state!==previous){console.log(state);previous=state;}if(run.status!=='RUNNING')break;await new Promise(r=>setTimeout(r,1000));}
  await save(label+'-human-review.json',run);expect(run.status).toBe('AWAITING_APPROVAL');expect(run.pendingApproval.issues.filter(i=>i.severity==='blocking')).toHaveLength(0);
  expect(run.drafts.length).toBeLessThanOrEqual(3);expect(run.reviews.length).toBe(run.drafts.length);expect(run.events.some(e=>e.type.startsWith('A2A'))).toBe(true);
  for(const round of run.reviews.slice(0,-1))expect(round.issues.length>0 || round.reviewHistory.comments.some(c=>c.required&&c.history.at(-1)?.status!=='resolved')).toBe(true);
  const history=run.pendingApproval.reviewHistory;expect(history).toBeTruthy();expect(history.runId).toBe(run.id);
  for(const comment of history.comments.filter(c=>c.required)){const latest=comment.history.at(-1);expect(latest.status).toBe('resolved');expect(latest.confirmedBy).toBe(comment.reviewer);expect(latest.round).toBe(history.round);expect(latest.runId).toBe(run.id);}
  report.checks[label+'-required-comments-confirmed-for-current-draft']=true;
  for(const reviewer of run.pendingApproval.reviews){expect(reviewer.summary.trim().length).toBeGreaterThan(0);expect(reviewer.checks.length).toBeGreaterThanOrEqual(2);for(const check of reviewer.checks){expect(check.criterion.trim().length).toBeGreaterThan(0);expect(check.explanation.trim().length).toBeGreaterThan(0);}}
  const sources=new Map(run.request.brief.sources.map(source=>[source.id,source.text]));for(const finding of run.pendingApproval.proposal.research.findings)expect(sources.get(finding.sourceId)).toContain(finding.passage);
  report.runs.push({id:run.id,sessionId:run.sessionId,drafts:run.drafts.length,reviewRounds:run.reviews.length,localProposalModelCalls:run.modelCalls,blockingIssues:0,advisoryIssues:run.pendingApproval.issues.filter(i=>i.severity==='advisory').length,revisionReasons:run.events.filter(e=>e.type==='StudioProgressEvent'&&e.data?.nextRevision).map(e=>e.data)});
  report.checks[label+'-a2a-detailed-review-and-bounded-handoff']=true;return run;
}
async function inspectReview(run,label){
  await page.getByRole('tab',{name:/Reviews/}).click();await expect(page.locator('.reviewer-report')).toHaveCount(2);await expect(page.locator('.review-assessment')).toHaveCount(2);
  for(const reviewer of run.pendingApproval.reviews)await expect(page.locator('.review-assessment').filter({hasText:reviewer.summary})).toBeVisible();
  await page.getByText('View saved assessment JSON',{exact:true}).first().click();await expect(page.locator('.raw-review pre').first()).toContainText(run.pendingApproval.reviews[0].summary);await page.getByText('View saved assessment JSON',{exact:true}).first().click();
  await page.evaluate(()=>{window.scrollTo(0,0);document.activeElement?.blur();});await page.screenshot({path:path.join(directory,label+'-detailed-reviews.png'),fullPage:true});
  const history=run.pendingApproval.reviewHistory;const panel=page.getByRole('region',{name:'Comment resolutions'});await expect(panel).toBeVisible();await expect(panel.locator('.resolution-comment')).toHaveCount(history.comments.length);
  for(const comment of history.comments){const card=panel.locator(`[data-comment-id="${comment.id}"]`);await expect(card).toContainText(comment.issue.suggestedChange);await expect(card).toContainText(comment.history.at(-1).explanation);if(comment.beforeText)await expect(card).toContainText(comment.beforeText);if(comment.history.at(-1).afterText)await expect(card).toContainText(comment.history.at(-1).afterText);}
  await panel.screenshot({path:path.join(directory,label+'-comment-resolutions.png')});
  report.checks[label+'-actual-review-output-visible']=true;report.checks[label+'-per-comment-resolution-proof-visible']=true;
}
async function inspectClaims(run,label){
  const observations=[];const picker=page.getByLabel('Proposal revision');
  for(let version=0;version<run.drafts.length;version++){
    if(run.drafts.length>1)await picker.selectOption(String(version));
    const draft=run.drafts[version];const bundle=run.reviews.filter(r=>r.proposal.research.request.revision===draft.research.request.revision).at(-1);
    expect(bundle).toBeTruthy();expect(draft.claims.length).toBeGreaterThan(0);await expect(page.locator('.claim-row')).toHaveCount(draft.claims.length);
    for(let index=0;index<draft.claims.length;index++){
      const claim=draft.claims[index];const row=page.locator('.claim-row').nth(index);const badge=await row.locator('.claim-status').innerText();
      const checks=bundle.reviews.flatMap(r=>(r.checks||[]).filter(c=>c.claimIds.includes(claim.id)).map(check=>({reviewer:r.reviewer,check})));
      const issues=bundle.issues.filter(issue=>issue.claimId===claim.id || claim.findingIds.includes(issue.claimId) || new RegExp(`^/claims/${index}(?:/|$)`).test(issue.evidence?.path||''));
      // Verify UI conclusions against raw saved checks, without importing the UI's label function.
      if(badge==='Supported in review'){expect(checks.length).toBeGreaterThan(0);expect(checks.every(c=>c.check.outcome==='supported')).toBe(true);expect(issues).toHaveLength(0);}
      else if(badge==='Needs attention'){expect(issues.length>0 || checks.some(c=>c.check.outcome==='concern')).toBe(true);}
      else if(badge==='Not assessed'){expect(checks.every(c=>c.check.outcome==='not_assessed')).toBe(true);expect(issues).toHaveLength(0);}
      else if(badge==='Partly assessed'){expect(checks.some(c=>c.check.outcome==='supported')).toBe(true);expect(checks.some(c=>c.check.outcome==='not_assessed')).toBe(true);expect(issues).toHaveLength(0);}
      else throw new Error('Completed review displayed an unexpected claim label: '+badge);
      await row.click();const panel=page.getByRole('region',{name:'Selected claim assessment'});
      await expect(panel.locator('.proposed-claim')).toHaveText(claim.text);await expect(panel.locator('.claim-status')).toHaveText(badge);
      for(const {check} of checks)await expect(panel).toContainText(check.explanation);
      for(const issue of issues)await expect(panel).toContainText(issue.message);
      if(!checks.length)await expect(panel).toContainText('No claim-specific assessment was saved.');
      const linked=claim.findingIds.map(id=>draft.research.findings.find(f=>f.id===id));expect(linked.every(Boolean)).toBe(true);
      expect(await page.locator('.evidence-item .finding-statement').allTextContents()).toEqual(draft.research.findings.filter(f=>claim.findingIds.includes(f.id)).map(f=>f.statement));
      expect(await page.locator('.evidence-item blockquote').allTextContents()).toEqual(draft.research.findings.filter(f=>claim.findingIds.includes(f.id)).map(f=>f.passage));
      observations.push({draft:version+1,claimId:claim.id,label:badge,checks:checks.map(c=>({reviewer:c.reviewer,criterion:c.check.criterion,outcome:c.check.outcome})),linkedIssues:issues.map(i=>i.code),findingIds:claim.findingIds});
    }
  }
  if(run.drafts.length>1)await picker.selectOption('-1');
  await save(label+'-claim-labels.json',observations);
  await page.locator('.inspector').screenshot({path:path.join(directory,label+'-claim-inspection.png')});
  report.claimLabels ||= {};report.claimLabels[label]=observations;
  report.checks[label+'-claim-labels-reasons-passages-and-draft-association']=true;
}
try{
  browser=await chromium.launch({executablePath:process.env.STUDIO_CHROME_PATH || undefined});page=await browser.newPage({viewport:{width:1440,height:1000},storageState:{cookies:[],origins:[{origin:new URL(base).origin,localStorage:[{name:'speaking-studio:last-run',value:'stale-run'},{name:'speaking-studio:last-ideas',value:'stale-ideas'}]}]}});
  const implicitRestores=[];page.on('request',r=>{if(/\/api\/(runs\/stale-run|ideas\/stale-ideas)$/.test(r.url()))implicitRestores.push(r.url());});await page.goto(base);
  const config=await call('/config');expect(config.mode).toBe('live');expect(config.revisionPolicy).toBe('all-feedback');report.model=config.model;report.revisionPolicy=config.revisionPolicy;
  const before=await call('/runs');
  await expect(page.getByRole('heading',{name:'Your next idea belongs here.'})).toBeVisible();await expect(page.locator('.proposal-title')).toHaveCount(0);await expect(page.locator('.claim-row')).toHaveCount(0);
  await page.screenshot({path:path.join(directory,'empty-start.png'),fullPage:true});
  await page.getByRole('button',{name:'Sources',exact:true}).click();await expect(page.locator('.library-source')).toHaveCount(0);await expect(page.getByText('No sources selected. Start research or open a proposal from Run history.',{exact:true})).toBeVisible();
  report.checks['empty-start-with-stale-cache-and-no-sample-sources']=true;
  await page.getByRole('button',{name:'Explore ideas',exact:true}).first().click();await page.getByLabel('Research direction').fill('Find practical introductory conference talk ideas about the Model Context Protocol (MCP) with Spring AI, using official documentation. Focus on MCP tools and avoid claims of measured security or reliability improvements.');
  await expect(page.locator('.idea-card')).toHaveCount(0);expect(implicitRestores).toEqual([]);report.checks['no-implicit-run-or-idea-restore']=true;
  let responsePromise=page.waitForResponse(r=>r.url().endsWith('/api/ideas')&&r.request().method()==='POST',{timeout:180000});await page.getByRole('button',{name:'Find ideas',exact:true}).click();
  let response=await responsePromise;if(!response.ok()){const failure=await response.json();await save('discovery-error.json',failure);throw new Error('Initial discovery returned '+response.status()+': '+(failure.error||failure.message||'Unknown error'));}expect(JSON.parse(response.request().postData()).sources).toEqual([]);const parent=await response.json();await save('initial-ideas.json',parent);
  expect(parent.sourceMode).toBe('web');expect(parent.ideas.length).toBeGreaterThan(0);expect(parent.sources.length).toBeGreaterThan(0);expect(await call('/runs')).toEqual(before);
  report.rootIdeaSetId=parent.id;report.checks['no-supplied-sources-web-discovery-no-proposal']=true;
  await page.getByRole('button',{name:'Refine research',exact:true}).first().click();await page.getByLabel('Research refinement').fill(focus);
  await expect(page.getByRole('button',{name:'Approve idea & start research',exact:true}).first()).toBeDisabled();
  responsePromise=page.waitForResponse(r=>r.url().endsWith('/refine')&&r.request().method()==='POST',{timeout:180000});await page.getByRole('button',{name:'Update research & ideas',exact:true}).click();
  response=await responsePromise;if(!response.ok()){const failure=await response.json();await save('refinement-error.json',failure);throw new Error('Refinement returned '+response.status()+': '+(failure.error||failure.message||'Unknown error'));}const refined=await response.json();await save('refined-ideas.json',refined);
  expect(refined.refinement.parentSetId).toBe(parent.id);expect(refined.refinement.parentIdeaId).toBe(parent.ideas[0].id);expect(refined.refinement.rootId).toBe(parent.id);expect(refined.refinement.instructions).toEqual([focus]);expect(refined.sourceMode).toBe('web');expect(refined.runId).toBe('');expect(refined.ideas.length).toBeGreaterThan(0);expect(await call('/runs')).toEqual(before);
  expect((await call('/ideas/'+parent.id)).supersededBy).toBe(refined.id);
  for(const idea of refined.ideas)expect(idea.sourceIds.every(id=>refined.sources.some(s=>s.id===id))).toBe(true);
  report.refinedIdeaSetId=refined.id;report.refinementSourcesReused=!!refined.refinement.sourcesReused;report.refinementSearchAttempted=true;report.refinementFreshSourcesFetched=!refined.refinement.sourcesReused;if(refined.refinement.sourcesReused){expect(refined.warnings.some(w=>w.includes('no new evidence'))).toBe(true);await expect(page.getByText('Using previously retrieved web sources; no new evidence was obtained.',{exact:true})).toBeVisible();report.checks['source-reuse-warning-visible-before-approval']=true;}report.sources=refined.sources.map(s=>({id:s.id,title:s.title,url:s.url,characters:s.text.length}));report.checks['selected-idea-refinement-keeps-lineage-and-explicit-evidence-basis']=true;
  const stale=await page.request.post(base+'/api/ideas/'+parent.id+'/approve',{data:{ideaId:parent.ideas[0].id,durationMinutes:20,abstractWordLimit:250,scenarioId:'remote-research'}});expect(stale.status()).toBe(409);report.checks['stale-idea-approval-blocked']=true;
  await page.goto(base+'/?view=ideas&ideas='+parent.id);await page.getByRole('button',{name:'Explore ideas',exact:true}).first().click();
  await expect(page.getByRole('heading',{name:'Refined research',exact:true})).toBeVisible();await expect(page.locator('.refinement-history')).toContainText(focus);await expect(page.locator('.idea-card')).toHaveCount(refined.ideas.length);
  await page.evaluate(()=>{window.scrollTo(0,0);document.activeElement?.blur();});await page.screenshot({path:path.join(directory,'refined-ideas-awaiting-approval.png'),fullPage:true});report.checks['refinement-survives-reload-and-still-needs-approval']=true;
  responsePromise=page.waitForResponse(r=>r.url().endsWith('/approve')&&r.request().method()==='POST');await page.getByRole('button',{name:'Approve idea & start research',exact:true}).first().click();const started=await(await responsePromise).json();report.firstRunId=started.id;
  expect(started.sessionId).toBe(parent.id);expect(started.request.brief.topic).toBe(refined.ideas[0].title);expect(started.request.brief.sources).toEqual(refined.sources);expect(started.request.requestedChanges).toContain(focus);expect(started.scenarioId).toBe('remote-research');report.checks['approved-refined-idea-starts-matching-a2a-workflow']=true;
  const duplicate=await page.request.post(base+'/api/ideas/'+refined.id+'/approve',{data:{ideaId:refined.ideas[0].id,durationMinutes:20,abstractWordLimit:250,scenarioId:'remote-research'}});expect((await duplicate.json()).id).toBe(started.id);report.checks['exact-idea-approval-retry-reuses-workflow']=true;
  const first=await waitForHuman(started.id,'initial');await inspectReview(first,'initial');await inspectClaims(first,'initial');const content=first.pendingApproval.proposal;expect(content.learningObjectives).toHaveLength(3);
  await page.getByLabel('Approval comment or requested changes').fill(changes);await page.getByRole('button',{name:'Request changes',exact:true}).click();await expect(page.getByText('Changes requested',{exact:true})).toBeVisible({timeout:20000});
  const returned=await call('/runs/'+first.id);await save('returned.json',returned);expect(returned.status).toBe('RETURNED');expect(returned.modelCalls).toBe(first.modelCalls);report.checks['request-changes-resumes-without-model-calls']=true;
  await page.reload();await page.getByRole('button',{name:'Continue this proposal',exact:true}).click();await expect(page.getByLabel('Workflow scenario')).toHaveValue('remote-research');
  await page.getByRole('combobox',{name:'Edit scope',exact:true}).selectOption('/learningObjectives/1');const expectedChanges=first.request.requestedChanges.trim()+'\n\n'+changes;await expect(page.getByLabel('Requested changes (optional)')).toHaveValue(expectedChanges);
  responsePromise=page.waitForResponse(r=>r.url().endsWith('/api/runs')&&r.request().method()==='POST');await page.getByRole('button',{name:'Start research',exact:true}).click();const continued=await(await responsePromise).json();report.continuationRunId=continued.id;
  expect(continued.request.editScope.editablePaths).toEqual(['/learningObjectives/1']);expect(continued.sessionId).toBe(first.sessionId);expect(continued.request.requestedChanges).toBe(expectedChanges);expect(continued.request.previousDraft.title).toBe(content.title);expect(JSON.stringify(continued.request.previousDraft)).not.toContain('findingIds');report.checks['continuation-keeps-refinement-changes-context-and-a2a']=true;
  const second=await waitForHuman(continued.id,'continuation');await inspectReview(second,'continuation');await inspectClaims(second,'continuation');const revised=second.pendingApproval.proposal;
  const human=second.pendingApproval.reviewHistory.comments.filter(c=>c.requestedBy==='human').at(-1);expect(human).toBeTruthy();expect(human.beforeText).toBe(content.learningObjectives[1]);expect(human.history.at(-1).afterText).toBe(replacement);expect(human.history.at(-1).path).toBe('/learningObjectives/1');expect(human.history.at(-1).confirmedBy).toBe('audience');report.checks['human-request-current-field-reviewer-confirmation']=true;
  expect(revised.title).toBe(content.title);expect(revised.abstractText).toBe(content.abstractText);expect(revised.outline).toEqual(content.outline);expect(revised.learningObjectives).toEqual([content.learningObjectives[0],replacement,content.learningObjectives[2]]);
  for(const draft of second.drafts)expect(draft.research.request.requestedChanges).toBe(expectedChanges);report.checks['exact-edit-and-preserved-content']=true;
  await page.getByLabel('Approval comment or requested changes').fill(approvalNote);await page.getByRole('button',{name:'Approve draft',exact:true}).click();await expect(page.getByRole('link',{name:'Export proposal'})).toBeVisible({timeout:20000});const approved=await call('/runs/'+second.id);await save('approved.json',approved);expect(approved.status).toBe('APPROVED');expect(approved.modelCalls).toBe(second.modelCalls);report.checks['final-approval-without-new-model-calls']=true;
  const downloadPromise=page.waitForEvent('download');await page.getByRole('link',{name:'Export proposal'}).click();const download=await downloadPromise;await download.saveAs(path.join(directory,'approved-proposal.md'));report.checks['approved-export']=true;
  await page.reload();await page.getByRole('button',{name:'Continue this proposal',exact:true}).click();await expect(page.getByLabel('Requested changes (optional)')).toHaveValue(expectedChanges);expect(await page.getByLabel('Requested changes (optional)').inputValue()).not.toContain(approvalNote);await page.getByRole('button',{name:'Close new proposal',exact:true}).click();report.checks['approved-continuation-retains-research-instructions-excludes-approval-note']=true;
  await page.getByRole('button',{name:'Start fresh',exact:true}).click();await expect(page.getByRole('heading',{name:'Your next idea belongs here.'})).toBeVisible();expect(new URL(page.url()).searchParams.has('run')).toBe(false);expect(new URL(page.url()).searchParams.has('ideas')).toBe(false);
  expect((await call('/runs/'+second.id)).status).toBe('APPROVED');report.checks['start-fresh-keeps-approved-work-saved']=true;
  await page.getByRole('button',{name:'Run history',exact:true}).click();await page.locator('.history-row').filter({hasText:revised.title}).first().click();await expect(page.getByRole('link',{name:'Export proposal'})).toBeVisible();expect(new URL(page.url()).searchParams.get('run')).toBe(second.id);report.checks['approved-proposal-reopens-explicitly-from-history']=true;
  await page.getByRole('button',{name:'Start fresh',exact:true}).click();await page.reload();await expect(page.getByRole('heading',{name:'Your next idea belongs here.'})).toBeVisible();await expect(page.locator('.claim-row')).toHaveCount(0);await page.screenshot({path:path.join(directory,'empty-finish.png'),fullPage:true});report.checks['plain-url-still-empty-after-complete-flow']=true;
  report.featureIds=['research-refinement','idea-approval','web-discovery','review-explanations','focused-continuation','comment-resolutions','cited-passage-support'];report.status='passed';
}catch(error){report.failureType=error.name;report.failureMessage=error.message.slice(0,1200);if(page)await page.screenshot({path:path.join(directory,'failure.png'),fullPage:true}).catch(()=>{});console.error('Full MCP check failed:',report.failureMessage);process.exitCode=1;}
finally{if(browser)await browser.close();await save('browser.json',report);}
console.log(JSON.stringify(report));
