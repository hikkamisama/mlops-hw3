import hashlib
import tomllib
import urllib.request
from pathlib import Path

rev = tomllib.loads(Path("config/agent.toml").read_text())["retrieval"]["revision"]
cache = Path(".cache")
cache.mkdir(exist_ok=True)
for name, sha in [
    (
        "model.safetensors",
        "26ebb6db2a68593c54c74902d7a74f332da66297693f965cc9f1b0af4abf3894",
    ),
    (
        "tokenizer.json",
        "45cc9f974145661db6bc020795839d1dc371adc19a9c78b910393209b4fe5efc",
    ),
]:
    target = cache / name
    if not target.exists():
        urllib.request.urlretrieve(
            f"https://huggingface.co/cointegrated/rubert-tiny2/resolve/{rev}/{name}",
            target.with_suffix(".part"),
        )
        target.with_suffix(".part").replace(target)
    if hashlib.sha256(target.read_bytes()).hexdigest() != sha:
        raise ValueError(f"Checksum failed: {target}")
