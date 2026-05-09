from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import httpx
from dotenv import find_dotenv, load_dotenv


_ENV_LOADED = False


def ensure_env() -> None:
    """Load .env from the repo root once. Sets FAL_KEY if only FAL_API_KEY is present."""
    global _ENV_LOADED
    if _ENV_LOADED:
        return
    dotenv_path = find_dotenv(usecwd=True)
    if dotenv_path:
        load_dotenv(dotenv_path)
    # fal-client reads FAL_KEY, but the project's .env uses FAL_API_KEY.
    if "FAL_KEY" not in os.environ and "FAL_API_KEY" in os.environ:
        os.environ["FAL_KEY"] = os.environ["FAL_API_KEY"]
    _ENV_LOADED = True


def have_fal_key() -> bool:
    ensure_env()
    return bool(os.environ.get("FAL_KEY"))


async def submit_sdxl(
    prompt: str,
    negative_prompt: str = "",
    image_size: str = "square_hd",
    num_inference_steps: int = 30,
    guidance_scale: float = 7.0,
    num_images: int = 1,
    seed: int | None = None,
    model: str = "fal-ai/fast-sdxl",
) -> dict[str, Any]:
    """Submit an SDXL job to fal.ai and await completion. Returns the full result payload."""
    ensure_env()
    import fal_client  # imported lazily so module import doesn't fail without FAL_KEY

    arguments: dict[str, Any] = {
        "prompt": prompt,
        "image_size": image_size,
        "num_inference_steps": num_inference_steps,
        "guidance_scale": guidance_scale,
        "num_images": num_images,
    }
    if negative_prompt:
        arguments["negative_prompt"] = negative_prompt
    if seed is not None:
        arguments["seed"] = seed

    handler = await fal_client.submit_async(model, arguments=arguments)
    result = await handler.get()
    return result


async def download_image(url: str) -> bytes:
    async with httpx.AsyncClient(timeout=60.0) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        return resp.content


def extract_image_urls(result: dict[str, Any]) -> list[str]:
    """fal.ai returns {'images': [{'url': ..., ...}, ...]} for SDXL endpoints."""
    images = result.get("images") or []
    return [img["url"] for img in images if isinstance(img, dict) and "url" in img]


def extract_seed(result: dict[str, Any]) -> int | None:
    seed = result.get("seed")
    return int(seed) if isinstance(seed, (int, float)) else None
