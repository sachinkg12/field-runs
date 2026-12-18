"""Compare the frozen keyword replays with local BGE similarity rankings."""

import argparse
import hashlib
import json
import os
from pathlib import Path

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"

import torch
from transformers import AutoModel, AutoTokenizer


HERE = Path(__file__).resolve().parent
MODEL = "BAAI/bge-small-en-v1.5"
REVISION = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
MODES = ("description", "name_and_description")
SHORTLIST_SIZE = 5
MODEL_FILES = {
    "model.safetensors": "3c9f31665447c8911517620762200d2245a2518d6e7208acc78cd9db317e21ad",
    "config.json": "094f8e891b932f2000c92cfc663bac4c62069f5d8af5b5278c4306aef3084750",
    "tokenizer_config.json": "9261e7d79b44c8195c1cada2b453e55b00aeb81e907a6664974b4d7776172ab3",
    "tokenizer.json": "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
    "special_tokens_map.json": "b6d346be366a7d1d48332dbc9fdf3bf8960b5d879522b7799ddba59e76237ee3",
    "vocab.txt": "07eced375cec144d27c900241f3e339478dec958f92fddbc551f295c992038a3",
}


def encode(texts, tokenizer, model):
    vectors = []
    for start in range(0, len(texts), 32):
        batch = tokenizer(texts[start : start + 32], padding=True, return_tensors="pt")
        if batch["input_ids"].shape[1] > model.config.max_position_embeddings:
            raise ValueError("Text would exceed the embedding model's context")
        with torch.inference_mode():
            cls = model(**batch).last_hidden_state[:, 0]
            vectors.append(torch.nn.functional.normalize(cls, p=2, dim=1))
    return torch.cat(vectors)


def replay(model_dir):
    for filename, expected in MODEL_FILES.items():
        with (model_dir / filename).open("rb") as handle:
            if hashlib.file_digest(handle, "sha256").hexdigest() != expected:
                raise ValueError(f"Unexpected model file: {filename}")
    frozen_bytes = (HERE / "inputs.json").read_bytes()
    frozen = json.loads(frozen_bytes)
    tools = frozen["tools"]
    names = [tool["name"] for tool in tools]
    observations = frozen["observations"]
    queries = list(dict.fromkeys(row["query"] for row in observations))
    if len(names) != 100 or len(set(names)) != 100 or len(observations) != 6 or len(queries) != 3:
        raise ValueError("Frozen catalog or search observations do not match the study")
    torch.set_num_threads(1)
    tokenizer = AutoTokenizer.from_pretrained(model_dir, local_files_only=True, trust_remote_code=False)
    model = AutoModel.from_pretrained(
        model_dir, local_files_only=True, trust_remote_code=False, use_safetensors=True,
    ).eval()
    query_vectors = encode([QUERY_PREFIX + query for query in queries], tokenizer, model)
    by_query = {query: {} for query in queries}
    for mode in MODES:
        documents = [
            tool["description"] if mode == "description" else f'{tool["name"]}: {tool["description"]}'
            for tool in tools
        ]
        scores = query_vectors @ encode(documents, tokenizer, model).T
        for query, row in zip(queries, scores.tolist(), strict=True):
            ranking = sorted(zip(names, row, strict=True), key=lambda pair: (-pair[1], pair[0]))
            positions = {name: rank for rank, (name, _) in enumerate(ranking, 1)}
            by_query[query][mode] = {
                "approved_rank": positions[frozen["approved_tool"]],
                "archive_rank": positions[frozen["archive_tool"]],
                "first_five": [name for name, _ in ranking[:SHORTLIST_SIZE]],
                "ranked": [{"name": name, "cosine": round(score, 8)} for name, score in ranking],
            }
    return {
        "model": MODEL,
        "model_revision": REVISION,
        "inputs_sha256": hashlib.sha256(frozen_bytes).hexdigest(),
        "weights_sha256": MODEL_FILES["model.safetensors"],
        "query_prefix": QUERY_PREFIX,
        "queries": by_query,
        "observations": [
            {**row, "semantic": {
                mode: {k: v for k, v in by_query[row["query"]][mode].items() if k != "ranked"}
                for mode in MODES
            }}
            for row in observations
        ],
    }


def comparable(result):
    summary = {
        key: result[key]
        for key in ("model", "model_revision", "inputs_sha256", "weights_sha256", "query_prefix", "observations")
    }
    summary["ranked_names"] = {
        query: {mode: [entry["name"] for entry in details["ranked"]] for mode, details in modes.items()}
        for query, modes in result["queries"].items()
    }
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, required=True, help="Local snapshot of the pinned model")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--out", type=Path)
    action.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    result = replay(args.model_dir)
    if args.verify:
        reference = json.loads((HERE / "results.json").read_text())
        if comparable(result) != comparable(reference):
            raise ValueError("Inputs, weights, or recorded rankings differ")
        print("Verified six observations, three query texts, two embedding inputs.")
    else:
        with args.out.open("x") as out:
            json.dump(result, out, indent=2)
            out.write("\n")


if __name__ == "__main__":
    main()
