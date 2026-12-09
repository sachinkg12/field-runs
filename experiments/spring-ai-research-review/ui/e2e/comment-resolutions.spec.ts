import {test,expect} from '@playwright/test';

test('current owner confirmation, before and after, unresolved gate, and old review history stay visible',async({page})=>{
  const request={brief:{topic:'Resolution example',audience:'Java developers',durationMinutes:20,abstractWordLimit:250,sources:[]},feedback:[],revision:1,requestedChanges:''};
  const proposal={research:{request,findings:[]},title:'A reviewed proposal',abstractText:'A short abstract.',learningObjectives:['Trace a discovery request.'],outline:[{title:'Example',minutes:20,description:'Trace the request.'}],claims:[]};
  const issue={code:'HUMAN_REQUEST',claimId:'proposal',severity:'blocking',message:'Human requested changes',suggestedChange:'Explain a discovery request.'};
  const initial={runId:'earlier',round:1,draftRevision:0,status:'open',explanation:'An example is missing.',path:'/learningObjectives/0',afterText:'Describe MCP.',disposition:'raised',confirmedBy:'audience',currentIssue:issue};
  const latest={runId:'resolution-ui',round:2,draftRevision:1,status:'resolved',explanation:'The current objective explicitly traces the requested discovery call.',path:'/learningObjectives/0',afterText:proposal.learningObjectives[0],disposition:'present',confirmedBy:'audience',currentIssue:null};
  const comment={id:'comment-fixed',requestedBy:'human',reviewer:'audience',issue,raisedRunId:'earlier',raisedRound:1,beforePath:'/learningObjectives/0',beforeText:'Describe MCP.',required:true,history:[initial,latest]};
  const history={lineageId:'earlier',runId:'resolution-ui',round:2,comments:[comment]};
  const review={proposal,reviews:[],issues:[],reviewHistory:history};
  const run={id:'resolution-ui',sessionId:'session',scenarioId:'standard',mode:'demo',createdAt:'2026-12-06T18:00:00Z',status:'AWAITING_APPROVAL',error:'',request,pendingApproval:{...review,status:'AWAITING_APPROVAL',approvalComment:''},result:null,drafts:[proposal],reviews:[review],events:[],modelCalls:0,inputTokens:null,outputTokens:null};
  await page.route('**/api/runs/resolution-ui',route=>route.fulfill({json:run}));
  await page.goto('/?run=resolution-ui');
  const panel=page.getByRole('region',{name:'Comment resolutions'});
  await expect(panel).toContainText('Your requested changes');await expect(panel).toContainText('Describe MCP.');await expect(panel).toContainText(proposal.learningObjectives[0]);await expect(panel).toContainText(latest.explanation);
  await expect(page.getByRole('button',{name:'Approve draft',exact:true})).toBeEnabled();
  await panel.getByText('Comment history (2)',{exact:true}).click();await expect(panel).toContainText(initial.explanation);await expect(panel).toContainText('Earlier run');
  // A fresh empty issue list cannot substitute for the owner's current confirmation.
  latest.status='not_assessed';latest.confirmedBy='';latest.explanation='The reviewer could not confirm the requested example.';
  await page.reload();await expect(panel).toContainText('1 required · unresolved');await expect(page.getByRole('button',{name:'Approve draft',exact:true})).toBeDisabled();await expect(page.getByRole('button',{name:'Request changes',exact:true})).toBeEnabled();
  await expect(page.getByRole('button',{name:'Inspect Validate',exact:true})).toContainText('Changes required');
  latest.status='resolved';latest.confirmedBy='audience';latest.round=1;
  await page.reload();await expect(page.getByRole('button',{name:'Approve draft',exact:true})).toBeDisabled();
  Object.assign(run,{status:'RETURNED',result:run.pendingApproval,pendingApproval:null});
  await page.reload();await page.getByRole('button',{name:'Continue this proposal',exact:true}).click();
  const replace=page.getByRole('checkbox',{name:'Replace earlier human requests',exact:true});await expect(replace).not.toBeChecked();
  await replace.check();await page.getByLabel('Requested changes (optional)').fill('Use just one objective; earlier objective requests are withdrawn.');
  let submitted:any;
  await page.route('**/api/runs',async route=>{if(route.request().method()==='POST'){submitted=route.request().postDataJSON();await route.fulfill({json:run});}else await route.continue();});
  await page.getByRole('button',{name:'Start research',exact:true}).click();await expect(page.getByRole('dialog')).not.toBeVisible();
  expect(submitted.replaceHumanRequests).toBe(true);expect(submitted.continuationOf).toBe(run.id);
  await page.getByRole('button',{name:'Continue this proposal',exact:true}).click();await expect(replace).not.toBeChecked();
});
