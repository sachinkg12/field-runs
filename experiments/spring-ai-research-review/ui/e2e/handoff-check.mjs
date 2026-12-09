import { chromium, expect } from '@playwright/test';
import { writeFile } from 'node:fs/promises';
import path from 'node:path';

const base=process.env.STUDIO_TEST_URL || 'http://127.0.0.1:8090';
const id=process.env.STUDIO_LIVE_RUN_ID;
const directory=process.env.STUDIO_LIVE_ARTIFACT_DIRECTORY;
if (!id || !directory) throw new Error('Set the run ID and handoff artifact directory.');
const report={status:'failed',checks:{}};
const browser=await chromium.launch({executablePath:process.env.STUDIO_CHROME_PATH || undefined});
try {
  const page=await browser.newPage({viewport:{width:1280,height:900}});
  await page.goto(base);
  const run=await (await page.request.get(base+'/api/runs/'+id)).json();
  expect(run.status).toBe('AWAITING_APPROVAL');
  const blocked=run.pendingApproval.issues.some(issue => issue.severity==='blocking');
  await page.goto(base+'/?run='+id);
  const heading=page.getByRole('heading',{name:blocked?'Your review is needed.':'The next step is yours.'});
  await expect(heading).toBeVisible();
  await page.getByRole('button',{name:'Inspect Your approval',exact:true}).click();
  await expect(heading).toBeInViewport();
  report.checks.approvalStepOpensHumanReview=true;
  const approve=page.getByRole('button',{name:'Approve draft',exact:true});
  if (blocked) await expect(approve).toBeDisabled(); else await expect(approve).toBeEnabled();
  report.checks.approvalMatchesBlockingIssues=true;
  await expect(page.getByRole('button',{name:'Request changes',exact:true})).toBeEnabled();
  report.checks.requestChangesAvailable=true;
  if (run.drafts.length>1) {
    await expect(page.getByText(/Revision \d of 2:/)).toBeVisible();
    report.checks.revisionReasonVisible=true;
  }
  await page.screenshot({path:path.join(directory,'human-review-ready.png'),fullPage:true});
  report.status='passed';
} catch (error) {report.failureType=error.name;console.error(error.message);process.exitCode=1;}
finally {await browser.close();await writeFile(path.join(directory,'browser.json'),JSON.stringify(report,null,2)+'\n');}
console.log(JSON.stringify(report));
