from nimbus.observability import tracing
from nimbus.retrieval.search import vector
from nimbus.settings import LIMITS, dumps


async def update(db, space, user, name, value, stale=False):
    async with db.transaction():
        version = await db.fetchval(
            """insert into facts values($1,$2,$3,1,$4,$5)
         on conflict(space,owner,name) do update set version=facts.version+1,
         value=excluded.value,deleted=excluded.deleted returning version""",
            space,
            user,
            name,
            value,
            value is None,
        )
        if not stale:
            await db.execute(
                "delete from vectors where space=$1 and owner=$2 and name=$3",
                space,
                user,
                name,
            )
            if value is not None:
                await db.execute(
                    "insert into vectors values ($1,$2,$3,$4,$5::vector)",
                    space,
                    user,
                    name,
                    version,
                    await vector(name + " " + value),
                )
    return dict(name=name, version=version, deleted=value is None)


async def rebuild(db, space):
    async with db.transaction():
        await db.execute("lock table facts in share mode")
        await db.execute("delete from vectors where space=$1", space)
        for row in await db.fetch(
            "select owner,name,version,value from facts where space=$1 and not deleted",
            space,
        ):
            await db.execute(
                "insert into vectors values ($1,$2,$3,$4,$5::vector)",
                space,
                *row[:3],
                await vector(row["name"] + " " + row["value"]),
            )


async def context(db, space, user, session, text, parent):
    async with db.transaction(isolation="repeatable_read"):
        with tracing.stage("pgvector.memory", parent) as memory:
            epoch = await db.fetchval(
                "select coalesce(sum(version),0) from facts where space=$1 and owner=$2",
                space,
                user,
            )
            rows = await db.fetch(
                """select name,value,version,1-(embedding <=> $3::vector) score
              from vectors join facts using(space,owner,name,version)
              where space=$1 and owner=$2 and not deleted order by embedding <=> $3::vector limit $4""",
                space,
                user,
                await vector(text),
                LIMITS["memory_k"],
            )
            memory.set_attribute("facts", len(rows))
        with tracing.stage("postgres.history", parent) as dialog:
            history = []
            for r in await db.fetch(
                """select question,answer from turns where space=$1 and owner=$2 and session=$3
                    and epoch=$4 order by created desc limit 6""",
                space,
                user,
                session,
                int(epoch),
            ):
                if len(dumps([*history, dict(r)]).encode()) > LIMITS["history_bytes"]:
                    break
                history.insert(0, dict(r))
            dialog.set_attribute("turns", len(history))
    return int(epoch), history, [dict(r) for r in rows]
