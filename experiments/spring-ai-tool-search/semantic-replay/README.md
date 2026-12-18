# Offline semantic replay

This compares the candidates each search strategy returns for the same 100-tool maintenance catalog. It replays six recorded Opus manual searches covering three distinct query texts. The archived and approved pump tools are separate candidates.

- **Frozen inputs:** Tool names and descriptions match the first all-tools request in each client’s recorded Opus comparison. The six exact queries and keyword rankings come from the original audited replay. Run identifiers refer to the fictional study schedule.
- **Semantic ranking:** CPU inference with BAAI/bge-small-en-v1.5, revision 5c38ec7c405ec4b44b94cc5a9bb96e735b38267a. Embed the query with the model card's retrieval prefix and rank with cosine similarity on normalized first-token vectors. The primary condition uses descriptions. The sensitivity condition adds names to the descriptions. Everything else stays the same. Ties break by tool name. Compare the first five, with no additional similarity threshold.
- **Scope:** The result measures candidate visibility for fixed queries. The embedding model runs locally. There are no hosted API calls, model-generated answers, token charges, or latency measurements in this replay.

To reproduce, install the pinned Python 3.12 dependencies and obtain the pinned [model snapshot](https://huggingface.co/BAAI/bge-small-en-v1.5/tree/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a) locally. The script checks the hashes of the weights and tokenizer files and disables online access through the model libraries. Model weights are obtained separately under their own license.

```sh
python replay.py --model-dir /path/to/local/model-snapshot --verify
python replay.py --model-dir /path/to/local/model-snapshot --out reproduced.json
```

Verification compares the frozen inputs, model identity, the approved and archived ranks, each shortlist, and the ordered names of all 100 candidates with the saved result. Fresh output requires a new filename. The keyword ranks are frozen comparison evidence from the original replay. This script recomputes the semantic ranks.
