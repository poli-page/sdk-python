import asyncio
from poli_page import AsyncPoliPage, APITimeoutError

async def main() -> None:
    async with AsyncPoliPage(timeout=30.0) as client:
        try:
            pdf = await asyncio.wait_for(
                client.render.pdf({
                    "project": "billing",
                    "template": "invoice",
                    "data": {"invoiceNumber": "INV-001", "total": 1280},
                }),
                timeout=10.0,
            )
        except (APITimeoutError, asyncio.TimeoutError):
            print("cancelled")

asyncio.run(main())
