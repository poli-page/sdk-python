import asyncio

from poli_page import AsyncPoliPage


async def main():
    async with AsyncPoliPage() as client:
        task = asyncio.create_task(
            client.render.pdf({"project": "billing", "template": "invoice", "data": {}})
        )
        await asyncio.sleep(0)  # let the render start
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:  # not a PoliPageError, never retried
            print("Render cancelled.")


asyncio.run(main())
