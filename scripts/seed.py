import asyncio
import sys

from nimbus.api import app
from nimbus.retrieval.search import index
from nimbus.storage.memory import rebuild


async def seed():
    async with app.router.lifespan_context(app):
        async with app.state.pool.acquire() as db:
            if "rebuild" in sys.argv:
                await rebuild(db, "main")
                print("Векторы сохранённых фактов обновлены.")
            else:
                result = (
                    (await app.state.domain.post("/seed")).raise_for_status().json()
                )
                print(
                    "Справочник загружен." if result["seeded"] else "Справочник пуст."
                )
                documents = await index(db)
                print(f"Фрагментов в поисковом индексе — {documents['chunks']}.")


if __name__ == "__main__":
    asyncio.run(seed())
