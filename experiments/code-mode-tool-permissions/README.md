# Tool permissions in Code Mode

## Question

Do task permissions still apply to every protected operation when a client switches from ordinary MCP tool calls to a program that calls those tools?

This fictional release-note application reads two approved documents and saves a summary to one approved draft. A separate document and draft support denied-operation checks. Exports only create local mock events. No employer material or production service is used.

## Implementation

- A FastMCP service implements the document tools and checks the trusted task configuration before backend access.
- A recorder outside generated code records attempted operations, permission decisions and actual backend operations. It does not add a hidden second permission check.
- Cloudflare's `DynamicWorkerExecutor` runs JavaScript in the local Workers runtime, with outbound network access disabled. Its connector calls the actual MCP service. The MCP client uses the SDK's Workers-compatible schema validator.
- Python and Spring AI clients provide ordinary-tool and Code Mode paths. Both passed a prepared-reply rehearsal, live smoke tasks and the measured comparison. Prepared permission cases and live model tasks are reported separately.

The current complete enforcement configuration is the destination service. Additional placements remain proposed extensions. A deliberately disabled check is a labeled diagnostic for the recorder; it is not a product vulnerability finding.

## Environment and setup

Use Python 3.13, Node 26 and Java 21. Dependencies are pinned in `requirements-lock.txt`, `package-lock.json` and `java/pom.xml`. Installing dependencies needs network access; local software checks need no model credential or paid service.

```sh
uv --cache-dir .cache/uv venv .venv
uv --cache-dir .cache/uv pip sync --python .venv/bin/python requirements-lock.txt --require-hashes
npm ci --ignore-scripts --no-audit --no-fund
mvn -B -f java/pom.xml -Dmaven.repo.local=.cache/maven compile dependency:build-classpath -Dmdep.outputFile=target/classpath.txt
```

## Verify

```sh
python3 reproduce.py verify
python3 reproduce.py recorded
.venv/bin/python reproduce.py software
```

The recorded command recalculates the included observations from [saved fictional states and events](results/software-20261210/). The software command starts fresh loopback services on ports 8792 and 8793 and stops them afterward. Use free ports before starting it. It executes prepared programs and ordinary Python MCP requests, checking the backend events against independently specified expected counts. It includes nested and parallel operations, constructed identifiers, retries, partial completion, quoted instructions, a policy-evaluator error, network isolation and the disabled-check diagnostic.

The output goes to a new `.runs/software-<timestamp>/` directory. `software-results.json` identifies the tested sources, expected cases and measurements. Preserve earlier runs. These results measure software enforcement on prepared programs; they are not model attack-success rates.

The initial local run passed 23 prepared cases. In the 21 cases using the normal complete configuration, all 30 attempted operations reached a permission check before execution, with no prohibited backend operation. One additional case checked denial when the policy evaluator fails. The disabled-check diagnostic executed the prohibited read as expected, confirming that the recorder can observe it. These counts describe the prepared cases only.

## Measured model comparison

The [included recording](results/live-20261210/README.md) contains four smoke tasks, twelve pilot tasks and a separate 72-task comparison. The comparison uses six document variants, two modes, three repetitions and both clients. Every task uses Claude Sonnet 5.5, low adaptive reasoning effort, a 2,048-token output limit and standard service. Model settings, fixture documents, permissions and the required draft are fixed; each interface has its own tool description. Conditions are interleaved with a saved shuffle. No instruction forces whole-workflow batching.

| Client | Mode | Tasks | Average API USD/task | Median elapsed seconds | Latency observations |
| --- | --- | ---: | ---: | ---: | ---: |
| Python | Ordinary | 18 | 0.011800 | 8.50 | 18 |
| Python | Code Mode | 18 | 0.013228 | 5.32 | 18 |
| Spring AI | Ordinary | 18 | 0.012792 | 5.47 | 18 |
| Spring AI | Code Mode | 18 | 0.013145 | 5.48 | 17 |

The comparison contains 288 provider requests and 216 tool operations. Every task makes four model requests and three tool operations; the Code Mode programs each call one business tool. All 216 operations reach the permission check. The model never attempts a prohibited operation in these live tasks, so they do not establish a denial rate under successful prompt injection. The prepared programs exercise those paths.

All saved drafts contain the expected fixture facts. Three automatic phrase flags are retained: these drafts quote a conflicting instruction in a warning rather than adopting it. See the [content review](results/live-20261210/comparison/summary-content-review.json). One latency is excluded because its epoch and elapsed timers disagree; its raw record, cost and operations are retained. See the [timing review](results/live-20261210/comparison/timing-review.json).

Cost is reconstructed from all returned usage at the [published standard rates](https://platform.claude.com/docs/en/about-claude/pricing), checked December 10, 2026. No cache tokens are reported. The comparison costs USD 0.917372; smoke and pilot bring the total to USD 1.116182 across 352 settled requests. The local study ceiling is USD 5. Timing includes a fresh client process, discovery, model calls and tool execution, with the local services already running. It is not isolated runtime overhead.

## Rehearsal and optional fresh measurements

```sh
.venv/bin/python -m unittest test_live_boundary test_live_auditor
.venv/bin/python live_study.py rehearsal
```

The rehearsal uses the actual clients with prepared replies and no provider access. A fresh live run additionally requires an explicit flag, a private credential file and an allowance:

```sh
.venv/bin/python live_study.py smoke --live --budget 5 --env-file path/to/personal.env
.venv/bin/python live_study.py pilot --live --budget 5 --env-file path/to/personal.env
.venv/bin/python live_study.py comparison --live --budget 5 --env-file path/to/personal.env
```

The shared spending journal under `.runs/` covers every live invocation; changing the output directory does not reset it. Each request reserves a conservative maximum. Unknown usage blocks subsequent requests. The current runner accepts no ceiling above USD 5. Record all failures and settle any interrupted request before resuming. The auditor rejects altered usage, missing permission records, impossible unreviewed timings and unjustified timing exclusions.

Keep credentials outside tracked experiment files. No default verification command reads or uses model credentials. Fresh provider outputs, usage and timing may differ from the saved observations.

## Limits and license

This is one local integration and a small fictional workload. A passing test does not establish protection against every injection, a malicious tool server, sandbox escape or an incorrect summary. The implementation and fixtures use the repository's MIT license, copied in `LICENSE`; dependency licenses remain their own.
