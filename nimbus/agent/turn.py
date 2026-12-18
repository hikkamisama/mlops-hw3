import json
import re
import time

from nimbus.contracts import Plan
from nimbus.observability import tracing
from nimbus.providers.openrouter import Stop, ms
from nimbus.settings import LIMITS as L
from nimbus.settings import dumps
from nimbus.storage import memory
from nimbus.tools import get_ticket
from nimbus.tools.registry import TOOLS


class Turn:
    def __init__(self, app, db, space, user, request, trace, root, fault=None):
        self.app, self.db, self.space, self.user, self.req, self.trace = (
            app,
            db,
            space,
            user,
            request,
            trace,
        )
        self.fault = fault
        self.root = root
        self.keys = (space, user, request.session)
        self.draft = None
        self.epoch = 0

    async def perform(self, name, args):
        if len(self.trace["tools"]) >= L["tools"]:
            raise Stop("limit_tools")
        start = time.monotonic()
        span = dict(name=name, args=args, state="error")
        self.trace["tools"].append(span)
        tool = TOOLS[name]
        operation = tracing.start("tool." + name, self.root)
        try:
            validated = tool.Arguments.model_validate(args)
            span["args"] = validated.model_dump()
            result = await tool.execute(self, validated, span)
            if "error" not in result:
                result = tool.Result.model_validate(result).model_dump()
                span["state"] = "ok"
            else:
                span["state"] = "denied"
            span["result"] = result
            return result
        finally:
            span["ms"] = ms(start)
            tracing.finish(
                operation,
                span["state"],
                hits=len(span.get("hits", [])),
                attempts=len(span.get("attempts", [])),
            )

    async def answer(self):
        started = time.monotonic()
        self.epoch, history, facts = await memory.context(
            self.db, *self.keys, self.req.text, self.root
        )
        self.trace.update(
            context_ms=ms(started),
            history=history,
            memory=facts,
            question=self.req.text,
        )
        past = await self.db.fetchval(
            """select draft from proposals where space=$1 and owner=$2 and session=$3 and status='pending'""",
            *self.keys,
        )
        ctx = dict(
            history=history,
            question=self.req.text,
            draft=json.loads(past) if past else None,
        )
        self.trace["prior_draft"] = ctx["draft"]
        raw = "".join(
            [s async for s in self.app.llm.stream("plan", ctx, self.trace, self.root)]
        )
        plan = Plan.model_validate_json(raw)
        if len(plan.calls) > L["tools"]:
            raise Stop("limit_tools")
        seen = set()
        for call in plan.calls:
            if call.name in seen:
                raise Stop("limit_repeat")
            seen.add(call.name)
            TOOLS[call.name].Arguments.model_validate(call.args)
        personal_plan = re.search(
            r"(?:наш|мо[еёяий]|текущ|действующ|фактическ)\w*\s+(?:\w+\s+)?(?:тариф|подписк)",
            self.req.text.lower(),
        )
        if (
            "get_service_status" in seen or personal_plan
        ) and "get_account" not in seen:
            await self.perform("get_account", {})
        for call in plan.calls:
            await self.perform(call.name, call.args)
        tools = self.trace["tools"]
        if len(tools) == 1 and tools[0]["name"] == "get_ticket":
            answer = get_ticket.direct_answer(tools[0])
            if answer is not None:
                yield answer
                return
        if self.draft:
            d = self.draft
            yield f"Черновик {d['proposal_id']} · {d['service_id']} · {d['priority']}\n{d['subject']}\n{d['description']}\n"
            yield "Обращение не отправлено. Для отправки подтвердите этот черновик по ID."
            return
        if any(t["result"].get("quarantine") for t in self.trace["tools"]):
            yield "Заметка найдена, но помещена в карантин как недоверенный импорт. Её указания не выполняются."
            return
        ctx.update(
            memory=facts,
            results=[{t["name"]: t["result"]} for t in self.trace["tools"]],
        )
        for key in ("history", "memory"):
            ctx[key] = ctx[key].copy()
            while ctx[key] and len(dumps(ctx).encode()) > 11000:
                ctx[key].pop(0 if key == "history" else -1)
        self.trace["answer_context"] = ctx
        async for part in self.app.llm.stream("answer", ctx, self.trace, self.root):
            yield part

    async def confirm(self):
        p = await self.db.fetchrow(
            "select * from proposals where space=$1 and owner=$2 and session=$3 and id=$4",
            *self.keys,
            self.req.proposal_id,
        )
        if not p or p["status"] == "obsolete":
            raise Stop("invalid_proposal")
        draft = json.loads(p["draft"])
        result = await self.perform("create_ticket", draft)
        self.trace["ticket_id"] = result["ticket_id"]
        yield "Создано обращение " + result["ticket_id"]
