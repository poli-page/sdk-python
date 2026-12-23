import asyncio

from poli_page import AsyncPoliPage


async def main():
    async with AsyncPoliPage() as client:  # reads POLI_PAGE_API_KEY
        pdf = await client.render.pdf(
            {
                "project": "getting-started",
                "template": "welcome",
                "data": {"name": "SDK Demo"},
            }
        )


asyncio.run(main())
