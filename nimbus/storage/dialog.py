from nimbus.settings import dumps


async def commit(db, keys, request, trace, draft, epoch):
    if draft:
        await db.execute(
            """update proposals set status='obsolete' where space=$1 and owner=$2 and session=$3 and status='pending'""",
            *keys,
        )
        await db.execute(
            "insert into proposals values($1,$2,$3,$4,$5,'pending',null)",
            draft["proposal_id"],
            *keys,
            dumps(draft),
        )
        trace["proposal"] = draft
    if "ticket_id" in trace:
        await db.execute(
            "update proposals set ticket=$1,status='created' where id=$2",
            trace["ticket_id"],
            request.proposal_id,
        )
    else:
        await db.execute(
            "insert into turns(id,space,owner,session,question,answer,epoch) values ($1,$2,$3,$4,$5,$6,$7)",
            trace["id"],
            *keys,
            request.text,
            trace["answer"],
            epoch,
        )
