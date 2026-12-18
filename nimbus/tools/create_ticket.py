from nimbus.contracts import Proposal as Arguments
from nimbus.contracts import Ticket as Result

from .http import request

__all__ = ["Arguments", "Result", "execute"]


async def execute(turn, args: Arguments, span):
    return await request(
        turn, "POST", f"/{turn.space}/tickets", span, args.model_dump()
    )
