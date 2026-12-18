import argparse
import asyncio
import json
import uuid

import httpx

from nimbus.providers.openrouter import OpenRouter, Stop
from nimbus.settings import TOKENS


async def probe(model):
    llm = OpenRouter(model)
    try:
        async for _ in llm.stream("plan", {"question": "Привет"}, dict(llm=[])):
            pass
        print(f"Модель {model} ответила на проверочный запрос.")
    except Stop as e:
        if str(e) == "missing_token":
            print("Ключ модели не задан. Проверка генерации пропущена.")
        else:
            print(f"Ошибка при проверке модели {model} — {e}")
    finally:
        await llm.client.aclose()


p = argparse.ArgumentParser()
p.add_argument(
    "op",
    choices=["health", "chat", "confirm", "remember", "delete", "history", "trace"],
)
p.add_argument("value", nargs="?", default="")
p.add_argument("--user", default="alice", choices=list(TOKENS))
p.add_argument("--session", default="demo")
p.add_argument("--key", default=uuid.uuid4().hex)
a = p.parse_args()
headers = {}
if a.op != "health":
    if not TOKENS[a.user]:
        p.error(
            "Нет токена пользователя. Выполните make setup и загрузите настройки командой . ./scripts/env.sh"
        )
    headers["Authorization"] = "Bearer " + TOKENS[a.user]
with httpx.Client(
    base_url="http://127.0.0.1:55330",
    timeout=45,
    headers=headers,
) as c:
    if a.op == "health":
        info = c.get("/health").raise_for_status().json()
        print(f"Активная конфигурация — {info['config']} · модель {info['model']}")
        print(f"PostgreSQL {info['postgres'].split()[0]} · pgvector {info['pgvector']}")
        print(f"Фрагментов в поисковом индексе — {info['documents']}")
        print(
            "Справочник загружен." if info["domain"]["seeded"] else "Справочник пуст."
        )
        if not info["documents"] or not info["domain"]["seeded"]:
            print("Для загрузки учебных данных выполните make seed.")
        assert info["postgres"] and info["pgvector"]
        httpx.get("http://127.0.0.1:16686/api/services").raise_for_status()
        print("Jaeger доступен — http://127.0.0.1:16686")
        asyncio.run(probe(info["model"]))
    elif a.op in ("chat", "confirm"):
        path = "/messages" if a.op == "chat" else "/confirm"
        body = dict(session=a.session, idempotency_key=a.key)
        body["text" if a.op == "chat" else "proposal_id"] = a.value
        with c.stream("POST", path, json=body) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if line.startswith("event: "):
                    typ = line[7:]
                if not line.startswith("data: "):
                    continue
                x = json.loads(line[6:])
                if typ == "text":
                    print(x, end="", flush=True)
                if typ == "end":
                    print(
                        f"\nЗапрос {x['id']} · {x['config']} · {x['ms']} мс · {x['state']}"
                    )
                    if x.get("error"):
                        print(f"Причина — {x['error']}")
                    if x.get("otel_trace_id"):
                        print(
                            f"Трасса — http://127.0.0.1:16686/trace/{x['otel_trace_id']}"
                        )
    else:
        if a.op == "remember":
            name, value = a.value.split("=", 1)
            r = c.put("/memory/" + name, json={"value": value})
        if a.op == "delete":
            r = c.delete("/memory/" + a.value)
        if a.op == "history":
            r = c.get("/history/" + a.session)
        if a.op == "trace":
            r = c.get("/traces/" + a.value)
        print(json.dumps(r.raise_for_status().json(), ensure_ascii=False, indent=2))
