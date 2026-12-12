# Ordinary tools or Code Mode: complete a coding task

Compare two ways for an agent to use the same MCP application:

- **Ordinary calling:** the model requests tools and receives their results.
- **Code Mode:** the model writes JavaScript that calls tools and processes results before returning.

The application has a document job and a coding job. The document job reads two linked notes and saves a structured release record. The coding job adds pagination to document search and its Python and Java clients, verifies the changes, commits and pushes to a local test Git remote, then saves a release plan. It never pushes to an external remote or deploys a service.

Both interfaces use the same application permissions and completion checks. Python and Spring AI hosts share tool, execution, repository and verification contracts. New implementations register through those interfaces. Model providers and MCP transports stay outside the application domain.

## Check the measured results

The included December 12, 2026 comparison contains **64 live Python tasks and 547 provider responses**: two models, two jobs, two interfaces, caching on/off and four balanced repetitions. These are recorded model measurements, not prepared replies.

Code Mode cost more in all 16 document pairs and less in all 16 coding pairs. Estimated API charges total **$5.7830323**. Each task passed its declared result checks. This does not establish correctness for every input or a universal cost saving.

The [method and results](results/controlled-20261212/README.md), [measurements](results/controlled-20261212/measurements.csv) and [comparison](results/controlled-20261212/comparison.json) describe the scope. Recalculate them without an API key or model calls:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install --require-hashes -r requirements-lock.txt
.venv/bin/python recorded_results.py
```

The verifier reconstructs charges from raw provider usage, checks the request history and cache policies, replays the application checks over saved events, and verifies the CSV and comparison. It does not execute generated code, start services or read credentials. The compressed recording stores each original selected file as text and one shared producing-source snapshot. Private spending authorizations, credentials, personal paths and runtime directories are excluded. Private funding-journal checks are therefore outside this public verifier's scope.

## Run the application checks

Use Python 3.13.7, Node 26.12.1, Java 21 and Maven. Docker must be running. Install the pinned dependencies and verifier images:

```sh
npm ci --ignore-scripts --no-audit --no-fund
docker pull python@sha256:adafcc17694d715c905b4c7bebd96907a1fd5cf183395f0ebc4d3428bd22d92d
docker pull eclipse-temurin@sha256:83435ddf44f8299b65d24d1471d884fb31047559708e4013246d9159b75f4ed0
.venv/bin/python reproduce.py unit
.venv/bin/python reproduce.py recorded
.venv/bin/python reproduce.py software
.venv/bin/python reproduce.py boundary
.venv/bin/python reproduce.py rehearsal
```

These commands make no model API calls. The rehearsal runs Python and Spring AI in both interfaces, with approvals available or withheld. Prepared model replies drive real MCP, Code Mode, Git, container verification and release-plan handling. They test software behavior; they are not live-model cost observations. New reports go to distinct directories under `.runs/`.

The local services use ports 8892–8894. The Code Mode executor disables outbound networking. Generated Python and Java run only in pinned, network-disabled containers. Verification is tied to the candidate files; changing source invalidates earlier verification, approval and release decisions. A denied operation does not undo earlier permitted operations.

## What is included

- `app/`: tools, permissions, repository interfaces and release checks.
- `clients/`, `java/`: Python and Spring AI hosts.
- `verification/`, `fixtures/`: isolated verifiers, fixed inputs and reference checks.
- `tests/`: contracts, failure paths, budgeting and evidence validation.
- `recorded_results.py`, `results/controlled-20261212/`: provider-free reconstruction of the 64-task study.
- `results/prepared-20261210-final/`: prepared workflow recording used by regression checks.
- `results/native-python-pilot-20261211/summary/`: two preserved document packets used by usage-parser and failure-accounting regression tests.
- `plans/`: frozen machine-readable protocols required by the runner and regression checks.

The live adapters are opt-in. Default commands and GitHub Actions do not use provider keys or make paid calls. Existing study grants are consumed. Fresh model measurements need a new explicit spending authorization and durable journal; choosing a new output folder does not reset spending.

## Limits and license

Only three components contain executable source. Nine additional service records support discovery and dependency checks; they are not nine running services. The 24 selected coding cases cover pagination and compatibility, not every possible input. Fixture approvals are software-test inputs, not real reviewer endorsements. Prompt-injection resistance and sandbox escape are not established by these results.

Offline reconstruction of the saved observations is repeatable. Fresh model answers, costs and timings can differ. Code and fixtures use the included MIT license; dependencies retain their own licenses.
