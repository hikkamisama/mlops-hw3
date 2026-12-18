from typing import Literal

from nimbus.contracts import Ticket, TicketArgs
from nimbus.providers.openrouter import Stop

from .http import request


class Arguments(TicketArgs):
    view: Literal["status", "details"] = "status"


Result = Ticket


async def execute(turn, args: Arguments, span):
    result = await request(turn, "GET", f"/{turn.space}/ticket/{args.ticket_id}", span)
    if "error" not in result and result.get("ticket_id") != args.ticket_id:
        raise Stop("ticket_id_mismatch")
    return result


def direct_answer(tool):
    if tool["state"] == "denied":
        return "Обращение не найдено или у вас нет доступа к нему."
    if tool["args"]["view"] == "status":
        ticket = tool["result"]
        return f"Статус обращения {ticket['ticket_id']} — {ticket['status']}."
    return None
