# Workload Authorization Grant with a local document service

This example tests how two software callers representing agents obtain limited API access through one trusted issuer registration. It follows the grant shape in [draft revision 02](https://datatracker.ietf.org/doc/html/draft-carleton-workload-authz-grant-02), an individual Internet-Draft, not an approved standard.

## Run it

Use Node.js 20 or later. The current local validation used Node.js 24.22.3. No npm installation, cloud account, API key or model call is needed.

```sh
node wag-demo.mjs
node --test wag-demo.test.mjs
node verify.mjs
```

The example opens two temporary HTTP servers on 127.0.0.1 and closes them when finished. It generates an ES256 signing key in memory and performs actual HTTP requests. The issuer is a local fixture; there is no connection to an external identity provider. The https://*.example values are logical identifiers, not network destinations.

## Expected observations

| Operation | HTTP status |
| --- | --- |
| First agent requests reading and deletion | 200; only docs:read granted |
| Second agent requests access under the same trust registration | 200 |
| Read a document | 200 |
| Delete a document | 403 |
| Reuse an accepted grant | 400 |
| Present a grant for the wrong authorization server | 400 |
| Present an expired grant | 400 |
| Blocked first agent requests a new token | 400 |
| Second agent requests another token | 200 |
| First agent uses an outstanding token before expiry | 200 |
| First agent uses that token after expiry | 401 |

There is one issuer registration and two successfully admitted agents. Seven automated tests also check signatures, audience, customer separation, allowed algorithms, token type, scopes and a misleading display name. A separate test waits for real time to expire a token; the walkthrough uses a clock offset for its final expiry step.

## What is reproducible

The status sequence and admission/denial decisions are checked. Keys, signatures, token strings, grant identifiers, ephemeral ports and timings intentionally vary. Passing these checks is not a guarantee of production security or protocol interoperability.

Both grants and access tokens are bearer credentials. The issuer's private key belongs to the local issuer fixture, not an independently deployed agent. The server accepts only the configured issuer and public key. Custom roles and tenant claims, single-use grants and the local lifetime policy are choices made by this demonstration. New-token blocking does not immediately revoke outstanding access tokens.

This has not been tested against a vendor implementation. It has no real platform attestation, TLS deployment, key rotation, durable state, distributed replay handling or MCP transport. The document API is a local HTTP service. Do not use it as a production authorization server.

## Files

- wag-demo.mjs: issuer fixture, authorization server, document API and HTTP walkthrough.
- wag-demo.test.mjs: seven tests against actual local HTTP endpoints.
- verify.mjs: runs the tests and checks the walkthrough's decisions.
- package.json and .node-version: commands and the validated local runtime version. There are no third-party packages or package lockfile.

The software uses the MIT license in LICENSE. No provider output or paid service is involved.

## Recorded local checks

The first recorded run is preserved in results/2026-12-14, with its producing source in source/. A later check after changing only the fictional organization identifiers is recorded separately in results/2026-12-14-neutral-names. Both runs check the same decisions. To rerun the first source, copy its source/ folder elsewhere and run node verify.mjs there.
