# Reproduce the code and numbers

| Mode | What runs | What it establishes |
| --- | --- | --- |
| Recorded analysis | Validates producing-source hashes, saved provider responses, tool events and checked answers | The included counts and usage charges can be recalculated |
| Local rehearsal | Runs actual client libraries and local services with prepared model replies | The software works with fixed inputs; fixture token counts do not measure provider caching |
| Live measurement | Makes new provider calls under the included configuration | A new observation, which can differ from an earlier response, price, cache state or timing |

## Inputs and source versions

Every included live run contains its task plan, configuration, exact producing-source snapshots, package versions, raw request and response bodies, tool events and answer checks. Recorded source and active source must match. A changed execution script or fixture makes verification fail rather than silently treating earlier numbers as a test of new code.

The public result export omits local worker-assignment files and process logs. They contain local machine locations and are not inputs to the result auditor. Saved model request and response bodies are not rewritten. The original local run remains in an ignored working directory.

Each experiment lists its historical evidence in `recorded-files.sha256`. The repository checker verifies those file hashes. This detects changed files; it does not prove the method or interpretation correct.

## Repeat a measurement

Use a new output directory. Preserve both successful and failed attempts. The prompt-caching study uses three batches per Python/Java and Sonnet/Opus/Fable combination, six questions with caching on and off, and two model requests per task. A full run plans 216 tasks and 432 generation requests.

The live command requires explicit paid opt-in and a stated allowance. A new per-run allowance does not erase previous spending records. The allowance uses estimated token charges and is not a provider-account hard cap.

The task-order seed is fixed. Cache namespaces, UUIDs, process IDs, ports, model responses and timings can vary. Fresh hosted-model outputs are therefore not promised to be identical.

## Verification before sharing

The [pre-push checks](PRE-PUSH.md) run the actual local software again, challenge the result auditor and confirm that the live recording matches the current source. GitHub Actions runs equivalent provider-free checks on Ubuntu 24.04. Exact local tool versions and hosted run links belong in `verification.json`; never describe a configured workflow as a successful hosted run.
