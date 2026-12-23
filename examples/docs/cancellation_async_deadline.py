import asyncio
from poli_page import AsyncPoliPage

async def render_with_deadline() -> bytes:
    async with AsyncPoliPage() as client:
        return await asyncio.wait_for(
            client.render.pdf({
                "project": "billing",
                "template": "invoice",
                "data": {"invoiceNumber": "INV-001", "total": 1280},
            }),
            timeout=5.0,
        )

pdf = asyncio.run(render_with_deadline())
