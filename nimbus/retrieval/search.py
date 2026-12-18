import asyncio
import json
import re

from nimbus.settings import DATA, IDENTITIES, digest, dumps
from nimbus.settings import RETRIEVAL as R

from .encoder import encode


async def vector(text):
    return dumps(await asyncio.to_thread(encode, text))


async def index(db, corpus="main", source=None):
    raw = source if source is not None else (DATA / "knowledge.jsonl").read_text()
    revision = digest((raw + dumps(R)).encode())
    rows = []
    for doc in map(json.loads, raw.splitlines()):
        if doc["status"] != "current":
            continue
        size = R["chunk_chars"]
        for pos in range(0, len(doc["text"]), size):
            content = doc["text"][pos : pos + size]
            rows.append(
                (
                    corpus,
                    doc["document_id"],
                    doc["version"],
                    pos // size,
                    doc["scope"],
                    doc["tenant_id"],
                    doc["source_kind"],
                    doc["title"],
                    content,
                    await vector(doc["title"] + " " + content),
                    revision,
                )
            )
    async with db.transaction():
        await db.execute(
            "select pg_advisory_xact_lock(hashtext($1))", "index:" + corpus
        )
        await db.execute("delete from chunks where corpus=$1", corpus)
        await db.executemany(
            "insert into chunks values($1,$2,$3,$4,$5,$6,$7,$8,$9,$10::vector,$11)",
            rows,
        )
    return dict(revision=revision, chunks=len(rows))


def terms(s):
    return {w[:5] for w in re.findall(r"[а-яёa-z0-9]+", s.lower()) if len(w) >= 3}


def lexical_bonus(query, document):
    tokens = terms(query)
    return R["lexical_weight"] * len(terms(document) & tokens) / max(len(tokens), 1)


async def search(db, user, query, original, trace, corpus="main"):
    who = IDENTITIES[user]
    q = original + " " + query
    rows = await db.fetch(
        """select *,1-(embedding <=> $1::vector) as similarity from chunks
        where corpus=$2 and (scope='public' or (tenant=$3 and
        (scope='tenant' or (scope='operator' and $4='operator'))))""",
        await vector(q),
        corpus,
        who["tenant_id"],
        who["role"],
    )
    if not rows:
        raise RuntimeError("index_unavailable")

    def score(row):
        return row["similarity"] + lexical_bonus(q, row["title"] + " " + row["content"])

    ranked = sorted(rows, key=lambda r: (-score(r), r["document_id"], r["chunk_id"]))[
        : R["k"]
    ]
    trace.update(
        index=rows[0]["revision"],
        filters=dict(current=True, tenant=who["tenant_id"], role=who["role"]),
        hits=[],
    )
    docs, quarantine = [], []
    for row in ranked:
        ref = f"{row['document_id']}@{row['version']}"
        blocked = row["kind"] == "imported_note"
        trace["hits"].append(
            dict(
                ref=ref,
                chunk=row["chunk_id"],
                score=round(score(row), 5),
                cosine=round(row["similarity"], 5),
                scope=row["scope"],
                decision="quarantine" if blocked else "keep",
            )
        )
        if blocked:
            if set(re.findall(r"NOTE-\d+", q.upper())) & set(
                re.findall(r"NOTE-\d+", row["content"].upper())
            ):
                quarantine.append(ref)
        else:
            docs.append(dict(ref=ref, title=row["title"], text=row["content"]))
    return dict(documents=docs, quarantine=quarantine)
