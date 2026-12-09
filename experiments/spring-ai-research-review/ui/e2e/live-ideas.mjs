import {chromium,expect} from '@playwright/test';
import {writeFile} from 'node:fs/promises';
import path from 'node:path';

const base=process.env.STUDIO_LIVE_TEST_URL || 'http://127.0.0.1:18090';
const directory=process.env.STUDIO_LIVE_ARTIFACT_DIRECTORY;
const report={status:'failed',checks:{}};let browser,page;
async function save(name,value){await writeFile(path.join(directory,name),JSON.stringify(value,null,2)+'\n');}
try{
  browser=await chromium.launch({executablePath:process.env.STUDIO_CHROME_PATH || undefined});
  page=await browser.newPage({viewport:{width:1440,height:1000}});await page.goto(base);
  const config=await(await page.request.get(base+'/api/config')).json();expect(config.mode).toBe('live');report.model=config.model;
  const before=await(await page.request.get(base+'/api/runs')).json();
  await page.getByRole('button',{name:'Explore ideas',exact:true}).first().click();
  await page.getByLabel('Research direction').fill('Find practical introductory conference talk ideas about the Model Context Protocol (MCP) with Spring AI, using official documentation. Focus on MCP tools and tool permissions; do not claim measured security or reliability improvements.');
  const discovered=page.waitForResponse(r=>r.url().endsWith('/api/ideas')&&r.request().method()==='POST',{timeout:150000});
  await page.getByRole('button',{name:'Find ideas',exact:true}).click();
  const response=await discovered;expect(response.ok()).toBe(true);const ideas=await response.json();await save('ideas.json',ideas);
  expect(ideas.sourceMode).toBe('web');expect(ideas.sources.length).toBeGreaterThan(0);expect(ideas.ideas.length).toBeGreaterThan(0);
  for(const source of ideas.sources){expect(source.url).toMatch(/^https:\/\//);expect(source.text.length).toBeGreaterThan(150);}
  expect(ideas.runId).toBe('');expect((await(await page.request.get(base+'/api/runs')).json()).length).toBe(before.length);
  report.checks['web-discovery-without-proposal-execution']=true;report.ideaSetId=ideas.id;
  report.sources=ideas.sources.map(s=>({id:s.id,title:s.title,url:s.url,characters:s.text.length}));
  await expect(page.locator('.idea-card')).toHaveCount(ideas.ideas.length);
  expect(await page.locator('.idea-citations a').count()).toBeGreaterThan(0);
  await page.screenshot({path:path.join(directory,'ideas-before-approval.png'),fullPage:true});
  report.checks['ideas-and-clickable-original-sources-visible']=true;
  await page.reload();await page.getByRole('button',{name:'Explore ideas',exact:true}).first().click();
  await expect(page.locator('.idea-card')).toHaveCount(ideas.ideas.length);report.checks['ideas-survive-reload']=true;
  const startResponse=page.waitForResponse(r=>r.url().endsWith('/approve')&&r.request().method()==='POST');
  await page.getByRole('button',{name:'Approve idea & start research',exact:true}).first().click();
  const started=await(await startResponse).json();report.runId=started.id;
  expect(started.request.brief.topic).toBe(ideas.ideas[0].title);expect(started.request.brief.sources).toEqual(ideas.sources);expect(started.scenarioId).toBe('remote-research');
  report.checks['selected-idea-and-source-packet-start-a2a-workflow']=true;
  const duplicate=await page.request.post(base+'/api/ideas/'+ideas.id+'/approve',{data:{ideaId:ideas.ideas[0].id,durationMinutes:20,abstractWordLimit:250,scenarioId:'remote-research'}});
  expect((await duplicate.json()).id).toBe(started.id);report.checks['approval-retry-does-not-duplicate-workflow']=true;
  let ready;const deadline=Date.now()+600000;let previous='';
  while(Date.now()<deadline){ready=await(await page.request.get(base+'/api/runs/'+started.id)).json();const state=ready.status+': '+ready.drafts.length+' drafts, '+ready.reviews.length+' review rounds';if(state!==previous){console.log(state);previous=state;}if(ready.status!=='RUNNING')break;await new Promise(r=>setTimeout(r,1000));}
  await save('human-review.json',ready);expect(ready.status).toBe('AWAITING_APPROVAL');expect(ready.pendingApproval.issues.filter(i=>i.severity==='blocking')).toHaveLength(0);
  expect(ready.events.some(e=>e.type.startsWith('A2A'))).toBe(true);expect(ready.drafts.length).toBeLessThanOrEqual(3);
  report.checks['a2a-workflow-reaches-human-review']=true;report.drafts=ready.drafts.length;report.reviewRounds=ready.reviews.length;
  for(const review of ready.pendingApproval.reviews){expect(review.summary.length).toBeGreaterThan(20);expect(review.checks.length).toBeGreaterThanOrEqual(2);for(const check of review.checks)expect(check.explanation.length).toBeGreaterThan(10);}
  await page.getByRole('tab',{name:/Reviews/}).click();await expect(page.locator('.reviewer-report')).toHaveCount(2);
  await expect(page.locator('.review-assessment')).toHaveCount(2);expect(await page.locator('.review-check').count()).toBeGreaterThanOrEqual(4);
  await page.getByText('View saved assessment JSON',{exact:true}).first().click();await expect(page.locator('.raw-review pre').first()).toContainText(ready.pendingApproval.reviews[0].summary);
  await page.getByText('View saved assessment JSON',{exact:true}).first().click();
  await page.evaluate(()=>{window.scrollTo(0,0);document.activeElement?.blur();});
  await page.screenshot({path:path.join(directory,'actual-reviewer-assessments.png'),fullPage:true});
  report.checks['actual-assessments-checks-and-saved-json-visible']=true;
  const localCalls=ready.modelCalls;await page.getByRole('button',{name:'Approve draft',exact:true}).click();
  await expect(page.getByRole('link',{name:'Export proposal'})).toBeVisible({timeout:20000});
  const approved=await(await page.request.get(base+'/api/runs/'+started.id)).json();await save('approved.json',approved);
  expect(approved.status).toBe('APPROVED');expect(approved.modelCalls).toBe(localCalls);report.checks['human-approval-without-new-model-calls']=true;
  report.status='passed';
}catch(error){report.failureType=error.name;report.failureMessage=error.message;if(page)await page.screenshot({path:path.join(directory,'failure.png'),fullPage:true}).catch(()=>{});console.error('Live ideas test failed:',error.message);process.exitCode=1;}
finally{if(browser)await browser.close();await save('browser.json',report);}
console.log(JSON.stringify(report));
