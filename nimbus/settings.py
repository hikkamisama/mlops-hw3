import hashlib
import json
import os
import tomllib
from pathlib import Path
from secrets import compare_digest

from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[1]
CONFIG = tomllib.loads((ROOT / "config/agent.toml").read_text())
LIMITS, RETRIEVAL = CONFIG["limits"], CONFIG["retrieval"]
DATA = ROOT / "data"
PROMPTS = {k: (ROOT / f"config/{k}.txt").read_text() for k in ("plan", "answer")}
IDENTITIES = {
    x["user_id"]: x
    for x in json.loads((DATA / "service_state.json").read_text())["identities"]
}
DSN = (
    os.getenv("DATABASE_URL")
    or "postgresql://nimbus:" + os.getenv("DB_PASSWORD", "") + "@127.0.0.1:55331/nimbus"
)
DOMAIN = os.getenv("DOMAIN_URL", "http://127.0.0.1:55332")
KEY = os.getenv("DOMAIN_KEY", "")
TOKENS = {u: os.getenv("TOKEN_" + u.upper(), "") for u in IDENTITIES}


def digest(data):
    return hashlib.sha256(data).hexdigest()[:16]


def versions():
    source = ROOT / "nimbus"

    def fingerprint(files):
        return digest(b"".join(p.read_bytes() for p in sorted(files)))

    return {
        "code": fingerprint([*source.rglob("*.py"), source / "storage/schema.sql"]),
        "schema": fingerprint(
            [source / "contracts.py", *(source / "tools").glob("*.py")]
        ),
        "settings": fingerprint((ROOT / "config").glob("*")),
        "index": digest(
            ((DATA / "knowledge.jsonl").read_text() + dumps(RETRIEVAL)).encode()
        ),
        "corpus": fingerprint([DATA / "knowledge.jsonl", DATA / "service_state.json"]),
    }


def dumps(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def authenticate(header):
    for u, t in TOKENS.items():
        if t and compare_digest(("Bearer " + t).encode(), header.encode()):
            return u
    raise HTTPException(401, "unauthorized")
