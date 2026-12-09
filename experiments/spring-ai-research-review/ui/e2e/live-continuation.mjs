import { chromium, expect } from '@playwright/test';
import { mkdir, writeFile } from 'node:fs/promises';
import path from 'node:path';

const base=process.env.STUDIO_LIVE_TEST_URL || 'http://127.0.0.1:18090';
const directory=process.env.STUDIO_LIVE_ARTIFACT_DIRECTORY;
if (!directory) throw new Error('Set STUDIO_LIVE_ARTIFACT_DIRECTORY.');
await mkdir(directory,{recursive:true});
const requirement='Use exactly three learning objectives.';
const replacement='Explain how A2A failures affect a Spring AI workflow.';
const changes=`Keep the title, abstract, outline, and all other learning objectives exactly unchanged. Replace only the second learning objective with: "${replacement}"`;
const approvalNote='Approved for this isolated functional test; this comment is not a writing requirement.';
const report={status:'failed',checks:{},runs:[]};
let browser,page;
async function save(name,value) { await writeFile(path.join(directory,name),JSON.stringify(value,null,2)+'\n'); }
async function readRun(id) { return (await page.request.get(base+'/api/runs/'+id)).json(); }
async function waitForHuman(id) {
  const deadline=Date.now()+600000; let previous='';
  while (Date.now()<deadline) {
    const run=await readRun(id);
    const progress=`${run.status}: ${run.drafts.length} drafts, ${run.reviews.length} review rounds, ${run.modelCalls} local model calls`;
    if(progress!==previous) { console.log(progress);previous=progress; }
    if(run.status!=='RUNNING') {
      await save(id+'.json',run);
      expect(run.status).toBe('AWAITING_APPROVAL');
      expect(run.pendingApproval.issues.filter(i=>i.severity==='blocking')).toHaveLength(0);
      return run;
    }
    await new Promise(resolve=>setTimeout(resolve,1000));
  }
  throw new Error('Run exceeded the 10-minute live test limit');
}
function checkHandoff(run,label) {
  expect(run.drafts.length).toBeGreaterThan(0);
  expect(run.drafts.length).toBeLessThanOrEqual(3);
  expect(run.reviews.length).toBe(run.drafts.length);
  expect(run.events.some(e=>e.type.startsWith('A2A'))).toBe(true);
  // Advisory-only reviews must never re-enter research under the blocking policy.
  for(const review of run.reviews.slice(0,-1)) expect(review.issues.some(i=>i.severity==='blocking')).toBe(true);
  const sources=new Map(run.request.brief.sources.map(s=>[s.id,s.text]));
  for(const finding of run.pendingApproval.proposal.research.findings) expect(sources.get(finding.sourceId)).toContain(finding.passage);
  report.checks[label+'-a2a-human-review']=true;
  report.checks[label+'-no-advisory-loops']=true;
  report.runs.push({id:run.id,sessionId:run.sessionId,drafts:run.drafts.length,reviewRounds:run.reviews.length,
    localModelCalls:run.modelCalls,blockingIssues:run.pendingApproval.issues.filter(i=>i.severity==='blocking').length,
    advisoryIssues:run.pendingApproval.issues.filter(i=>i.severity==='advisory').length,
    revisionReasons:run.events.filter(e=>e.type==='StudioProgressEvent'&&e.data?.nextRevision).map(e=>e.data)});
  // This clean sample and single objective replacement should need no automatic rework.
  expect(run.drafts.length,'Clean targeted-edit fixture unexpectedly required automatic rework').toBe(1);
  report.checks[label+'-single-pass']=true;
}
try {
  browser=await chromium.launch({executablePath:process.env.STUDIO_CHROME_PATH || undefined});
  page=await browser.newPage({viewport:{width:1440,height:1000}});
  await page.goto(base);
  const config=await (await page.request.get(base+'/api/config')).json();
  expect(config.mode).toBe('live');expect(config.revisionPolicy).toBe('blocking');
  report.model=config.model;report.revisionPolicy=config.revisionPolicy;
  await page.getByRole('button',{name:'New proposal',exact:true}).click();
  await page.getByLabel('Workflow scenario').selectOption('remote-research');
  await page.getByLabel('Additional instructions (optional)').fill(requirement);
  let created=page.waitForResponse(r=>r.url().endsWith('/api/runs')&&r.request().method()==='POST');
  await page.getByRole('button',{name:'Start research',exact:true}).click();
  const firstCreated=await (await created).json();report.firstRunId=firstCreated.id;
  const first=await waitForHuman(firstCreated.id);checkHandoff(first,'initial');
  await expect(page.getByRole('heading',{name:'The next step is yours.'})).toBeVisible({timeout:20000});
  await expect(page.getByRole('button',{name:'Approve draft',exact:true})).toBeEnabled();
  const before=first.pendingApproval.proposal;
  expect(before.learningObjectives).toHaveLength(3);
  await page.getByLabel('Approval comment or requested changes').fill(changes);
  await page.getByRole('button',{name:'Request changes',exact:true}).click();
  await expect(page.getByText('Changes requested',{exact:true})).toBeVisible({timeout:20000});
  const returned=await readRun(first.id);await save('returned.json',returned);
  expect(returned.status).toBe('RETURNED');expect(returned.modelCalls).toBe(first.modelCalls);
  report.checks['request-changes-without-model-rerun']=true;
  await page.reload();
  await page.getByRole('button',{name:'Continue this proposal',exact:true}).click();
  await expect(page.getByLabel('Workflow scenario')).toHaveValue('remote-research');
  await expect(page.getByLabel('Requested changes (optional)')).toHaveValue(requirement+'\n\n'+changes);
  created=page.waitForResponse(r=>r.url().endsWith('/api/runs')&&r.request().method()==='POST');
  await page.getByRole('button',{name:'Start research',exact:true}).click();
  const secondCreated=await (await created).json();report.continuationRunId=secondCreated.id;
  expect(secondCreated.sessionId).toBe(first.sessionId);expect(secondCreated.id).not.toBe(first.id);
  expect(secondCreated.scenarioId).toBe('remote-research');
  expect(secondCreated.request.requestedChanges).toBe(requirement+'\n\n'+changes);
  expect(secondCreated.request.previousDraft.title).toBe(before.title);
  expect(JSON.stringify(secondCreated.request.previousDraft)).not.toContain('findingIds');
  report.checks['reloaded-a2a-continuation-and-cumulative-instructions']=true;
  const second=await waitForHuman(secondCreated.id);checkHandoff(second,'continuation');
  for(const draft of second.drafts) {
    expect(draft.research.request.requestedChanges).toBe(requirement+'\n\n'+changes);
    expect(draft.research.request.previousDraft).toEqual(secondCreated.request.previousDraft);
  }
  const after=second.pendingApproval.proposal;
  expect(after.title).toBe(before.title);expect(after.abstractText).toBe(before.abstractText);
  expect(after.outline).toEqual(before.outline);expect(after.learningObjectives).toHaveLength(3);
  expect(after.learningObjectives).toEqual([before.learningObjectives[0],replacement,before.learningObjectives[2]]);
  report.checks['relative-edit-preserves-untouched-content']=true;
  await expect(page.getByRole('heading',{name:'The next step is yours.'})).toBeVisible({timeout:20000});
  await page.screenshot({path:path.join(directory,'continuation-human-review.png'),fullPage:true});
  await page.getByLabel('Approval comment or requested changes').fill(approvalNote);
  await page.getByRole('button',{name:'Approve draft',exact:true}).click();
  await expect(page.getByRole('link',{name:'Export proposal'})).toBeVisible({timeout:20000});
  const approved=await readRun(second.id);await save('approved.json',approved);
  expect(approved.status).toBe('APPROVED');expect(approved.modelCalls).toBe(second.modelCalls);
  report.checks['ui-approval-without-model-rerun']=true;
  const downloadPromise=page.waitForEvent('download');
  await page.getByRole('link',{name:'Export proposal'}).click();
  const download=await downloadPromise;expect(download.suggestedFilename()).toBe('proposal.md');
  await download.saveAs(path.join(directory,'approved-proposal.md'));
  report.checks['export']=true;
  await page.reload();
  await page.screenshot({path:path.join(directory,'approved.png'),fullPage:true});
  await page.getByRole('button',{name:'Continue this proposal',exact:true}).click();
  await expect(page.getByLabel('Workflow scenario')).toHaveValue('remote-research');
  await expect(page.getByLabel('Requested changes (optional)')).toHaveValue(requirement+'\n\n'+changes);
  expect(await page.getByLabel('Requested changes (optional)').inputValue()).not.toContain(approvalNote);
  await page.getByRole('button',{name:'Close new proposal',exact:true}).click();
  report.checks['approved-continuation-keeps-requirements-excludes-approval-note']=true;
  report.status='passed';
} catch(error) {
  report.failureType=error.name;report.failureMessage=error.message;
  if(page) await page.screenshot({path:path.join(directory,'failure.png'),fullPage:true}).catch(()=>{});
  console.error('Live continuation check failed:',error.message);
  process.exitCode=1;
} finally {
  if(browser) await browser.close();
  await save('browser.json',report);
}
console.log(JSON.stringify(report));
