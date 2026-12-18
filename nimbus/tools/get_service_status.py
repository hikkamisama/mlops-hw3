from nimbus.contracts import ServiceArgs as Arguments
from nimbus.contracts import Status as Result

from .http import request

__all__ = ["Arguments", "Result", "execute"]


async def execute(turn, args: Arguments, span):
    return await request(turn, "GET", f"/status/{args.service_id}", span)
