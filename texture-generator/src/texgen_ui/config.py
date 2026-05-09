from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field


class StyleBlock(BaseModel):
    positive: str = ""
    negative: str = ""


class Defaults(BaseModel):
    model: str = "fal-ai/fast-sdxl"
    image_size: str = "square_hd"
    num_inference_steps: int = 30
    guidance_scale: float = 7.0
    num_images: int = 1
    format: str = "png"


class PromptEntry(BaseModel):
    id: str
    label: str
    category: str = "general"
    prompt: str


class PromptLibrary(BaseModel):
    version: int = 1
    name: str = "Unnamed Library"
    style: StyleBlock = Field(default_factory=StyleBlock)
    defaults: Defaults = Field(default_factory=Defaults)
    prompts: list[PromptEntry] = Field(default_factory=list)

    def by_id(self, prompt_id: str) -> PromptEntry | None:
        return next((p for p in self.prompts if p.id == prompt_id), None)

    def categories(self) -> dict[str, list[PromptEntry]]:
        grouped: dict[str, list[PromptEntry]] = {}
        for entry in self.prompts:
            grouped.setdefault(entry.category, []).append(entry)
        return grouped

    def compose(self, entry: PromptEntry) -> tuple[str, str]:
        """Return (full_positive, full_negative) prompts with style block joined."""
        positive = " ".join(p.strip() for p in [entry.prompt, self.style.positive] if p.strip())
        negative = self.style.negative.strip()
        return positive, negative


def load_library(path: Path) -> PromptLibrary:
    raw: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return PromptLibrary.model_validate(raw)


def default_library_path() -> Path:
    # prompts.yaml sits next to pyproject.toml at the project root, which is
    # two levels above this file (src/texgen_ui/config.py → texture-generator/).
    return Path(__file__).resolve().parents[2] / "prompts.yaml"
