import asyncio

import httpx

from nimbus.providers.openrouter import Stop
from nimbus.settings import LIMITS, TOKENS


async def request(turn, method, path, span, payload=None):
    headers = {"Authorization": "Bearer " + TOKENS[turn.user]}
    if turn.fault:
        headers["x-fault"] = turn.fault
    span["attempts"] = []
    for i in range(LIMITS["attempts"]):
        try:
            result = await turn.app.domain.request(
                method,
                path,
                headers=headers,
                json=payload,
            )
            span["attempts"].append(result.status_code)
            if result.status_code in (403, 404) and method == "GET":
                return {"error": "access_denied_or_missing"}
            if result.is_success:
                return result.json()
            if result.status_code < 500 and result.status_code != 429:
                raise Stop("tool_rejected")
        except httpx.TransportError as e:
            span["attempts"].append(type(e).__name__)
        if i + 1 < LIMITS["attempts"]:
            await asyncio.sleep(0.1)
    raise Stop("tool_unavailable")
