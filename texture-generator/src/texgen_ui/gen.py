from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Awaitable, Callable

from texgen_ui import fal_wrapper, project as proj_mod
from texgen_ui.config import PromptEntry, PromptLibrary
from texgen_ui.project import HistoryEntry, Project


@dataclass
class GenerationJob:
    prompt_entry: PromptEntry
    batch_index: int         # index within the batch (for labelling)
    batch_size: int
    seed: int | None = None


async def run_job(
    project: Project,
    library: PromptLibrary,
    job: GenerationJob,
    on_complete: Callable[[HistoryEntry], Awaitable[None]] | None = None,
) -> HistoryEntry | None:
    positive, negative = library.compose(job.prompt_entry)
    defaults = library.defaults

    result = await fal_wrapper.submit_sdxl(
        prompt=positive,
        negative_prompt=negative,
        image_size=defaults.image_size,
        num_inference_steps=defaults.num_inference_steps,
        guidance_scale=defaults.guidance_scale,
        num_images=1,
        seed=job.seed,
        model=defaults.model,
    )

    urls = fal_wrapper.extract_image_urls(result)
    if not urls:
        return None

    # We submit num_images=1, so one URL expected per job.
    image_bytes = await fal_wrapper.download_image(urls[0])
    entry = proj_mod.add_history(
        project,
        image_bytes=image_bytes,
        prompt_id=job.prompt_entry.id,
        prompt_used=positive,
        seed=fal_wrapper.extract_seed(result),
        model=defaults.model,
    )
    if on_complete:
        await on_complete(entry)
    return entry


async def run_batch(
    project: Project,
    library: PromptLibrary,
    prompt_entries: list[PromptEntry],
    count_per_prompt: int,
    on_complete: Callable[[HistoryEntry], Awaitable[None]] | None = None,
    concurrency: int = 4,
) -> list[HistoryEntry]:
    """Run a batch of jobs concurrently, up to `concurrency` in flight at once."""
    jobs: list[GenerationJob] = []
    for entry in prompt_entries:
        for i in range(count_per_prompt):
            jobs.append(GenerationJob(prompt_entry=entry, batch_index=i, batch_size=count_per_prompt))

    semaphore = asyncio.Semaphore(concurrency)

    async def _bounded(job: GenerationJob) -> HistoryEntry | None:
        async with semaphore:
            try:
                return await run_job(project, library, job, on_complete=on_complete)
            except Exception as exc:  # surface to caller via None; caller can log
                print(f"[gen] job failed: {job.prompt_entry.id}: {exc}")
                return None

    results = await asyncio.gather(*(_bounded(j) for j in jobs))
    return [r for r in results if r is not None]
