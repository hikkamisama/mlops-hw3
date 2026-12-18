import uuid

from nimbus.contracts import Draft as Arguments
from nimbus.contracts import Proposal as Result
from nimbus.providers.openrouter import Stop

__all__ = ["Arguments", "Result", "execute"]


async def execute(turn, args: Arguments, span):
    if args.priority == "P1":
        raise Stop("invalid_priority")
    turn.draft = dict(**args.model_dump(), proposal_id=uuid.uuid4().hex)
    return turn.draft
