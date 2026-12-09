# MCP prompt caching with Python and Java clients

A complete experiment comparing prompt caching enabled and disabled through Python and Java MCP clients.

## Question and method

Do the released LangChain and Spring AI integrations preserve their configured tool order, and how does enabling prompt caching change estimated usage charges within each integration?

Model Context Protocol (MCP) connects AI applications to tools and data. The study uses three local MCP servers and fictional build, deployment and document records. Each task discovers tools, lets the model select one, executes it through MCP, returns its result and checks the final answer. Native framework schemas remain unchanged. Compare caching on and off within a framework; this is not a framework efficiency ranking.

## Recalculate the recorded numbers

Python 3.13 is sufficient. No package installation, key, model request or Java build is needed:

```bash
python3 reproduce.py recorded --out .runs/recorded-summary.json
python3 reproduce.py negative-controls --out .runs/negative-controls.json
```

The first command verifies producing-source hashes and reconstructs the results from raw records. The second first checks the unchanged baseline, then damages separate copies of the evidence and requires each to fail. It leaves the reference files unchanged.

[Recorded results](RESULTS.md) show the full live run. The included reference recording uses all three models and both client integrations. The full procedure plans 216 tasks and 432 generation requests. `reproduce.py recorded` derives the actual counts, checked answers, token usage and estimated charges from that recording. The generated summary and its raw inputs are included under the path in `reference-run.json`.

Each framework/model combination contains 18 tasks per condition, with two model requests per task. Compare caching on and off within each framework. The frameworks use different native schemas and result encodings, so the numbers do not rank their inherent efficiency. Charges use the recorded standard-price rates, not a provider invoice. Task timing is a measured observation rather than a general speed claim.

## Run the actual clients with prepared model replies

Install Python 3.13, Java 21 and Maven 3.9+. Then:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r demo/requirements-lock.txt
.venv/bin/python reproduce.py rehearsal
```

This builds the Java integration and runs 72 tasks through both real integrations and actual local MCP servers. It makes no provider calls. Usage values are fixtures and cannot establish cache savings or model quality. UUIDs, process IDs, ports and timings vary; the task allocation and acceptance decisions are checked.

The Maven cache defaults to `.cache/maven`. To use another cache, set `FIELD_RUNS_MAVEN_REPO`. Fresh results go to `.runs/`; use `--out .runs/my-run` to choose an unused directory.

## Optional fresh provider measurement

Set `ANTHROPIC_API_KEY` in your environment, or an ignored `.env` in this folder. `FIELD_RUNS_ENV_FILE` can name a different explicit file. The default verification commands never read a provider key.

```bash
.venv/bin/python reproduce.py live --allow-paid --budget-usd 12
```

Read `paid-config.json` first. This command requests paid completions and runs all three batches. `--budget-usd 12` sets a separate estimated-usage allowance for the new run. Earlier ledgers are retained; the per-run ledger is included with its evidence. The allowance is not an account hard cap. Future output, usage, availability, cache behavior and latency can differ.

## Files and checks

- `reference-run.json`: the included live recording used by the default result checker.
- `results/`: reviewed recordings, exact producing-source snapshots and calculated summaries.
- `demo/`: independent contracts, fictional records and fully pinned Python dependencies.
- `java/`: the actual Spring AI integration.
- `audit_study_v2.py`: checks raw request/response bodies, real tool execution and accepted answers.
- `test_study_auditor_v2.py`: deliberately corrupts copies of the evidence.
- `runtime_paths.py`: portable cache and credential configuration.

The reference checker requires current execution source to match the recording. If you change it, make and audit a new live recording before pushing. The pre-push hook also repeats the provider-free rehearsal. GitHub Actions checks the recorded numbers and runs the local software without provider secrets.

The public export excludes local worker-assignment files and process logs. Raw model bodies and tool events used by the auditor are retained. Original code and fictional fixtures use the MIT license in `LICENSE.txt`; captured provider outputs are evidence rather than MIT software.
