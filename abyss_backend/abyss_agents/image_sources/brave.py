"""The open web, through Brave image search: photographs from any site --
places, landscapes, cities, nature, food, everyday scenes, products.

Offered to the agent as "web" (the most striking photographs of places and
scenes are on travel, tourism and photography sites, not in encyclopedias),
and also what the coordinator (abyss_agents/images.py) tops up any subject with
when its chosen sources came back short. Stock-photo libraries are left out
(web_images.py). Off without ABYSS_CONFIG.IMAGES.brave_api_key."""
from __future__ import annotations

import httpx

from abyss_agents import web_images
from abyss_agents.image_sources.base import ImageSource


async def search(client: httpx.AsyncClient, query: str, limit: int) -> list[dict]:
    return await web_images.web_search(client, query, 2 * limit)


SOURCE = ImageSource(
    "web",
    "photographs from across the web -- the best choice for places, landscapes, cities, "
    "travel, nature, wildlife, food and everyday scenes (credited to their site)",
    search,
    available=lambda: bool(web_images.brave_api_key()),
    # The open web changes, and a search engine's results are its own: kept briefly.
    cache_seconds=6 * 3600,
)
