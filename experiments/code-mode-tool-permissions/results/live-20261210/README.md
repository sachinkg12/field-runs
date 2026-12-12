# Recorded live study

Raw provider bodies, task states and captured elapsed values are retained unchanged. `comparison/audit-reviewed.json`, `comparison-reviewed.csv` and `summary.json` give the current analysis. One inconsistent timing is excluded only from latency; all 72 cost and operation observations remain. See `comparison/timing-review.json` for the exact record. Initial analyses remain in `comparison/audit.json` and `analysis-history/`.

The 88 live tasks comprise 4 smoke, 12 pilot and 72 comparison tasks. The complete standard-price usage estimate is USD 1.116182, with 352 settled requests and no unresolved reservation. The comparison itself costs USD 0.917372. Three automatic phrase flags are preserved separately from the nine-text content review. Prepared software cases are stored separately under `results/software-20261210/`.

Use `python3 reproduce.py recorded` from the experiment folder to recompute the observations without model access. Current analysis code validates the raw bytes, source hashes, operation links, usage charges and declared timing exclusion. The source versions used to produce model records remain in each stage's `source/` directory.
