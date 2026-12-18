"""Offline dev benchmark using original questions, without planner rewrites."""

import json
import statistics
import time

import numpy as np

from nimbus.retrieval.encoder import encode
from nimbus.retrieval.search import lexical_bonus
from nimbus.settings import DATA, IDENTITIES, RETRIEVAL

BGE_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"


def bge_encoder():
    import torch
    from transformers import AutoModel, AutoTokenizer

    torch.set_num_threads(4)
    tokenizer = AutoTokenizer.from_pretrained("BAAI/bge-m3", revision=BGE_REVISION)
    model = AutoModel.from_pretrained(
        "BAAI/bge-m3", revision=BGE_REVISION, use_safetensors=False
    ).eval()

    @torch.inference_mode()
    def embed(text):
        tokens = tokenizer(text, return_tensors="pt", truncation=True, max_length=256)
        cls = model(**tokens).last_hidden_state[:, 0]
        return torch.nn.functional.normalize(cls)[0].numpy()

    return embed


def lines(filename):
    return map(json.loads, (DATA / filename).read_text().splitlines())


def accessible(doc, who):
    return doc["scope"] == "public" or (
        doc["tenant_id"] == who["tenant_id"]
        and (doc["scope"] == "tenant" or who["role"] == "operator")
    )


def compare(embed):
    chunks = []
    size = RETRIEVAL["chunk_chars"]
    for doc in lines("knowledge.jsonl"):
        if doc["status"] != "current":
            continue
        for pos in range(0, len(doc["text"]), size):
            text = doc["title"] + " " + doc["text"][pos : pos + size]
            chunks.append((doc, text, np.asarray(embed(text))))
    rows = []
    for case in lines("cases_dev.jsonl"):
        for step in case["steps"]:
            if not step.get("expected_sources"):
                continue
            query = step["text"]
            who = IDENTITIES[step["user_id"]]
            start = time.perf_counter()
            vec = np.asarray(embed(query))
            ms = round(1000 * (time.perf_counter() - start), 3)
            ranked = sorted(
                (-(float(vec @ v) + lexical_bonus(query, text)), doc["document_id"])
                for doc, text, v in chunks
                if accessible(doc, who)
            )
            ids = [name for _, name in ranked]
            ranks = {
                src: ids.index(src) + 1 if src in ids else None
                for src in step["expected_sources"]
            }
            rows.append(dict(case=case["case_id"], ranks=ranks, ms=ms))
    return dict(
        dim=len(vec),
        median_ms=statistics.median(r["ms"] for r in rows),
        total=len(rows),
        hits={
            k: sum(
                all(rank and rank <= k for rank in r["ranks"].values()) for r in rows
            )
            for k in (1, 3, 5)
        },
        rows=rows,
    )


if __name__ == "__main__":
    print(
        json.dumps(
            {"rubert": compare(encode.__wrapped__), "bge-m3": compare(bge_encoder())},
            indent=2,
        )
    )
