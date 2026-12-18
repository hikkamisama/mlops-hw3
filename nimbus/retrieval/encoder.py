"""CPU inference for the pinned 3-layer RuBERT-tiny2, CLS pooling, tanh GELU."""

from functools import lru_cache

import numpy as np
from safetensors.numpy import load_file
from tokenizers import Tokenizer

from nimbus.settings import ROOT


@lru_cache(maxsize=1)
def model():
    tokenizer = Tokenizer.from_file(str(ROOT / ".cache/tokenizer.json"))
    tokenizer.enable_truncation(max_length=256)
    return tokenizer, load_file(ROOT / ".cache/model.safetensors")


@lru_cache(maxsize=256)
def encode(text):
    tokenizer, w = model()
    ids = tokenizer.encode(text).ids

    def norm(x, p):
        centered = x - x.mean(-1, keepdims=True)
        return (
            centered
            / np.sqrt((centered**2).mean(-1, keepdims=True) + 1e-12)
            * w[p + ".LayerNorm.weight"]
            + w[p + ".LayerNorm.bias"]
        )

    def linear(x, p):
        return x @ w[p + ".weight"].T + w[p + ".bias"]

    x = norm(
        w["bert.embeddings.word_embeddings.weight"][ids]
        + w["bert.embeddings.position_embeddings.weight"][: len(ids)]
        + w["bert.embeddings.token_type_embeddings.weight"][0],
        "bert.embeddings",
    )
    for layer in range(3):
        prefix = f"bert.encoder.layer.{layer}."
        q, k, v = [
            linear(x, prefix + "attention.self." + name)
            .reshape(len(ids), 12, 26)
            .transpose(1, 0, 2)
            for name in ("query", "key", "value")
        ]
        logits = q @ k.transpose(0, 2, 1) / (26**0.5)
        weights = np.exp(logits - logits.max(-1, keepdims=True))
        mix = (
            (weights / weights.sum(-1, keepdims=True) @ v)
            .transpose(1, 0, 2)
            .reshape(len(ids), 312)
        )
        att = prefix + "attention.output"
        x = norm(x + linear(mix, att + ".dense"), att)
        hidden = linear(x, prefix + "intermediate.dense")
        hidden = (
            0.5 * hidden * (1 + np.tanh(0.79788456 * (hidden + 0.044715 * hidden**3)))
        )
        x = norm(x + linear(hidden, prefix + "output.dense"), prefix + "output")
    return (x[0] / np.linalg.norm(x[0])).tolist()
