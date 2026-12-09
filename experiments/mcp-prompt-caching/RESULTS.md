# Recorded live results

Run: `results/live-20261209` (December 9, 2026).

All 216 tasks passed the final-answer checks. The run contains 432 generation requests and 216 actual MCP tool executions. Total estimated standard-price usage charges: **US$6.7405464**.

| Client | Model | Caching off | Caching on | Reduction |
| --- | --- | --- | --- | --- |
| langchain | claude-sonnet-5-5 | $0.350966 | $0.1354096 | 61.4% |
| langchain | claude-opus-5-5 | $0.698972 | $0.2700904 | 61.4% |
| langchain | claude-fable-5-2 | $1.395760 | $0.5163628 | 63.0% |
| spring-ai | claude-sonnet-5-5 | $0.345242 | $0.1407116 | 59.2% |
| spring-ai | claude-opus-5-5 | $0.687356 | $0.2805544 | 59.2% |
| spring-ai | claude-fable-5-2 | $1.378872 | $0.5402496 | 60.8% |

Each row contains 18 tasks per condition, including both model turns. Reduction is the difference between caching-off and caching-on charges, divided by caching-off charges. All four usage counters contribute: ordinary input, cache writes, cache reads and output.

These are within-client comparisons using fictional records and six question meanings repeated across three batches. Native schemas and tool-result encodings differ between clients, so the table does not rank the clients against one another. Prices are estimates using the rates saved with the run, not an invoice. Timings and model outputs can differ in a future run.

Recalculate every row:

```bash
python3 reproduce.py recorded
```

The raw captures, source snapshots, tool events, plan and configuration are beside `summary.json`.
