import test from 'node:test';
import assert from 'node:assert/strict';
import { createDemo, GRANT_TYPE, RESOURCE } from './wag-demo.mjs';

async function withDemo(check) {
  const demo = await createDemo();
  try { await check(demo); } finally { await demo.close(); }
}

async function requestToken(demo, fields, headers = {}) {
  const response = await fetch(demo.tokenEndpoint, {
    method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded', ...headers },
    body: fields instanceof URLSearchParams ? fields : new URLSearchParams(fields),
  });
  return { status: response.status, headers: response.headers, body: await response.json() };
}

function fieldsFor(demo, extra = {}) {
  return { grant_type: GRANT_TYPE, assertion: demo.grantFor(), resource: RESOURCE, ...extra };
}

test('equivalent registered media types identify the same grant profile', () => withDemo(async demo => {
  for (const typ of ['oauth-wag+jwt', 'application/oauth-wag+jwt', 'OAUTH-WAG+JWT', 'APPLICATION/OAUTH-WAG+JWT']) {
    const result = await demo.token(demo.grantFor('agent/7f3d', {}, { typ }));
    assert.equal(result.status, 200);
    assert.equal(result.body.scope, 'docs:read');
  }
}));

test('unsupported critical extensions and payload encodings are refused', () => withDemo(async demo => {
  for (const header of [{ crit: ['example-extension'], 'example-extension': true }, { crit: [] }, { b64: false }]) {
    const result = await demo.token(demo.grantFor('agent/7f3d', {}, header));
    assert.equal(result.status, 400);
    assert.equal(result.body.error, 'invalid_grant');
  }
}));

test('this unauthenticated client profile refuses supplied authentication credentials', () => withDemo(async demo => {
  for (const extra of [{ client_id: 'example-client', client_secret: 'example-secret' },
    { client_assertion: 'unsupported', client_assertion_type: 'unsupported' }]) {
    const result = await requestToken(demo, fieldsFor(demo, extra));
    assert.equal(result.status, 400);
    assert.equal(result.body.error, 'invalid_client');
  }
  const result = await requestToken(demo, fieldsFor(demo), { Authorization: 'Basic ZXhhbXBsZTpleGFtcGxl' });
  assert.equal(result.status, 401);
  assert.equal(result.body.error, 'invalid_client');
  assert.equal(result.headers.get('www-authenticate'), 'Basic realm="token"');
  const identified = await requestToken(demo, fieldsFor(demo, { client_id: 'identifier-only' }));
  assert.equal(identified.status, 200);
}));

test('missing grant parameters and duplicate singleton fields produce invalid_request', () => withDemo(async demo => {
  for (const name of ['grant_type', 'assertion']) {
    const fields = fieldsFor(demo); delete fields[name];
    const result = await requestToken(demo, fields);
    assert.equal(result.status, 400); assert.equal(result.body.error, 'invalid_request');
  }
  const duplicate = new URLSearchParams(fieldsFor(demo, { scope: 'docs:read' }));
  duplicate.append('scope', 'docs:read');
  const result = await requestToken(demo, duplicate);
  assert.equal(result.status, 400); assert.equal(result.body.error, 'invalid_request');
  const unsupported = await requestToken(demo, fieldsFor(demo, { grant_type: 'unsupported' }));
  assert.equal(unsupported.body.error, 'unsupported_grant_type');
}));

test('resource restrictions return invalid_target for absent or multiple targets', () => withDemo(async demo => {
  const missing = fieldsFor(demo); delete missing.resource;
  const multiple = new URLSearchParams(fieldsFor(demo)); multiple.append('resource', RESOURCE);
  for (const fields of [missing, multiple]) {
    const result = await requestToken(demo, fields);
    assert.equal(result.status, 400); assert.equal(result.body.error, 'invalid_target');
  }
}));

test('form media type is case insensitive and accepts parameters, not suffix text', () => withDemo(async demo => {
  const valid = await requestToken(demo, fieldsFor(demo), {
    'Content-Type': 'Application/X-WWW-Form-Urlencoded; charset=UTF-8',
  });
  assert.equal(valid.status, 200);
  const invalid = await requestToken(demo, fieldsFor(demo), {
    'Content-Type': 'application/x-www-form-urlencoded-extra',
  });
  assert.equal(invalid.status, 400); assert.equal(invalid.body.error, 'invalid_request');
}));

test('successful and failed token responses prohibit caching', () => withDemo(async demo => {
  const success = await requestToken(demo, fieldsFor(demo));
  const failure = await requestToken(demo, {});
  assert.equal(success.status, 200); assert.equal(failure.status, 400);
  for (const result of [success, failure]) {
    assert.equal(result.headers.get('cache-control'), 'no-store');
    assert.equal(result.headers.get('pragma'), 'no-cache');
  }
}));

test('Bearer scheme casing and permitted spaces do not change the token identity', () => withDemo(async demo => {
  const issued = await demo.token(demo.grantFor());
  for (const scheme of ['Bearer ', 'bearer ', 'BEARER  ']) {
    const response = await fetch(demo.documentEndpoint, {
      headers: { Authorization: scheme + issued.body.access_token },
    });
    assert.equal(response.status, 200);
    assert.equal((await response.json()).actor.subject, 'agent/7f3d');
  }
  const absent = await fetch(demo.documentEndpoint);
  assert.equal(absent.status, 401);
  assert.equal(absent.headers.get('www-authenticate'), 'Bearer');
  assert.deepEqual(await absent.json(), {});
}));

test('oversized requests receive a complete HTTP error and leave the service usable', { timeout: 5000 },
  () => withDemo(async demo => {
    for (const bytes of [20_000, 1_000_000]) {
      const result = await requestToken(demo, fieldsFor(demo, { padding: 'x'.repeat(bytes) }));
      assert.equal(result.status, 400); assert.equal(result.body.error, 'invalid_request');
    }
    assert.equal((await demo.token(demo.grantFor())).status, 200);
  }));

test('issuer lifetime and receiver lifetime policies remain distinct', () => withDemo(async demo => {
  const normal = JSON.parse(Buffer.from(demo.grantFor().split('.')[1], 'base64url'));
  assert.equal(normal.exp - normal.iat, 45);
  const now = demo.now;
  const accepted = await demo.token(demo.grantFor('agent/7f3d', { iat: now, exp: now + 60 }));
  assert.equal(accepted.status, 200);
  assert.ok(accepted.body.expires_in > 0 && accepted.body.expires_in <= 45);
  const refused = await demo.token(demo.grantFor('agent/7f3d', { iat: now, exp: now + 61 }));
  assert.equal(refused.status, 400); assert.equal(refused.body.error, 'invalid_grant');
}));
