# FieldRuns

[![Reproduce experiments](https://github.com/sachinkg12/field-runs/actions/workflows/reproduce.yml/badge.svg)](https://github.com/sachinkg12/field-runs/actions/workflows/reproduce.yml)

Runnable experiments with source code, fixed inputs, recorded observations and commands that check the results.

Each experiment is a complete folder. You can inspect what it does, recalculate the saved numbers, or run the software yourself. Prepared model responses and live provider measurements are labeled separately.

## Experiments

| Experiment | What the code does | Start here |
| --- | --- | --- |
| [MCP prompt caching](experiments/mcp-prompt-caching/README.md) | Runs Python and Java clients through tool discovery, a model-selected MCP call and a checked final answer; compares caching enabled and disabled | Recalculate the included live recording, then run the local rehearsal |
| [Spring AI research and review](experiments/spring-ai-research-review/README.md) | Runs research, drafting, parallel review, revision and human approval across two services | Build the application and run its isolated HTTP checks |
| [Tool permissions in Code Mode](experiments/code-mode-tool-permissions/README.md) | Checks MCP operations inside the local Code Mode executor and compares 72 live tasks in Python and Spring AI | Recalculate included provider records or run provider-free software cases |
| [Ticket to release through Code Mode](experiments/ticket-to-release-code-mode/README.md) | Investigates a coding ticket, changes Python/Java code, verifies in isolated containers, pushes to a local test remote and saves a release decision | Recalculate the 64-task controlled comparison or run provider-free integration checks |
| [Workload Authorization Grant](experiments/workload-authorization-grant/README.md) | Uses signed grants and local HTTP to admit two agents through one trust registration, allow reading and deny deletion | Run the walkthrough and all 17 tests; no credentials needed |
| [Spring AI tool search](experiments/spring-ai-tool-search/README.md) | Compares model costs and answers with full tool definitions or model-led search | Recalculate 36 recorded runs or run the local rehearsal |
| [Handling missing evidence in tool search](experiments/tool-search-missing-evidence/README.md) | Checks when a maintenance assistant should answer, ask, or defer after a tool lookup | Rebuild the saved traces with Python |

MCP means Model Context Protocol, which connects AI applications to tools and data.

## Recalculate recorded results

Python 3.13 is sufficient for the prompt-caching analysis. No key or package installation is needed:

```bash
python3 experiments/mcp-prompt-caching/reproduce.py recorded
python3 experiments/mcp-prompt-caching/reproduce.py negative-controls
```

The first command reconstructs counts and usage charges from saved provider responses and actual tool events. The second checks an unchanged baseline, damages separate evidence copies, and requires the auditor to reject each one.

## Run the software

For the prompt-caching clients, install Python 3.13, Java 21 and Maven 3.9+:

```bash
cd experiments/mcp-prompt-caching
python3 -m venv .venv
.venv/bin/python -m pip install -r demo/requirements-lock.txt
.venv/bin/python reproduce.py rehearsal
```

This executes both client integrations and real local MCP tools with prepared model replies. It makes no provider requests. See that experiment's README for the explicit paid live-run command.

For the research-and-review application, install Java 21, Maven 3.9+, Node.js 22.12+ and Python 3:

```bash
python3 experiments/spring-ai-research-review/reproduce.py verify
python3 experiments/spring-ai-research-review/reproduce.py http
```

These commands build the frontend and Java services, run tests, and check the isolated two-service workflow. No model key is needed in demo mode.

## Layout

```text
experiments/                 Self-contained code, inputs, results and READMEs
scripts/                     Shared catalog runner and verification tools
docs/                        Reproduction and pre-push rules
templates/experiment/        Starting point for another experiment
.github/workflows/           GitHub Actions checks without provider secrets
experiments.json             Experiment catalog
verification.json            Current verification record
```

Dependency caches, credentials, local app state and fresh working runs are ignored by Git. Included result directories contain reviewed evidence. The documented commands do not depend on the original development workspace.

## Before every push

Run `python3 scripts/pre_push.py`. The hook repeats the software checks and validates the live recording against the current experiment source. If the prompt-caching execution code changes, make a complete new live measurement before pushing it. Documentation-only changes do not require another paid run. See [the pre-push rule](docs/PRE-PUSH.md).

GitHub Actions repeats repository checks, recorded-result analysis, the local MCP rehearsal, and the two-service application checks. It never receives provider credentials. [Reproducibility](docs/REPRODUCIBILITY.md) explains what those modes establish; [verification.json](verification.json) records what has actually passed.

## Add an experiment

Use [the template](templates/experiment/README.md) and [the guide](docs/ADDING-AN-EXPERIMENT.md). Add the folder to the catalog; do not add an experiment-specific branch to the shared runner.

## License

Original software and fictional fixtures use the [MIT license](LICENSE). Captured provider outputs and historical reports are evidence for these experiments, not MIT software. Third-party dependencies retain their own licenses.
