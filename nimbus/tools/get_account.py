from nimbus.contracts import Account as Result
from nimbus.contracts import Strict as Arguments

from .http import request

__all__ = ["Arguments", "Result", "execute"]


async def execute(turn, args: Arguments, span):
    return await request(turn, "GET", "/account", span)
