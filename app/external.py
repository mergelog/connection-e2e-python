"""Bound the complete external exchange, including slow streaming bodies."""
import asyncio
import httpx


async def fetch_catalog(base, source, project_id, deadline=5):
    async with asyncio.timeout(deadline):
        async with httpx.AsyncClient(timeout=deadline, trust_env=False, follow_redirects=False) as client:
            async with client.stream('GET', base.rstrip('/') + '/catalog', params={'source': source},
                                     headers={'X-Project-ID': str(project_id)}) as response:
                response.raise_for_status()
                raw = bytearray()
                async for chunk in response.aiter_bytes():
                    raw.extend(chunk)
                    if len(raw) > 100000:
                        raise ValueError('response too large')
                return bytes(raw)
