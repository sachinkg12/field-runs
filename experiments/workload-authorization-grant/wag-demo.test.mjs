import test from 'node:test';
import assert from 'node:assert/strict';
import { createDemo, runDemo, RESOURCE } from './wag-demo.mjs';

test('one trust registration admits two new agents; resource enforces granted scope', async () => {
  const d = await createDemo();
  try {
    assert.equal(d.observedAgents, 0);
    const a = await d.token(d.grantFor());
    const b = await d.token(d.grantFor('agent/b812'));
    assert.equal(d.trustRegistrations, 1);
    assert.equal(d.observedAgents, 2);
    assert.equal(a.status, 200); assert.equal(b.status, 200);
    assert.equal(a.body.scope, 'docs:read');
    assert.ok(a.body.expires_in > 0 && a.body.expires_in <= 45);
    assert.equal(a.body.refresh_token, undefined);
    const read = await d.document(a.body.access_token);
    assert.equal(read.status, 200); assert.equal(read.body.actor.subject, 'agent/7f3d');
    assert.equal((await d.document(a.body.access_token, 'DELETE')).status, 403);
  } finally { await d.close(); }
});

test('reject wrong issuer, audience, tenant, token type, key ID, algorithm and invalid time', async () => {
  const d = await createDemo();
  try {
    const cases = [
      [{ iss: 'https://attacker.example' }, {}],
      [{ aud: 'https://other.example' }, {}],
      [{ aud: ['https://auth.docs.example', 'https://other.example'] }, {}],
      [{ tenant: 'other-customer' }, {}],
      [{ exp: d.now - 1, iat: d.now - 40 }, {}],
      [{ iat: d.now + 20, exp: d.now + 45 }, {}],
      [{ nbf: d.now + 20 }, {}],
      [{ jti: '' }, {}], [{ sub: '' }, {}],
      [{ exp: d.now + 3600 }, {}],
      [{}, { typ: 'JWT' }], [{}, { alg: 'HS256' }], [{}, { kid: 'untrusted-key' }],
    ];
    for (const [claims, header] of cases) {
      const result = await d.token(d.grantFor('agent/7f3d', claims, header));
      assert.equal(result.status, 400, JSON.stringify([claims, header]));
      assert.equal(result.body.error, 'invalid_grant');
    }
    assert.equal(d.observedAgents, 0);
    const oneAudience = await d.token(d.grantFor('agent/7f3d', { aud: ['https://auth.docs.example'] }));
    assert.equal(oneAudience.status, 200);
  } finally { await d.close(); }
});

test('tampering fails cryptographic verification and accepted grants cannot be replayed', async () => {
  const d = await createDemo();
  try {
    const good = d.grantFor();
    const [header, payload, signature] = good.split('.');
    const claims = JSON.parse(Buffer.from(payload, 'base64url'));
    claims.roles = ['administrator'];
    const altered = `${header}.${Buffer.from(JSON.stringify(claims)).toString('base64url')}.${signature}`;
    assert.equal((await d.token(altered)).body.error, 'invalid_grant');
    assert.equal((await d.token(good)).status, 200);
    assert.equal((await d.token(good)).body.error, 'invalid_grant');
  } finally { await d.close(); }
});

test('a signed display name does not grant permission; role and scope policy still apply', async () => {
  const d = await createDemo();
  try {
    const namedAdmin = await d.token(d.grantFor('agent/c913'));
    assert.equal(namedAdmin.body.error, 'invalid_scope');
    const deleteOnly = await d.token(d.grantFor(), { scope: 'docs:delete' });
    assert.equal(deleteOnly.body.error, 'invalid_scope');
    const wrongResource = await d.token(d.grantFor(), { resource: `${RESOURCE}/another-account` });
    assert.equal(wrongResource.body.error, 'invalid_target');
    const absentClaim = await d.token(d.grantFor('agent/7f3d', { scope: undefined }));
    assert.equal(absentClaim.body.scope, 'docs:read');
    const narrowClaim = await d.token(d.grantFor('agent/7f3d', { scope: 'docs:delete' }), { scope: 'docs:read' });
    assert.equal(narrowClaim.body.error, 'invalid_scope');
  } finally { await d.close(); }
});

test('blocking new issuance does not invalidate an outstanding token; expiry does', async () => {
  const d = await createDemo();
  try {
    const old = await d.token(d.grantFor());
    d.block('agent/7f3d');
    assert.equal((await d.token(d.grantFor())).body.error, 'invalid_grant');
    assert.equal((await d.token(d.grantFor('agent/b812'))).status, 200);
    assert.equal((await d.document(old.body.access_token)).status, 200);
    d.advance(45);
    assert.equal((await d.document(old.body.access_token)).status, 401);
  } finally { await d.close(); }
});

test('article demonstration produces the documented sequence without leaking credentials', async () => {
  const output = await runDemo();
  assert.deepEqual(output.checks.map(c => c.status), [200,200,200,403,400,400,400,400,200,200,401]);
  assert.equal(output.trust_registrations, 1);
  assert.equal(output.agents_seen, 2);
  assert.ok(!JSON.stringify(output).includes('access_token'));
});

test('real elapsed time expires an issued token without advancing the test clock', async () => {
  const d = await createDemo();
  try {
    const token = await d.token(d.grantFor('agent/7f3d', { exp: d.now + 2 }));
    assert.equal(token.status, 200);
    assert.equal((await d.document(token.body.access_token)).status, 200);
    await new Promise(resolve => setTimeout(resolve, 2100));
    assert.equal((await d.document(token.body.access_token)).status, 401);
  } finally { await d.close(); }
});
