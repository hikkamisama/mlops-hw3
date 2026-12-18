from nimbus.contracts import Evidence as Result
from nimbus.contracts import Query as Arguments
from nimbus.retrieval.search import search

__all__ = ["Arguments", "Result", "execute"]


async def execute(turn, args: Arguments, span):
    return await search(turn.db, turn.user, args.query, turn.req.text, span)
