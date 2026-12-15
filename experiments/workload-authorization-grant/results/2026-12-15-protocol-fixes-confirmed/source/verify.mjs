import { spawnSync } from 'node:child_process';
import assert from 'node:assert/strict';
import { runDemo } from './wag-demo.mjs';
const tests = spawnSync(process.execPath, ['--test', 'wag-demo.test.mjs', 'protocol.test.mjs'], {
  cwd: new URL('.', import.meta.url), stdio: 'inherit'
});
if (tests.error) throw tests.error;
if (tests.status !== 0) process.exit(tests.status ?? 1);
const observed = await runDemo();
assert.deepEqual(observed.checks.map(x => x.status), [200,200,200,403,400,400,400,400,200,200,401]);
assert.equal(observed.trust_registrations, 1);
assert.equal(observed.agents_seen, 2);
console.log(JSON.stringify(observed, null, 2));
