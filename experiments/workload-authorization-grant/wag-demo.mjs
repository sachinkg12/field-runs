// Local teaching example. No real identity provider, cloud account or AI model.
// Targets the grant shape in draft-carleton-workload-authz-grant-02.
import { generateKeyPairSync, randomBytes, randomUUID, sign, verify } from 'node:crypto';
import { createServer } from 'node:http';
import { pathToFileURL } from 'node:url';

export const ISSUER = 'https://identity.example';
export const AUTH_SERVER = 'https://auth.docs.example';
export const RESOURCE = 'https://docs.example/api';
export const GRANT_TYPE = 'urn:ietf:params:oauth:grant-type:jwt-bearer';
const identityKey = (issuer, subject) => JSON.stringify([issuer, subject]);
const encode = value => Buffer.from(JSON.stringify(value)).toString('base64url');

class OAuthError extends Error {
  constructor(code, { status = 400, challenge } = {}) {
    super(code); this.code = code; this.status = status; this.challenge = challenge;
  }
}

function decodePart(part) {
  if (!/^[A-Za-z0-9_-]+$/.test(part)) throw new OAuthError('invalid_grant');
  const decoded = JSON.parse(Buffer.from(part, 'base64url').toString('utf8'));
  if (!decoded || typeof decoded !== 'object' || Array.isArray(decoded)) {
    throw new OAuthError('invalid_grant');
  }
  return decoded;
}

function signedJwt(privateKey, claims, header = {}) {
  const protectedHeader = { alg: 'ES256', typ: 'oauth-wag+jwt', kid: 'demo-key-1', ...header };
  const input = `${encode(protectedHeader)}.${encode(claims)}`;
  const signature = sign('sha256', Buffer.from(input), {
    key: privateKey, dsaEncoding: 'ieee-p1363',
  }).toString('base64url');
  return `${input}.${signature}`;
}

function reply(response, status, body) {
  response.writeHead(status, {
    'Content-Type': 'application/json', 'Cache-Control': 'no-store', 'Pragma': 'no-cache',
  });
  response.end(JSON.stringify(body));
}

async function readForm(request) {
  const mediaType = request.headers['content-type']?.split(';', 1)[0].trim().toLowerCase();
  if (mediaType !== 'application/x-www-form-urlencoded') {
    throw new OAuthError('invalid_request');
  }
  // Drain an oversized body without retaining it or destroying the socket before
  // the HTTP error can be sent. Exiting an async iterator closes its stream.
  const body = await new Promise((resolve, reject) => {
    let chunks = [], bytes = 0, finished = false;
    const fail = () => {
      if (finished) return;
      finished = true; chunks = []; reject(new OAuthError('invalid_request'));
    };
    request.on('data', chunk => {
      if (finished) return;
      bytes += chunk.length;
      if (bytes > 16_384) { fail(); return; }
      chunks.push(chunk);
    });
    request.once('end', () => {
      if (finished) return;
      finished = true; resolve(Buffer.concat(chunks).toString('utf8'));
    });
    request.once('error', fail);
    request.once('aborted', fail);
  });
  const form = new URLSearchParams(body);
  for (const name of ['grant_type', 'assertion', 'scope', 'client_id', 'client_secret',
    'client_assertion', 'client_assertion_type']) {
    if (form.getAll(name).length > 1) throw new OAuthError('invalid_request');
  }
  return form;
}

function rejectUnsupportedClientAuthentication(request, form) {
  // This example supports the WAG exchange without client authentication. It
  // has no registered client credentials, so supplied credentials cannot pass.
  const authorization = request.headers.authorization;
  if (authorization !== undefined) {
    const scheme = authorization.match(/^([!#$%&'*+.^_`|~0-9A-Za-z-]+)(?:[ \t]|$)/)?.[1];
    throw new OAuthError('invalid_client', {
      status: 401, challenge: `${scheme || 'Basic'} realm="token"`,
    });
  }
  if (['client_secret', 'client_assertion', 'client_assertion_type'].some(name => form.has(name))) {
    throw new OAuthError('invalid_client');
  }
  // client_id by itself is an identifier, not an authentication credential.
  // The WAG draft attaches no meaning to it.
}

function validateGrantHeader(header, registration) {
  const type = typeof header.typ === 'string' ? header.typ.toLowerCase() : '';
  const mediaType = type.includes('/') ? type : `application/${type}`;
  if (!registration || header.alg !== 'ES256' || mediaType !== 'application/oauth-wag+jwt'
      || header.kid !== registration.kid
      || Object.hasOwn(header, 'crit') || Object.hasOwn(header, 'b64')) {
    // No critical JOSE extensions or alternate payload encodings are supported.
    throw new OAuthError('invalid_grant');
  }
}

export async function createDemo() {
  const { privateKey, publicKey } = generateKeyPairSync('ec', { namedCurve: 'prime256v1' });
  let timeOffset = 0;
  const currentTime = () => Math.floor(Date.now() / 1000) + timeOffset;
  // The platform knows its agents. The authorization server has no per-agent registry.
  const platformAgents = new Map([
    ['agent/7f3d', { roles: ['manual-review'], nickname: 'Manual reviewer' }],
    ['agent/b812', { roles: ['manual-review'], nickname: 'Second manual reviewer' }],
    ['agent/c913', { roles: ['unapproved-role'], nickname: 'Administrator' }],
  ]);
  // This is the one trust registration, plus this service's own access policy.
  const registrations = new Map([[ISSUER, {
    publicKey, kid: 'demo-key-1', tenant: 'example-docs',
    roleScopes: new Map([['manual-review', new Set(['docs:read'])]]),
  }]]);
  const usedGrants = new Map();
  const observedAgents = new Set();
  const blockedAgents = new Set();
  const accessTokens = new Map();

  // Issuer fixture runs in the test harness, not in the agent's trust boundary.
  function grantFor(subject = 'agent/7f3d', overrides = {}, header = {}) {
    const now = currentTime();
    const agent = platformAgents.get(subject);
    if (!agent) throw new Error('The platform has not created this agent');
    return signedJwt(privateKey, {
      iss: ISSUER, sub: subject, aud: AUTH_SERVER,
      iat: now, exp: now + 45, jti: randomUUID(), tenant: 'example-docs',
      roles: agent.roles, nickname: agent.nickname,
      scope: 'docs:read docs:delete', ...overrides,
    }, header);
  }

  function exchange(form) {
    const now = currentTime();
    if (!form.get('grant_type') || !form.get('assertion')) throw new OAuthError('invalid_request');
    if (form.get('grant_type') !== GRANT_TYPE) throw new OAuthError('unsupported_grant_type');
    const raw = form.get('assertion');
    const parts = raw.split('.');
    if (parts.length !== 3) throw new OAuthError('invalid_grant');
    const header = decodePart(parts[0]);
    const claims = decodePart(parts[1]);
    const registration = registrations.get(claims.iss);
    // Unverified claims select only an existing registration, never a URL to fetch.
    validateGrantHeader(header, registration);
    if (!/^[A-Za-z0-9_-]+$/.test(parts[2])) throw new OAuthError('invalid_grant');
    const signature = Buffer.from(parts[2], 'base64url');
    if (signature.length !== 64 || !verify('sha256', Buffer.from(`${parts[0]}.${parts[1]}`), {
      key: registration.publicKey, dsaEncoding: 'ieee-p1363',
    }, signature)) throw new OAuthError('invalid_grant');
    const audiences = Array.isArray(claims.aud) ? claims.aud : [claims.aud];
    if (audiences.length !== 1 || audiences[0] !== AUTH_SERVER || claims.tenant !== registration.tenant
        || typeof claims.sub !== 'string' || !claims.sub
        || typeof claims.jti !== 'string' || !claims.jti
        || !Number.isSafeInteger(claims.iat) || !Number.isSafeInteger(claims.exp)
        || claims.iat > now + 5 || claims.exp <= now || claims.exp <= claims.iat
        || claims.exp - claims.iat > 60
        || (claims.nbf !== undefined && (!Number.isSafeInteger(claims.nbf) || claims.nbf > now))) {
      throw new OAuthError('invalid_grant');
    }
    const resources = form.getAll('resource');
    if (resources.length !== 1 || resources[0] !== RESOURCE) throw new OAuthError('invalid_target');
    const actor = identityKey(claims.iss, claims.sub);
    if (blockedAgents.has(actor)) throw new OAuthError('invalid_grant');
    const replayKey = identityKey(claims.iss, claims.jti);
    for (const [key, expiry] of usedGrants) if (expiry <= now) usedGrants.delete(key);
    if (usedGrants.has(replayKey)) throw new OAuthError('invalid_grant');

    if (claims.scope !== undefined && typeof claims.scope !== 'string') throw new OAuthError('invalid_grant');
    if (claims.roles !== undefined && (!Array.isArray(claims.roles)
        || !claims.roles.every(role => typeof role === 'string'))) throw new OAuthError('invalid_grant');
    const roles = claims.roles ?? [];
    const permitted = new Set(roles.flatMap(role => [...(registration.roleScopes.get(role) ?? [])]));
    const asserted = claims.scope === undefined ? null : new Set(claims.scope.split(/\s+/).filter(Boolean));
    const requested = (form.get('scope') ?? claims.scope ?? 'docs:read').split(/\s+/).filter(Boolean);
    const granted = [...new Set(requested)].filter(scope => permitted.has(scope)
      && (asserted === null || asserted.has(scope)));
    if (!granted.length) throw new OAuthError('invalid_scope');

    // Single use is this demo's policy, not a MUST in draft -02.
    usedGrants.set(replayKey, claims.exp);
    observedAgents.add(actor);
    const token = randomBytes(32).toString('base64url');
    const expiresAt = Math.min(now + 45, claims.exp);
    accessTokens.set(token, {
      issuer: claims.iss, subject: claims.sub, tenant: claims.tenant,
      audience: RESOURCE, scopes: granted, expiresAt,
    });
    return { access_token: token, token_type: 'Bearer', expires_in: expiresAt - now,
      scope: granted.join(' ') };
  }

  const authorizationServer = createServer(async (request, response) => {
    if (request.method !== 'POST' || request.url !== '/token') return reply(response, 404, { error: 'not_found' });
    try {
      const form = await readForm(request);
      rejectUnsupportedClientAuthentication(request, form);
      reply(response, 200, exchange(form));
    } catch (error) {
      request.resume();
      if (error instanceof OAuthError) {
        if (error.challenge) response.setHeader('WWW-Authenticate', error.challenge);
        reply(response, error.status, { error: error.code });
      } else reply(response, 400, { error: 'invalid_grant' });
    }
  });
  const resourceServer = createServer((request, response) => {
    const now = currentTime();
    if (request.url !== '/documents' || !['GET', 'DELETE'].includes(request.method)) {
      return reply(response, 404, { error: 'not_found' });
    }
    const authorization = request.headers.authorization;
    if (authorization === undefined || !/^Bearer(?:[ \t]|$)/i.test(authorization)) {
      response.setHeader('WWW-Authenticate', 'Bearer');
      return reply(response, 401, {});
    }
    const credential = authorization.match(/^Bearer +([A-Za-z0-9._~+/-]+=*)$/i)?.[1];
    if (!credential) {
      response.setHeader('WWW-Authenticate', 'Bearer error="invalid_request"');
      return reply(response, 400, { error: 'invalid_request' });
    }
    const record = accessTokens.get(credential);
    if (!record || record.expiresAt <= now || record.audience !== RESOURCE) {
      response.setHeader('WWW-Authenticate', 'Bearer error="invalid_token"');
      return reply(response, 401, { error: 'invalid_token' });
    }
    const required = request.method === 'GET' ? 'docs:read' : 'docs:delete';
    if (!record.scopes.includes(required)) {
      response.setHeader('WWW-Authenticate', `Bearer error="insufficient_scope", scope="${required}"`);
      return reply(response, 403, { error: 'insufficient_scope' });
    }
    reply(response, 200, { actor: { issuer: record.issuer, subject: record.subject },
      documents: ['Public headphone manual'], action: 'read' });
  });
  const listen = server => new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', resolve);
  });
  await listen(authorizationServer);
  try { await listen(resourceServer); }
  catch (error) { authorizationServer.close(); throw error; }
  const base = server => `http://127.0.0.1:${server.address().port}`;

  return {
    grantFor,
    get tokenEndpoint() { return `${base(authorizationServer)}/token`; },
    get documentEndpoint() { return `${base(resourceServer)}/documents`; },
    async token(grant, { resource = RESOURCE, scope = 'docs:read docs:delete' } = {}) {
      const form = new URLSearchParams({ grant_type: GRANT_TYPE, assertion: grant, resource });
      if (scope !== null) form.set('scope', scope);
      const response = await fetch(`${base(authorizationServer)}/token`, {
        method: 'POST', body: form, headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      });
      return { status: response.status, body: await response.json() };
    },
    async document(token, method = 'GET') {
      const response = await fetch(`${base(resourceServer)}/documents`, {
        method, headers: { Authorization: `Bearer ${token}` },
      });
      return { status: response.status, body: await response.json() };
    },
    block(subject) { blockedAgents.add(identityKey(ISSUER, subject)); },
    advance(seconds) { timeOffset += seconds; },
    get now() { return currentTime(); },
    get observedAgents() { return observedAgents.size; },
    get trustRegistrations() { return registrations.size; },
    async close() {
      await Promise.all([authorizationServer, resourceServer].map(server => new Promise(resolve => server.close(resolve))));
    },
  };
}

export async function runDemo() {
  const demo = await createDemo();
  try {
    const firstGrant = demo.grantFor();
    const first = await demo.token(firstGrant);
    const second = await demo.token(demo.grantFor('agent/b812'));
    const token = first.body.access_token;
    const read = await demo.document(token);
    const remove = await demo.document(token, 'DELETE');
    const replay = await demo.token(firstGrant);
    const wrongAudience = await demo.token(demo.grantFor('agent/7f3d', { aud: 'https://other.example' }));
    const expired = await demo.token(demo.grantFor('agent/7f3d', { iat: demo.now - 60, exp: demo.now - 15 }));
    demo.block('agent/7f3d');
    const blocked = await demo.token(demo.grantFor());
    const otherAgent = await demo.token(demo.grantFor('agent/b812'));
    const outstanding = await demo.document(token);
    demo.advance(46);
    const oldToken = await demo.document(token);
    return {
      setup: 'Fictional local services. Real ES256 signatures and HTTP. No LLM or cloud calls.',
      trust_registrations: demo.trustRegistrations,
      agents_seen: demo.observedAgents,
      checks: [
        { action: 'First agent obtains token without per-agent registration', status: first.status, scope: first.body.scope },
        { action: 'Second new agent obtains token under the same policy', status: second.status, scope: second.body.scope },
        { action: 'Read a document', status: read.status, actor: read.body.actor.subject },
        { action: 'Delete a document', status: remove.status, error: remove.body.error },
        { action: 'Reuse an accepted grant', status: replay.status, error: replay.body.error },
        { action: 'Present grant to wrong audience', status: wrongAudience.status, error: wrongAudience.body.error },
        { action: 'Present expired grant', status: expired.status, error: expired.body.error },
        { action: 'Blocked first agent requests a new token', status: blocked.status, error: blocked.body.error },
        { action: 'Second agent still requests a new token', status: otherAgent.status },
        { action: 'Previously issued first-agent token before expiry', status: outstanding.status },
        { action: 'Previously issued first-agent token after expiry', status: oldToken.status, error: oldToken.body.error },
      ],
    };
  } finally { await demo.close(); }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  console.log(JSON.stringify(await runDemo(), null, 2));
}
