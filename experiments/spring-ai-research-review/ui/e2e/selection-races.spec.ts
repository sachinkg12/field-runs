import {test,expect,type Page,type Response} from '@playwright/test';

function fixture() {
  const brief={topic:'Saved selection',audience:'Java developers',durationMinutes:20,abstractWordLimit:250,sources:[{id:'source-1',title:'Original notes',url:'',text:'Original notes support a small example.'}]};
  const request={brief,feedback:[],revision:0,requestedChanges:''};
  const proposal={research:{request,findings:[]},title:'Saved proposal',abstractText:'A saved proposal.',learningObjectives:['Inspect a small example'],outline:[{title:'Example',minutes:20,description:'Show the example.'}],claims:[]};
  const pendingApproval={proposal,reviews:[],issues:[],status:'AWAITING_APPROVAL',approvalComment:''};
  const run={id:'selection-run',sessionId:'selection-session',scenarioId:'standard',mode:'demo',createdAt:'2026-12-06T18:00:00Z',status:'AWAITING_APPROVAL',error:'',request,pendingApproval,result:null,drafts:[proposal],reviews:[],events:[],modelCalls:3,inputTokens:null,outputTokens:null};
  const ideas={id:'selection-ideas',direction:'MCP',audience:brief.audience,sourceMode:'web',createdAt:run.createdAt,sources:brief.sources,ideas:[{id:'idea-1',title:'Saved MCP idea',angle:'A small example',rationale:'An introductory direction',sourceIds:['source-1'],limitations:''}],warnings:[],approvedIdeaId:'',runId:''};
  return {run,ideas};
}
function gate() {let release!:()=>void;const wait=new Promise<void>(resolve=>{release=resolve;});return {wait,release};}
async function settle(page:Page,response:Promise<Response>,release:()=>void) {
  release();await (await response).finished();
  await page.evaluate(()=>new Promise<void>(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve()))));
}

test('a delayed idea restore cannot undo Start fresh after leaving Explore ideas',async({page})=>{
  const {run,ideas}=fixture();const delayed=gate();
  await page.route('**/api/runs/selection-run',route=>route.fulfill({json:run}));
  await page.route('**/api/ideas/selection-ideas',async route=>{await delayed.wait;await route.fulfill({json:ideas});});
  const request=page.waitForRequest(r=>r.url().endsWith('/api/ideas/selection-ideas'));
  await page.goto('/?run=selection-run&ideas=selection-ideas&view=ideas');await request;
  await page.getByRole('button',{name:'Workspace',exact:true}).click();
  await page.getByRole('button',{name:'Start fresh',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Your next idea belongs here.'})).toBeVisible();
  const response=page.waitForResponse(r=>r.url().endsWith('/api/ideas/selection-ideas'));
  await settle(page,response,delayed.release);
  expect(new URL(page.url()).search).toBe('');
  await page.reload();await expect(page.getByRole('heading',{name:'Your next idea belongs here.'})).toBeVisible();
  await expect(page.locator('.idea-card')).toHaveCount(0);
});

test('a delayed approval response cannot reselect a proposal after Start fresh',async({page})=>{
  const {run}=fixture();const delayed=gate();
  await page.route('**/api/runs/selection-run',route=>route.fulfill({json:run}));
  await page.route('**/api/runs/selection-run/approval',async route=>{await delayed.wait;await route.fulfill({json:{...run,status:'RETURNED',pendingApproval:null,result:{...run.pendingApproval,status:'RETURNED',approvalComment:'Narrow the scope.'}}});});
  await page.goto('/?run=selection-run');
  await page.getByLabel('Approval comment or requested changes').fill('Narrow the scope.');
  const request=page.waitForRequest(r=>r.url().endsWith('/approval')&&r.method()==='POST');
  await page.getByRole('button',{name:'Request changes',exact:true}).click();await request;
  await page.getByRole('button',{name:'Start fresh',exact:true}).click();
  const response=page.waitForResponse(r=>r.url().endsWith('/approval'));
  await settle(page,response,delayed.release);
  await expect(page.getByRole('heading',{name:'Your next idea belongs here.'})).toBeVisible();
  expect(new URL(page.url()).search).toBe('');
  await expect(page.locator('.proposal-title')).toHaveCount(0);
});

test('closing a proposal dialog ignores its delayed start response and allows a new form',async({page})=>{
  const {run}=fixture();const delayed=gate();
  await page.route('**/api/runs',async route=>{await delayed.wait;await route.fulfill({json:run});});
  await page.goto('/');await page.getByRole('button',{name:'New proposal',exact:true}).click();
  const request=page.waitForRequest(r=>r.url().endsWith('/api/runs')&&r.method()==='POST');
  await page.getByRole('button',{name:'Start research',exact:true}).click();await request;
  await page.getByRole('button',{name:'Close new proposal',exact:true}).click();
  const response=page.waitForResponse(r=>r.url().endsWith('/api/runs'));
  await settle(page,response,delayed.release);
  await expect(page.getByRole('heading',{name:'Your next idea belongs here.'})).toBeVisible();
  expect(new URL(page.url()).search).toBe('');
  await page.getByRole('button',{name:'New proposal',exact:true}).click();
  await expect(page.getByRole('button',{name:'Start research',exact:true})).toBeEnabled();
});
