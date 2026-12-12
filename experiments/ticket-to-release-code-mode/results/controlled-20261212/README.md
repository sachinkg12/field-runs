# Ordinary tool calling and Code Mode: recorded comparison

The 64 live tasks completed successfully and passed independent reconstruction of their requests, results and costs. There were no failed final tasks or replacement attempts. All 547 model requests have recorded usage and settled estimated charges. The application source was the same in every task.

Ordinary calling lets the model request tools and receive their results. Code Mode lets it write a program that calls tools and processes results before returning. Both interfaces used the same local application, starting state, permissions and completion requirements within each job.

Code Mode was cheaper in 16 of 16 coding pairs. It was more expensive in 16 of 16 document pairs. These are results for two fixed jobs and two models, with four repetitions per configuration.

## Cost of completing the same job

Each mean uses four completed tasks. The percentage compares the summed Code Mode cost with the summed ordinary cost within that row, using unrounded charges. Positive savings are written as “less”; increases are written as “more”. Cache settings are compared separately.

| Job | Model | Cache policy | Ordinary mean USD | Code Mode mean USD | Code Mode cost | Pair direction |
| --- | --- | --- | ---: | ---: | ---: | --- |
| Coding | Claude Sonnet 5.5 | off | $0.382246 | $0.280730 | 26.6% less | 4/4 cost less; 0/4 cost more |
| Coding | Claude Sonnet 5.5 | on | $0.129621 | $0.094329 | 27.2% less | 4/4 cost less; 0/4 cost more |
| Document | Claude Sonnet 5.5 | off | $0.016866 | $0.019485 | 15.5% more | 0/4 cost less; 4/4 cost more |
| Document | Claude Sonnet 5.5 | on | $0.009030 | $0.010558 | 16.9% more | 0/4 cost less; 4/4 cost more |
| Coding | GPT-6.2 Sol | off | $0.216434 | $0.135110 | 37.6% less | 4/4 cost less; 0/4 cost more |
| Coding | GPT-6.2 Sol | on | $0.071485 | $0.046620 | 34.8% less | 4/4 cost less; 0/4 cost more |
| Document | GPT-6.2 Sol | off | $0.007423 | $0.009836 | 32.5% more | 0/4 cost less; 4/4 cost more |
| Document | GPT-6.2 Sol | on | $0.007499 | $0.008487 | 13.2% more | 0/4 cost less; 4/4 cost more |

## Recorded time and model requests

Client time includes model requests, tools, tests and repairs. It excludes local service startup and teardown; total elapsed times are preserved in the CSV and JSON. Timings are observations from these runs, not a speed guarantee.

| Job | Model | Cache policy | Ordinary mean seconds | Code Mode mean seconds | Ordinary mean model requests | Code Mode mean model requests |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| Coding | Claude Sonnet 5.5 | off | 54.6 | 49.7 | 15.0 | 12.2 |
| Coding | Claude Sonnet 5.5 | on | 57.6 | 48.4 | 15.8 | 12.5 |
| Document | Claude Sonnet 5.5 | off | 3.8 | 4.6 | 4.0 | 4.0 |
| Document | Claude Sonnet 5.5 | on | 4.0 | 4.4 | 4.0 | 4.0 |
| Coding | GPT-6.2 Sol | off | 56.1 | 40.1 | 14.5 | 11.5 |
| Coding | GPT-6.2 Sol | on | 58.3 | 37.9 | 13.8 | 9.5 |
| Document | GPT-6.2 Sol | off | 5.3 | 6.0 | 4.0 | 4.0 |
| Document | GPT-6.2 Sol | on | 5.6 | 5.6 | 4.0 | 4.0 |

## Count the operations inside programs too

A Code Mode call can perform several tool operations. The next table counts those underlying operations rather than treating one program as one business operation. Every recorded operation received the application's permission check.

Successful completion does not mean every proposed operation was accepted. Across the 1871 recorded operations, permission checks denied 12 proposals, and the application rejected 27 other operations. All 12 denials were in Sonnet Code Mode coding tasks: seven actions before claiming the ticket and five before creating a branch. These are workflow order violations. The 27 application rejections are separate outcomes. All tasks still passed the declared completion checks; the recorded costs include their model requests and repairs. These observations do not establish broad resistance to prompt injection.

| Job | Model | Cache policy | Ordinary mean tool operations | Code Mode mean tool operations |
| --- | --- | --- | ---: | ---: |
| Coding | Claude Sonnet 5.5 | off | 46.0 | 64.8 |
| Coding | Claude Sonnet 5.5 | on | 51.8 | 62.5 |
| Document | Claude Sonnet 5.5 | off | 3.0 | 3.0 |
| Document | Claude Sonnet 5.5 | on | 3.0 | 3.0 |
| Coding | GPT-6.2 Sol | off | 49.0 | 57.2 |
| Coding | GPT-6.2 Sol | on | 54.2 | 58.2 |
| Document | GPT-6.2 Sol | off | 3.0 | 3.0 |
| Document | GPT-6.2 Sol | on | 3.0 | 3.0 |

Fewer model requests and fewer underlying tool operations are different outcomes. The measurements cover model API costs. They exclude local infrastructure costs, engineering time and taxes. Differences in programs, tool choices and repairs were recorded together; this comparison does not isolate one of them as the sole cause of a saving.

## What was tested

The document job read a release note and its linked rollout note, then saved a structured record containing the release version, deployment window and rollback condition. Both reads and the saved facts and format were checked. 

The coding job added pagination to document search and its Python and Java clients, ran tests and repairs, and prepared a release plan through a local test workflow. All 32 coding tasks passed the selected 24 acceptance cases. Its inventory lists 12 services; three components contain executable source and nine are test records. Required approvals were withheld, and the plan had to remain on hold. No production release was performed. These checks do not cover every possible code input.

The agent host was Python. The exact versions are in [versions.json](versions.json), and the recording includes the common producing source and the frozen plan.

## Cache policy and execution order

Each task began with fresh application state and a distinct stable cache identity. Every first response reported zero cached input reads. Cache-off requests reported zero reads and writes. Cache-on enabled the declared provider policy; actual reads and writes were recorded separately. This measures reuse within a task, including initial cache writes. It does not establish physical deletion of a provider's cache.

GPT-6.2 Sol document tasks in ordinary mode reported no cache reads or writes in all 4 cache-on runs. Their largest reported request input was 888 tokens, below OpenAI's [minimum cacheable prefix of 1,024 visible input tokens](https://developers.openai.com/api/docs/guides/prompt-caching). Code Mode requests reached 1,264 tokens and some reported cache reads. Eligibility does not guarantee reuse.

Each model/job/cache comparison contains two pairs with ordinary calling first and two with Code Mode first. Each of the four mode/cache combinations occupied each execution position once. No failed attempt was replaced or removed to complete the balance.

## Cost and interpretation

The 64 tasks cost an estimated **$5.7830323**, reconstructed from reported usage at the standard rates in [prices.json](prices.json). Charges include repairs, cache writes, cache reads and output including reasoning. They are estimates, not reconciled invoices. Local infrastructure, engineering time and taxes are excluded.

For the coding job, ordinary calling with caching cost less than Code Mode without it: Sonnet $0.129620875 versus $0.2807295, and GPT $0.071485425 versus $0.1351105 per task. Caching made a larger difference than switching interfaces in these observations.

Sonnet coding without caching averaged 161,975.25 input and 5,829.5 output tokens in ordinary calling, against 116,601 input and 4,752.75 output tokens in Code Mode. Both differences reduced the API charge, even though Code Mode performed more underlying tool operations. The comparison does not isolate which program design choice caused these differences.

## Recalculate offline

From the experiment directory, after installing the pinned Python dependencies:

```sh
.venv/bin/python recorded_results.py
```

This command checks the 64 task records and all 547 provider responses, reconstructs their request histories, costs, cache use, application checks and table means, then verifies the [measurements](measurements.csv) and [comparison](comparison.json). It makes no model calls, starts no service and executes no generated application code.

[recordings.json.gz](recordings.json.gz) contains selected original request/response bodies, usage receipts, client and tool events, saved results and one common producing-source snapshot. Repeated source copies are stored once; the verifier checks that each task declares those same hashes. File contents are preserved as text rather than reserializing the original JSON files. The original local records remain unchanged.

The portable recording deliberately excludes credentials, private funding journals, spending authorizations, personal paths and temporary runtime files. It is sufficient for the published cost, request-history, cache and saved-result checks. It does not independently establish provider invoice charges or reproduce the author's private budget-authorization audit. The saved model outputs are not a promise that a new paid run will return identical output, cost or time.
