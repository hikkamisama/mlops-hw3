"""Verify restart and rollback using one live dialog. Costs three real messages."""

import json
import subprocess
import uuid
from pathlib import Path

import httpx

from evaluation.scenarios import headers, parse


def run():
    address = "http://127.0.0.1:55330"
    session = "rollout-" + uuid.uuid4().hex[:12]
    steps = [
        ("baseline", "Какой лимит одного файла для Team?"),
        ("candidate", "Какой у моей организации фактический тариф?"),
        ("baseline", "Напомни, какой лимит файла мы обсуждали в начале?"),
    ]
    rows = []
    for i, (cfg, text) in enumerate(steps):
        subprocess.run(["make", "switch", "CONFIG=" + cfg], check=True)
        with httpx.Client(base_url=address, headers=headers("alice"), timeout=45) as c:
            assert c.get("/health").json()["config"] == cfg
            history = c.get("/history/" + session).json()
            assert len(history) == i
            trace, _ = parse(
                c.post(
                    "/messages",
                    json=dict(
                        session=session, text=text, idempotency_key=uuid.uuid4().hex
                    ),
                )
            )
            assert (
                trace["config"] == cfg
                and trace["history"] == history
                and trace["state"] == "completed"
            )
            print(cfg, trace["id"], len(history), trace["answer"][:90], flush=True)
            rows.append(trace)
    path = Path("runs") / (session + ".json")
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
    print(path, flush=True)
    subprocess.run(["make", "switch", "CONFIG=candidate"], check=True)


if __name__ == "__main__":
    run()
